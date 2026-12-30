import json
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models import AuditLog, User

# Keys strictly forbidden from ever appearing in audit log details.
_FORBIDDEN_KEYS = {"password", "password_hash", "token", "cookie", "aadhaar", "ocr_text", "photo"}


def _sanitize_details(details: Optional[dict[str, Any]]) -> str:
    if not details:
        return "{}"
    cleaned: dict[str, Any] = {}
    for key, value in details.items():
        if key.lower() in _FORBIDDEN_KEYS:
            continue
        cleaned[key] = value
    return json.dumps(cleaned, default=str)


def write_audit_log(
    db: Session,
    *,
    actor: Optional[User],
    action: str,
    entity_type: str,
    entity_id: Optional[str] = None,
    details: Optional[dict[str, Any]] = None,
) -> AuditLog:
    entry = AuditLog(
        id=f"aud-{uuid.uuid4().hex[:12]}",
        created_at=datetime.now(timezone.utc),
        actor_id=actor.id if actor else None,
        actor_username=actor.username if actor else "system",
        actor_role=actor.role if actor else "system",
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details_json=_sanitize_details(details),
    )
    db.add(entry)
    return entry
