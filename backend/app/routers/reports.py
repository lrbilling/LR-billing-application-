from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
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

router = APIRouter(tags=["reports"])


def _validate_range(start_date: date, end_date: date) -> None:
    if end_date < start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="End date cannot be before start date.",
        )


@router.get("/api/reports", response_model=ReportResultOut)
def get_report(
    start_date: date = Query(..., alias="startDate"),
    end_date: date = Query(..., alias="endDate"),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReportResultOut:
    _validate_range(start_date, end_date)
    return build_report(db, start_date, end_date)


@router.get("/api/reports/export")
def export_report_excel(
    start_date: date = Query(..., alias="startDate"),
    end_date: date = Query(..., alias="endDate"),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    _validate_range(start_date, end_date)
    report = build_report(db, start_date, end_date)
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
