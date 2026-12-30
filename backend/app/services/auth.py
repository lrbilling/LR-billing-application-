import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.models import User, UserSession

_hasher = PasswordHasher()


def hash_password(plain_password: str) -> str:
    return _hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def create_session(db: Session, user: User) -> tuple[str, UserSession]:
    raw_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(hours=settings.session_expire_hours)
    session = UserSession(
        id=f"sess-{uuid.uuid4().hex[:12]}",
        token_hash=hash_session_token(raw_token),
        user_id=user.id,
        created_at=now,
        expires_at=expires_at,
    )
    db.add(session)
    db.commit()
    return raw_token, session


def get_user_by_session_token(db: Session, raw_token: Optional[str]) -> Optional[User]:
    if not raw_token:
        return None
    token_hash = hash_session_token(raw_token)
    session = db.execute(
        select(UserSession)
        .options(joinedload(UserSession.user))
        .where(UserSession.token_hash == token_hash)
    ).scalar_one_or_none()

    if not session:
        return None

    now = datetime.now(timezone.utc)
    if _as_utc(session.expires_at) <= now:
        db.delete(session)
        db.commit()
        return None

    if not session.user or not session.user.is_active:
        return None

    return session.user


def revoke_session(db: Session, raw_token: Optional[str]) -> None:
    if not raw_token:
        return
    token_hash = hash_session_token(raw_token)
    session = db.execute(
        select(UserSession).where(UserSession.token_hash == token_hash)
    ).scalar_one_or_none()
    if session:
        db.delete(session)
        db.commit()


def seed_default_users(db: Session) -> None:
    """Seeds initial Admin & Staff users only if no users exist yet."""
    count = db.execute(select(func.count(User.id))).scalar_one()
    if count > 0:
        return

    admin = User(
        id="user-admin",
        username=settings.default_admin_username.strip().lower(),
        name="Administrator",
        role="admin",
        password_hash=hash_password(settings.default_admin_password),
        is_active=True,
    )
    staff = User(
        id="user-staff",
        username=settings.default_staff_username.strip().lower(),
        name="Front Desk Staff",
        role="staff",
        password_hash=hash_password(settings.default_staff_password),
        is_active=True,
    )
    db.add_all([admin, staff])
    db.commit()
