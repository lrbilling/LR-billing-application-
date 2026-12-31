"""
Cloud data retention, permanent local archival, and multi-device guard service.

Rules:
- Triggers notify Admin only (never auto-delete):
  1. Oldest eligible data spans > 6 full years before today_ist().
  2. Database size > 950 MB (suppressed right after a purge until size actually shrinks).
- Purge runs ONLY on the primary PC (LOCAL_ARCHIVE_URL on 127.0.0.1 + loopback request)
  and ONLY by Admin, one oldest calendar year at a time:
  1. Runs a fresh backup & restore verification first (stops if it fails).
  2. Copies that year + referenced parent rows into the permanent local archive DB
     (lr_residency_archive, never touched by backup pruning).
  3. Verifies row counts, money totals (paise), and SHA-256 record content hashes.
  4. Deletes that year from Neon in ONE transaction, saves archived_up_to_date, and logs it.
- Viewing old data:
  - Primary PC (LOCAL_ARCHIVE_URL on 127.0.0.1 + loopback client): merges Neon + archive
    deduplicating strictly by primary key (zero double counting).
  - Every other device (phones, LAN PCs, online link): NEVER falls back. Raises HTTP 409
    with the exact message when a date/report/search crosses archived_up_to_date.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, status
from sqlalchemy import create_engine, delete, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, joinedload

from app.config import normalize_sqlalchemy_url, settings
from app.models import (
    AdminNotification,
    AppNotification,
    AppNotificationClear,
    AppNotificationRead,
    AuditLog,
    AuditorReport,
    Bill,
    BillExtraCharge,
    BillingRecord,
    Booking,
    BookingPayment,
    BookingRoom,
    DataRetentionState,
    Expense,
    ExpenseCategory,
    ExpenseEvent,
    ExpenseReceipt,
    ExpenseRoom,
    Guest,
    HotelSettings,
    MockEmail,
    NonBillingRecord,
    ReportEvent,
    ReservationRoomType,
    Room,
    RoomMaintenance,
    UserSession,
    SheetsSyncQueue,
    User,
)
from app.services.audit import write_audit_log
from app.services.money import paise_to_rupees
from app.services.notifications import record_notification
from app.services.time_ist import today_ist

SIZE_TRIGGER_BYTES = 950 * 1024 * 1024  # 950 MiB
AGE_TRIGGER_YEARS = 6
PROTECTED_RECENT_MONTHS = 12
STATE_ROW_ID = "default"
POST_PURGE_SIZE_NOTE = (
    "Deleted rows may not shrink the database size at once in PostgreSQL. "
    "The freed space is reused automatically for new records, so another purge is not triggered solely by unchanged size."
)
ARCHIVED_UNAVAILABLE_MSG = (
    "This information isn't available on this device because older records have been moved "
    "to the hotel's primary PC. Please check it there."
)

# Tables always preserved in Neon (copied as lookup references to archive when needed)
ALWAYS_KEEP_TABLES = {
    "users",
    "rooms",
    "hotel_settings",
    "expense_categories",
    "invoice_sequences",
    "used_invoice_numbers",
    "data_retention_state",
    "alembic_version",
}

LOOKUP_MODELS = (HotelSettings, User, Room, ExpenseCategory)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _cutoff_12_months_ago(ref_today: date) -> date:
    """First day guaranteed to stay inside the latest 12 months."""
    y = ref_today.year - 1
    m = ref_today.month
    d = min(ref_today.day, 28)
    return date(y, m, d)


def _age_trigger_cutoff(ref_today: date) -> date:
    """Data strictly older than 6 full years triggers the age notification."""
    y = ref_today.year - AGE_TRIGGER_YEARS
    d = min(ref_today.day, 28)
    return date(y, ref_today.month, d)


def is_local_archive_url_valid(url: str) -> bool:
    """Strictly requires LOCAL_ARCHIVE_URL pointing to 127.0.0.1."""
    raw = (url or "").strip()
    if not raw:
        return False
    parts = urlsplit(raw)
    return parts.scheme.startswith("postgres") and parts.hostname == "127.0.0.1"


def is_loopback_request(request: Optional[Request]) -> bool:
    """Returns True ONLY for direct loopback requests (never phones/LAN/proxied online link)."""
    if request is None:
        return False
    fwd = (request.headers.get("x-forwarded-for") or "").strip()
    if fwd:
        first_ip = fwd.split(",")[0].strip()
        if first_ip not in ("127.0.0.1", "::1"):
            return False
    client_host = (request.client.host if request.client else "").strip()
    return client_host in ("127.0.0.1", "::1", "testclient")


def is_primary_archive_pc(request: Optional[Request] = None) -> bool:
    """
    True ONLY when:
    - LOCAL_ARCHIVE_URL is configured and points strictly to 127.0.0.1
    - AND (when request is provided) the HTTP caller is local loopback (not a phone/LAN/online link).
    """
    if not is_local_archive_url_valid(settings.local_archive_url):
        return False
    if request is not None and not is_loopback_request(request):
        return False
    return True


def get_retention_state(db: Session) -> Optional[DataRetentionState]:
    return db.get(DataRetentionState, STATE_ROW_ID)


def get_archived_up_to_date(db: Session) -> Optional[date]:
    state = get_retention_state(db)
    return state.archived_up_to_date if state else None


def get_database_size_bytes(db: Session) -> int:
    bind = db.get_bind()
    if bind is not None and str(bind.url).startswith("postgresql"):
        return int(db.execute(text("SELECT pg_database_size(current_database())")).scalar_one() or 0)
    return 0


def _oldest_eligible_date(db: Session, ref_today: date) -> Optional[date]:
    """Finds the earliest date among archivable (non-active, non-unpaid) records."""
    candidates: list[date] = []
    cutoff_12m = _cutoff_12_months_ago(ref_today)

    unpaid_bk_ids = select(Bill.booking_id).where(Bill.balance_paise > 0)
    bk_min = db.execute(
        select(func.min(Booking.check_out_date)).where(
            Booking.status.notin_(["reserved", "checked_in"]),
            Booking.id.notin_(unpaid_bk_ids),
            Booking.check_out_date < cutoff_12m,
        )
    ).scalar_one_or_none()
    if bk_min:
        candidates.append(bk_min)

    open_maint_exp = select(RoomMaintenance.expense_id).where(
        RoomMaintenance.status == "open", RoomMaintenance.expense_id.is_not(None)
    )
    exp_min = db.execute(
        select(func.min(Expense.expense_date)).where(
            Expense.id.notin_(open_maint_exp),
            Expense.expense_date < cutoff_12m,
        )
    ).scalar_one_or_none()
    if exp_min:
        candidates.append(exp_min)

    cutoff_dt = datetime(cutoff_12m.year, cutoff_12m.month, cutoff_12m.day, tzinfo=timezone.utc)
    log_min_dt = db.execute(
        select(func.min(AuditLog.created_at)).where(AuditLog.created_at < cutoff_dt)
    ).scalar_one_or_none()
    if log_min_dt:
        candidates.append(log_min_dt.date() if isinstance(log_min_dt, datetime) else log_min_dt)

    return min(candidates) if candidates else None


def get_retention_status(
    db: Session,
    *,
    request: Optional[Request] = None,
    today: Optional[date] = None,
    db_size_bytes_override: Optional[int] = None,
    notify_if_triggered: bool = False,
) -> dict[str, Any]:
    ref_today = today or today_ist()
    state = get_retention_state(db)
    db_size = db_size_bytes_override if db_size_bytes_override is not None else get_database_size_bytes(db)
    db_size_mb = round(db_size / (1024 * 1024), 2)

    oldest_date = _oldest_eligible_date(db, ref_today)
    age_cutoff = _age_trigger_cutoff(ref_today)
    age_triggered = bool(oldest_date is not None and oldest_date <= age_cutoff)

    raw_size_exceeded = db_size > SIZE_TRIGGER_BYTES
    # Post-purge guard: if we purged before and size hasn't dropped below last_purge_size_bytes,
    # do NOT trigger another purge solely because PostgreSQL hasn't shrunk the file yet.
    size_suppressed_after_purge = bool(
        raw_size_exceeded
        and state is not None
        and state.last_purge_at is not None
        and state.last_purge_size_bytes is not None
        and db_size >= state.last_purge_size_bytes
    )
    size_triggered = raw_size_exceeded and not size_suppressed_after_purge
    triggered = age_triggered or size_triggered

    trigger_reasons: list[str] = []
    if age_triggered and oldest_date:
        trigger_reasons.append(
            f"Database holds records older than {AGE_TRIGGER_YEARS} full years (oldest eligible: {oldest_date.isoformat()})."
        )
    if size_triggered:
        trigger_reasons.append(
            f"Database size ({db_size_mb:.1f} MB) exceeds the 950 MB threshold."
        )

    if notify_if_triggered and triggered:
        # Dedupe within the last 5 hours so repeated refreshes don't spam Admin
        recent_cutoff = _utc_now() - timedelta(hours=5)
        existing = db.execute(
            select(AppNotification.id).where(
                AppNotification.kind == "retention_trigger",
                AppNotification.created_at >= recent_cutoff,
            )
        ).first()
        if existing is None:
            record_notification(
                db,
                kind="retention_trigger",
                icon="info",
                message="Cloud retention review recommended (6+ yrs or >950 MB)",
                severity="warning",
                link_url="/reports",
                is_admin_only=True,
            )

    return {
        "dbSizeBytes": db_size,
        "dbSizeMb": db_size_mb,
        "sizeThresholdMb": 950,
        "ageThresholdYears": AGE_TRIGGER_YEARS,
        "oldestEligibleDate": oldest_date.isoformat() if oldest_date else None,
        "ageTriggered": age_triggered,
        "sizeTriggered": size_triggered,
        "sizeSuppressedAfterPurge": size_suppressed_after_purge,
        "triggered": triggered,
        "triggerReasons": trigger_reasons,
        "archivedUpToDate": state.archived_up_to_date.isoformat() if (state and state.archived_up_to_date) else None,
        "lastPurgeAt": state.last_purge_at.isoformat() if (state and state.last_purge_at) else None,
        "lastPurgeYear": state.last_purge_year if state else None,
        "lastPurgeNote": state.last_purge_note if state else None,
        "postPurgeSizeNote": POST_PURGE_SIZE_NOTE,
        "isPrimaryPc": is_primary_archive_pc(request),
        "archiveConfigured": is_local_archive_url_valid(settings.local_archive_url),
        "autoDeleteEnabled": False,
    }


def raise_if_archived_for_device(
    db: Session,
    request: Optional[Request],
    *,
    start_date: Optional[date] = None,
    year: Optional[int] = None,
    all_dates_requested: bool = False,
) -> bool:
    """
    Checks whether a query touches archived data (`<= archived_up_to_date`).
    - On the Primary PC: returns True (caller should merge Neon + local archive).
    - On ANY other device: raises HTTP 409 with the exact required message — never partial totals!
    Returns False when no archived data is touched.
    """
    archived_up_to = get_archived_up_to_date(db)
    if archived_up_to is None:
        return False

    touches_archived = False
    if start_date is not None and start_date <= archived_up_to:
        touches_archived = True
    elif year is not None and date(year, 1, 1) <= archived_up_to:
        touches_archived = True
    elif all_dates_requested:
        touches_archived = True

    if not touches_archived:
        return False

    if is_primary_archive_pc(request):
        return True

    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=ARCHIVED_UNAVAILABLE_MSG,
        headers={
            "X-Archive-Code": "ARCHIVED_ON_PRIMARY_PC",
            "X-Archived-Up-To": archived_up_to.isoformat(),
        },
    )


def _row_to_dict(row: Any) -> dict[str, Any]:
    return {col.name: getattr(row, col.name) for col in row.__table__.columns}


def _canonical_value(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, datetime):
        dt_utc = v.astimezone(timezone.utc) if v.tzinfo is not None else v.replace(tzinfo=timezone.utc)
        return dt_utc.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return str(v)


def _canonical_hash(rows_by_table: dict[str, list[dict[str, Any]]]) -> str:
    """Computes a deterministic SHA-256 hash over every archived row's contents (UTC-normalized)."""
    h = hashlib.sha256()
    for tbl in sorted(rows_by_table.keys()):
        rows = sorted(
            rows_by_table[tbl],
            key=lambda r: json.dumps({k: _canonical_value(v) for k, v in sorted(r.items())}, sort_keys=True),
        )
        for row in rows:
            serialized = json.dumps(
                {k: _canonical_value(v) for k, v in sorted(row.items())},
                sort_keys=True,
                separators=(",", ":"),
            )
            h.update(f"{tbl}:{serialized}\n".encode("utf-8"))
    return h.hexdigest()


def _money_summary(rows_by_table: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, int]]:
    return {
        "bills": {
            "count": len(rows_by_table.get("bills", [])),
            "total_paise": sum(int(r["total_paise"]) for r in rows_by_table.get("bills", [])),
            "tax_paise": sum(int(r["tax_paise"]) for r in rows_by_table.get("bills", [])),
            "received_paise": sum(int(r["amount_received_paise"]) for r in rows_by_table.get("bills", [])),
            "balance_paise": sum(int(r["balance_paise"]) for r in rows_by_table.get("bills", [])),
        },
        "billing_records": {
            "count": len(rows_by_table.get("billing_records", [])),
            "total_paise": sum(int(r["total_paise"]) for r in rows_by_table.get("billing_records", [])),
            "tax_paise": sum(int(r["tax_paise"]) for r in rows_by_table.get("billing_records", [])),
        },
        "non_billing_records": {
            "count": len(rows_by_table.get("non_billing_records", [])),
            "total_paise": sum(int(r["total_paise"]) for r in rows_by_table.get("non_billing_records", [])),
            "tax_paise": sum(int(r["tax_paise"]) for r in rows_by_table.get("non_billing_records", [])),
        },
        "booking_payments": {
            "count": len(rows_by_table.get("booking_payments", [])),
            "amount_paise": sum(int(r["amount_paise"]) for r in rows_by_table.get("booking_payments", [])),
        },
        "expenses": {
            "count": len(rows_by_table.get("expenses", [])),
            "amount_paise": sum(int(r["amount_paise"]) for r in rows_by_table.get("expenses", [])),
        },
    }


def _collect_purge_bundle(db: Session, *, today: Optional[date] = None) -> dict[str, Any]:
    """Computes the exact oldest eligible calendar year and all dependent rows to archive & purge."""
    ref_today = today or today_ist()
    cutoff_12m = _cutoff_12_months_ago(ref_today)
    oldest_date = _oldest_eligible_date(db, ref_today)

    if oldest_date is None:
        return {"eligible": False, "reason": "No records are old enough to archive (latest 12 months are always kept)."}

    target_year = oldest_date.year
    year_end = date(target_year, 12, 31)
    if year_end >= cutoff_12m:
        return {
            "eligible": False,
            "reason": f"Oldest year ({target_year}) overlaps the protected latest 12 months.",
        }
    year_end_dt = datetime(target_year, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)

    # Protected counts for preview transparency
    active_bookings_count = db.execute(
        select(func.count(Booking.id)).where(Booking.status.in_(["reserved", "checked_in"]))
    ).scalar_one()
    unpaid_bk_ids = {
        str(x) for x in db.execute(select(Bill.booking_id).where(Bill.balance_paise > 0)).scalars().all()
    }
    unpaid_bills_count = db.execute(
        select(func.count(Bill.id)).where(Bill.balance_paise > 0)
    ).scalar_one()

    # Eligible bookings in target_year (NEVER active, NEVER unpaid, ALWAYS <= year_end < cutoff_12m)
    bk_stmt = select(Booking).where(
        Booking.check_out_date <= year_end,
        Booking.status.notin_(["reserved", "checked_in"]),
    )
    if unpaid_bk_ids:
        bk_stmt = bk_stmt.where(Booking.id.notin_(unpaid_bk_ids))
    elig_bookings = list(db.execute(bk_stmt).scalars().all())
    elig_bk_ids = [b.id for b in elig_bookings]

    elig_bills = list(db.execute(select(Bill).where(Bill.booking_id.in_(elig_bk_ids))).scalars().all()) if elig_bk_ids else []
    elig_bill_ids = [b.id for b in elig_bills]

    elig_extras = list(db.execute(select(BillExtraCharge).where(BillExtraCharge.bill_id.in_(elig_bill_ids))).scalars().all()) if elig_bill_ids else []
    elig_bk_rooms = list(db.execute(select(BookingRoom).where(BookingRoom.booking_id.in_(elig_bk_ids))).scalars().all()) if elig_bk_ids else []
    elig_payments = list(db.execute(select(BookingPayment).where(BookingPayment.booking_id.in_(elig_bk_ids))).scalars().all()) if elig_bk_ids else []
    elig_res_types = list(db.execute(select(ReservationRoomType).where(ReservationRoomType.booking_id.in_(elig_bk_ids))).scalars().all()) if elig_bk_ids else []
    elig_billing_recs = list(db.execute(select(BillingRecord).where(BillingRecord.booking_id.in_(elig_bk_ids))).scalars().all()) if elig_bk_ids else []
    elig_non_bill_recs = list(db.execute(select(NonBillingRecord).where(NonBillingRecord.booking_id.in_(elig_bk_ids))).scalars().all()) if elig_bk_ids else []
    elig_sheets_q = list(db.execute(select(SheetsSyncQueue).where(SheetsSyncQueue.booking_id.in_(elig_bk_ids))).scalars().all()) if elig_bk_ids else []

    # Guests: delete ONLY guests not referenced by ANY kept booking!
    elig_guest_ids = {b.guest_id for b in elig_bookings if b.guest_id}
    kept_guest_ids = {
        str(gid)
        for gid in db.execute(
            select(Booking.guest_id).where(Booking.id.notin_(elig_bk_ids) if elig_bk_ids else True)
        ).scalars().all()
        if gid
    }
    deletable_guest_ids = sorted(elig_guest_ids - kept_guest_ids)
    # Copy ALL referenced guests to archive (so archived bookings stay complete), delete only unreferenced
    archive_guests = list(db.execute(select(Guest).where(Guest.id.in_(elig_guest_ids))).scalars().all()) if elig_guest_ids else []
    delete_guests = [g for g in archive_guests if g.id in deletable_guest_ids]

    # Expenses (never delete if linked to an open room maintenance!)
    open_maint_exp_ids = {
        str(x)
        for x in db.execute(
            select(RoomMaintenance.expense_id).where(
                RoomMaintenance.status == "open", RoomMaintenance.expense_id.is_not(None)
            )
        ).scalars().all()
    }
    exp_stmt = select(Expense).where(Expense.expense_date <= year_end)
    if open_maint_exp_ids:
        exp_stmt = exp_stmt.where(Expense.id.notin_(open_maint_exp_ids))
    elig_expenses = list(db.execute(exp_stmt).scalars().all())
    elig_exp_ids = [e.id for e in elig_expenses]

    elig_exp_events = list(db.execute(select(ExpenseEvent).where(ExpenseEvent.expense_id.in_(elig_exp_ids))).scalars().all()) if elig_exp_ids else []
    elig_exp_rooms = list(db.execute(select(ExpenseRoom).where(ExpenseRoom.expense_id.in_(elig_exp_ids))).scalars().all()) if elig_exp_ids else []
    elig_exp_receipts = list(db.execute(select(ExpenseReceipt).where(ExpenseReceipt.expense_id.in_(elig_exp_ids))).scalars().all()) if elig_exp_ids else []

    # Closed maintenances only
    elig_maint = list(
        db.execute(
            select(RoomMaintenance).where(
                RoomMaintenance.status.in_(["fixed", "cancelled"]),
                RoomMaintenance.start_date <= year_end,
            )
        ).scalars().all()
    )

    # Logs, notifications, mock emails, old auditor reports, expired sessions
    elig_logs = list(db.execute(select(AuditLog).where(AuditLog.created_at <= year_end_dt)).scalars().all())
    elig_app_notifs = list(db.execute(select(AppNotification).where(AppNotification.created_at <= year_end_dt)).scalars().all())
    elig_app_notif_ids = [n.id for n in elig_app_notifs]
    elig_reads = list(db.execute(select(AppNotificationRead).where(AppNotificationRead.notification_id.in_(elig_app_notif_ids))).scalars().all()) if elig_app_notif_ids else []
    elig_clears = list(db.execute(select(AppNotificationClear).where(AppNotificationClear.notification_id.in_(elig_app_notif_ids))).scalars().all()) if elig_app_notif_ids else []
    elig_admin_notifs = list(db.execute(select(AdminNotification).where(AdminNotification.created_at <= year_end_dt)).scalars().all())
    elig_mock_emails = list(db.execute(select(MockEmail).where(MockEmail.created_at <= year_end_dt)).scalars().all())
    elig_reports = list(db.execute(select(AuditorReport).where(AuditorReport.end_date <= year_end)).scalars().all())
    elig_report_ids = [r.id for r in elig_reports]
    elig_report_events = list(db.execute(select(ReportEvent).where(ReportEvent.report_id.in_(elig_report_ids))).scalars().all()) if elig_report_ids else []
    elig_sessions = list(db.execute(select(UserSession).where(UserSession.created_at <= year_end_dt)).scalars().all())

    rows_to_delete: dict[str, list[dict[str, Any]]] = {
        "bill_extra_charges": [_row_to_dict(r) for r in elig_extras],
        "booking_rooms": [_row_to_dict(r) for r in elig_bk_rooms],
        "booking_payments": [_row_to_dict(r) for r in elig_payments],
        "reservation_room_types": [_row_to_dict(r) for r in elig_res_types],
        "billing_records": [_row_to_dict(r) for r in elig_billing_recs],
        "non_billing_records": [_row_to_dict(r) for r in elig_non_bill_recs],
        "sheets_sync_queue": [_row_to_dict(r) for r in elig_sheets_q],
        "bills": [_row_to_dict(r) for r in elig_bills],
        "bookings": [_row_to_dict(r) for r in elig_bookings],
        "guests": [_row_to_dict(r) for r in delete_guests],
        "expense_events": [_row_to_dict(r) for r in elig_exp_events],
        "expense_rooms": [_row_to_dict(r) for r in elig_exp_rooms],
        "expense_receipts": [_row_to_dict(r) for r in elig_exp_receipts],
        "room_maintenances": [_row_to_dict(r) for r in elig_maint],
        "expenses": [_row_to_dict(r) for r in elig_expenses],
        "app_notification_reads": [_row_to_dict(r) for r in elig_reads],
        "app_notification_clears": [_row_to_dict(r) for r in elig_clears],
        "app_notifications": [_row_to_dict(r) for r in elig_app_notifs],
        "admin_notifications": [_row_to_dict(r) for r in elig_admin_notifs],
        "report_events": [_row_to_dict(r) for r in elig_report_events],
        "mock_emails": [_row_to_dict(r) for r in elig_mock_emails],
        "auditor_reports": [_row_to_dict(r) for r in elig_reports],
        "audit_logs": [_row_to_dict(r) for r in elig_logs],
        "sessions": [_row_to_dict(r) for r in elig_sessions],
    }

    # Include kept referenced guests in archive payload so FK integrity holds in archive
    archive_payload = dict(rows_to_delete)
    archive_payload["guests"] = [_row_to_dict(r) for r in archive_guests]

    # ORM model map in child->parent DELETE order
    model_delete_order = [
        ("bill_extra_charges", BillExtraCharge, [r.id for r in elig_extras]),
        ("booking_rooms", BookingRoom, [r.id for r in elig_bk_rooms]),
        ("booking_payments", BookingPayment, [r.id for r in elig_payments]),
        ("reservation_room_types", ReservationRoomType, [r.id for r in elig_res_types]),
        ("billing_records", BillingRecord, [r.id for r in elig_billing_recs]),
        ("non_billing_records", NonBillingRecord, [r.id for r in elig_non_bill_recs]),
        ("sheets_sync_queue", SheetsSyncQueue, [r.id for r in elig_sheets_q]),
        ("bills", Bill, elig_bill_ids),
        ("bookings", Booking, elig_bk_ids),
        ("guests", Guest, deletable_guest_ids),
        ("expense_events", ExpenseEvent, [r.id for r in elig_exp_events]),
        ("expense_rooms", ExpenseRoom, [r.id for r in elig_exp_rooms]),
        ("expense_receipts", ExpenseReceipt, [r.id for r in elig_exp_receipts]),
        ("room_maintenances", RoomMaintenance, [r.id for r in elig_maint]),
        ("expenses", Expense, elig_exp_ids),
        ("app_notification_reads", AppNotificationRead, [(r.notification_id, r.user_id) for r in elig_reads]),
        ("app_notification_clears", AppNotificationClear, [(r.notification_id, r.user_id) for r in elig_clears]),
        ("app_notifications", AppNotification, elig_app_notif_ids),
        ("admin_notifications", AdminNotification, [r.id for r in elig_admin_notifs]),
        ("report_events", ReportEvent, [r.id for r in elig_report_events]),
        ("mock_emails", MockEmail, [r.id for r in elig_mock_emails]),
        ("auditor_reports", AuditorReport, elig_report_ids),
        ("audit_logs", AuditLog, [r.id for r in elig_logs]),
        ("sessions", UserSession, [r.id for r in elig_sessions]),
    ]

    counts = {k: len(v) for k, v in rows_to_delete.items() if len(v) > 0}
    total_to_delete = sum(counts.values())
    money = _money_summary(rows_to_delete)

    return {
        "eligible": total_to_delete > 0,
        "year": target_year,
        "archiveUpToDate": year_end.isoformat(),
        "confirmPhrase": f"DELETE YEAR {target_year}",
        "totalRowsToDelete": total_to_delete,
        "countsByTable": counts,
        "moneySummary": money,
        "protectedKept": {
            "activeBookings": active_bookings_count,
            "unpaidBills": unpaid_bills_count,
            "referencedGuestsKept": len(elig_guest_ids) - len(deletable_guest_ids),
            "latest12MonthsCutoff": cutoff_12m.isoformat(),
        },
        "postPurgeSizeNote": POST_PURGE_SIZE_NOTE,
        "_rowsToDelete": rows_to_delete,
        "_archivePayload": archive_payload,
        "_modelDeleteOrder": model_delete_order,
    }


def preview_oldest_year_purge(db: Session, *, today: Optional[date] = None) -> dict[str, Any]:
    bundle = _collect_purge_bundle(db, today=today)
    return {k: v for k, v in bundle.items() if not k.startswith("_")}


def _default_run_fresh_backup() -> None:
    script = Path(__file__).resolve().parents[2] / "scripts" / "backup_neon_to_local.py"
    res = subprocess.run([sys.executable, str(script)], check=False)
    if res.returncode != 0:
        raise RuntimeError("Fresh backup and restore verification failed. Purge aborted.")


def _upsert_rows(conn: Any, table: Any, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    stmt = pg_insert(table).values(rows).on_conflict_do_nothing()
    conn.execute(stmt)


def execute_oldest_year_purge(
    db: Session,
    *,
    admin: User,
    confirmation: str,
    request: Optional[Request] = None,
    today: Optional[date] = None,
    backup_runner: Optional[Callable[[], None]] = None,
    archive_url_override: Optional[str] = None,
) -> dict[str, Any]:
    """
    Executes one-oldest-year purge safely:
    1. Admin + Primary PC only.
    2. Exact typed confirmation required (`DELETE YEAR <Y>`).
    3. Fresh backup & restore check first (stops immediately if it fails).
    4. Copies year + referenced lookups to permanent local archive DB.
    5. Verifies row counts, money totals (paise), AND SHA-256 record content hashes.
    6. Permanently deletes year from Neon in ONE transaction + saves archived_up_to_date.
    """
    archive_url_raw = (archive_url_override or settings.local_archive_url or "").strip()
    if not is_local_archive_url_valid(archive_url_raw):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Purge is allowed only on the hotel's primary PC (LOCAL_ARCHIVE_URL on 127.0.0.1).",
        )
    if request is not None and not is_loopback_request(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Purge can only be executed directly from the hotel's primary PC.",
        )

    bundle = _collect_purge_bundle(db, today=today)
    if not bundle.get("eligible"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(bundle.get("reason") or "No eligible records to purge."),
        )

    expected_phrase = bundle["confirmPhrase"]
    if (confirmation or "").strip() != expected_phrase:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Confirmation text must match exactly: {expected_phrase}",
        )

    # 1. Fresh backup & restore verification FIRST
    runner = backup_runner or _default_run_fresh_backup
    try:
        runner()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Backup failed — purge cancelled and no data was removed: {exc}",
        ) from exc

    archive_payload: dict[str, list[dict[str, Any]]] = bundle["_archivePayload"]
    rows_to_delete: dict[str, list[dict[str, Any]]] = bundle["_rowsToDelete"]
    target_year: int = bundle["year"]
    archive_up_to = date.fromisoformat(bundle["archiveUpToDate"])

    # Compute source hash & money summary BEFORE copying
    src_hash = _canonical_hash(rows_to_delete)
    src_money = bundle["moneySummary"]

    # 2. Copy referenced lookup rows + year payload into permanent local archive DB
    arch_engine = create_engine(normalize_sqlalchemy_url(archive_url_raw), future=True)
    try:
        model_insert_order = [
            ("guests", Guest),
            ("bookings", Booking),
            ("booking_rooms", BookingRoom),
            ("booking_payments", BookingPayment),
            ("reservation_room_types", ReservationRoomType),
            ("bills", Bill),
            ("bill_extra_charges", BillExtraCharge),
            ("billing_records", BillingRecord),
            ("non_billing_records", NonBillingRecord),
            ("sheets_sync_queue", SheetsSyncQueue),
            ("expenses", Expense),
            ("expense_events", ExpenseEvent),
            ("expense_rooms", ExpenseRoom),
            ("expense_receipts", ExpenseReceipt),
            ("room_maintenances", RoomMaintenance),
            ("app_notifications", AppNotification),
            ("app_notification_reads", AppNotificationRead),
            ("app_notification_clears", AppNotificationClear),
            ("admin_notifications", AdminNotification),
            ("auditor_reports", AuditorReport),
            ("report_events", ReportEvent),
            ("mock_emails", MockEmail),
            ("audit_logs", AuditLog),
            ("sessions", UserSession),
        ]
        with arch_engine.begin() as arch_conn:
            # Copy lookup tables so archive DB is fully self-contained
            for lookup_model in LOOKUP_MODELS:
                lookup_rows = [_row_to_dict(r) for r in db.execute(select(lookup_model)).scalars().all()]
                _upsert_rows(arch_conn, lookup_model.__table__, lookup_rows)
            for tbl_name, model in model_insert_order:
                _upsert_rows(arch_conn, model.__table__, archive_payload.get(tbl_name, []))

        # 3. Verify archived copy: row counts, money totals (paise), AND SHA-256 content hash!
        verify_rows: dict[str, list[dict[str, Any]]] = {}
        with arch_engine.connect() as arch_conn:
            for tbl_name, model in model_insert_order:
                expected_rows = rows_to_delete.get(tbl_name, [])
                if not expected_rows:
                    verify_rows[tbl_name] = []
                    continue
                if tbl_name in ("app_notification_reads", "app_notification_clears"):
                    pk_set = {(r["notification_id"], r["user_id"]) for r in expected_rows}
                    fetched = [
                        dict(r._mapping)
                        for r in arch_conn.execute(select(model.__table__)).fetchall()
                        if (r._mapping["notification_id"], r._mapping["user_id"]) in pk_set
                    ]
                else:
                    ids = [r["id"] for r in expected_rows]
                    fetched = [
                        dict(r._mapping)
                        for r in arch_conn.execute(
                            select(model.__table__).where(model.__table__.c.id.in_(ids))
                        ).fetchall()
                    ]
                verify_rows[tbl_name] = fetched

        for tbl_name, expected_rows in rows_to_delete.items():
            if len(verify_rows.get(tbl_name, [])) != len(expected_rows):
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Archive verification failed (row count mismatch on {tbl_name}). Neon data was NOT deleted.",
                )

        if _money_summary(verify_rows) != src_money:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Archive verification failed (money totals mismatch). Neon data was NOT deleted.",
            )

        if _canonical_hash(verify_rows) != src_hash:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Archive verification failed (record content hash mismatch). Neon data was NOT deleted.",
            )
    finally:
        arch_engine.dispose()

    # 4. Single-transaction delete from Neon + record archived_up_to_date + audit log
    pre_size = get_database_size_bytes(db)
    summary_payload = {
        "year": target_year,
        "archiveUpToDate": archive_up_to.isoformat(),
        "totalDeleted": bundle["totalRowsToDelete"],
        "countsByTable": bundle["countsByTable"],
        "contentSha256": src_hash,
    }
    try:
        for tbl_name, model, id_list in bundle["_modelDeleteOrder"]:
            if not id_list:
                continue
            if tbl_name in ("app_notification_reads", "app_notification_clears"):
                for nid, uid in id_list:
                    db.execute(
                        delete(model).where(
                            model.notification_id == nid, model.user_id == uid
                        )
                    )
            else:
                db.execute(delete(model).where(model.id.in_(id_list)))

        state = get_retention_state(db)
        if state is None:
            state = DataRetentionState(id=STATE_ROW_ID)
            db.add(state)
        state.archived_up_to_date = archive_up_to
        state.last_purge_at = _utc_now()
        state.last_purge_year = target_year
        state.last_purge_size_bytes = pre_size
        state.last_purge_note = POST_PURGE_SIZE_NOTE
        state.last_purge_summary_json = json.dumps(summary_payload)
        state.updated_at = _utc_now()

        write_audit_log(
            db,
            actor=admin,
            action="retention.year_purged",
            entity_type="data_retention",
            entity_id=str(target_year),
            details=summary_payload,
        )
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Neon purge transaction rolled back safely (no data deleted): {exc}",
        ) from exc

    record_notification(
        db,
        kind="retention_purged",
        icon="info",
        message=f"Archived and purged year {target_year} to primary PC",
        severity="info",
        link_url="/reports",
        is_admin_only=True,
        actor_user_id=admin.id,
    )

    return {
        "ok": True,
        **summary_payload,
        "postPurgeSizeNote": POST_PURGE_SIZE_NOTE,
    }


def open_archive_session() -> Optional[Session]:
    """Opens a short-lived read-only session to LOCAL_ARCHIVE_URL (Primary PC only)."""
    if not is_local_archive_url_valid(settings.local_archive_url):
        return None
    eng = create_engine(normalize_sqlalchemy_url(settings.local_archive_url), future=True)
    return Session(bind=eng)


def merge_dicts_by_id(neon_items: list[dict[str, Any]], archive_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merges Neon + Archive rows strictly by `id` (Neon wins on overlap -> zero double counting)."""
    by_id: dict[str, dict[str, Any]] = {}
    for row in archive_items:
        rid = str(row.get("id") or "")
        if rid:
            by_id[rid] = row
    for row in neon_items:
        rid = str(row.get("id") or "")
        if rid:
            by_id[rid] = row
    return list(by_id.values())
