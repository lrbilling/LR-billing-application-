from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import User
from app.schemas import LoginCredentials, UserOut
from app.services.audit import write_audit_log
from app.services.auth import (
    create_session,
    get_user_by_session_token,
    revoke_session,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=UserOut)
def login(
    payload: LoginCredentials,
    response: Response,
    db: Session = Depends(get_db),
) -> UserOut:
    username = payload.username.strip().lower()
    user = db.execute(
        select(User).where(func.lower(User.username) == username)
    ).scalar_one_or_none()

    if not user or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password. Please check and try again.",
        )

    raw_token, _session = create_session(db, user)
    write_audit_log(
        db,
        actor=user,
        action="auth.login",
        entity_type="user",
        entity_id=user.id,
        details={"role": user.role},
    )
    db.commit()
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=settings.session_cookie_secure,
        max_age=settings.session_expire_hours * 3600,
        path="/",
    )
    return UserOut.model_validate(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> Response:
    raw_token = request.cookies.get(settings.session_cookie_name)
    revoke_session(db, raw_token)
    response.delete_cookie(key=settings.session_cookie_name, path="/")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=Optional[UserOut])
def get_me(request: Request, db: Session = Depends(get_db)) -> Optional[UserOut]:
    raw_token = request.cookies.get(settings.session_cookie_name)
    user = get_user_by_session_token(db, raw_token)
    return UserOut.model_validate(user) if user else None
