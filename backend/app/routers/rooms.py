import json
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.database import get_db
from app.deps import get_current_user, require_admin
from app.models import (
    Booking,
    BookingRoom,
    Expense,
    ExpenseCategory,
    ExpenseEvent,
    ExpenseRoom,
    Room,
    RoomMaintenance,
    User,
)
from app.schemas import (
    RoomInput,
    RoomMaintenanceCreateInput,
    RoomMaintenanceFixInput,
    RoomMaintenanceOut,
    RoomMaintenanceUpdateInput,
    RoomOut,
)
from app.services.audit import write_audit_log
from app.services.availability import (
    acquire_sqlite_write_lock,
    compute_daily_availability,
    compute_room_status,
    compute_room_status_map,
    compute_walk_in_selectable_rooms,
    find_overlapping_booking,
    is_maintenance_blocking_night,
    summarize_walk_in_meta,
)
from app.services.money import paise_to_rupees, rupees_to_paise
from app.services.notifications import record_notification
from app.services.room_seed import room_floor_sort_key
from app.services.time_ist import today_ist

router = APIRouter(tags=["rooms"])

ROOMS_MAINTENANCE_CATEGORY_NAME = "Rooms Maintenance"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_room_out(room: Room, status_override: Optional[str] = None, today: Optional[date] = None) -> RoomOut:
    return RoomOut(
        id=room.id,
        number=room.number,
        type=room.type,  # type: ignore[arg-type]
        price_per_night=paise_to_rupees(room.price_per_night_paise),
        status=(status_override or compute_room_status(room.bookings, today)),  # type: ignore[arg-type]
        floor=room.floor,
        notes=room.notes,
    )


def _natural_room_sort_key(room: Room):
    return room_floor_sort_key(room)


def _serialize_maintenance(m: RoomMaintenance, warnings: Optional[list[str]] = None) -> RoomMaintenanceOut:
    exp = m.expense
    return RoomMaintenanceOut(
        id=m.id,
        room_id=m.room_id,
        room_number=m.room.number if m.room else "",
        room_type=m.room.type if m.room else "",
        room_floor=m.room.floor if m.room else None,
        status=m.status,  # type: ignore[arg-type]
        start_date=m.start_date,
        expected_ready_date=m.expected_ready_date,
        fixed_date=m.fixed_date,
        issue_description=m.issue_description,
        notes=m.notes,
        expense_id=m.expense_id,
        expense_code=exp.expense_code if exp else None,
        expense_amount=str(paise_to_rupees(exp.amount_paise)) if exp else None,
        expense_verification_status=exp.verification_status if exp else None,
        created_by_id=m.created_by_id,
        created_by_name=m.created_by_name,
        fixed_by_id=m.fixed_by_id,
        fixed_by_name=m.fixed_by_name,
        fixed_at=m.fixed_at,
        created_at=m.created_at,
        updated_at=m.updated_at,
        warnings=warnings or [],
    )


def _load_maintenance_or_404(db: Session, room_id: str, maintenance_id: str) -> RoomMaintenance:
    m = (
        db.execute(
            select(RoomMaintenance)
            .execution_options(populate_existing=True)
            .options(joinedload(RoomMaintenance.room), joinedload(RoomMaintenance.expense))
            .where(RoomMaintenance.id == maintenance_id, RoomMaintenance.room_id == room_id)
        )
        .scalar_one_or_none()
    )
    if not m:
        raise HTTPException(status_code=404, detail="Maintenance record not found.")
    return m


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


def _find_rooms_maintenance_category(db: Session) -> ExpenseCategory:
    cat = db.execute(
        select(ExpenseCategory).where(
            func.lower(ExpenseCategory.name) == ROOMS_MAINTENANCE_CATEGORY_NAME.lower(),
            ExpenseCategory.is_active.is_(True),
        )
    ).scalar_one_or_none()
    if not cat:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Active expense category 'Rooms Maintenance' was not found. Run category seeding first.",
        )
    return cat


@router.get("/api/rooms", response_model=list[RoomOut])
def list_rooms(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RoomOut]:
    rooms = db.execute(select(Room).options(selectinload(Room.bookings))).scalars().all()
    today = today_ist()
    status_map = compute_room_status_map(db, today)
    return [_to_room_out(r, status_map.get(r.id), today) for r in sorted(rooms, key=_natural_room_sort_key)]


@router.get("/api/rooms/available")
def list_available_rooms(
    check_in_date: date = Query(..., alias="checkInDate"),
    check_out_date: date = Query(..., alias="checkOutDate"),
    exclude_booking_id: Optional[str] = Query(default=None, alias="excludeBookingId"),
    include_meta: bool = Query(default=False, alias="includeMeta"),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if check_out_date <= check_in_date:
        return (
            {
                "rooms": [],
                "byType": [],
                "totals": {"totalFree": 0, "maintenanceCount": 0, "heldForReservations": 0, "selectableCount": 0},
            }
            if include_meta
            else []
        )

    today = today_ist()
    status_map = compute_room_status_map(db, today)
    all_free, by_type_meta = compute_walk_in_selectable_rooms(
        db, check_in_date, check_out_date, exclude_booking_id=exclude_booking_id, today=today
    )
    out_rooms = [_to_room_out(r, status_map.get(r.id), today) for r in all_free]
    if include_meta:
        return {
            "rooms": out_rooms,
            "byType": by_type_meta,
            "totals": summarize_walk_in_meta(by_type_meta),
        }
    return out_rooms


@router.post("/api/rooms", response_model=RoomOut, status_code=status.HTTP_201_CREATED)
def create_room(
    payload: RoomInput,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> RoomOut:
    existing = db.execute(
        select(Room).where(func.lower(Room.number) == payload.number.lower())
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Room {payload.number} already exists.",
        )

    room = Room(
        id=f"room-{uuid.uuid4().hex[:10]}",
        number=payload.number,
        type=payload.type,
        price_per_night_paise=rupees_to_paise(payload.price_per_night),
        floor=payload.floor.strip() if payload.floor else None,
        notes=payload.notes.strip() if payload.notes else None,
    )
    db.add(room)
    write_audit_log(
        db,
        actor=admin,
        action="room.created",
        entity_type="room",
        entity_id=room.id,
        details={"number": room.number, "type": room.type, "pricePerNight": str(payload.price_per_night)},
    )
    db.commit()
    db.refresh(room)
    return _to_room_out(room)


@router.put("/api/rooms/{room_id}", response_model=RoomOut)
def update_room(
    room_id: str,
    payload: RoomInput,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> RoomOut:
    room = db.execute(
        select(Room).options(selectinload(Room.bookings)).where(Room.id == room_id)
    ).scalar_one_or_none()
    if not room:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room not found.")

    conflict = db.execute(
        select(Room).where(
            Room.id != room_id,
            func.lower(Room.number) == payload.number.lower(),
        )
    ).scalar_one_or_none()
    if conflict:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Room {payload.number} already exists.",
        )

    old_price = paise_to_rupees(room.price_per_night_paise)
    room.number = payload.number
    room.type = payload.type
    room.price_per_night_paise = rupees_to_paise(payload.price_per_night)
    room.floor = payload.floor.strip() if payload.floor else None
    room.notes = payload.notes.strip() if payload.notes else None
    write_audit_log(
        db,
        actor=admin,
        action="room.updated",
        entity_type="room",
        entity_id=room.id,
        details={
            "number": room.number,
            "oldPrice": str(old_price),
            "newPrice": str(paise_to_rupees(room.price_per_night_paise)),
        },
    )
    db.commit()
    db.refresh(room)
    return _to_room_out(room)


@router.delete("/api/rooms/{room_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_room(
    room_id: str,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Response:
    room = db.get(Room, room_id)
    if not room:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room not found.")

    has_booking = db.execute(
        select(Booking.id).where(Booking.room_id == room_id).limit(1)
    ).scalar_one_or_none()
    has_br = db.execute(
        select(BookingRoom.id).where(BookingRoom.room_id == room_id).limit(1)
    ).scalar_one_or_none()
    has_maint = db.execute(
        select(RoomMaintenance.id).where(RoomMaintenance.room_id == room_id).limit(1)
    ).scalar_one_or_none()
    if has_booking or has_br or has_maint:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete a room that has active or past bookings or maintenance records.",
        )

    db.delete(room)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Room Maintenance Endpoints (additive — reuses existing 'Rooms Maintenance' category)
# ---------------------------------------------------------------------------


@router.get("/api/maintenance", response_model=list[RoomMaintenanceOut])
def list_all_maintenances(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RoomMaintenanceOut]:
    stmt = (
        select(RoomMaintenance)
        .options(joinedload(RoomMaintenance.room), joinedload(RoomMaintenance.expense))
        .order_by(RoomMaintenance.start_date.desc(), RoomMaintenance.created_at.desc())
    )
    if status_filter:
        stmt = stmt.where(RoomMaintenance.status == status_filter)
    rows = list(db.execute(stmt).scalars().all())
    return [_serialize_maintenance(m) for m in rows]


@router.get("/api/rooms/{room_id}/maintenance", response_model=list[RoomMaintenanceOut])
def list_room_maintenances(
    room_id: str,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RoomMaintenanceOut]:
    room = db.get(Room, room_id)
    if not room:
        raise HTTPException(status_code=404, detail="Room not found.")
    rows = list(
        db.execute(
            select(RoomMaintenance)
            .options(joinedload(RoomMaintenance.room), joinedload(RoomMaintenance.expense))
            .where(RoomMaintenance.room_id == room_id)
            .order_by(RoomMaintenance.start_date.desc(), RoomMaintenance.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [_serialize_maintenance(m) for m in rows]


@router.post("/api/rooms/{room_id}/maintenance", response_model=RoomMaintenanceOut, status_code=status.HTTP_201_CREATED)
def start_room_maintenance(
    room_id: str,
    payload: RoomMaintenanceCreateInput,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RoomMaintenanceOut:
    room = db.get(Room, room_id)
    if not room:
        raise HTTPException(status_code=404, detail="Room not found.")

    if payload.expected_ready_date is not None and payload.expected_ready_date <= payload.start_date:
        raise HTTPException(
            status_code=400,
            detail="Expected ready date must be after the maintenance start date (check-ins are allowed on the expected ready date).",
        )

    acquire_sqlite_write_lock(db)
    check_end = payload.expected_ready_date or (payload.start_date + timedelta(days=30))
    today = today_ist()

    # Block if room already has an overlapping open maintenance record
    existing_open = list(
        db.execute(
            select(RoomMaintenance).where(
                RoomMaintenance.room_id == room_id,
                RoomMaintenance.status == "open",
            )
        )
        .scalars()
        .all()
    )
    for ex in existing_open:
        ex_end = ex.expected_ready_date
        # Check overlap between [start, expected) and [ex.start, ex.expected)
        if ex_end is None or payload.expected_ready_date is None:
            if ex_end is None and payload.expected_ready_date is None:
                overlap = True
            elif ex_end is None:
                overlap = payload.expected_ready_date > ex.start_date
            else:
                overlap = ex_end > payload.start_date
        else:
            overlap = payload.start_date < ex_end and ex.start_date < payload.expected_ready_date
        if overlap or (ex_end is not None and today >= ex_end):
            raise HTTPException(
                status_code=409,
                detail=f"Room {room.number} already has an open maintenance record starting {ex.start_date.strftime('%d/%m/%Y')}.",
            )

    # Block if a specific checked-in (or assigned) booking occupies this room during maintenance
    overlap_bk = find_overlapping_booking(db, room_id, payload.start_date, check_end)
    if overlap_bk is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Room {room.number} is assigned to booking {overlap_bk.booking_code} "
                f"({overlap_bk.check_in_date.strftime('%d/%m/%Y')}–{overlap_bk.check_out_date.strftime('%d/%m/%Y')}) "
                "and cannot be put under maintenance for those dates."
            ),
        )

    now = _utc_now()
    m = RoomMaintenance(
        id=f"mnt-{uuid.uuid4().hex[:10]}",
        room_id=room.id,
        status="open",
        start_date=payload.start_date,
        expected_ready_date=payload.expected_ready_date,
        issue_description=payload.issue_description.strip(),
        notes=payload.notes.strip() if payload.notes else None,
        created_by_id=current_user.id,
        created_by_name=current_user.name,
        created_at=now,
        updated_at=now,
    )
    db.add(m)
    db.flush()

    # Check whether this maintenance reduces Bookable < 0 for existing unassigned reservations (warning, not block)
    warnings: list[str] = []
    warn_end = (payload.expected_ready_date - timedelta(days=1)) if payload.expected_ready_date else (payload.start_date + timedelta(days=14))
    if warn_end >= payload.start_date:
        daily = compute_daily_availability(db, payload.start_date, warn_end, today=today)
        for day_info in daily:
            entry = next((x for x in day_info["byType"] if x["roomType"] == room.type), None)
            if entry and entry["rawAvailable"] < 0:
                short = abs(entry["rawAvailable"])
                d_fmt = date.fromisoformat(day_info["date"]).strftime("%d/%m/%Y")
                warnings.append(
                    f"Heads up: {room.type} is over-committed by {short} room(s) on {d_fmt} due to existing reservations."
                )

    write_audit_log(
        db,
        actor=current_user,
        action="room_maintenance.started",
        entity_type="room_maintenance",
        entity_id=m.id,
        details={
            "roomNumber": room.number,
            "startDate": m.start_date.isoformat(),
            "expectedReadyDate": m.expected_ready_date.isoformat() if m.expected_ready_date else None,
            "issue": m.issue_description,
            "warningsCount": len(warnings),
        },
    )
    db.commit()
    record_notification(
        db,
        kind="maintenance_started",
        icon="wrench",
        message=f"Room {room.number} marked for maintenance",
        severity="warning",
        link_url="/rooms",
        is_admin_only=False,
        actor_user_id=current_user.id,
    )
    loaded = _load_maintenance_or_404(db, room.id, m.id)
    return _serialize_maintenance(loaded, warnings=warnings)


@router.patch("/api/rooms/{room_id}/maintenance/{maintenance_id}", response_model=RoomMaintenanceOut)
def update_room_maintenance(
    room_id: str,
    maintenance_id: str,
    payload: RoomMaintenanceUpdateInput,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RoomMaintenanceOut:
    m = _load_maintenance_or_404(db, room_id, maintenance_id)
    if m.status != "open":
        raise HTTPException(status_code=400, detail="Only open maintenance records can be edited.")

    if payload.clear_expected_ready_date:
        m.expected_ready_date = None
    elif payload.expected_ready_date is not None:
        if payload.expected_ready_date <= m.start_date:
            raise HTTPException(
                status_code=400,
                detail="Expected ready date must be after the maintenance start date.",
            )
        m.expected_ready_date = payload.expected_ready_date

    if payload.issue_description is not None:
        cleaned = payload.issue_description.strip()
        if not cleaned:
            raise HTTPException(status_code=400, detail="Issue description cannot be empty.")
        m.issue_description = cleaned
    if payload.notes is not None:
        m.notes = payload.notes.strip() or None

    m.updated_at = _utc_now()
    write_audit_log(
        db,
        actor=current_user,
        action="room_maintenance.updated",
        entity_type="room_maintenance",
        entity_id=m.id,
        details={
            "roomNumber": m.room.number if m.room else room_id,
            "expectedReadyDate": m.expected_ready_date.isoformat() if m.expected_ready_date else None,
        },
    )
    db.commit()
    return _serialize_maintenance(_load_maintenance_or_404(db, room_id, maintenance_id))


@router.post("/api/rooms/{room_id}/maintenance/{maintenance_id}/fix", response_model=RoomMaintenanceOut)
def mark_room_maintenance_fixed(
    room_id: str,
    maintenance_id: str,
    payload: RoomMaintenanceFixInput,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RoomMaintenanceOut:
    """
    Atomically marks a maintenance record as Fixed AND (if repair_cost > 0) creates
    a single linked Expense under existing category 'Rooms Maintenance'.
    Idempotent on retries: if already 'fixed', returns the existing record & expense
    without creating duplicate Expenses rows.
    """
    acquire_sqlite_write_lock(db)
    m = _load_maintenance_or_404(db, room_id, maintenance_id)

    if m.status == "cancelled":
        raise HTTPException(status_code=400, detail="Cancelled maintenance cannot be marked fixed.")
    if m.status == "fixed":
        # Safe retry: never create a duplicate expense!
        return _serialize_maintenance(m)

    if payload.fixed_date < m.start_date:
        raise HTTPException(
            status_code=400,
            detail=f"Fixed date cannot be before maintenance start date ({m.start_date.strftime('%d/%m/%Y')}).",
        )

    now = _utc_now()
    cost_paise = rupees_to_paise(payload.repair_cost)
    created_expense: Optional[Expense] = None

    if cost_paise > 0:
        cat = _find_rooms_maintenance_category(db)
        if current_user.role != "admin" and not cat.allow_staff:
            raise HTTPException(
                status_code=403,
                detail="Staff are not permitted to add 'Rooms Maintenance' expenses.",
            )
        desc = (payload.description or "").strip() or f"Room {m.room.number} repair: {m.issue_description}"
        created_expense = Expense(
            id=f"exp-{uuid.uuid4().hex[:10]}",
            expense_code=_next_expense_code(db, payload.fixed_date),
            expense_date=payload.fixed_date,
            category_id=cat.id,
            room_id=m.room_id,
            room_scope="single_room",
            vendor_name=payload.vendor_name.strip() if payload.vendor_name else None,
            description=desc[:1000],
            amount_paise=cost_paise,
            payment_mode=payload.payment_mode,
            status="active",
            # Respect Expenses role/verification rules: always starts pending until Admin verifies
            verification_status="pending",
            is_locked=False,
            created_by_id=current_user.id,
            created_by_name=current_user.name,
            created_by_role=current_user.role,
            notes=(payload.notes.strip() if payload.notes else None),
            created_at=now,
            updated_at=now,
        )
        db.add(created_expense)
        db.flush()

        db.add(
            ExpenseRoom(
                id=f"exr-{uuid.uuid4().hex[:10]}",
                expense_id=created_expense.id,
                room_id=m.room_id,
            )
        )
        db.add(
            ExpenseEvent(
                id=f"expev-{uuid.uuid4().hex[:10]}",
                expense_id=created_expense.id,
                event_type="created",
                actor_id=current_user.id,
                actor_name=current_user.name,
                actor_role=current_user.role,
                message=(
                    f"Created from Room {m.room.number} maintenance fix ({m.id}) — "
                    f"₹{paise_to_rupees(cost_paise)} (pending Admin verification)."
                ),
                details_json=json.dumps({"maintenanceId": m.id, "roomId": m.room_id}),
                created_at=now,
            )
        )
        m.expense_id = created_expense.id

    m.status = "fixed"
    m.fixed_date = payload.fixed_date
    m.fixed_by_id = current_user.id
    m.fixed_by_name = current_user.name
    m.fixed_at = now
    if payload.notes and payload.notes.strip():
        m.notes = (f"{m.notes}\n{payload.notes.strip()}" if m.notes else payload.notes.strip())[:2000]
    m.updated_at = now

    write_audit_log(
        db,
        actor=current_user,
        action="room_maintenance.fixed",
        entity_type="room_maintenance",
        entity_id=m.id,
        details={
            "roomNumber": m.room.number if m.room else room_id,
            "fixedDate": payload.fixed_date.isoformat(),
            "repairCost": str(paise_to_rupees(cost_paise)),
            "expenseId": created_expense.id if created_expense else None,
            "expenseCode": created_expense.expense_code if created_expense else None,
        },
    )
    db.commit()
    r_num = m.room.number if m.room else room_id
    record_notification(
        db,
        kind="maintenance_fixed",
        icon="check",
        message=f"Room {r_num} maintenance fixed",
        severity="success",
        link_url="/rooms",
        is_admin_only=False,
        actor_user_id=current_user.id,
    )
    return _serialize_maintenance(_load_maintenance_or_404(db, room_id, maintenance_id))
