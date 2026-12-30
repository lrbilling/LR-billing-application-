"""
API endpoints for viewing, exporting, and emailing:
- Billing records (`billing_records`, with GST) — Admin only
- Non-Bill records (`non_billing_records`, free stays, GST 0) — Admin only
- Combined report email (Billing + Non-Billing Excel) — Staff (Receptionist) & Admin,
  sent strictly to `REPORT_EMAIL_TO` in backend/.env. Staff cannot choose recipient,
  view, or download Non-Billing data or counts.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.deps import get_current_user, require_admin
from app.models import User
from app.services.audit import write_audit_log
from app.services.billing_tracks import (
    TrackKind,
    generate_track_xlsx,
    query_track_records,
)
from app.services.emailer import EmailServiceError, send_email
from app.services.notifications import record_notification
from app.services.retention import (
    merge_dicts_by_id,
    open_archive_session,
    raise_if_archived_for_device,
)

router = APIRouter(tags=["billing-tracks"])

IST = ZoneInfo("Asia/Kolkata")


def _validate_range(
    start_date: Optional[date],
    end_date: Optional[date],
    *,
    required: bool = False,
) -> None:
    if required and (not start_date or not end_date):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please select both a From date and a To date.",
        )
    if start_date and end_date and end_date < start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="End date cannot be before start date.",
        )


def _format_range(start_date: date, end_date: date) -> str:
    return f"{start_date.strftime('%d/%m/%Y')} to {end_date.strftime('%d/%m/%Y')}"


def _ist_timestamp() -> str:
    return datetime.now(IST).strftime("%d/%m/%Y %I:%M %p IST")


def _resolve_report_recipient() -> str:
    recipient = settings.clean_report_email_to
    if not recipient:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="REPORT_EMAIL_TO is not configured in backend/.env.",
        )
    return recipient


def _professional_body(
    *,
    report_label: str,
    range_str: str,
    sender: User,
    extra_note: Optional[str] = None,
) -> str:
    role_label = "Admin" if sender.role == "admin" else "Staff (Receptionist)"
    note_block = f"\n\n{extra_note}" if extra_note else ""
    return (
        "Hello,\n\n"
        f"Please find attached the {report_label} for the period {range_str}."
        f"{note_block}\n\n"
        f"Sent by: {sender.name} ({role_label})\n"
        f"Sent at: {_ist_timestamp()}\n\n"
        "Regards,\n"
        "Atithi Desk — L. R RESIDENCY"
    )


def _send_track_email(
    *,
    db: Session,
    admin: User,
    track: TrackKind,
    start_date: Optional[date],
    end_date: Optional[date],
) -> dict[str, object]:
    _validate_range(start_date, end_date, required=True)
    assert start_date is not None and end_date is not None
    recipient = _resolve_report_recipient()

    data = query_track_records(db, track, start_date=start_date, end_date=end_date)
    is_non_bill = track == "non_bill"
    label = "Non-Billing" if is_non_bill else "Billing"
    slug = "non-billing" if is_non_bill else "billing"

    if data["count"] == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No {label} records found for this date range.",
        )

    xlsx_bytes = generate_track_xlsx(data)
    range_str = _format_range(start_date, end_date)
    filename = f"{slug}-{start_date.isoformat()}_to_{end_date.isoformat()}.xlsx"
    subject = f"{label} Report | {range_str}"
    body = _professional_body(
        report_label=f"{label} Excel report",
        range_str=range_str,
        sender=admin,
    )

    try:
        res = send_email(
            recipient=recipient,
            subject=subject,
            body=body,
            attachments=[(filename, xlsx_bytes)],
        )
    except EmailServiceError as exc:
        record_notification(
            db,
            kind="report_email_failed",
            icon="mail_x",
            message=f"{label} report email failed ({range_str})",
            severity="error",
            link_url="/reports",
            is_admin_only=is_non_bill,
            actor_user_id=admin.id,
        )
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc

    write_audit_log(
        db,
        actor=admin,
        action=f"{slug}.emailed_to_admin",
        entity_type=slug,
        entity_id=None,
        details={
            "track": track,
            "startDate": start_date.isoformat(),
            "endDate": end_date.isoformat(),
            "count": data["count"],
            "recipients": res["recipients"],
        },
    )
    db.commit()
    record_notification(
        db,
        kind="report_emailed",
        icon="mail",
        message=f"{label} report emailed ({range_str})",
        severity="success",
        link_url="/reports",
        is_admin_only=is_non_bill,
        actor_user_id=admin.id,
    )
    return {
        "ok": True,
        "track": track,
        "count": data["count"],
        "recipient": ", ".join(res["recipients"]),
        "filename": filename,
    }


@router.post("/api/reports/send-combined-email")
def send_combined_report_email(
    startDate: Optional[date] = Query(default=None),
    endDate: Optional[date] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """
    Sends ONE email containing BOTH Billing and Non-Billing Excel files strictly to
    `REPORT_EMAIL_TO` in backend/.env. Accessible to Staff (Receptionist) and Admin.
    Staff callers NEVER receive Non-Billing data, rows, or counts in the response.
    """
    _validate_range(startDate, endDate, required=True)
    assert startDate is not None and endDate is not None
    recipient = _resolve_report_recipient()

    billing_data = query_track_records(db, "billing", start_date=startDate, end_date=endDate)
    non_bill_data = query_track_records(db, "non_bill", start_date=startDate, end_date=endDate)

    has_billing = billing_data["count"] > 0
    has_non_bill = non_bill_data["count"] > 0

    if not has_billing and not has_non_bill:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No Billing or Non-Billing records found for this date range.",
        )

    attachments: list[tuple[str, bytes]] = []
    notes: list[str] = []
    range_iso = f"{startDate.isoformat()}_to_{endDate.isoformat()}"

    if has_billing:
        attachments.append((f"billing-{range_iso}.xlsx", generate_track_xlsx(billing_data)))
    else:
        notes.append("Note: No Billing records were found for this period.")

    if has_non_bill:
        attachments.append((f"non-billing-{range_iso}.xlsx", generate_track_xlsx(non_bill_data)))
    else:
        notes.append("Note: No Non-Billing records were found for this period.")

    range_str = _format_range(startDate, endDate)
    subject = f"Billing & Non-Billing Report | {range_str}"
    body = _professional_body(
        report_label="Billing and Non-Billing Excel reports",
        range_str=range_str,
        sender=current_user,
        extra_note=" ".join(notes) if notes else None,
    )

    try:
        res = send_email(
            recipient=recipient,
            subject=subject,
            body=body,
            attachments=attachments,
        )
    except EmailServiceError as exc:
        record_notification(
            db,
            kind="report_email_failed",
            icon="mail_x",
            message=f"Report email failed ({range_str})",
            severity="error",
            link_url="/reports",
            is_admin_only=False,
            actor_user_id=current_user.id,
        )
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc

    write_audit_log(
        db,
        actor=current_user,
        action="combined_report.emailed_to_admin",
        entity_type="combined_report",
        entity_id=None,
        details={
            "startDate": startDate.isoformat(),
            "endDate": endDate.isoformat(),
            "includedBilling": has_billing,
            "includedNonBill": has_non_bill,
            "recipients": res["recipients"],
        },
    )
    db.commit()
    record_notification(
        db,
        kind="report_emailed",
        icon="mail",
        message=f"Report emailed ({range_str})",
        severity="success",
        link_url="/reports",
        is_admin_only=False,
        actor_user_id=current_user.id,
    )

    # Never expose Non-Billing existence or counts to Staff!
    if current_user.role == "admin":
        return {
            "ok": True,
            "message": f"Report emailed to {', '.join(res['recipients'])}.",
            "includedBilling": has_billing,
            "includedNonBill": has_non_bill,
            "note": " ".join(notes) if notes else None,
        }
    return {
        "ok": True,
        "message": "Report emailed to Admin successfully.",
    }


def _query_track_with_archive(
    db: Session,
    request: Request,
    track: TrackKind,
    start_date: Optional[date],
    end_date: Optional[date],
) -> dict:
    need_archive = raise_if_archived_for_device(
        db,
        request,
        start_date=start_date,
        all_dates_requested=(start_date is None),
    )
    neon_data = query_track_records(db, track, start_date=start_date, end_date=end_date)
    if not need_archive:
        return neon_data

    arch_session = open_archive_session()
    if arch_session is None:
        return neon_data
    try:
        arch_data = query_track_records(arch_session, track, start_date=start_date, end_date=end_date)
    finally:
        eng = arch_session.get_bind()
        arch_session.close()
        eng.dispose()

    merged = merge_dicts_by_id(neon_data["records"], arch_data["records"])
    merged.sort(key=lambda r: (r["checkInDate"], r["bookingCode"]), reverse=True)

    def _dec_sum(key: str) -> str:
        total = sum((Decimal(str(r.get(key) or "0")) for r in merged), Decimal("0.00"))
        return f"{total:.2f}"

    return {
        "track": track,
        "startDate": start_date.isoformat() if start_date else None,
        "endDate": end_date.isoformat() if end_date else None,
        "count": len(merged),
        "records": merged,
        "totals": {
            "roomSubtotal": _dec_sum("roomSubtotal"),
            "extraCharges": _dec_sum("extraCharges"),
            "discount": _dec_sum("discount"),
            "taxableAmount": _dec_sum("taxableAmount"),
            "cgstAmount": _dec_sum("cgstAmount"),
            "sgstAmount": _dec_sum("sgstAmount"),
            "taxAmount": _dec_sum("taxAmount"),
            "totalAmount": _dec_sum("totalAmount"),
            "amountReceived": _dec_sum("amountReceived"),
            "balance": _dec_sum("balance"),
        },
    }


@router.get("/api/admin/billing-records")
def get_billing_records(
    request: Request,
    startDate: Optional[date] = Query(default=None),
    endDate: Optional[date] = Query(default=None),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    _validate_range(startDate, endDate)
    return _query_track_with_archive(db, request, "billing", startDate, endDate)


@router.get("/api/admin/non-billing-records")
def get_non_billing_records(
    request: Request,
    startDate: Optional[date] = Query(default=None),
    endDate: Optional[date] = Query(default=None),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    _validate_range(startDate, endDate)
    return _query_track_with_archive(db, request, "non_bill", startDate, endDate)


@router.get("/api/admin/billing-records/export")
def export_billing_records(
    request: Request,
    startDate: Optional[date] = Query(default=None),
    endDate: Optional[date] = Query(default=None),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Response:
    _validate_range(startDate, endDate)
    data = _query_track_with_archive(db, request, "billing", startDate, endDate)
    xlsx_bytes = generate_track_xlsx(data)
    filename = (
        f"billing-{startDate.isoformat()}_to_{endDate.isoformat()}.xlsx"
        if (startDate and endDate)
        else "billing-all.xlsx"
    )
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/api/admin/non-billing-records/export")
def export_non_billing_records(
    request: Request,
    startDate: Optional[date] = Query(default=None),
    endDate: Optional[date] = Query(default=None),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Response:
    _validate_range(startDate, endDate)
    data = _query_track_with_archive(db, request, "non_bill", startDate, endDate)
    xlsx_bytes = generate_track_xlsx(data)
    filename = (
        f"non-billing-{startDate.isoformat()}_to_{endDate.isoformat()}.xlsx"
        if (startDate and endDate)
        else "non-billing-all.xlsx"
    )
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/api/admin/billing-records/send-email")
def email_billing_records(
    startDate: Optional[date] = Query(default=None),
    endDate: Optional[date] = Query(default=None),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return _send_track_email(
        db=db, admin=admin, track="billing", start_date=startDate, end_date=endDate
    )


@router.post("/api/admin/non-billing-records/send-email")
def email_non_billing_records(
    startDate: Optional[date] = Query(default=None),
    endDate: Optional[date] = Query(default=None),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return _send_track_email(
        db=db, admin=admin, track="non_bill", start_date=startDate, end_date=endDate
    )
