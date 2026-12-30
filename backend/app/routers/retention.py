from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import require_admin
from app.models import User
from app.services.retention import (
    execute_oldest_year_purge,
    get_retention_status,
    preview_oldest_year_purge,
)

router = APIRouter(prefix="/api/admin/retention", tags=["retention"])


class ExecutePurgeBody(BaseModel):
    confirmation: str = Field(..., min_length=1, max_length=64)


@router.get("/status")
def retention_status(
    request: Request,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    return get_retention_status(db, request=request, notify_if_triggered=True)


@router.post("/preview")
def retention_preview(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    return preview_oldest_year_purge(db)


@router.post("/execute")
def retention_execute(
    payload: ExecutePurgeBody,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    return execute_oldest_year_purge(
        db,
        admin=admin,
        confirmation=payload.confirmation,
        request=request,
    )
