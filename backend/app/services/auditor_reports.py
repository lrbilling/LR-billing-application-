"""
Auditor Reporting System (approval-gated billing-only workflow + unified SMTP email).

Covers:
- Phase 2: Manual/monthly billing-only report generation, read-only audit validation, Excel export
- Phase 3: Explicit Admin approval gate, manual Send to Admin & Send to Auditor via unified SMTP
- Phase 4: Admin bell notifications & login popup alerts (always shown even if email delivery fails)
- Phase 5: APScheduler month-end generation & missed-month startup recovery (Admin alerts only)
- Phase 6: History, timeline, insights, health checks, and Testing Lab helpers
"""

import calendar
import hashlib
import json
import logging
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from io import BytesIO
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.models import (
    AdminNotification,
    AuditorReport,
    Bill,
    Booking,
    BookingRoom,
    MockEmail,
    MonthlyAuditRun,
    ReportEvent,
    User,
)
from app.services.availability import booking_net_advance_paise, booking_room_numbers_label
from app.services.backup import list_backups
from app.services.emailer import EmailServiceError, get_smtp_status, send_email
from app.services.money import paise_to_rupees
from app.services.time_ist import today_ist

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def month_bounds(year: int, month: int) -> tuple[date, date]:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


def previous_month(today: Optional[date] = None) -> tuple[int, int]:
    ref = today or today_ist()
    if ref.month == 1:
        return ref.year - 1, 12
    return ref.year, ref.month - 1


def _next_report_code(db: Session, start_date: date) -> str:
    prefix = f"AUD-{start_date.year:04d}-{start_date.month:02d}"
    count = db.execute(select(func.count(AuditorReport.id))).scalar_one()
    seq = count + 1
    while (
        db.execute(
            select(AuditorReport.id).where(AuditorReport.report_code == f"{prefix}-{seq:03d}")
        ).scalar_one_or_none()
        is not None
    ):
        seq += 1
    return f"{prefix}-{seq:03d}"


def _booking_late_checkout_paise(bk: Booking) -> int:
    if not bk.bill:
        return 0
    return sum(
        c.amount_paise
        for c in (bk.bill.extra_charges or [])
        if "late check-out" in c.description.lower()
    )


def classify_stays_for_audit(
    db: Session, start_date: date, end_date: date
) -> tuple[list[Booking], list[Booking]]:
    """
    Audit completeness rule:
    - Every stay with ANY payment, advance, charge (including late check-out charges),
      or non-zero bill MUST appear in the Billing report.
    - ONLY true zero-amount non-chargeable stays (no payments, no advances, no extra charges,
      total == 0) may be excluded, and their count & dates are shown in the summary.
    """
    bookings = (
        db.execute(
            select(Booking)
            .options(
                joinedload(Booking.room),
                joinedload(Booking.guest),
                joinedload(Booking.assigned_rooms).joinedload(BookingRoom.room),
                joinedload(Booking.payments),
                joinedload(Booking.bill).joinedload(Bill.extra_charges),
            )
            .where(
                Booking.check_out_date >= start_date,
                Booking.check_in_date <= end_date,
            )
            .order_by(Booking.check_in_date.asc(), Booking.booking_code.asc())
        )
        .unique()
        .scalars()
        .all()
    )

    billing_stays: list[Booking] = []
    excluded_nc: list[Booking] = []

    for bk in bookings:
        bill = bk.bill
        has_bill_amount = bool(
            bill is not None
            and (
                bill.total_paise > 0
                or bill.extra_charges_paise > 0
                or bill.amount_received_paise > 0
            )
        )
        has_advance = booking_net_advance_paise(bk) > 0
        is_true_zero_nc = (
            bk.booking_type == "non_chargeable" and not has_bill_amount and not has_advance
        )
        if is_true_zero_nc:
            excluded_nc.append(bk)
        else:
            billing_stays.append(bk)

    return billing_stays, excluded_nc


def validate_report_data(
    billing_stays: list[Booking], excluded_nc: list[Booking]
) -> dict:
    """Strictly READ-ONLY validation. Never modifies or blocks billing."""
    issues: list[dict[str, str]] = []
    seen_invoices: set[str] = set()

    for bk in billing_stays:
        bill = bk.bill
        if not bk.guest or not bk.guest.name.strip():
            issues.append(
                {
                    "severity": "error",
                    "code": "MISSING_GUEST_NAME",
                    "bookingCode": bk.booking_code,
                    "message": f"{bk.booking_code} is missing a guest name.",
                }
            )
        if bill is not None:
            if bill.invoice_number in seen_invoices:
                issues.append(
                    {
                        "severity": "error",
                        "code": "DUPLICATE_INVOICE",
                        "bookingCode": bk.booking_code,
                        "message": f"Duplicate invoice number {bill.invoice_number}.",
                    }
                )
            seen_invoices.add(bill.invoice_number)

            if bill.taxable_paise + bill.cgst_paise + bill.sgst_paise != bill.total_paise:
                issues.append(
                    {
                        "severity": "error",
                        "code": "GST_MISMATCH",
                        "bookingCode": bk.booking_code,
                        "message": f"{bill.invoice_number}: taxable + CGST + SGST does not equal total.",
                    }
                )
            if bill.balance_paise < 0:
                issues.append(
                    {
                        "severity": "warning",
                        "code": "NEGATIVE_BALANCE",
                        "bookingCode": bk.booking_code,
                        "message": f"{bill.invoice_number} has a negative balance.",
                    }
                )
            if bk.booking_type == "non_chargeable" and (
                bill.total_paise > 0 or bill.extra_charges_paise > 0 or bill.amount_received_paise > 0
            ):
                issues.append(
                    {
                        "severity": "error",
                        "code": "PAID_NON_CHARGEABLE",
                        "bookingCode": bk.booking_code,
                        "message": f"{bk.booking_code} is marked non-chargeable but has charges/payments; kept in Billing.",
                    }
                )
        elif bk.status in ("checked_in", "checked_out"):
            issues.append(
                {
                    "severity": "warning",
                    "code": "MISSING_INVOICE",
                    "bookingCode": bk.booking_code,
                    "message": f"{bk.booking_code} ({bk.status}) has no issued invoice yet.",
                }
            )

    for bk in excluded_nc:
        if not (bk.non_chargeable_reason or "").strip():
            issues.append(
                {
                    "severity": "warning",
                    "code": "NC_MISSING_REASON",
                    "bookingCode": bk.booking_code,
                    "message": f"Excluded non-chargeable stay {bk.booking_code} is missing a reason.",
                }
            )

    error_count = sum(1 for i in issues if i["severity"] == "error")
    warning_count = sum(1 for i in issues if i["severity"] == "warning")
    return {
        "ok": error_count == 0,
        "errorCount": error_count,
        "warningCount": warning_count,
        "issues": issues,
    }


def _excluded_nc_summary_items(excluded_nc: list[Booking]) -> list[dict]:
    return [
        {
            "bookingCode": bk.booking_code,
            "guestName": bk.guest.name if bk.guest else "",
            "checkInDate": bk.check_in_date.isoformat(),
            "checkOutDate": bk.check_out_date.isoformat(),
            "reason": bk.non_chargeable_reason or "",
        }
        for bk in excluded_nc
    ]


def build_auditor_workbook_bytes(
    db: Session,
    start_date: date,
    end_date: date,
    report_code: str,
) -> tuple[bytes, dict]:
    """
    Generates the billing-only auditor workbook:
    - Sheet 1: `Billing` (every chargeable stay and any stay with payment/late check-out charge)
    - Sheet 2: `Summary & Validation` (totals, validation findings, and count/dates of excluded zero-amount NC stays)
    """
    billing_stays, excluded_nc = classify_stays_for_audit(db, start_date, end_date)
    validation = validate_report_data(billing_stays, excluded_nc)

    wb = Workbook()
    header_fill = PatternFill(start_color="E6F4F1", end_color="E6F4F1", fill_type="solid")
    header_font = Font(bold=True, color="0F172A")

    # Tab 1: Billing (billing-only report)
    ws = wb.active
    ws.title = "Billing"
    headers = [
        "Invoice / Booking No.",
        "Booking Date",
        "Check-in",
        "Check-out",
        "Guest Name",
        "Room No.",
        "Days",
        "Source",
        "Status",
        "Taxable (INR)",
        "CGST (INR)",
        "SGST (INR)",
        "Late Check-out (INR)",
        "Total (INR)",
        "Received (INR)",
        "Balance (INR)",
    ]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    t_taxable = 0
    t_cgst = 0
    t_sgst = 0
    t_late = 0
    t_total = 0
    t_recv = 0
    t_bal = 0

    for bk in billing_stays:
        bill = bk.bill
        key_no = bill.invoice_number if bill else bk.booking_code
        days = bill.nights if bill else max(1, (bk.check_out_date - bk.check_in_date).days)
        taxable_p = bill.taxable_paise if bill else 0
        cgst_p = bill.cgst_paise if bill else 0
        sgst_p = bill.sgst_paise if bill else 0
        late_p = _booking_late_checkout_paise(bk)
        total_p = bill.total_paise if bill else 0
        recv_p = bill.amount_received_paise if bill else booking_net_advance_paise(bk)
        bal_p = bill.balance_paise if bill else max(0, total_p - recv_p)

        ws.append(
            [
                key_no,
                bk.booking_date.strftime("%d/%m/%Y"),
                bk.check_in_date.strftime("%d/%m/%Y"),
                bk.check_out_date.strftime("%d/%m/%Y"),
                bk.guest.name if bk.guest else "",
                booking_room_numbers_label(bk),
                days,
                bk.booked_through_other
                if bk.booked_through == "Other" and bk.booked_through_other
                else bk.booked_through,
                bk.status,
                paise_to_rupees(taxable_p),
                paise_to_rupees(cgst_p),
                paise_to_rupees(sgst_p),
                paise_to_rupees(late_p),
                paise_to_rupees(total_p),
                paise_to_rupees(recv_p),
                paise_to_rupees(bal_p),
            ]
        )
        t_taxable += taxable_p
        t_cgst += cgst_p
        t_sgst += sgst_p
        t_late += late_p
        t_total += total_p
        t_recv += recv_p
        t_bal += bal_p

    ws.append(
        [
            "TOTAL",
            f"{len(billing_stays)} stays",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            paise_to_rupees(t_taxable),
            paise_to_rupees(t_cgst),
            paise_to_rupees(t_sgst),
            paise_to_rupees(t_late),
            paise_to_rupees(t_total),
            paise_to_rupees(t_recv),
            paise_to_rupees(t_bal),
        ]
    )
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=ws.max_row, column=col_idx)
        c.font = Font(bold=True)
        c.fill = header_fill
    for r in range(2, ws.max_row + 1):
        for col_idx in range(10, 17):
            cell = ws.cell(row=r, column=col_idx)
            if isinstance(cell.value, Decimal):
                cell.number_format = "#,##0.00"

    widths = [20, 13, 12, 12, 22, 11, 7, 16, 13, 14, 12, 12, 18, 14, 14, 14]
    for idx, w in enumerate(widths, start=1):
        ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = w

    # Tab 2: Summary & Validation (includes count & dates of excluded zero-amount NC stays)
    sum_ws = wb.create_sheet(title="Summary & Validation")
    sum_ws.append(["Field", "Value"])
    for cell in sum_ws[1]:
        cell.font = header_font
        cell.fill = header_fill

    excluded_dates = ", ".join(
        f"{bk.check_in_date.strftime('%d/%m/%Y')}–{bk.check_out_date.strftime('%d/%m/%Y')}"
        for bk in excluded_nc
    ) or "None"

    summary_rows = [
        ("Report Code", report_code),
        ("Report Type", "Billing-Only Auditor Report"),
        ("Period", f"{start_date.strftime('%d/%m/%Y')} to {end_date.strftime('%d/%m/%Y')}"),
        ("Billing Stays Included", len(billing_stays)),
        ("Excluded Zero-Amount Non-Chargeable Count", len(excluded_nc)),
        ("Excluded Zero-Amount Non-Chargeable Dates", excluded_dates),
        ("Total Taxable (INR)", str(paise_to_rupees(t_taxable))),
        ("Total CGST (INR)", str(paise_to_rupees(t_cgst))),
        ("Total SGST (INR)", str(paise_to_rupees(t_sgst))),
        ("Total Late Check-out Charges (INR)", str(paise_to_rupees(t_late))),
        ("Total Revenue (INR)", str(paise_to_rupees(t_total))),
        ("Validation Errors", validation["errorCount"]),
        ("Validation Warnings", validation["warningCount"]),
    ]
    for k, v in summary_rows:
        sum_ws.append([k, v])
    if validation["issues"]:
        sum_ws.append([])
        sum_ws.append(["Severity", "Booking", "Issue"])
        for iss in validation["issues"]:
            sum_ws.append([iss["severity"].upper(), iss["bookingCode"], iss["message"]])

    sum_ws.column_dimensions["A"].width = 42
    sum_ws.column_dimensions["B"].width = 48

    buf = BytesIO()
    wb.save(buf)
    meta = {
        "billing_count": len(billing_stays),
        "excluded_nc_count": len(excluded_nc),
        "excluded_nc_items": _excluded_nc_summary_items(excluded_nc),
        "total_taxable_paise": t_taxable,
        "total_cgst_paise": t_cgst,
        "total_sgst_paise": t_sgst,
        "total_revenue_paise": t_total,
        "late_checkout_total_paise": t_late,
        "validation": validation,
    }
    return buf.getvalue(), meta


def add_report_event(
    db: Session, report_id: str, event_type: str, actor: str, message: str
) -> ReportEvent:
    ev = ReportEvent(
        id=f"ev-{uuid.uuid4().hex[:10]}",
        report_id=report_id,
        event_type=event_type,
        actor=actor,
        message=message,
        created_at=_utc_now(),
    )
    db.add(ev)
    return ev


def create_admin_notification(
    db: Session,
    *,
    kind: str,
    title: str,
    message: str,
    severity: str = "info",
    link_url: Optional[str] = "/reports",
    show_popup: bool = False,
) -> AdminNotification:
    notif = AdminNotification(
        id=f"ntf-{uuid.uuid4().hex[:10]}",
        kind=kind,
        title=title,
        message=message,
        severity=severity,
        link_url=link_url,
        is_read=False,
        show_popup=show_popup,
        popup_dismissed=False,
        created_at=_utc_now(),
    )
    db.add(notif)
    return notif


def generate_auditor_report(
    db: Session,
    start_date: date,
    end_date: date,
    *,
    report_type: str = "manual",
    year_month: Optional[str] = None,
    triggered_by: str = "admin",
) -> AuditorReport:
    report_code = _next_report_code(db, start_date)
    xlsx_bytes, meta = build_auditor_workbook_bytes(db, start_date, end_date, report_code)
    filename = f"auditor-{report_code}.xlsx"
    sha = hashlib.sha256(xlsx_bytes).hexdigest()
    now = _utc_now()

    validation = meta["validation"]
    report = AuditorReport(
        id=f"aud-{uuid.uuid4().hex[:10]}",
        report_code=report_code,
        report_type=report_type,
        year_month=year_month,
        start_date=start_date,
        end_date=end_date,
        status="pending_approval",
        triggered_by=triggered_by,
        billing_count=meta["billing_count"],
        excluded_nc_count=meta["excluded_nc_count"],
        total_taxable_paise=meta["total_taxable_paise"],
        total_cgst_paise=meta["total_cgst_paise"],
        total_sgst_paise=meta["total_sgst_paise"],
        total_revenue_paise=meta["total_revenue_paise"],
        late_checkout_total_paise=meta["late_checkout_total_paise"],
        validation_ok=validation["ok"],
        validation_issues_json=json.dumps(validation["issues"]),
        excluded_nc_json=json.dumps(meta["excluded_nc_items"]),
        excel_filename=filename,
        excel_sha256=sha,
        created_at=now,
        updated_at=now,
    )
    db.add(report)
    db.flush()

    add_report_event(
        db,
        report.id,
        "generated",
        triggered_by,
        f"Generated {report_type} billing-only report {report_code} ({meta['billing_count']} billing, {meta['excluded_nc_count']} excluded zero-amount NC).",
    )
    add_report_event(
        db,
        report.id,
        "validated",
        "system",
        f"Validation finished: {validation['errorCount']} error(s), {validation['warningCount']} warning(s).",
    )

    if validation["errorCount"] > 0 or validation["warningCount"] > 0:
        sev = "error" if validation["errorCount"] > 0 else "warning"
        create_admin_notification(
            db,
            kind="validation_warning",
            title=f"Audit validation alert ({report_code})",
            message=f"{validation['errorCount']} error(s) and {validation['warningCount']} warning(s) found. Review before approving.",
            severity=sev,
            show_popup=True,
        )
    else:
        create_admin_notification(
            db,
            kind="report_pending_approval",
            title=f"Auditor report ready ({report_code})",
            message=f"Pending Admin approval for {start_date.strftime('%d/%m/%Y')} – {end_date.strftime('%d/%m/%Y')}.",
            severity="info",
            show_popup=(report_type in ("month_end", "recovery")),
        )

    db.commit()
    return report


def deliver_mock_email(
    db: Session,
    *,
    recipient: str,
    subject: str,
    body: str,
    report_id: Optional[str] = None,
    attachment_name: Optional[str] = None,
    attachment_size_bytes: int = 0,
) -> MockEmail:
    msg = MockEmail(
        id=f"mail-{uuid.uuid4().hex[:10]}",
        report_id=report_id,
        recipient=recipient,
        subject=subject,
        body=body,
        attachment_name=attachment_name,
        attachment_size_bytes=attachment_size_bytes,
        status="delivered",
        created_at=_utc_now(),
    )
    db.add(msg)
    return msg


def approve_report(db: Session, report: AuditorReport, admin: User) -> AuditorReport:
    """Explicit Administrator approval gate required before sending to the auditor."""
    if report.status == "sent":
        raise ValueError("This report has already been approved and sent to the auditor.")
    now = _utc_now()
    report.status = "approved"
    report.approved_by_id = admin.id
    report.approved_at = now
    report.rejected_reason = None
    report.error_message = None
    report.updated_at = now
    add_report_event(
        db,
        report.id,
        "approved",
        admin.username,
        f"Explicitly approved by {admin.username}. Ready to send to auditor.",
    )
    create_admin_notification(
        db,
        kind="report_approved",
        title=f"Report {report.report_code} approved",
        message="You can now click 'Send to Auditor' to deliver it by email.",
        severity="info",
        show_popup=False,
    )
    db.commit()
    return report


def _report_email_body(report: AuditorReport, *, recipient_role: str, actor_label: str) -> str:
    return (
        f"L. R RESIDENCY — Billing-Only Auditor Report ({report.report_code})\n"
        f"Recipient: {recipient_role}\n"
        f"Action by: {actor_label}\n"
        f"Period: {report.start_date.strftime('%d/%m/%Y')} to {report.end_date.strftime('%d/%m/%Y')}\n\n"
        f"Billing stays included: {report.billing_count}\n"
        f"Excluded zero-amount non-chargeable stays: {report.excluded_nc_count}\n"
        f"Total Taxable (INR): {paise_to_rupees(report.total_taxable_paise)}\n"
        f"CGST (INR): {paise_to_rupees(report.total_cgst_paise)}\n"
        f"SGST (INR): {paise_to_rupees(report.total_sgst_paise)}\n"
        f"Late Check-out Charges (INR): {paise_to_rupees(report.late_checkout_total_paise)}\n"
        f"Total Revenue (INR): {paise_to_rupees(report.total_revenue_paise)}\n\n"
        f"Attached: Billing-only Excel workbook (Billing + Summary & Validation tabs)."
    )


def send_report_to_admin(
    db: Session,
    report: AuditorReport,
    admin: User,
    *,
    recipient: Optional[str] = None,
) -> dict[str, object]:
    """Manually sends the billing-only Excel report to the Admin email via unified SMTP."""
    target = (recipient or "").strip() or settings.resolved_admin_email
    xlsx_bytes, _ = build_auditor_workbook_bytes(
        db, report.start_date, report.end_date, report.report_code
    )
    filename = report.excel_filename or f"auditor-{report.report_code}.xlsx"
    subject = f"L. R RESIDENCY — [Admin Review] Billing Report {report.report_code}"
    body = _report_email_body(report, recipient_role="Admin Review", actor_label=admin.username)

    try:
        res = send_email(
            recipient=target,
            subject=subject,
            body=body,
            attachment_bytes=xlsx_bytes,
            attachment_filename=filename,
        )
    except EmailServiceError as exc:
        report.error_message = str(exc)[:400]
        report.updated_at = _utc_now()
        add_report_event(
            db,
            report.id,
            "admin_email_failed",
            admin.username,
            f"Send to Admin failed: {exc}",
        )
        create_admin_notification(
            db,
            kind="email_failed",
            title=f"Admin email failed ({report.report_code})",
            message=str(exc),
            severity="error",
            show_popup=True,
        )
        db.commit()
        raise

    report.error_message = None
    report.updated_at = _utc_now()
    add_report_event(
        db,
        report.id,
        "sent_to_admin",
        admin.username,
        f"Sent billing-only report to Admin email ({', '.join(res['recipients'])}).",
    )
    create_admin_notification(
        db,
        kind="report_sent_admin",
        title=f"Sent {report.report_code} to Admin",
        message=f"Emailed billing-only report to {', '.join(res['recipients'])}.",
        severity="info",
        show_popup=False,
    )
    db.commit()
    return {"recipient": ", ".join(res["recipients"]), "filename": filename}


def send_report_to_auditor(
    db: Session,
    report: AuditorReport,
    admin: User,
    *,
    recipient: Optional[str] = None,
) -> dict[str, object]:
    """
    Sends the billing-only Excel report to the Auditor via unified SMTP.
    STRICTLY blocked unless explicitly approved by an Administrator first.
    """
    if report.approved_at is None or report.status in ("pending_approval", "rejected"):
        raise ValueError(
            "Auditor report must be explicitly approved by an Administrator before sending to the auditor."
        )

    target = (recipient or "").strip() or settings.resolved_auditor_email
    xlsx_bytes, _ = build_auditor_workbook_bytes(
        db, report.start_date, report.end_date, report.report_code
    )
    filename = report.excel_filename or f"auditor-{report.report_code}.xlsx"
    subject = (
        f"L. R RESIDENCY — Auditor Report {report.report_code} "
        f"({report.start_date.strftime('%d/%m/%Y')}–{report.end_date.strftime('%d/%m/%Y')})"
    )
    body = _report_email_body(
        report,
        recipient_role="External Auditor",
        actor_label=f"{admin.name} ({admin.username})",
    )

    try:
        res = send_email(
            recipient=target,
            subject=subject,
            body=body,
            attachment_bytes=xlsx_bytes,
            attachment_filename=filename,
        )
    except EmailServiceError as exc:
        report.error_message = str(exc)[:400]
        report.updated_at = _utc_now()
        if report.year_month:
            run = db.get(MonthlyAuditRun, report.year_month)
            if not run:
                run = MonthlyAuditRun(
                    year_month=report.year_month,
                    status="failed",
                    triggered_by=report.triggered_by,
                    error_message=str(exc)[:300],
                )
                db.add(run)
            else:
                run.status = "failed"
                run.error_message = str(exc)[:300]
        add_report_event(
            db,
            report.id,
            "auditor_email_failed",
            admin.username,
            f"Send to Auditor failed: {exc}",
        )
        create_admin_notification(
            db,
            kind="email_failed",
            title=f"Auditor email failed ({report.report_code})",
            message=f"Approval is saved, but delivery failed: {exc}",
            severity="error",
            show_popup=True,
        )
        db.commit()
        raise

    now = _utc_now()
    report.status = "sent"
    report.sent_at = now
    report.error_message = None
    report.updated_at = now

    if report.year_month:
        run = db.get(MonthlyAuditRun, report.year_month)
        if not run:
            run = MonthlyAuditRun(
                year_month=report.year_month,
                status="sent",
                triggered_by=report.triggered_by,
                sent_at=now,
            )
            db.add(run)
        else:
            run.status = "sent"
            run.sent_at = now
            run.error_message = None

    add_report_event(
        db,
        report.id,
        "sent_to_auditor",
        admin.username,
        f"Emailed approved billing-only report to auditor ({', '.join(res['recipients'])}).",
    )
    create_admin_notification(
        db,
        kind="report_sent",
        title=f"Report {report.report_code} sent to auditor",
        message=f"Delivered approved report to {', '.join(res['recipients'])}.",
        severity="success",
        show_popup=False,
    )
    db.commit()
    return {"recipient": ", ".join(res["recipients"]), "filename": filename}


def notify_admin_of_pending_report(
    db: Session,
    report: AuditorReport,
    *,
    is_recovery: bool = False,
) -> bool:
    """
    Used by APScheduler on month-end and startup catch-up:
    - ALWAYS keeps a pending Admin dashboard notification (even if email delivery fails).
    - NEVER sends the report to the auditor automatically (requires explicit Admin approval).
    - Emails the Admin (when SMTP is configured) using the unified email service.
    Returns True if Admin email succeeded, False otherwise.
    """
    if is_recovery:
        create_admin_notification(
            db,
            kind="recovery_ran",
            title=f"Missed month-end report recovered ({report.report_code})",
            message=(
                f"Automatically generated on startup for {report.year_month}. "
                "Explicit Admin approval is required before sending to the auditor."
            ),
            severity="warning",
            show_popup=True,
        )
        db.commit()

    target = settings.resolved_admin_email
    if not settings.smtp_auth_configured or not target:
        add_report_event(
            db,
            report.id,
            "admin_alert_skipped",
            "scheduler",
            "SMTP not configured; pending report remains visible in Admin dashboard notifications.",
        )
        db.commit()
        return False

    try:
        subject = f"L. R RESIDENCY — Action Required: Approve Monthly Report {report.report_code}"
        body = (
            f"The monthly billing-only report {report.report_code} "
            f"({report.start_date.strftime('%d/%m/%Y')} to {report.end_date.strftime('%d/%m/%Y')}) "
            f"has been generated and is waiting for your approval.\n\n"
            f"Billing stays: {report.billing_count}\n"
            f"Excluded zero-amount non-chargeable stays: {report.excluded_nc_count}\n"
            f"Total Revenue (INR): {paise_to_rupees(report.total_revenue_paise)}\n\n"
            f"For security, this report will NOT be sent to the auditor until you explicitly approve it "
            f"inside Atithi Desk → Reports → Auditor Console."
        )
        send_email(recipient=target, subject=subject, body=body)
        add_report_event(
            db,
            report.id,
            "admin_alert_emailed",
            "scheduler",
            f"Sent pending-approval alert email to Admin ({target}).",
        )
        db.commit()
        return True
    except EmailServiceError as exc:
        report.error_message = str(exc)[:400]
        report.updated_at = _utc_now()
        add_report_event(
            db,
            report.id,
            "admin_alert_failed",
            "scheduler",
            f"Admin email alert failed (dashboard notification kept): {exc}",
        )
        create_admin_notification(
            db,
            kind="email_failed",
            title=f"Monthly alert email failed ({report.report_code})",
            message=f"Report is pending in dashboard. Email error: {exc}",
            severity="error",
            show_popup=True,
        )
        db.commit()
        logger.warning("Pending report alert email failed for %s: %s", report.report_code, exc)
        return False


def reject_report(db: Session, report: AuditorReport, admin: User, reason: str) -> AuditorReport:
    cleaned = reason.strip()
    if not cleaned:
        raise ValueError("A rejection reason is required.")
    report.status = "rejected"
    report.approved_by_id = None
    report.approved_at = None
    report.rejected_reason = cleaned
    report.updated_at = _utc_now()
    add_report_event(db, report.id, "rejected", admin.username, f"Rejected: {cleaned}")
    db.commit()
    return report


def recover_missed_month_end_report(
    db: Session, year: Optional[int] = None, month: Optional[int] = None, *, triggered_by: str = "recovery"
) -> Optional[AuditorReport]:
    """Generates a missed previous-month billing-only auditor report if none exists yet for YYYY-MM."""
    if year is None or month is None:
        year, month = previous_month()
    ym = f"{year:04d}-{month:02d}"
    existing = db.execute(
        select(AuditorReport).where(AuditorReport.year_month == ym)
    ).scalars().first()
    if existing:
        return None
    start_d, end_d = month_bounds(year, month)
    report = generate_auditor_report(
        db,
        start_d,
        end_d,
        report_type="recovery" if triggered_by != "scheduler" else "month_end",
        year_month=ym,
        triggered_by=triggered_by,
    )
    add_report_event(db, report.id, "recovered", triggered_by, f"Generated pending month-end report for {ym}.")
    db.commit()
    return report


def serialize_auditor_report(report: AuditorReport) -> dict:
    return {
        "id": report.id,
        "reportCode": report.report_code,
        "reportType": report.report_type,
        "yearMonth": report.year_month,
        "startDate": report.start_date.isoformat(),
        "endDate": report.end_date.isoformat(),
        "status": report.status,
        "triggeredBy": report.triggered_by,
        "approvedById": report.approved_by_id,
        "approvedAt": report.approved_at.isoformat() if report.approved_at else None,
        "rejectedReason": report.rejected_reason,
        "sentAt": report.sent_at.isoformat() if report.sent_at else None,
        "billingCount": report.billing_count,
        "excludedNcCount": report.excluded_nc_count,
        "totalTaxable": str(paise_to_rupees(report.total_taxable_paise)),
        "totalCgst": str(paise_to_rupees(report.total_cgst_paise)),
        "totalSgst": str(paise_to_rupees(report.total_sgst_paise)),
        "totalRevenue": str(paise_to_rupees(report.total_revenue_paise)),
        "lateCheckoutTotal": str(paise_to_rupees(report.late_checkout_total_paise)),
        "validationOk": report.validation_ok,
        "validationIssues": json.loads(report.validation_issues_json or "[]"),
        "excludedNcStays": json.loads(report.excluded_nc_json or "[]"),
        "excelFilename": report.excel_filename,
        "excelSha256": report.excel_sha256,
        "errorMessage": report.error_message,
        "createdAt": report.created_at.isoformat(),
        "updatedAt": report.updated_at.isoformat(),
        "events": [
            {
                "id": ev.id,
                "eventType": ev.event_type,
                "actor": ev.actor,
                "message": ev.message,
                "createdAt": ev.created_at.isoformat(),
            }
            for ev in (report.events or [])
        ],
    }


def get_auditor_insights(db: Session) -> dict:
    reports = db.execute(select(AuditorReport)).scalars().all()
    pending = sum(1 for r in reports if r.status == "pending_approval")
    approved = sum(1 for r in reports if r.status == "approved")
    sent = sum(1 for r in reports if r.status == "sent")
    rejected = sum(1 for r in reports if r.status == "rejected")
    total_rev = sum(r.total_revenue_paise for r in reports if r.status == "sent")
    total_late = sum(r.late_checkout_total_paise for r in reports if r.status == "sent")
    total_nc = sum(r.excluded_nc_count for r in reports)
    issues_count = sum(len(json.loads(r.validation_issues_json or "[]")) for r in reports)
    return {
        "totalReports": len(reports),
        "pendingApproval": pending,
        "approvedReports": approved,
        "sentReports": sent,
        "rejectedReports": rejected,
        "approvedRevenue": str(paise_to_rupees(total_rev)),
        "approvedLateCheckoutTotal": str(paise_to_rupees(total_late)),
        "totalExcludedNonChargeable": total_nc,
        "totalValidationIssues": issues_count,
    }


def get_auditor_health(db: Session, scheduler_running: bool) -> dict:
    db_ok = True
    db_msg = "ok"
    try:
        bind = db.get_bind()
        if bind is not None and str(bind.url).startswith("sqlite"):
            res = db.execute(text("PRAGMA quick_check")).scalar_one()
            db_ok = str(res).lower() == "ok"
            db_msg = str(res)
        else:
            db.execute(text("SELECT 1")).scalar_one()
            db_ok = True
            db_msg = "ok (postgresql)"
    except Exception as exc:
        db_ok = False
        db_msg = str(exc)

    backups = list_backups()
    latest_backup = backups[0] if backups else None
    mock_count = db.execute(select(func.count(MockEmail.id))).scalar_one()
    unread_notif = db.execute(
        select(func.count(AdminNotification.id)).where(AdminNotification.is_read.is_(False))
    ).scalar_one()

    prev_y, prev_m = previous_month()
    prev_ym = f"{prev_y:04d}-{prev_m:02d}"
    prev_exists = (
        db.execute(
            select(AuditorReport.id).where(AuditorReport.year_month == prev_ym)
        ).scalars().first()
        is not None
    )

    smtp_status = get_smtp_status()

    return {
        "databaseOk": db_ok,
        "databaseMessage": db_msg,
        "schedulerRunning": scheduler_running,
        "backupCount": len(backups),
        "latestBackup": latest_backup,
        "mockEmailsCount": mock_count,
        "unreadNotifications": unread_notif,
        "previousMonth": prev_ym,
        "previousMonthCovered": prev_exists,
        "mode": "smtp" if smtp_status.configured else "smtp-unconfigured",
        "smtp": smtp_status.to_dict(),
    }
