"""
Expenses Management API — Phases 1, 2 & 3:
- Phase 1: DB-backed category permissions (`allow_staff`), core CRUD, multi-room, custom type, fixed assets, 405 on DELETE.
- Phase 2: Private receipt upload, replace, soft-remove & download (outside Git & public web root).
- Phase 3: Admin verify/lock, return for correction, void-only workflow, monthly/yearly summaries, category breakdown & Excel export.
"""

import json
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.deps import get_current_user, require_admin
from app.models import (
    Expense,
    ExpenseCategory,
    ExpenseEvent,
    ExpenseReceipt,
    ExpenseRoom,
    Room,
    User,
)
from app.services.audit import write_audit_log
from app.services.expenses_export import build_expense_summary, generate_expenses_xlsx
from app.services.money import paise_to_rupees, rupees_to_paise
from app.services.retention import raise_if_archived_for_device

router = APIRouter(prefix="/api/expenses", tags=["expenses"])

RoomScope = Literal["general", "single_room", "multiple_rooms"]
PaymentMode = Literal["cash", "upi", "card", "bank_transfer", "other"]

# Private receipt storage inside gitignored backend/data/ (never mounted as static files)
RECEIPTS_DIR = Path(__file__).resolve().parents[2] / "data" / "expense_receipts"
MAX_RECEIPT_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_RECEIPT_EXTS = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}


class CategoryOut(BaseModel):
    id: str
    name: str
    kind: str
    isActive: bool
    allowStaff: bool
    sortOrder: int


class CategoryUpdateInput(BaseModel):
    allowStaff: Optional[bool] = None
    isActive: Optional[bool] = None
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)


class CategoryCreateInput(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    kind: str = Field(default="operating", max_length=24)
    allowStaff: bool = False


class FixedAssetDetailsInput(BaseModel):
    assetName: Optional[str] = Field(default=None, max_length=160)
    assetCode: Optional[str] = Field(default=None, max_length=64)
    usefulLifeMonths: Optional[int] = Field(default=None, ge=1, le=600)
    salvageValue: Optional[Decimal] = Field(default=None, ge=0)
    notes: Optional[str] = Field(default=None, max_length=500)


class ExpenseCreateInput(BaseModel):
    expenseDate: date
    categoryId: str = Field(..., min_length=1)
    roomScope: RoomScope = "general"
    roomId: Optional[str] = None
    roomIds: list[str] = Field(default_factory=list)
    customType: Optional[str] = Field(default=None, max_length=120)
    vendorName: Optional[str] = Field(default=None, max_length=160)
    description: str = Field(..., min_length=1, max_length=1000)
    amount: Decimal = Field(..., gt=0)
    paymentMode: PaymentMode = "cash"
    notes: Optional[str] = Field(default=None, max_length=1000)
    fixedAssetDetails: Optional[FixedAssetDetailsInput] = None

    @field_validator("description")
    @classmethod
    def strip_desc(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("Description is required.")
        return s


class ExpenseUpdateInput(BaseModel):
    expenseDate: Optional[date] = None
    categoryId: Optional[str] = None
    roomScope: Optional[RoomScope] = None
    roomId: Optional[str] = None
    roomIds: Optional[list[str]] = None
    customType: Optional[str] = Field(default=None, max_length=120)
    vendorName: Optional[str] = Field(default=None, max_length=160)
    description: Optional[str] = Field(default=None, min_length=1, max_length=1000)
    amount: Optional[Decimal] = Field(default=None, gt=0)
    paymentMode: Optional[PaymentMode] = None
    notes: Optional[str] = Field(default=None, max_length=1000)
    fixedAssetDetails: Optional[FixedAssetDetailsInput] = None


class ReasonInput(BaseModel):
    reason: str = Field(..., min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("Reason is required.")
        return s


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _next_expense_code(db: Session, exp_date: date) -> str:
    count = db.execute(select(func.count(Expense.id))).scalar_one()
    seq = count + 1
    prefix = f"EXP-{exp_date.year:04d}"
    while (
        db.execute(
            select(Expense.id).where(Expense.expense_code == f"{prefix}-{seq:04d}")
        ).scalar_one_or_none()
        is not None
    ):
        seq += 1
    return f"{prefix}-{seq:04d}"


def _load_options():
    return (
        joinedload(Expense.category),
        joinedload(Expense.room),
        joinedload(Expense.expense_rooms).joinedload(ExpenseRoom.room),
        joinedload(Expense.receipts),
        joinedload(Expense.events),
    )


def _get_expense_or_404(db: Session, expense_id: str) -> Expense:
    exp = (
        db.execute(
            select(Expense)
            .execution_options(populate_existing=True)
            .options(*_load_options())
            .where(Expense.id == expense_id)
        )
        .unique()
        .scalar_one_or_none()
    )
    if not exp:
        raise HTTPException(status_code=404, detail="Expense not found.")
    return exp


def _serialize_category(cat: ExpenseCategory) -> dict:
    return {
        "id": cat.id,
        "name": cat.name,
        "kind": cat.kind,
        "isActive": cat.is_active,
        "allowStaff": cat.allow_staff,
        "sortOrder": cat.sort_order,
    }


def _serialize_receipt(r: ExpenseReceipt) -> dict:
    return {
        "id": r.id,
        "expenseId": r.expense_id,
        "originalFilename": r.original_filename,
        "contentType": r.content_type,
        "sizeBytes": r.size_bytes,
        "uploadedById": r.uploaded_by_id,
        "isCurrent": r.is_current,
        "replacedById": r.replaced_by_id,
        "removedAt": r.removed_at.isoformat() if r.removed_at else None,
        "removedById": r.removed_by_id,
        "createdAt": r.created_at.isoformat(),
    }


def _serialize_expense(exp: Expense) -> dict:
    rooms_list = []
    seen: set[str] = set()
    for er in exp.expense_rooms or []:
        if er.room and er.room_id not in seen:
            rooms_list.append({"id": er.room.id, "number": er.room.number, "type": er.room.type})
            seen.add(er.room_id)
    if not rooms_list and exp.room and exp.room_id not in seen:
        rooms_list.append({"id": exp.room.id, "number": exp.room.number, "type": exp.room.type})

    current_receipts = [r for r in (exp.receipts or []) if r.is_current and r.removed_at is None]
    fixed_meta = json.loads(exp.fixed_asset_details_json) if exp.fixed_asset_details_json else None

    return {
        "id": exp.id,
        "expenseCode": exp.expense_code,
        "expenseDate": exp.expense_date.isoformat(),
        "categoryId": exp.category_id,
        "categoryName": exp.category.name if exp.category else "",
        "categoryKind": exp.category.kind if exp.category else "operating",
        "allowStaff": exp.category.allow_staff if exp.category else False,
        "roomScope": exp.room_scope,
        "roomId": exp.room_id,
        "roomIds": [r["id"] for r in rooms_list],
        "roomNumbers": [r["number"] for r in rooms_list],
        "rooms": rooms_list,
        "customType": exp.custom_type,
        "vendorName": exp.vendor_name,
        "description": exp.description,
        "amount": str(paise_to_rupees(exp.amount_paise)),
        "paymentMode": exp.payment_mode,
        "status": exp.status,
        "verificationStatus": exp.verification_status,
        "isLocked": exp.is_locked,
        "verifiedById": exp.verified_by_id,
        "verifiedAt": exp.verified_at.isoformat() if exp.verified_at else None,
        "returnReason": exp.return_reason,
        "returnedById": exp.returned_by_id,
        "returnedAt": exp.returned_at.isoformat() if exp.returned_at else None,
        "voidReason": exp.void_reason,
        "voidedById": exp.voided_by_id,
        "voidedAt": exp.voided_at.isoformat() if exp.voided_at else None,
        "createdById": exp.created_by_id,
        "createdByName": exp.created_by_name,
        "createdByRole": exp.created_by_role,
        "notes": exp.notes,
        "fixedAssetDetails": fixed_meta,
        "receiptCount": len(current_receipts),
        "createdAt": exp.created_at.isoformat(),
        "updatedAt": exp.updated_at.isoformat(),
        "events": [
            {
                "id": ev.id,
                "eventType": ev.event_type,
                "actorName": ev.actor_name,
                "actorRole": ev.actor_role,
                "message": ev.message,
                "createdAt": ev.created_at.isoformat(),
            }
            for ev in (exp.events or [])
        ],
    }


def _add_event(
    db: Session,
    expense_id: str,
    event_type: str,
    user: User,
    message: str,
    details: Optional[dict] = None,
) -> None:
    db.add(
        ExpenseEvent(
            id=f"expev-{uuid.uuid4().hex[:10]}",
            expense_id=expense_id,
            event_type=event_type,
            actor_id=user.id,
            actor_name=user.name,
            actor_role=user.role,
            message=message,
            details_json=json.dumps(details) if details else None,
            created_at=_utc_now(),
        )
    )


def _resolve_expense_rooms(
    db: Session, room_scope: str, room_id: Optional[str], room_ids: list[str]
) -> list[Room]:
    if room_scope == "general":
        return []
    ids: list[str] = []
    if room_scope == "single_room":
        target = room_id or (room_ids[0] if room_ids else None)
        if not target:
            raise HTTPException(status_code=400, detail="Select a room for single-room expense.")
        ids = [target]
    elif room_scope == "multiple_rooms":
        ids = list(dict.fromkeys([rid for rid in room_ids if rid] + ([room_id] if room_id else [])))
        if len(ids) < 2:
            raise HTTPException(
                status_code=400,
                detail="Select at least 2 rooms for a multiple-room expense.",
            )
    rooms = list(db.execute(select(Room).where(Room.id.in_(ids))).scalars().all())
    if len(rooms) != len(ids):
        raise HTTPException(status_code=404, detail="One or more selected rooms were not found.")
    return sorted(rooms, key=lambda r: r.number)


def _check_staff_category_allowed(user: User, cat: ExpenseCategory) -> None:
    if not cat.is_active:
        raise HTTPException(status_code=400, detail="This expense category is inactive.")
    if user.role != "admin" and not cat.allow_staff:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Staff are not permitted to use category '{cat.name}'.",
        )


def _check_staff_can_view(user: User, exp: Expense) -> None:
    if user.role == "admin":
        return
    if exp.created_by_id != user.id:
        raise HTTPException(status_code=403, detail="You can view only your own expenses.")
    if exp.category and not exp.category.allow_staff:
        raise HTTPException(status_code=403, detail="Access denied for Admin-only category.")


def _check_can_modify_receipts(user: User, exp: Expense) -> None:
    if exp.status == "voided":
        raise HTTPException(status_code=400, detail="Voided expenses cannot modify receipts.")
    if user.role == "admin":
        return
    _check_staff_can_view(user, exp)
    if exp.is_locked or exp.verification_status == "verified":
        raise HTTPException(
            status_code=403,
            detail="Verified expenses are locked. Staff cannot upload, replace, or remove receipts.",
        )


def _detect_magic_content_type(raw: bytes, ext: str) -> str:
    """Validates actual file signature (magic bytes) against allowed types."""
    if raw.startswith(b"%PDF-"):
        return "application/pdf"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    raise HTTPException(
        status_code=400,
        detail=f"Unsupported or invalid receipt file ({ext}). Upload JPG, PNG, WEBP, or PDF.",
    )


def _query_filtered_expenses(
    db: Session,
    *,
    current_user: User,
    startDate: Optional[date] = None,
    endDate: Optional[date] = None,
    year: Optional[int] = None,
    month: Optional[int] = None,
    categoryId: Optional[str] = None,
    roomId: Optional[str] = None,
    roomScope: Optional[RoomScope] = None,
    statusFilter: Optional[str] = None,
    verificationStatus: Optional[str] = None,
    q: Optional[str] = None,
) -> list[Expense]:
    if current_user.role != "admin" and categoryId:
        cat = db.get(ExpenseCategory, categoryId)
        if cat and not cat.allow_staff:
            raise HTTPException(status_code=403, detail="Access denied for Admin-only category.")

    stmt = (
        select(Expense)
        .join(ExpenseCategory, Expense.category_id == ExpenseCategory.id)
        .options(*_load_options())
    )

    if current_user.role != "admin":
        stmt = stmt.where(
            Expense.created_by_id == current_user.id,
            ExpenseCategory.allow_staff.is_(True),
        )

    if startDate:
        stmt = stmt.where(Expense.expense_date >= startDate)
    if endDate:
        stmt = stmt.where(Expense.expense_date <= endDate)
    if year:
        stmt = stmt.where(func.strftime("%Y", Expense.expense_date) == f"{year:04d}")
    if month:
        stmt = stmt.where(func.strftime("%m", Expense.expense_date) == f"{month:02d}")
    if categoryId:
        stmt = stmt.where(Expense.category_id == categoryId)
    if roomScope:
        stmt = stmt.where(Expense.room_scope == roomScope)
    if roomId:
        sub_er = select(ExpenseRoom.expense_id).where(ExpenseRoom.room_id == roomId)
        stmt = stmt.where(or_(Expense.room_id == roomId, Expense.id.in_(sub_er)))
    if statusFilter:
        stmt = stmt.where(Expense.status == statusFilter)
    if verificationStatus:
        stmt = stmt.where(Expense.verification_status == verificationStatus)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Expense.expense_code.ilike(like),
                Expense.description.ilike(like),
                Expense.vendor_name.ilike(like),
                Expense.custom_type.ilike(like),
            )
        )

    return list(
        db.execute(stmt.order_by(Expense.expense_date.desc(), Expense.created_at.desc()))
        .unique()
        .scalars()
        .all()
    )


# ---------------------------------------------------------------------------
# Categories (DB-backed Staff permission control)
# ---------------------------------------------------------------------------

@router.get("/categories", response_model=list[CategoryOut])
def list_categories(
    includeInactive: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(ExpenseCategory)
    if current_user.role != "admin":
        stmt = stmt.where(ExpenseCategory.is_active.is_(True), ExpenseCategory.allow_staff.is_(True))
    elif not includeInactive:
        stmt = stmt.where(ExpenseCategory.is_active.is_(True))
    cats = db.execute(
        stmt.order_by(ExpenseCategory.sort_order.asc(), ExpenseCategory.name.asc())
    ).scalars().all()
    return [_serialize_category(c) for c in cats]


@router.post("/categories", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
def create_category(
    payload: CategoryCreateInput,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    name = payload.name.strip()
    dup = db.execute(
        select(ExpenseCategory).where(func.lower(ExpenseCategory.name) == name.lower())
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(status_code=409, detail=f"Category '{name}' already exists.")
    cat = ExpenseCategory(
        id=f"expcat-{uuid.uuid4().hex[:8]}",
        name=name,
        kind=payload.kind.strip() or "operating",
        is_active=True,
        allow_staff=payload.allowStaff,
        sort_order=50,
        created_at=_utc_now(),
        updated_at=_utc_now(),
    )
    db.add(cat)
    write_audit_log(
        db, actor=admin, action="expense_category.created", entity_type="expense_category",
        entity_id=cat.id, details={"name": cat.name, "allowStaff": cat.allow_staff},
    )
    db.commit()
    return _serialize_category(cat)


@router.patch("/categories/{category_id}", response_model=CategoryOut)
def update_category(
    category_id: str,
    payload: CategoryUpdateInput,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    cat = db.get(ExpenseCategory, category_id)
    if not cat:
        raise HTTPException(status_code=404, detail="Expense category not found.")
    if payload.name is not None:
        cleaned = payload.name.strip()
        dup = db.execute(
            select(ExpenseCategory).where(
                func.lower(ExpenseCategory.name) == cleaned.lower(),
                ExpenseCategory.id != cat.id,
            )
        ).scalar_one_or_none()
        if dup:
            raise HTTPException(status_code=409, detail=f"Category '{cleaned}' already exists.")
        cat.name = cleaned
    if payload.allowStaff is not None:
        cat.allow_staff = payload.allowStaff
    if payload.isActive is not None:
        cat.is_active = payload.isActive
    cat.updated_at = _utc_now()
    write_audit_log(
        db, actor=admin, action="expense_category.updated", entity_type="expense_category",
        entity_id=cat.id,
        details={"name": cat.name, "allowStaff": cat.allow_staff, "isActive": cat.is_active},
    )
    db.commit()
    return _serialize_category(cat)


# ---------------------------------------------------------------------------
# Phase 3: Summary & Excel Export (must be registered BEFORE /{expense_id})
# ---------------------------------------------------------------------------

@router.get("/summary")
def get_expenses_summary(
    startDate: Optional[date] = Query(default=None),
    endDate: Optional[date] = Query(default=None),
    year: Optional[int] = Query(default=None, ge=2000, le=2100),
    month: Optional[int] = Query(default=None, ge=1, le=12),
    categoryId: Optional[str] = Query(default=None),
    roomId: Optional[str] = Query(default=None),
    roomScope: Optional[RoomScope] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    rows = _query_filtered_expenses(
        db,
        current_user=current_user,
        startDate=startDate,
        endDate=endDate,
        year=year,
        month=month,
        categoryId=categoryId,
        roomId=roomId,
        roomScope=roomScope,
    )
    return build_expense_summary(rows)


@router.get("/export")
def export_expenses_excel(
    startDate: Optional[date] = Query(default=None),
    endDate: Optional[date] = Query(default=None),
    year: Optional[int] = Query(default=None, ge=2000, le=2100),
    month: Optional[int] = Query(default=None, ge=1, le=12),
    categoryId: Optional[str] = Query(default=None),
    roomId: Optional[str] = Query(default=None),
    roomScope: Optional[RoomScope] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    rows = _query_filtered_expenses(
        db,
        current_user=current_user,
        startDate=startDate,
        endDate=endDate,
        year=year,
        month=month,
        categoryId=categoryId,
        roomId=roomId,
        roomScope=roomScope,
    )
    summary = build_expense_summary(rows)
    xlsx_bytes = generate_expenses_xlsx(rows, summary)
    label = f"{year:04d}-{month:02d}" if (year and month) else (str(year) if year else "all")
    filename = f"hotel-expenses-{label}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# Phase 1: Core Expenses CRUD (No hard delete — DELETE returns 405)
# ---------------------------------------------------------------------------

@router.get("")
def list_expenses(
    request: Request,
    startDate: Optional[date] = Query(default=None),
    endDate: Optional[date] = Query(default=None),
    year: Optional[int] = Query(default=None, ge=2000, le=2100),
    month: Optional[int] = Query(default=None, ge=1, le=12),
    categoryId: Optional[str] = Query(default=None),
    roomId: Optional[str] = Query(default=None),
    roomScope: Optional[RoomScope] = Query(default=None),
    statusFilter: Optional[str] = Query(default=None, alias="status"),
    verificationStatus: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    raise_if_archived_for_device(db, request, start_date=startDate, year=year)
    rows = _query_filtered_expenses(
        db,
        current_user=current_user,
        startDate=startDate,
        endDate=endDate,
        year=year,
        month=month,
        categoryId=categoryId,
        roomId=roomId,
        roomScope=roomScope,
        statusFilter=statusFilter,
        verificationStatus=verificationStatus,
        q=q,
    )
    return [_serialize_expense(r) for r in rows]


@router.get("/{expense_id}")
def get_expense(
    expense_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    exp = _get_expense_or_404(db, expense_id)
    _check_staff_can_view(current_user, exp)
    return _serialize_expense(exp)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_expense(
    payload: ExpenseCreateInput,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    cat = db.get(ExpenseCategory, payload.categoryId)
    if not cat:
        raise HTTPException(status_code=404, detail="Expense category not found.")
    _check_staff_category_allowed(current_user, cat)

    rooms = _resolve_expense_rooms(db, payload.roomScope, payload.roomId, payload.roomIds)
    amount_paise = rupees_to_paise(payload.amount)
    now = _utc_now()
    fixed_json = (
        json.dumps(payload.fixedAssetDetails.model_dump(mode="json"))
        if payload.fixedAssetDetails is not None
        else None
    )

    exp = Expense(
        id=f"exp-{uuid.uuid4().hex[:10]}",
        expense_code=_next_expense_code(db, payload.expenseDate),
        expense_date=payload.expenseDate,
        category_id=cat.id,
        room_id=rooms[0].id if rooms else None,
        room_scope=payload.roomScope,
        custom_type=payload.customType.strip() if payload.customType else None,
        vendor_name=payload.vendorName.strip() if payload.vendorName else None,
        description=payload.description.strip(),
        amount_paise=amount_paise,
        payment_mode=payload.paymentMode,
        status="active",
        verification_status="pending",
        is_locked=False,
        created_by_id=current_user.id,
        created_by_name=current_user.name,
        created_by_role=current_user.role,
        notes=payload.notes.strip() if payload.notes else None,
        fixed_asset_details_json=fixed_json,
        created_at=now,
        updated_at=now,
    )
    db.add(exp)
    db.flush()

    for r in rooms:
        db.add(
            ExpenseRoom(
                id=f"exprm-{uuid.uuid4().hex[:10]}",
                expense_id=exp.id,
                room_id=r.id,
            )
        )

    _add_event(
        db, exp.id, "created", current_user,
        f"Created expense {exp.expense_code} ({cat.name}) for INR {paise_to_rupees(amount_paise)}.",
    )
    write_audit_log(
        db, actor=current_user, action="expense.created", entity_type="expense",
        entity_id=exp.id,
        details={"expenseCode": exp.expense_code, "category": cat.name, "amount": str(paise_to_rupees(amount_paise))},
    )
    db.commit()
    return _serialize_expense(_get_expense_or_404(db, exp.id))


@router.put("/{expense_id}")
def update_expense(
    expense_id: str,
    payload: ExpenseUpdateInput,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    exp = _get_expense_or_404(db, expense_id)
    if exp.status == "voided":
        raise HTTPException(status_code=400, detail="Voided expenses cannot be edited.")

    if current_user.role != "admin":
        if exp.created_by_id != current_user.id:
            raise HTTPException(status_code=403, detail="You can edit only your own expenses.")
        if exp.is_locked or exp.verification_status == "verified":
            raise HTTPException(
                status_code=403,
                detail="Verified expenses are locked and cannot be edited by Staff.",
            )
        if exp.category and not exp.category.allow_staff:
            raise HTTPException(status_code=403, detail="Access denied for Admin-only category.")

    if payload.categoryId is not None:
        cat = db.get(ExpenseCategory, payload.categoryId)
        if not cat:
            raise HTTPException(status_code=404, detail="Expense category not found.")
        _check_staff_category_allowed(current_user, cat)
        exp.category_id = cat.id

    target_scope = payload.roomScope if payload.roomScope is not None else exp.room_scope
    if payload.roomScope is not None or payload.roomId is not None or payload.roomIds is not None:
        raw_room_id = payload.roomId if payload.roomId is not None else exp.room_id
        raw_room_ids = (
            payload.roomIds
            if payload.roomIds is not None
            else [er.room_id for er in exp.expense_rooms]
        )
        rooms = _resolve_expense_rooms(db, target_scope, raw_room_id, raw_room_ids)
        exp.room_scope = target_scope
        exp.room_id = rooms[0].id if rooms else None
        exp.expense_rooms.clear()
        db.flush()
        for r in rooms:
            exp.expense_rooms.append(
                ExpenseRoom(id=f"exprm-{uuid.uuid4().hex[:10]}", expense_id=exp.id, room_id=r.id)
            )

    if payload.expenseDate is not None:
        exp.expense_date = payload.expenseDate
    if payload.customType is not None:
        exp.custom_type = payload.customType.strip() or None
    if payload.vendorName is not None:
        exp.vendor_name = payload.vendorName.strip() or None
    if payload.description is not None:
        exp.description = payload.description.strip()
    if payload.amount is not None:
        exp.amount_paise = rupees_to_paise(payload.amount)
    if payload.paymentMode is not None:
        exp.payment_mode = payload.paymentMode
    if payload.notes is not None:
        exp.notes = payload.notes.strip() or None
    if payload.fixedAssetDetails is not None:
        exp.fixed_asset_details_json = json.dumps(payload.fixedAssetDetails.model_dump(mode="json"))

    was_returned = exp.verification_status == "returned"
    if was_returned and current_user.role != "admin":
        exp.verification_status = "pending"
        exp.return_reason = None
        _add_event(db, exp.id, "resubmitted", current_user, "Updated and resubmitted for Admin verification.")
    else:
        _add_event(db, exp.id, "updated", current_user, f"Updated expense {exp.expense_code}.")

    exp.updated_at = _utc_now()
    write_audit_log(
        db, actor=current_user, action="expense.updated", entity_type="expense",
        entity_id=exp.id,
        details={"expenseCode": exp.expense_code, "amount": str(paise_to_rupees(exp.amount_paise))},
    )
    db.commit()
    return _serialize_expense(_get_expense_or_404(db, exp.id))


@router.delete("/{expense_id}")
def delete_expense_blocked(expense_id: str) -> None:
    raise HTTPException(
        status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
        detail="Expenses cannot be permanently deleted. Admin must void them with a reason.",
    )


# ---------------------------------------------------------------------------
# Phase 3: Verification, Return for Correction & Void-only Workflow (Admin)
# ---------------------------------------------------------------------------

@router.post("/{expense_id}/verify")
def verify_expense(
    expense_id: str,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    exp = _get_expense_or_404(db, expense_id)
    if exp.status == "voided":
        raise HTTPException(status_code=400, detail="Voided expenses cannot be verified.")
    now = _utc_now()
    exp.verification_status = "verified"
    exp.is_locked = True
    exp.verified_by_id = admin.id
    exp.verified_at = now
    exp.return_reason = None
    exp.updated_at = now
    _add_event(db, exp.id, "verified", admin, f"Verified and locked by {admin.name}.")
    write_audit_log(
        db, actor=admin, action="expense.verified", entity_type="expense",
        entity_id=exp.id, details={"expenseCode": exp.expense_code},
    )
    db.commit()
    return _serialize_expense(_get_expense_or_404(db, exp.id))


@router.post("/{expense_id}/return")
def return_expense_for_correction(
    expense_id: str,
    payload: ReasonInput,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    exp = _get_expense_or_404(db, expense_id)
    if exp.status == "voided":
        raise HTTPException(status_code=400, detail="Voided expenses cannot be returned.")
    now = _utc_now()
    exp.verification_status = "returned"
    exp.is_locked = False
    exp.return_reason = payload.reason
    exp.returned_by_id = admin.id
    exp.returned_at = now
    exp.updated_at = now
    _add_event(db, exp.id, "returned", admin, f"Returned for correction: {payload.reason}")
    write_audit_log(
        db, actor=admin, action="expense.returned", entity_type="expense",
        entity_id=exp.id, details={"expenseCode": exp.expense_code, "reason": payload.reason},
    )
    db.commit()
    return _serialize_expense(_get_expense_or_404(db, exp.id))


@router.post("/{expense_id}/void")
def void_expense(
    expense_id: str,
    payload: ReasonInput,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    exp = _get_expense_or_404(db, expense_id)
    if exp.status == "voided":
        raise HTTPException(status_code=400, detail="Expense is already voided.")
    now = _utc_now()
    exp.status = "voided"
    exp.is_locked = True
    exp.void_reason = payload.reason
    exp.voided_by_id = admin.id
    exp.voided_at = now
    exp.updated_at = now
    _add_event(db, exp.id, "voided", admin, f"Voided: {payload.reason}")
    write_audit_log(
        db, actor=admin, action="expense.voided", entity_type="expense",
        entity_id=exp.id, details={"expenseCode": exp.expense_code, "reason": payload.reason},
    )
    db.commit()
    return _serialize_expense(_get_expense_or_404(db, exp.id))


# ---------------------------------------------------------------------------
# Phase 2: Private Receipt Upload, Replace, Soft-Remove & Download
# ---------------------------------------------------------------------------

@router.get("/{expense_id}/receipts")
def list_expense_receipts(
    expense_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    exp = _get_expense_or_404(db, expense_id)
    _check_staff_can_view(current_user, exp)
    return [_serialize_receipt(r) for r in (exp.receipts or [])]


@router.post("/{expense_id}/receipts", status_code=status.HTTP_201_CREATED)
async def upload_expense_receipt(
    expense_id: str,
    file: UploadFile = File(...),
    replaceReceiptId: Optional[str] = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    exp = _get_expense_or_404(db, expense_id)
    _check_can_modify_receipts(current_user, exp)

    orig_name = Path(file.filename or "receipt").name[:200]
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_RECEIPT_EXTS:
        raise HTTPException(
            status_code=400,
            detail="Only JPG, PNG, WEBP, and PDF receipts are allowed.",
        )

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(raw) > MAX_RECEIPT_BYTES:
        raise HTTPException(status_code=413, detail="Receipt file exceeds 10 MB limit.")

    detected_ct = _detect_magic_content_type(raw, ext)
    RECEIPTS_DIR.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}{ext}"
    dest = (RECEIPTS_DIR / stored_name).resolve()
    if not dest.is_relative_to(RECEIPTS_DIR.resolve()):
        raise HTTPException(status_code=400, detail="Invalid filename.")
    dest.write_bytes(raw)

    new_id = f"rcpt-{uuid.uuid4().hex[:10]}"
    receipt = ExpenseReceipt(
        id=new_id,
        expense_id=exp.id,
        stored_filename=stored_name,
        original_filename=orig_name,
        content_type=detected_ct,
        size_bytes=len(raw),
        uploaded_by_id=current_user.id,
        is_current=True,
        created_at=_utc_now(),
    )
    db.add(receipt)
    db.flush()

    if replaceReceiptId:
        old = db.get(ExpenseReceipt, replaceReceiptId)
        if old and old.expense_id == exp.id and old.is_current:
            old.is_current = False
            old.replaced_by_id = new_id
            _add_event(
                db, exp.id, "receipt_replaced", current_user,
                f"Replaced receipt '{old.original_filename}' with '{orig_name}' (history kept).",
            )
    else:
        _add_event(db, exp.id, "receipt_uploaded", current_user, f"Uploaded receipt '{orig_name}'.")

    exp.updated_at = _utc_now()
    db.commit()
    return _serialize_receipt(receipt)


@router.get("/{expense_id}/receipts/{receipt_id}/download")
def download_expense_receipt(
    expense_id: str,
    receipt_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    exp = _get_expense_or_404(db, expense_id)
    _check_staff_can_view(current_user, exp)

    rcpt = db.get(ExpenseReceipt, receipt_id)
    if not rcpt or rcpt.expense_id != exp.id:
        raise HTTPException(status_code=404, detail="Receipt not found.")

    file_path = (RECEIPTS_DIR / rcpt.stored_filename).resolve()
    if not file_path.is_relative_to(RECEIPTS_DIR.resolve()) or not file_path.exists():
        raise HTTPException(status_code=404, detail="Receipt file not found on disk.")

    return FileResponse(
        path=str(file_path),
        media_type=rcpt.content_type,
        filename=rcpt.original_filename,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'attachment; filename="{rcpt.original_filename}"',
        },
    )


@router.delete("/{expense_id}/receipts/{receipt_id}")
def remove_expense_receipt(
    expense_id: str,
    receipt_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Soft-removes a receipt from active view while keeping the file and row in history."""
    exp = _get_expense_or_404(db, expense_id)
    _check_can_modify_receipts(current_user, exp)

    rcpt = db.get(ExpenseReceipt, receipt_id)
    if not rcpt or rcpt.expense_id != exp.id:
        raise HTTPException(status_code=404, detail="Receipt not found.")

    rcpt.is_current = False
    rcpt.removed_at = _utc_now()
    rcpt.removed_by_id = current_user.id
    _add_event(
        db, exp.id, "receipt_removed", current_user,
        f"Removed receipt '{rcpt.original_filename}' (kept in history).",
    )
    exp.updated_at = _utc_now()
    db.commit()
    return _serialize_receipt(rcpt)
