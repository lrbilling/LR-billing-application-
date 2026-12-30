from datetime import date, datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.deps import require_admin
from app.models import AdminNotification, AuditorReport, MockEmail, User
from app.services.auditor_reports import (
    add_report_event,
    approve_report,
    build_auditor_workbook_bytes,
    classify_stays_for_audit,
    create_admin_notification,
    deliver_mock_email,
    generate_auditor_report,
    get_auditor_health,
    get_auditor_insights,
    month_bounds,
    previous_month,
    recover_missed_month_end_report,
    reject_report,
    send_report_to_admin,
    send_report_to_auditor,
    serialize_auditor_report,
    validate_report_data,
)
from app.services.emailer import EmailServiceError, get_smtp_status, send_test_email, verify_smtp_connection
from app.services.scheduler import is_scheduler_running

router = APIRouter(prefix="/api/auditor", tags=["auditor"])


class GenerateReportBody(BaseModel):
    startDate: date
    endDate: date
    yearMonth: Optional[str] = None


class RejectReportBody(BaseModel):
    reason: str = Field(..., min_length=1, max_length=500)


class SendEmailBody(BaseModel):
    recipient: Optional[str] = Field(default=None, max_length=254)


class SimulateRecoveryBody(BaseModel):
    year: Optional[int] = Field(default=None, ge=2000, le=2100)
    month: Optional[int] = Field(default=None, ge=1, le=12)


def _load_report_with_events(db: Session, report_id: str) -> Optional[AuditorReport]:
    return (
        db.execute(
            select(AuditorReport)
            .options(joinedload(AuditorReport.events))
            .where(AuditorReport.id == report_id)
        )
        .unique()
        .scalar_one_or_none()
    )


# ---------------------------------------------------------------------------
# Unified SMTP Email Status & Diagnostics (Admin only)
# ---------------------------------------------------------------------------


@router.get("/email/status")
def email_status_endpoint(_admin: User = Depends(require_admin)) -> dict:
    return get_smtp_status().to_dict()


@router.post("/email/test-connection")
def email_test_connection_endpoint(_admin: User = Depends(require_admin)) -> dict:
    try:
        return verify_smtp_connection()
    except EmailServiceError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc


@router.post("/email/send-test")
def email_send_test_endpoint(
    payload: Optional[SendEmailBody] = None,
    _admin: User = Depends(require_admin),
) -> dict:
    try:
        recipient = payload.recipient if payload else None
        return send_test_email(recipient=recipient)
    except EmailServiceError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Auditor Report Generation, Approval Gate, and Email Submission
# ---------------------------------------------------------------------------


@router.post("/reports/generate", status_code=status.HTTP_201_CREATED)
def generate_report_endpoint(
    payload: GenerateReportBody,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    if payload.endDate < payload.startDate:
        raise HTTPException(status_code=400, detail="End date cannot be before start date.")
    report = generate_auditor_report(
        db,
        payload.startDate,
        payload.endDate,
        report_type="manual",
        year_month=payload.yearMonth,
        triggered_by=admin.username,
    )
    loaded = _load_report_with_events(db, report.id)
    assert loaded is not None
    return serialize_auditor_report(loaded)


@router.get("/reports")
def list_auditor_reports(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    reports = (
        db.execute(
            select(AuditorReport)
            .options(joinedload(AuditorReport.events))
            .order_by(AuditorReport.created_at.desc())
        )
        .unique()
        .scalars()
        .all()
    )
    return [serialize_auditor_report(r) for r in reports]


@router.get("/reports/{report_id}")
def get_auditor_report(
    report_id: str,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    report = _load_report_with_events(db, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Auditor report not found.")
    return serialize_auditor_report(report)


@router.get("/reports/{report_id}/download")
def download_auditor_report(
    report_id: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Response:
    report = db.get(AuditorReport, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Auditor report not found.")
    xlsx_bytes, _ = build_auditor_workbook_bytes(
        db, report.start_date, report.end_date, report.report_code
    )
    add_report_event(
        db, report.id, "downloaded", admin.username, "Downloaded billing-only Excel workbook."
    )
    db.commit()
    filename = report.excel_filename or f"auditor-{report.report_code}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/reports/{report_id}/send-admin")
def send_auditor_report_to_admin(
    report_id: str,
    payload: Optional[SendEmailBody] = None,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    report = db.get(AuditorReport, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Auditor report not found.")
    try:
        res = send_report_to_admin(
            db,
            report,
            admin,
            recipient=payload.recipient if payload else None,
        )
    except EmailServiceError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
    loaded = _load_report_with_events(db, report.id)
    assert loaded is not None
    return {"report": serialize_auditor_report(loaded), **res}


@router.post("/reports/{report_id}/approve")
def approve_auditor_report(
    report_id: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    report = db.get(AuditorReport, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Auditor report not found.")
    try:
        updated = approve_report(db, report, admin)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    loaded = _load_report_with_events(db, updated.id)
    assert loaded is not None
    return {"report": serialize_auditor_report(loaded)}


@router.post("/reports/{report_id}/send-auditor")
def send_auditor_report_endpoint(
    report_id: str,
    payload: Optional[SendEmailBody] = None,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    report = db.get(AuditorReport, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Auditor report not found.")
    try:
        res = send_report_to_auditor(
            db,
            report,
            admin,
            recipient=payload.recipient if payload else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except EmailServiceError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
    loaded = _load_report_with_events(db, report.id)
    assert loaded is not None
    return {"report": serialize_auditor_report(loaded), **res}


@router.post("/reports/{report_id}/reject")
def reject_auditor_report(
    report_id: str,
    payload: RejectReportBody,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    report = db.get(AuditorReport, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Auditor report not found.")
    try:
        updated = reject_report(db, report, admin, payload.reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    loaded = _load_report_with_events(db, updated.id)
    assert loaded is not None
    return serialize_auditor_report(loaded)


@router.get("/mock-inbox")
def list_mock_emails(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict]:
    items = db.execute(select(MockEmail).order_by(MockEmail.created_at.desc())).scalars().all()
    return [
        {
            "id": m.id,
            "reportId": m.report_id,
            "recipient": m.recipient,
            "subject": m.subject,
            "body": m.body,
            "attachmentName": m.attachment_name,
            "attachmentSizeBytes": m.attachment_size_bytes,
            "status": m.status,
            "createdAt": m.created_at.isoformat(),
        }
        for m in items
    ]


@router.get("/notifications")
def list_admin_notifications(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    items = (
        db.execute(select(AdminNotification).order_by(AdminNotification.created_at.desc()).limit(30))
        .scalars()
        .all()
    )
    unread = sum(1 for n in items if not n.is_read)
    popups = [n for n in items if n.show_popup and not n.popup_dismissed]
    return {
        "unreadCount": unread,
        "popupItems": [
            {
                "id": n.id,
                "kind": n.kind,
                "title": n.title,
                "message": n.message,
                "severity": n.severity,
                "linkUrl": n.link_url,
                "createdAt": n.created_at.isoformat(),
            }
            for n in popups
        ],
        "items": [
            {
                "id": n.id,
                "kind": n.kind,
                "title": n.title,
                "message": n.message,
                "severity": n.severity,
                "linkUrl": n.link_url,
                "isRead": n.is_read,
                "showPopup": n.show_popup,
                "popupDismissed": n.popup_dismissed,
                "createdAt": n.created_at.isoformat(),
            }
            for n in items
        ],
    }


@router.post("/notifications/{notif_id}/read")
def mark_notification_read(
    notif_id: str,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    n = db.get(AdminNotification, notif_id)
    if not n:
        raise HTTPException(status_code=404, detail="Notification not found.")
    n.is_read = True
    n.read_at = datetime.now(timezone.utc)
    db.commit()
    return {"status": "ok"}


@router.post("/notifications/read-all")
def mark_all_notifications_read(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    now = datetime.now(timezone.utc)
    items = (
        db.execute(select(AdminNotification).where(AdminNotification.is_read.is_(False)))
        .scalars()
        .all()
    )
    for n in items:
        n.is_read = True
        n.read_at = now
    db.commit()
    return {"updated": len(items)}


@router.post("/notifications/dismiss-popups")
def dismiss_popup_notifications(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    items = (
        db.execute(
            select(AdminNotification).where(
                AdminNotification.show_popup.is_(True),
                AdminNotification.popup_dismissed.is_(False),
            )
        )
        .scalars()
        .all()
    )
    for n in items:
        n.popup_dismissed = True
    db.commit()
    return {"dismissed": len(items)}


@router.get("/insights")
def insights_endpoint(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    return get_auditor_insights(db)


@router.get("/health")
def health_endpoint(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    return get_auditor_health(db, is_scheduler_running())


@router.post("/testing-lab/run-validation")
def test_lab_validation(
    startDate: Optional[date] = Query(default=None),
    endDate: Optional[date] = Query(default=None),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    if not startDate or not endDate:
        y, m = previous_month()
        startDate, endDate = month_bounds(y, m)
    billing_stays, excluded_nc = classify_stays_for_audit(db, startDate, endDate)
    result = validate_report_data(billing_stays, excluded_nc)
    return {
        "startDate": startDate.isoformat(),
        "endDate": endDate.isoformat(),
        "billingCount": len(billing_stays),
        "excludedNcCount": len(excluded_nc),
        **result,
    }


@router.post("/testing-lab/simulate-recovery")
def test_lab_recovery(
    payload: SimulateRecoveryBody,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    report = recover_missed_month_end_report(
        db,
        year=payload.year,
        month=payload.month,
        triggered_by=f"testing-lab:{admin.username}",
    )
    if report is None:
        return {"status": "already_exists", "message": "Report already exists for that month."}
    loaded = _load_report_with_events(db, report.id)
    assert loaded is not None
    return {"status": "recovered", "report": serialize_auditor_report(loaded)}


@router.post("/testing-lab/test-mock-email")
def test_lab_mock_email(
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    mail = deliver_mock_email(
        db,
        recipient="auditor@mock-inbox.local",
        subject="L. R RESIDENCY — Test Mock Email (Development Mode)",
        body=f"Triggered from Testing Lab by {admin.username}. No external email was sent.",
        attachment_name=None,
        attachment_size_bytes=0,
    )
    create_admin_notification(
        db,
        kind="report_sent",
        title="Test mock email delivered",
        message="Development mock inbox test message created.",
        severity="info",
        show_popup=False,
    )
    db.commit()
    return {"status": "delivered", "mockEmailId": mail.id}
