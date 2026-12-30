from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models import Guest, User
from app.schemas import GuestOut, phone_digits_only, phone_lookup_candidates

router = APIRouter(prefix="/api/guests", tags=["guests"])


@router.get("", response_model=list[GuestOut])
def list_guests(
    q: Optional[str] = Query(default=None, description="Optional partial phone search"),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[GuestOut]:
    if q is not None and q.strip():
        digits = phone_digits_only(q)
        if not digits:
            return []
        patterns = [f"%{digits}%"]
        # If staff type '+91987...' or '91987...', also match old 10-digit Indian rows ('987...')
        if digits.startswith("91") and len(digits) > 4:
            patterns.append(f"%{digits[2:]}%")
        elif len(digits) >= 3:
            patterns.append(f"%91{digits}%")
        stmt = (
            select(Guest)
            .where(or_(*(Guest.phone_digits.like(p) for p in patterns)))
            .order_by(Guest.name.asc())
            .limit(8)
        )
        guests = db.execute(stmt).scalars().all()
        return [GuestOut.model_validate(g) for g in guests]

    guests = db.execute(select(Guest).order_by(Guest.name.asc())).scalars().all()
    return [GuestOut.model_validate(g) for g in guests]


@router.get("/lookup", response_model=Optional[GuestOut])
def lookup_guest_by_phone(
    phone: str = Query(..., min_length=1),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Optional[GuestOut]:
    candidates = phone_lookup_candidates(phone)
    if not candidates or max(len(c) for c in candidates) < 7:
        return None
    matches = db.execute(select(Guest).where(Guest.phone_digits.in_(candidates))).scalars().all()
    if not matches:
        return None
    # Prefer exact digit match if multiple legacy rows ever existed
    primary = phone_digits_only(phone)
    best = next((g for g in matches if g.phone_digits == primary), matches[0])
    return GuestOut.model_validate(best)
