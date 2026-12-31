from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.deps import get_current_user, require_admin
from app.models import User
from app.schemas import ReportResultOut
from app.services.audit import write_audit_log
from app.services.backup import create_sqlite_backup, list_backups
from app.services.emailer import EmailServiceError, send_email
from app.services.excel_export import generate_report_xlsx
from app.services.gstr1_export import (
    build_gstr1_data,
    generate_gstr1_xlsx,
    serialize_gstr1_preview,
)
from app.services.notifications import record_notification
from app.services.reporting import build_report
from app.services.retention import open_archive_session, raise_if_archived_for_device

router = APIRouter(tags=["reports"])
IST = ZoneInfo("Asia/Kolkata")


def _validate_range(start_date: date, end_date: date) -> None:
    if end_date < start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="End date cannot be before start date.",
        )


def _build_report_with_archive(
    db: Session,
    request: Request,
    start_date: date,
    end_date: date,
) -> ReportResultOut:
    need_archive = raise_if_archived_for_device(db, request, start_date=start_date)
    neon_rep = build_report(db, start_date, end_date)
    if not need_archive:
        return neon_rep

    arch_session = open_archive_session()
    if arch_session is None:
        return neon_rep
    try:
        arch_rep = build_report(arch_session, start_date, end_date)
    finally:
        eng = arch_session.get_bind()
        arch_session.close()
        eng.dispose()

    # Deduplicate strictly by bill.id (Neon wins on overlap -> zero double counting)
    by_id = {b.id: b for b in arch_rep.bills}
    for b in neon_rep.bills:
        by_id[b.id] = b
    merged = sorted(by_id.values(), key=lambda b: (b.check_in_date, b.invoice_number))

    def _sum(attr: str) -> Decimal:
        return sum((getattr(b, attr) for b in merged), Decimal("0.00"))

    return ReportResultOut(
        start_date=start_date,
        end_date=end_date,
        bills=merged,
        total_bills=len(merged),
        total_room_revenue=_sum("room_subtotal"),
        total_extra_charges=_sum("extra_charges_total"),
        total_discounts=_sum("discount"),
        total_tax=_sum("tax_amount"),
        grand_total=_sum("total_amount"),
        paid_total=_sum("amount_received"),
        unpaid_total=_sum("balance"),
    )


@router.get("/api/reports", response_model=ReportResultOut)
def get_report(
    request: Request,
    start_date: date = Query(..., alias="startDate"),
    end_date: date = Query(..., alias="endDate"),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReportResultOut:
    _validate_range(start_date, end_date)
    return _build_report_with_archive(db, request, start_date, end_date)


@router.get("/api/reports/export")
def export_report_excel(
    request: Request,
    start_date: date = Query(..., alias="startDate"),
    end_date: date = Query(..., alias="endDate"),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _validate_range(start_date, end_date)
    report = _build_report_with_archive(db, request, start_date, end_date)
    xlsx_bytes = generate_report_xlsx(report)
    filename = (
        f"hotel-bills-{start_date.strftime('%d-%m-%Y')}_to_{end_date.strftime('%d-%m-%Y')}.xlsx"
    )
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/api/backups", status_code=status.HTTP_201_CREATED)
def trigger_backup(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    try:
        dest = create_sqlite_backup()
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    write_audit_log(
        db,
        actor=admin,
        action="backup.created",
        entity_type="backup",
        entity_id=dest.name,
        details={"sizeBytes": dest.stat().st_size},
    )
    db.commit()
    return {"filename": dest.name, "sizeBytes": dest.stat().st_size}


@router.get("/api/backups")
def get_backups(
    _admin: User = Depends(require_admin),
) -> list[dict[str, object]]:
    return list_backups()


@router.get("/api/admin/audit-report")
def get_audit_report_preview(
    request: Request,
    start_date: date = Query(..., alias="startDate"),
    end_date: date = Query(..., alias="endDate"),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    _validate_range(start_date, end_date)
    raise_if_archived_for_device(db, request, start_date=start_date)
    data = build_gstr1_data(db, start_date, end_date)
    return serialize_gstr1_preview(data)


@router.get("/api/admin/audit-report/export")
def export_audit_report_xlsx(
    request: Request,
    start_date: date = Query(..., alias="startDate"),
    end_date: date = Query(..., alias="endDate"),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Response:
    _validate_range(start_date, end_date)
    raise_if_archived_for_device(db, request, start_date=start_date)
    data = build_gstr1_data(db, start_date, end_date)
    xlsx_bytes = generate_gstr1_xlsx(data)
    filename = (
        f"GSTR1-Audit-{start_date.strftime('%d-%m-%Y')}_to_{end_date.strftime('%d-%m-%Y')}.xlsx"
    )
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/api/admin/audit-report/email")
def email_audit_report(
    request: Request,
    start_date: date = Query(..., alias="startDate"),
    end_date: date = Query(..., alias="endDate"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    _validate_range(start_date, end_date)
    raise_if_archived_for_device(db, request, start_date=start_date)
    recipient = settings.clean_report_email_to
    if not recipient:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="REPORT_EMAIL_TO is not configured in backend/.env.",
        )

    data = build_gstr1_data(db, start_date, end_date)
    if data["docs"]["totalNumber"] == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No billing invoices found in this date range to email.",
        )

    xlsx_bytes = generate_gstr1_xlsx(data)
    range_str = f"{start_date.strftime('%d/%m/%Y')} to {end_date.strftime('%d/%m/%Y')}"
    filename = (
        f"GSTR1-Audit-{start_date.strftime('%d-%m-%Y')}_to_{end_date.strftime('%d-%m-%Y')}.xlsx"
    )
    ts = datetime.now(IST).strftime("%d/%m/%Y %I:%M %p IST")
    body = (
        "Hello,\n\n"
        f"Please find attached the GSTR-1 Audit Report workbook (10 sheets) for the period {range_str}.\n\n"
        f"Sent by: {admin.name} (Admin)\n"
        f"Sent at: {ts}\n\n"
        "Regards,\nAtithi Desk — L. R RESIDENCY"
    )
    subject = f"GSTR-1 Audit Report | {start_date.strftime('%d/%m/%Y')} to {end_date.strftime('%d/%m/%Y')}"
    try:
        send_email(
            recipient=recipient,
            subject=subject,
            body=body,
            attachment_bytes=xlsx_bytes,
            attachment_filename=filename,
        )
    except EmailServiceError as exc:
        record_notification(
            db,
            kind="report_email_failed",
            icon="mail_x",
            message="GSTR-1 Audit report email failed to send",
            severity="error",
            link_url="/reports",
            is_admin_only=True,
            actor_user_id=admin.id,
        )
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc

    record_notification(
        db,
        kind="report_email_sent",
        icon="mail",
        message="GSTR-1 Audit report emailed successfully",
        severity="success",
        link_url="/reports",
        is_admin_only=True,
        actor_user_id=admin.id,
    )
    return {"ok": True, "message": f"GSTR-1 Audit Report sent to {recipient}."}
