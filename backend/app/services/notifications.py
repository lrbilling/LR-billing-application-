"""
Short-form activity notifications for Staff (Receptionist) and Admin.

Rules:
- Never include phone numbers, ID details, or rupee amounts in messages.
- Show only the last 5 hours, newest first. Older items are hidden (never deleted).
- Non-billing entries are strictly filtered server-side to Admin only.
- Read state (`app_notification_reads`) and cleared state (`app_notification_clears`)
  are tracked SEPARATELY per user.
- Creating a notification MUST NEVER raise or undo a booking, payment, or email.
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import (
    AppNotification,
    AppNotificationClear,
    AppNotificationRead,
    User,
)

logger = logging.getLogger(__name__)

NOTIFICATION_WINDOW_HOURS = 5


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def record_notification(
    db: Session,
    *,
    kind: str,
    message: str,
    icon: str = "info",
    severity: str = "info",
    link_url: Optional[str] = None,
    is_admin_only: bool = False,
    actor_user_id: Optional[str] = None,
) -> Optional[AppNotification]:
    """
    Safely persists a notification in its own commit or best-effort flush.
    Swallows and logs all exceptions so a notification failure never undoes business data.
    """
    try:
        clean_msg = " ".join(str(message or "").split())[:235]
        if not clean_msg:
            return None
        row = AppNotification(
            id=f"ntf-{uuid.uuid4().hex[:12]}",
            kind=str(kind)[:40],
            icon=str(icon)[:32],
            message=clean_msg,
            severity=severity if severity in ("info", "success", "warning", "error") else "info",
            link_url=link_url[:200] if link_url else None,
            is_admin_only=bool(is_admin_only),
            actor_user_id=actor_user_id,
            created_at=_utc_now(),
        )
        db.add(row)
        db.commit()
        return row
    except Exception:
        logger.exception("Failed to record notification (kind=%s); business action preserved.", kind)
        try:
            db.rollback()
        except Exception:
            pass
        return None


def _visible_un_cleared_ids(
    db: Session,
    *,
    user: User,
    window_hours: int = NOTIFICATION_WINDOW_HOURS,
) -> list[str]:
    cutoff = _utc_now() - timedelta(hours=window_hours)
    cleared_subq = select(AppNotificationClear.notification_id).where(
        AppNotificationClear.user_id == user.id
    )
    stmt = select(AppNotification.id).where(
        AppNotification.created_at >= cutoff,
        AppNotification.id.notin_(cleared_subq),
    )
    if user.role != "admin":
        stmt = stmt.where(AppNotification.is_admin_only.is_(False))
    return [str(nid) for nid in db.execute(stmt).scalars().all()]


def list_recent_notifications(
    db: Session,
    *,
    user: User,
    window_hours: int = NOTIFICATION_WINDOW_HOURS,
    limit: int = 50,
) -> dict[str, object]:
    """Returns non-cleared notifications from the last `window_hours` visible to `user`, newest first."""
    cutoff = _utc_now() - timedelta(hours=window_hours)
    cleared_subq = select(AppNotificationClear.notification_id).where(
        AppNotificationClear.user_id == user.id
    )

    stmt = select(AppNotification).where(
        AppNotification.created_at >= cutoff,
        AppNotification.id.notin_(cleared_subq),
    )
    if user.role != "admin":
        stmt = stmt.where(AppNotification.is_admin_only.is_(False))
    stmt = stmt.order_by(AppNotification.created_at.desc()).limit(limit)

    rows = db.execute(stmt).scalars().all()
    if not rows:
        return {"items": [], "unreadCount": 0, "windowHours": window_hours}

    ids = [r.id for r in rows]
    read_ids = {
        str(rid)
        for rid in db.execute(
            select(AppNotificationRead.notification_id).where(
                AppNotificationRead.user_id == user.id,
                AppNotificationRead.notification_id.in_(ids),
            )
        ).scalars()
    }

    items = []
    unread = 0
    for r in rows:
        is_read = r.id in read_ids
        if not is_read:
            unread += 1
        items.append(
            {
                "id": r.id,
                "kind": r.kind,
                "icon": r.icon,
                "message": r.message,
                "severity": r.severity,
                "linkUrl": r.link_url,
                "isAdminOnly": r.is_admin_only,
                "isRead": is_read,
                "createdAt": _ensure_utc(r.created_at).isoformat(),
            }
        )

    return {"items": items, "unreadCount": unread, "windowHours": window_hours}


def mark_notification_read(db: Session, *, user: User, notification_id: str) -> bool:
    """Marks a single visible notification as read for `user`."""
    row = db.get(AppNotification, notification_id)
    if not row:
        return False
    if row.is_admin_only and user.role != "admin":
        return False

    existing = db.get(AppNotificationRead, (notification_id, user.id))
    if not existing:
        db.add(
            AppNotificationRead(
                notification_id=notification_id,
                user_id=user.id,
                read_at=_utc_now(),
            )
        )
        db.commit()
    return True


def mark_all_notifications_read(
    db: Session,
    *,
    user: User,
    window_hours: int = NOTIFICATION_WINDOW_HOURS,
) -> int:
    """Marks all visible non-cleared notifications in the active window as read for `user` only."""
    visible_ids = _visible_un_cleared_ids(db, user=user, window_hours=window_hours)
    if not visible_ids:
        return 0

    already_read = {
        str(rid)
        for rid in db.execute(
            select(AppNotificationRead.notification_id).where(
                AppNotificationRead.user_id == user.id,
                AppNotificationRead.notification_id.in_(visible_ids),
            )
        ).scalars()
    }
    now = _utc_now()
    marked = 0
    for nid in visible_ids:
        if nid not in already_read:
            db.add(AppNotificationRead(notification_id=nid, user_id=user.id, read_at=now))
            marked += 1
    if marked:
        db.commit()
    return marked


def clear_notification(db: Session, *, user: User, notification_id: str) -> bool:
    """Hides a single visible notification for `user` only (separate from read state)."""
    row = db.get(AppNotification, notification_id)
    if not row:
        return False
    if row.is_admin_only and user.role != "admin":
        return False

    existing = db.get(AppNotificationClear, (notification_id, user.id))
    if not existing:
        db.add(
            AppNotificationClear(
                notification_id=notification_id,
                user_id=user.id,
                cleared_at=_utc_now(),
            )
        )
        db.commit()
    return True


def clear_all_notifications(
    db: Session,
    *,
    user: User,
    window_hours: int = NOTIFICATION_WINDOW_HOURS,
) -> list[str]:
    """
    Hides all currently visible notifications in the active window for `user` ONLY.
    Stores exact IDs so notifications arriving afterwards remain visible.
    Returns the list of newly cleared notification IDs (for Undo).
    """
    visible_ids = _visible_un_cleared_ids(db, user=user, window_hours=window_hours)
    if not visible_ids:
        return []

    now = _utc_now()
    cleared_ids: list[str] = []
    for nid in visible_ids:
        db.add(AppNotificationClear(notification_id=nid, user_id=user.id, cleared_at=now))
        cleared_ids.append(nid)
    db.commit()
    return cleared_ids


def restore_cleared_notifications(
    db: Session,
    *,
    user: User,
    notification_ids: list[str],
) -> int:
    """Restores exact cleared notification IDs for `user` (Undo within 5 seconds)."""
    clean_ids = [str(nid).strip() for nid in notification_ids if str(nid).strip()]
    if not clean_ids:
        return 0

    # Restrict strictly to IDs allowed for this user's role
    stmt = select(AppNotification.id).where(AppNotification.id.in_(clean_ids))
    if user.role != "admin":
        stmt = stmt.where(AppNotification.is_admin_only.is_(False))
    allowed_ids = [str(nid) for nid in db.execute(stmt).scalars().all()]
    if not allowed_ids:
        return 0

    result = db.execute(
        delete(AppNotificationClear).where(
            AppNotificationClear.user_id == user.id,
            AppNotificationClear.notification_id.in_(allowed_ids),
        )
    )
    db.commit()
    return int(result.rowcount or 0)
