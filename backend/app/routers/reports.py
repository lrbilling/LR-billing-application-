from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user, require_admin
from app.models import User
from app.schemas import ReportResultOut
from app.services.audit import write_audit_log
from app.services.backup import create_sqlite_backup, list_backups
from app.services.excel_export import generate_report_xlsx
from app.services.reporting import build_report
from app.services.retention import open_archive_session, raise_if_archived_for_device

router = APIRouter(tags=["reports"])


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
