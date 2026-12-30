from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models import User
from app.services.notifications import (
    clear_all_notifications,
    clear_notification,
    list_recent_notifications,
    mark_all_notifications_read,
    mark_notification_read,
    restore_cleared_notifications,
)

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


class RestoreNotificationsBody(BaseModel):
    notificationIds: list[str] = Field(default_factory=list, max_length=200)


@router.get("")
def get_notifications(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Lists non-cleared activity notifications from the last 5 hours visible to the logged-in user."""
    return list_recent_notifications(db, user=current_user)


@router.post("/mark-all-read")
def mark_all_read(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    marked = mark_all_notifications_read(db, user=current_user)
    return {"ok": True, "marked": marked}


@router.post("/clear-all")
def clear_all(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    cleared_ids = clear_all_notifications(db, user=current_user)
    return {"ok": True, "cleared": len(cleared_ids), "clearedIds": cleared_ids}


@router.post("/restore")
def restore_cleared(
    payload: RestoreNotificationsBody,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    restored = restore_cleared_notifications(
        db, user=current_user, notification_ids=payload.notificationIds
    )
    return {"ok": True, "restored": restored}


@router.post("/{notification_id}/read")
def mark_one_read(
    notification_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    found = mark_notification_read(db, user=current_user, notification_id=notification_id)
    if not found:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found.",
        )
    return {"ok": True}


@router.post("/{notification_id}/clear")
def clear_one(
    notification_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    found = clear_notification(db, user=current_user, notification_id=notification_id)
    if not found:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found.",
        )
    return {"ok": True, "clearedIds": [notification_id]}
