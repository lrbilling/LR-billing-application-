"""
Per-night, per-room-type availability & anti-overbooking engine.

Rules:
- Half-open stay interval: [check_in_date, check_out_date).
  The check-out date does NOT occupy that night.
- Active inventory holders: status in ('reserved', 'checked_in').
  'checked_out', 'cancelled', and 'no_show' hold 0 rooms.
- Counting rule (no double-counting):
  * For a booking with rows in `booking_rooms` (walk-in, checked-in, or legacy pre-assigned),
    count the assigned rooms by each room's `type`.
  * For an unassigned phone reservation (no rows in `booking_rooms` and `room_id IS NULL`),
    count `num_rooms` under `booking.room_type`.
  * When a reservation checks in, its SAME row transitions `reserved -> checked_in` and its
    assigned rooms enter `booking_rooms`, so it moves cleanly from `reserved` to `occupied`.
"""

from collections import defaultdict
from datetime import date, timedelta
from typing import Iterable, Optional

from sqlalchemy import and_, or_, select, text
from sqlalchemy.orm import Session, joinedload

from app.models import Booking, BookingRoom, Room, RoomMaintenance
from app.services.room_seed import REAL_ROOM_TYPES, room_floor_sort_key
from app.services.time_ist import today_ist

DEFAULT_ROOM_TYPES = list(REAL_ROOM_TYPES)
ACTIVE_HOLD_STATUSES = ("reserved", "checked_in")


class AvailabilityConflictError(Exception):
    """Raised when a booking/edit/check-in would exceed room availability or double-assign a room."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def acquire_sqlite_write_lock(db: Session) -> None:
    """
    Serializes concurrent availability checks and booking/invoice writes on BOTH engines:
    - SQLite: upgrades transaction to IMMEDIATE.
    - PostgreSQL: acquires transaction-scoped advisory lock (released on commit/rollback).
    """
    bind = db.get_bind()
    if bind is None:
        return
    url_str = str(bind.url)
    if url_str.startswith("sqlite"):
        try:
            conn = db.connection()
            if not conn.in_transaction():
                conn.execute(text("BEGIN IMMEDIATE"))
        except Exception:
            # If SQLAlchemy already opened a transaction in test/autobegin mode, proceed safely.
            pass
    elif url_str.startswith("postgresql"):
        # Transaction-scoped lock prevents double-booking & overbooking races across concurrent workers.
        db.execute(text("SELECT pg_advisory_xact_lock(74291048321)"))


def iter_stay_nights(check_in_date: date, check_out_date: date) -> list[date]:
    """Returns every night date d where check_in_date <= d < check_out_date."""
    if check_out_date <= check_in_date:
        return []
    nights: list[date] = []
    cur = check_in_date
    while cur < check_out_date:
        nights.append(cur)
        cur += timedelta(days=1)
    return nights


def booking_assigned_rooms(booking: Booking) -> list[Room]:
    """Returns distinct assigned Room objects for a booking (supports multi-room & legacy single room)."""
    rooms: list[Room] = []
    seen: set[str] = set()
    for br in booking.assigned_rooms or []:
        if br.room is not None and br.room_id not in seen:
            rooms.append(br.room)
            seen.add(br.room_id)
    if not rooms and booking.room is not None and booking.room_id not in seen:
        rooms.append(booking.room)
    rooms.sort(key=lambda r: ("".join(ch for ch in r.number if ch.isdigit()).zfill(6), r.number.lower()))
    return rooms


def booking_room_numbers_label(booking: Booking) -> str:
    rooms = booking_assigned_rooms(booking)
    if not rooms:
        counts = _booking_room_counts_by_type(booking)
        parts = [f"{cnt}× {rt}" for rt, cnt in counts.items()]
        return f"Unassigned ({', '.join(parts)})"
    return ", ".join(r.number for r in rooms)


def booking_room_type_label(booking: Booking) -> str:
    rooms = booking_assigned_rooms(booking)
    if not rooms:
        counts = _booking_room_counts_by_type(booking)
        return ", ".join(counts.keys()) if counts else booking.room_type
    unique_types: list[str] = []
    for r in rooms:
        if r.type not in unique_types:
            unique_types.append(r.type)
    return ", ".join(unique_types)


def booking_net_advance_paise(booking: Booking) -> int:
    """Computes net advance held = SUM(advance) - SUM(refund) in integer paise."""
    total = 0
    for p in booking.payments or []:
        if p.entry_type == "advance":
            total += p.amount_paise
        elif p.entry_type == "refund":
            total -= p.amount_paise
    return max(0, total)


def booking_total_advance_paise(booking: Booking) -> int:
    return sum(p.amount_paise for p in (booking.payments or []) if p.entry_type == "advance")


def booking_total_refund_paise(booking: Booking) -> int:
    return sum(p.amount_paise for p in (booking.payments or []) if p.entry_type == "refund")


def get_room_type_totals(db: Session) -> dict[str, int]:
    totals: dict[str, int] = {t: 0 for t in DEFAULT_ROOM_TYPES}
    rooms = db.execute(select(Room)).scalars().all()
    for r in rooms:
        totals[r.type] = totals.get(r.type, 0) + 1
    return totals


def _booking_room_counts_by_type(booking: Booking) -> dict[str, int]:
    """Counts how many rooms of each type this booking holds — strictly once per booking."""
    assigned = booking_assigned_rooms(booking)
    if assigned:
        counts: dict[str, int] = defaultdict(int)
        for room in assigned:
            counts[room.type] += 1
        return dict(counts)
    if booking.reservation_room_types:
        counts = defaultdict(int)
        for entry in booking.reservation_room_types:
            if entry.count > 0:
                counts[entry.room_type] += entry.count
        if counts:
            return dict(counts)
    return {booking.room_type: max(1, booking.num_rooms)}


def format_reserved_limit_message(room_type: str, held: int, selectable: int) -> str:
    verb = "room is" if held == 1 else "rooms are"
    return f"{held} {room_type} {verb} reserved for these dates. You can select only {selectable}."


def _load_active_bookings_overlapping(
    db: Session,
    start_date: date,
    end_date_exclusive: date,
    exclude_booking_id: Optional[str] = None,
) -> list[Booking]:
    conditions = [
        Booking.status.in_(ACTIVE_HOLD_STATUSES),
        Booking.check_in_date < end_date_exclusive,
        Booking.check_out_date > start_date,
    ]
    if exclude_booking_id:
        conditions.append(Booking.id != exclude_booking_id)

    stmt = (
        select(Booking)
        .options(
            joinedload(Booking.room),
            joinedload(Booking.assigned_rooms).joinedload(BookingRoom.room),
            joinedload(Booking.reservation_room_types),
        )
        .where(and_(*conditions))
    )
    return list(db.execute(stmt).unique().scalars().all())


def is_maintenance_blocking_night(
    m: RoomMaintenance, night: date, today: Optional[date] = None
) -> bool:
    """
    Exact room maintenance blocking rules:
    - 'cancelled' never blocks.
    - 'fixed' blocks [start_date, fixed_date) historically; never blocks fixed_date or later.
    - 'open' with no expected_ready_date blocks all nights >= start_date until fixed.
    - 'open' with expected_ready_date blocks [start_date, expected_ready_date).
      If today >= expected_ready_date (overdue and still not fixed), keep blocked until fixed.
    """
    if m.status == "cancelled":
        return False
    if m.status == "fixed":
        return m.fixed_date is not None and m.start_date <= night < m.fixed_date
    if night < m.start_date:
        return False
    if m.expected_ready_date is None:
        return True
    ref_today = today or today_ist()
    if ref_today >= m.expected_ready_date:
        return True
    return night < m.expected_ready_date


def _load_non_cancelled_maintenances(db: Session) -> list[RoomMaintenance]:
    return list(
        db.execute(
            select(RoomMaintenance)
            .options(joinedload(RoomMaintenance.room))
            .where(RoomMaintenance.status.in_(("open", "fixed")))
        )
        .scalars()
        .all()
    )


def find_maintenance_blocking_stay(
    db: Session,
    room_id: str,
    check_in_date: date,
    check_out_date: date,
    today: Optional[date] = None,
) -> Optional[RoomMaintenance]:
    """Returns the first maintenance record blocking `room_id` on any night in [check_in_date, check_out_date)."""
    ref_today = today or today_ist()
    records = list(
        db.execute(
            select(RoomMaintenance).where(
                RoomMaintenance.room_id == room_id,
                RoomMaintenance.status.in_(("open", "fixed")),
            )
        )
        .scalars()
        .all()
    )
    for night in iter_stay_nights(check_in_date, check_out_date):
        for m in records:
            if is_maintenance_blocking_night(m, night, ref_today):
                return m
    return None


def compute_daily_availability(
    db: Session,
    start_date: date,
    end_date_inclusive: date,
    exclude_booking_id: Optional[str] = None,
    today: Optional[date] = None,
) -> list[dict]:
    """
    Computes exact per-night, per-room-type availability for every date in [start_date, end_date_inclusive].
    - Free = Total - Occupied - Maintenance
    - Bookable (Available) = Free - Reserved
    """
    ref_today = today or today_ist()
    all_rooms = list(db.execute(select(Room)).scalars().all())
    room_type_by_id = {r.id: r.type for r in all_rooms}
    totals: dict[str, int] = {t: 0 for t in DEFAULT_ROOM_TYPES}
    for r in all_rooms:
        totals[r.type] = totals.get(r.type, 0) + 1
    room_types = list(totals.keys())

    end_exclusive = end_date_inclusive + timedelta(days=1)
    active = _load_active_bookings_overlapping(db, start_date, end_exclusive, exclude_booking_id)
    maint_records = _load_non_cancelled_maintenances(db)

    days: list[dict] = []
    cur = start_date
    while cur <= end_date_inclusive:
        occ: dict[str, int] = {t: 0 for t in room_types}
        res: dict[str, int] = {t: 0 for t in room_types}
        maint: dict[str, int] = {t: 0 for t in room_types}
        occ_room_ids: set[str] = set()

        for bk in active:
            if not (bk.check_in_date <= cur < bk.check_out_date):
                continue
            if bk.status == "checked_in":
                for r in booking_assigned_rooms(bk):
                    occ_room_ids.add(r.id)
            counts = _booking_room_counts_by_type(bk)
            target = occ if bk.status == "checked_in" else res
            for rtype, cnt in counts.items():
                if rtype not in target:
                    target[rtype] = 0
                    if rtype not in totals:
                        totals[rtype] = 0
                target[rtype] += cnt

        # Count distinct maintenance-blocked rooms (skip any already counted as occupied so rooms never double-count)
        maint_counted_ids: set[str] = set()
        for m in maint_records:
            if m.room_id in occ_room_ids or m.room_id in maint_counted_ids:
                continue
            if is_maintenance_blocking_night(m, cur, ref_today):
                maint_counted_ids.add(m.room_id)
                rtype = room_type_by_id.get(m.room_id) or (m.room.type if m.room else "2 Bedroom")
                maint[rtype] = maint.get(rtype, 0) + 1

        by_type = []
        for rtype in sorted(totals.keys(), key=lambda t: (DEFAULT_ROOM_TYPES.index(t) if t in DEFAULT_ROOM_TYPES else 99, t)):
            tot = totals[rtype]
            o = occ.get(rtype, 0)
            mt = maint.get(rtype, 0)
            r = res.get(rtype, 0)
            free_raw = tot - o - mt
            free_clamped = max(0, free_raw)
            bookable_raw = free_raw - r
            by_type.append(
                {
                    "roomType": rtype,
                    "total": tot,
                    "occupied": o,
                    "maintenance": mt,
                    "free": free_clamped,
                    "reserved": r,
                    "available": max(0, bookable_raw),
                    "bookable": max(0, bookable_raw),
                    "rawAvailable": bookable_raw,
                }
            )

        total_all = sum(x["total"] for x in by_type)
        occ_all = sum(x["occupied"] for x in by_type)
        maint_all = sum(x["maintenance"] for x in by_type)
        free_all = max(0, total_all - occ_all - maint_all)
        res_all = sum(x["reserved"] for x in by_type)
        bookable_all = max(0, free_all - res_all)
        days.append(
            {
                "date": cur.isoformat(),
                "total": total_all,
                "occupied": occ_all,
                "maintenance": maint_all,
                "free": free_all,
                "reserved": res_all,
                "available": bookable_all,
                "bookable": bookable_all,
                "byType": by_type,
            }
        )
        cur += timedelta(days=1)

    return days


def compute_min_availability_for_range(
    db: Session,
    check_in_date: date,
    check_out_date: date,
    exclude_booking_id: Optional[str] = None,
) -> list[dict]:
    """
    Returns the lowest (bottleneck) availability per room type across nights [check_in_date, check_out_date).
    Check-out date does NOT occupy a night.
    """
    totals = get_room_type_totals(db)
    if check_out_date <= check_in_date:
        return [
            {
                "roomType": rtype,
                "total": tot,
                "minAvailable": 0,
                "maxOccupied": 0,
                "maxReserved": 0,
                "maxMaintenance": 0,
                "checkingOutOnCheckIn": 0,
                "availableAllDay": 0,
                "latestCheckOutTime": None,
                "departingRoomNumbers": [],
            }
            for rtype, tot in totals.items()
        ]

    last_night = check_out_date - timedelta(days=1)
    daily = compute_daily_availability(db, check_in_date, last_night, exclude_booking_id)

    # Detect active stays/reservations checking OUT on check_in_date so staff know
    # those rooms are only free AFTER their scheduled check-out time (e.g. 11:00 AM),
    # not for early-morning (e.g. 1:00 AM) arrivals!
    departing_stmt = (
        select(Booking)
        .options(
            joinedload(Booking.room),
            joinedload(Booking.assigned_rooms).joinedload(BookingRoom.room),
            joinedload(Booking.reservation_room_types),
        )
        .where(
            Booking.status.in_(ACTIVE_HOLD_STATUSES),
            Booking.check_out_date == check_in_date,
        )
    )
    if exclude_booking_id:
        departing_stmt = departing_stmt.where(Booking.id != exclude_booking_id)
    departing_bookings = list(db.execute(departing_stmt).unique().scalars().all())

    departing_count_by_type: dict[str, int] = defaultdict(int)
    departing_latest_time_by_type: dict[str, str] = {}
    departing_rooms_by_type: dict[str, list[str]] = defaultdict(list)

    for bk in departing_bookings:
        co_time = (bk.check_out_time or "11:00").strip()[:5]
        assigned = booking_assigned_rooms(bk)
        if assigned:
            for r in assigned:
                departing_count_by_type[r.type] += 1
                if r.number not in departing_rooms_by_type[r.type]:
                    departing_rooms_by_type[r.type].append(r.number)
                prev_t = departing_latest_time_by_type.get(r.type)
                if not prev_t or co_time > prev_t:
                    departing_latest_time_by_type[r.type] = co_time
        else:
            for rt, cnt in _booking_room_counts_by_type(bk).items():
                departing_count_by_type[rt] += cnt
                prev_t = departing_latest_time_by_type.get(rt)
                if not prev_t or co_time > prev_t:
                    departing_latest_time_by_type[rt] = co_time

    summary_map: dict[str, dict] = {}
    for d in daily:
        for item in d["byType"]:
            rt = item["roomType"]
            if rt not in summary_map:
                summary_map[rt] = {
                    "roomType": rt,
                    "total": item["total"],
                    "minAvailable": item["available"],
                    "maxOccupied": item["occupied"],
                    "maxReserved": item["reserved"],
                    "maxMaintenance": item.get("maintenance", 0),
                }
            else:
                summary_map[rt]["minAvailable"] = min(
                    summary_map[rt]["minAvailable"], item["available"]
                )
                summary_map[rt]["maxOccupied"] = max(
                    summary_map[rt]["maxOccupied"], item["occupied"]
                )
                summary_map[rt]["maxReserved"] = max(
                    summary_map[rt]["maxReserved"], item["reserved"]
                )
                summary_map[rt]["maxMaintenance"] = max(
                    summary_map[rt]["maxMaintenance"], item.get("maintenance", 0)
                )

    for rt, entry in summary_map.items():
        dep_cnt = departing_count_by_type.get(rt, 0)
        # Only rooms genuinely free on check-in day are reduced by departing turnovers
        capped_dep = min(dep_cnt, entry["minAvailable"])
        entry["checkingOutOnCheckIn"] = capped_dep
        entry["availableAllDay"] = max(0, entry["minAvailable"] - capped_dep)
        entry["latestCheckOutTime"] = departing_latest_time_by_type.get(rt) if capped_dep > 0 else None
        entry["departingRoomNumbers"] = sorted(departing_rooms_by_type.get(rt, [])) if capped_dep > 0 else []

    return list(summary_map.values())


def compute_walk_in_selectable_rooms(
    db: Session,
    check_in_date: date,
    check_out_date: date,
    exclude_booking_id: Optional[str] = None,
    today: Optional[date] = None,
    include_checkout_day_reservations: bool = False,
) -> tuple[list[Room], list[dict]]:
    """
    Returns (all_free_rooms, by_type_meta) for walk-ins / reservation check-in.

    Rule (show-all-free + maintenance exclusion + per-type selection limits):
    - Excludes rooms occupied by bookings OR blocked by maintenance on any night in [check_in_date, check_out_date).
    - Never hides room numbers for unassigned reservations.
    - For each room type: selectableCount = max(0, totalFree - heldForReservations),
      where heldForReservations is the highest count held by UNASSIGNED `reserved`
      bookings on any single night of the stay (and, when
      `include_checkout_day_reservations=True` for Extend Stay, ALSO includes
      reservations starting on `check_out_date`, since reserved guests may arrive
      any time on that date, e.g. 1 AM).
    - Passing `exclude_booking_id` releases that reservation's own held counts on check-in.
    """
    if check_out_date <= check_in_date:
        return [], []

    ref_today = today or today_ist()
    all_rooms = sorted(db.execute(select(Room)).scalars().all(), key=room_floor_sort_key)
    maint_records = _load_non_cancelled_maintenances(db)
    maint_by_room: dict[str, list[RoomMaintenance]] = defaultdict(list)
    for m in maint_records:
        maint_by_room[m.room_id].append(m)

    stay_nights = iter_stay_nights(check_in_date, check_out_date)
    res_check_end = (
        check_out_date + timedelta(days=1) if include_checkout_day_reservations else check_out_date
    )
    res_nights = iter_stay_nights(check_in_date, res_check_end)

    free_rooms: list[Room] = []
    free_by_type: dict[str, list[Room]] = defaultdict(list)
    maint_count_by_type: dict[str, int] = defaultdict(int)
    for room in all_rooms:
        if find_overlapping_booking(
            db, room.id, check_in_date, check_out_date, exclude_booking_id=exclude_booking_id
        ) is not None:
            continue
        blocked_by_maint = any(
            is_maintenance_blocking_night(m, night, ref_today)
            for night in stay_nights
            for m in maint_by_room.get(room.id, ())
        )
        if blocked_by_maint:
            maint_count_by_type[room.type] += 1
            continue
        free_rooms.append(room)
        free_by_type[room.type].append(room)

    # Calculate max UNASSIGNED reserved hold per room type across every night of the stay
    # (and check-out day itself when include_checkout_day_reservations=True for Extend Stay).
    active = _load_active_bookings_overlapping(
        db, check_in_date, res_check_end, exclude_booking_id=exclude_booking_id
    )
    unassigned_res = [
        bk for bk in active if bk.status == "reserved" and not booking_assigned_rooms(bk)
    ]

    max_held_by_type: dict[str, int] = defaultdict(int)
    for night in res_nights:
        night_held: dict[str, int] = defaultdict(int)
        for bk in unassigned_res:
            if bk.check_in_date <= night < bk.check_out_date:
                for rtype, cnt in _booking_room_counts_by_type(bk).items():
                    night_held[rtype] += cnt
        for rtype, cnt in night_held.items():
            if cnt > max_held_by_type[rtype]:
                max_held_by_type[rtype] = cnt

    # Preserve canonical room type order
    all_types = sorted(
        {r.type for r in all_rooms},
        key=lambda t: (DEFAULT_ROOM_TYPES.index(t) if t in DEFAULT_ROOM_TYPES else 99, t),
    )

    meta_by_type: list[dict] = []
    for rtype in all_types:
        free_list = free_by_type.get(rtype, [])
        held = max_held_by_type.get(rtype, 0)
        allowed = max(0, len(free_list) - held)
        meta_by_type.append(
            {
                "roomType": rtype,
                "totalFree": len(free_list),
                "maintenanceCount": maint_count_by_type.get(rtype, 0),
                "heldForReservations": held,
                "selectableCount": allowed,
            }
        )

    return free_rooms, meta_by_type


def summarize_walk_in_meta(meta_by_type: list[dict]) -> dict:
    return {
        "totalFree": sum(m["totalFree"] for m in meta_by_type),
        "maintenanceCount": sum(m.get("maintenanceCount", 0) for m in meta_by_type),
        "heldForReservations": sum(m["heldForReservations"] for m in meta_by_type),
        "selectableCount": sum(m["selectableCount"] for m in meta_by_type),
    }


def assert_availability_for_stay(
    db: Session,
    check_in_date: date,
    check_out_date: date,
    requested_by_type: dict[str, int],
    exclude_booking_id: Optional[str] = None,
) -> None:
    """
    Enforces that for EVERY night d in [check_in_date, check_out_date) and EVERY requested room type,
    remaining availability >= requested_count. Raises AvailabilityConflictError otherwise.
    """
    if check_out_date <= check_in_date:
        raise AvailabilityConflictError("Check-out date must be after check-in date.")

    last_night = check_out_date - timedelta(days=1)
    daily = compute_daily_availability(db, check_in_date, last_night, exclude_booking_id)
    totals = get_room_type_totals(db)

    for rtype, req_count in requested_by_type.items():
        if req_count <= 0:
            continue
        if rtype not in totals or totals[rtype] == 0:
            raise AvailabilityConflictError(
                f"No rooms of type '{rtype}' exist in inventory."
            )
        for day_info in daily:
            entry = next((x for x in day_info["byType"] if x["roomType"] == rtype), None)
            avail = entry["rawAvailable"] if entry else 0
            if avail < req_count:
                d_fmt = date.fromisoformat(day_info["date"]).strftime("%d/%m/%Y")
                raise AvailabilityConflictError(
                    f"Overbooking blocked: {rtype} on {d_fmt} has only {max(0, avail)} "
                    f"room(s) available, cannot book {req_count}."
                )


def find_overlapping_booking(
    db: Session,
    room_id: str,
    check_in_date: date,
    check_out_date: date,
    exclude_booking_id: Optional[str] = None,
) -> Optional[Booking]:
    """
    Half-open interval overlap check for a specific room ID across BOTH `booking_rooms`
    and legacy `bookings.room_id`. Check-out and same-day check-in do NOT overlap.
    Only status in ('reserved', 'checked_in') block rooms.
    """
    sub_br = select(BookingRoom.booking_id).where(BookingRoom.room_id == room_id)
    conditions = [
        Booking.status.in_(ACTIVE_HOLD_STATUSES),
        Booking.check_in_date < check_out_date,
        Booking.check_out_date > check_in_date,
        or_(Booking.room_id == room_id, Booking.id.in_(sub_br)),
    ]
    if exclude_booking_id:
        conditions.append(Booking.id != exclude_booking_id)

    stmt = select(Booking).where(and_(*conditions)).limit(1)
    return db.execute(stmt).scalar_one_or_none()


def assert_specific_rooms_free(
    db: Session,
    rooms: Iterable[Room],
    check_in_date: date,
    check_out_date: date,
    exclude_booking_id: Optional[str] = None,
    include_checkout_day_reservations: bool = False,
) -> None:
    """
    Validates BOTH:
    1. None of the specific room IDs are already assigned on overlapping nights.
    2. Room-type pool availability stays >= 0 on every night (accounts for unassigned reservations!).
    """
    room_list = list(rooms)
    if not room_list:
        raise AvailabilityConflictError("Please select at least one room.")

    counts_by_type: dict[str, int] = defaultdict(int)
    for room in room_list:
        overlap = find_overlapping_booking(
            db, room.id, check_in_date, check_out_date, exclude_booking_id=exclude_booking_id
        )
        if overlap:
            raise AvailabilityConflictError(
                f"Room {room.number} is already assigned to {overlap.booking_code} for overlapping dates."
            )
        maint = find_maintenance_blocking_stay(db, room.id, check_in_date, check_out_date)
        if maint:
            until_label = (
                f"until {maint.expected_ready_date.strftime('%d/%m/%Y')}"
                if maint.expected_ready_date and today_ist() < maint.expected_ready_date
                else "until marked fixed"
            )
            raise AvailabilityConflictError(
                f"Room {room.number} is under maintenance {until_label} and cannot be booked."
            )
        counts_by_type[room.type] += 1

    _, meta_by_type = compute_walk_in_selectable_rooms(
        db,
        check_in_date,
        check_out_date,
        exclude_booking_id=exclude_booking_id,
        include_checkout_day_reservations=include_checkout_day_reservations,
    )
    meta_map = {m["roomType"]: m for m in meta_by_type}
    for rtype, req_count in counts_by_type.items():
        meta = meta_map.get(rtype)
        if not meta:
            raise AvailabilityConflictError(f"No rooms of type '{rtype}' exist in inventory.")
        allowed = meta["selectableCount"]
        held = meta["heldForReservations"]
        if req_count > allowed:
            if held > 0:
                raise AvailabilityConflictError(
                    format_reserved_limit_message(rtype, held, allowed)
                )
            raise AvailabilityConflictError(
                f"Overbooking blocked: {rtype} has only {allowed} room(s) available, cannot select {req_count}."
            )

    assert_availability_for_stay(
        db,
        check_in_date,
        check_out_date,
        dict(counts_by_type),
        exclude_booking_id=exclude_booking_id,
    )


def compute_room_status_map(db: Session, today: Optional[date] = None) -> dict[str, str]:
    """
    Computes live room status ('available' | 'occupied' | 'maintenance') for every room ID.
    Unassigned reservations never mark room numbers as reserved/held.
    """
    ref = today or today_ist()
    rooms = db.execute(select(Room)).scalars().all()
    statuses = {r.id: "available" for r in rooms}

    for m in _load_non_cancelled_maintenances(db):
        if m.room_id in statuses and is_maintenance_blocking_night(m, ref, ref):
            statuses[m.room_id] = "maintenance"

    active = _load_active_bookings_overlapping(db, ref, ref + timedelta(days=1))
    # Also include departing-today checked_in guests until they check out
    departing = (
        db.execute(
            select(Booking)
            .options(
                joinedload(Booking.room),
                joinedload(Booking.assigned_rooms).joinedload(BookingRoom.room),
            )
            .where(
                Booking.status == "checked_in",
                Booking.check_in_date <= ref,
                Booking.check_out_date == ref,
            )
        )
        .unique()
        .scalars()
        .all()
    )

    for bk in list(active) + list(departing):
        if bk.status == "checked_in" and bk.check_in_date <= ref <= bk.check_out_date:
            for r in booking_assigned_rooms(bk):
                if r.id in statuses:
                    statuses[r.id] = "occupied"

    return statuses


def compute_room_status(room_bookings: list[Booking], today: Optional[date] = None) -> str:
    """Compatibility helper for single-room status checks ('occupied' | 'available')."""
    ref = today or date.today()
    active = [b for b in room_bookings if b.status in ACTIVE_HOLD_STATUSES]

    if any(
        b.status == "checked_in" and b.check_in_date <= ref <= b.check_out_date for b in active
    ):
        return "occupied"

    return "available"
