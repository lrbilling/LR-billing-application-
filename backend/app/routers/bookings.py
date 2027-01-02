import calendar
import uuid
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.database import get_db
from app.deps import get_current_user, require_admin
from app.models import Bill, BillExtraCharge, Booking, BookingPayment, BookingRoom, Guest, ReservationRoomType, Room, StayExtension, User
from app.routers.bills import build_room_stay_history, serialize_bill
from app.services.excel_export import generate_bookings_xlsx
from app.schemas import (
    BookingMutationOut,
    BookingOut,
    BookingPaymentInput,
    BookingPaymentOut,
    CancelBookingInput,
    CheckOutBookingInput,
    CreateBookingInput,
    CreateReservationInput,
    ExtendStayInput,
    NcDecisionInput,
    ReservationCheckInInput,
    RoomTypeCountInput,
    StayExtensionOut,
    UpdateBookingDatesInput,
    UpdateReservationInput,
    phone_digits_only,
    phone_lookup_candidates,
)
from app.services.audit import write_audit_log
from app.services.availability import (
    AvailabilityConflictError,
    acquire_sqlite_write_lock,
    assert_availability_for_stay,
    assert_specific_rooms_free,
    _booking_room_counts_by_type,
    booking_assigned_rooms,
    booking_net_advance_paise,
    booking_room_numbers_label,
    booking_room_type_label,
    booking_total_advance_paise,
    booking_total_refund_paise,
    compute_daily_availability,
    compute_min_availability_for_range,
    compute_walk_in_selectable_rooms,
    find_maintenance_blocking_stay,
    find_overlapping_booking,
    format_reserved_limit_message,
    summarize_walk_in_meta,
)
from app.services.billing import (
    compute_inclusive_bill_paise,
    create_bill_for_booking,
    ensure_default_settings,
    sync_bill_for_booking_dates,
)
from app.services.billing_tracks import is_non_bill_type, sync_booking_track_record
from app.services.money import paise_to_rupees, rupees_to_paise
from app.services.notifications import record_notification
from app.services.time_ist import now_ist, today_ist

router = APIRouter(tags=["bookings"])


def _to_payment_out(p: BookingPayment) -> BookingPaymentOut:
    return BookingPaymentOut(
        id=p.id,
        booking_id=p.booking_id,
        entry_type=p.entry_type,  # type: ignore[arg-type]
        amount=paise_to_rupees(p.amount_paise),
        payment_date=p.payment_date,
        payment_mode=p.payment_mode,  # type: ignore[arg-type]
        notes=p.notes,
        recorded_by_id=p.recorded_by_id,
        created_at=p.created_at,
    )


def _to_booking_out(booking: Booking) -> BookingOut:
    num_days = max(1, (booking.check_out_date - booking.check_in_date).days)
    assigned = booking_assigned_rooms(booking)
    room_ids = [r.id for r in assigned]
    room_numbers = [r.number for r in assigned]
    room_number_display = booking_room_numbers_label(booking)
    room_type_display = booking_room_type_label(booking)

    adv_paise = booking_total_advance_paise(booking)
    ref_paise = booking_total_refund_paise(booking)
    net_adv_paise = booking_net_advance_paise(booking)
    agreed_total_dec = (
        paise_to_rupees(booking.agreed_total_paise)
        if booking.agreed_total_paise is not None
        else None
    )
    agreed_balance_dec = (
        paise_to_rupees(max(0, booking.agreed_total_paise - net_adv_paise))
        if booking.agreed_total_paise is not None
        else None
    )

    room_counts_map = _booking_room_counts_by_type(booking)
    room_counts_list = [
        RoomTypeCountInput(room_type=rt, count=cnt) for rt, cnt in room_counts_map.items()
    ]

    return BookingOut(
        id=booking.id,
        booking_code=booking.booking_code,
        bill_number=booking.bill.invoice_number if booking.bill else None,
        booking_date=booking.booking_date,
        booking_mode=booking.booking_mode,  # type: ignore[arg-type]
        room_id=booking.room_id or (room_ids[0] if room_ids else None),
        room_ids=room_ids,
        room_number=room_number_display,
        room_numbers=room_numbers,
        room_type=room_type_display,
        num_rooms=len(assigned) if assigned else sum(room_counts_map.values()),
        room_counts=room_counts_list,
        agreed_total=agreed_total_dec,
        advance_total=paise_to_rupees(adv_paise),
        refund_total=paise_to_rupees(ref_paise),
        net_advance=paise_to_rupees(net_adv_paise),
        agreed_balance=agreed_balance_dec,
        payments=[_to_payment_out(p) for p in (booking.payments or [])],
        guest_id=booking.guest_id,
        guest_name=booking.guest.name,
        guest_phone=booking.guest.phone,
        guest_address=booking.guest.address,
        guest_gstin=booking.guest_gstin or booking.guest.gstin,
        gender=booking.gender,  # type: ignore[arg-type]
        num_persons=booking.num_persons,
        id_checked=booking.id_checked,
        check_in_date=booking.check_in_date,
        check_in_time=booking.check_in_time,
        check_out_date=booking.check_out_date,
        check_out_time=booking.check_out_time,
        actual_check_out_date=booking.actual_check_out_date,
        actual_check_out_time=booking.actual_check_out_time,
        num_days=num_days,
        booked_through=booking.booked_through,
        booked_through_other=booking.booked_through_other,
        booking_type=booking.booking_type,  # type: ignore[arg-type]
        non_chargeable_reason=booking.non_chargeable_reason,
        nc_approval_status=booking.nc_approval_status,  # type: ignore[arg-type]
        nc_approved_by_id=booking.nc_approved_by_id,
        nc_approved_at=booking.nc_approved_at,
        cancellation_reason=booking.cancellation_reason,
        cancelled_by_id=booking.cancelled_by_id,
        cancelled_at=booking.cancelled_at,
        price_per_night=paise_to_rupees(booking.price_per_night_paise),
        status=booking.status,  # type: ignore[arg-type]
        notes=booking.notes,
        created_at=booking.created_at,
        updated_at=booking.updated_at,
    )


def _normalize_booked_through(source: str, other: Optional[str]) -> tuple[str, Optional[str]]:
    cleaned = source.strip() or "Walk-in"
    if cleaned.lower() == "other":
        other_clean = (other or "").strip()
        if not other_clean:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Please specify where the booking came from when choosing 'Other'.",
            )
        return "Other", other_clean[:120]
    return cleaned[:64], None


def _next_booking_code(db: Session) -> str:
    count = db.execute(select(func.count(Booking.id))).scalar_one()
    seq = 1001 + count
    while (
        db.execute(
            select(Booking.id).where(Booking.booking_code == f"BK-{seq}")
        ).scalar_one_or_none()
        is not None
    ):
        seq += 1
    return f"BK-{seq}"


def _booking_load_options():
    return (
        joinedload(Booking.room),
        joinedload(Booking.guest),
        joinedload(Booking.assigned_rooms).joinedload(BookingRoom.room),
        joinedload(Booking.reservation_room_types),
        joinedload(Booking.payments),
        joinedload(Booking.bill).joinedload(Bill.extra_charges),
    )


def _normalize_reservation_counts(
    room_counts: Optional[list[RoomTypeCountInput]],
    room_type: Optional[str],
    num_rooms: Optional[int],
) -> dict[str, int]:
    merged: dict[str, int] = defaultdict(int)
    if room_counts:
        for entry in room_counts:
            if entry.count > 0:
                merged[entry.room_type] += entry.count
    elif room_type:
        merged[room_type] += max(1, num_rooms or 1)
    if not merged:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please select at least 1 room for the reservation.",
        )
    return dict(merged)


def _sync_reservation_room_types(
    db: Session, booking: Booking, counts_by_type: dict[str, int]
) -> None:
    booking.reservation_room_types.clear()
    db.flush()
    for rtype, cnt in counts_by_type.items():
        booking.reservation_room_types.append(
            ReservationRoomType(
                id=f"rrt-{uuid.uuid4().hex[:10]}",
                booking_id=booking.id,
                room_type=rtype,
                count=cnt,
            )
        )
    primary_type = next(iter(counts_by_type.keys()))
    booking.room_type = primary_type
    booking.num_rooms = sum(counts_by_type.values())
    db.flush()


def _get_booking_or_404(db: Session, booking_id: str) -> Booking:
    booking = (
        db.execute(
            select(Booking)
            .execution_options(populate_existing=True)
            .options(*_booking_load_options())
            .where(Booking.id == booking_id)
        )
        .unique()
        .scalar_one_or_none()
    )
    if not booking:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found.")
    return booking


def _normalize_gstin(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    cleaned = "".join(raw.split()).upper()
    return cleaned[:32] if cleaned else None


def _upsert_guest(
    db: Session,
    *,
    name: str,
    phone: str,
    address: Optional[str] = None,
    gstin: Optional[str] = None,
    gender: Optional[str] = None,
    preserve_existing_address: bool = False,
) -> Guest:
    digits = phone_digits_only(phone)
    candidates = phone_lookup_candidates(phone)
    norm_gstin = _normalize_gstin(gstin)
    norm_gender = (
        gender
        if gender in ("male", "female", "other")
        else None
    )
    guest = (
        db.execute(select(Guest).where(Guest.phone_digits.in_(candidates))).scalars().first()
        if candidates
        else None
    )
    if guest:
        guest.name = name
        # Reuse existing guest without rewriting old phone format to avoid duplicate/destructive changes
        if not preserve_existing_address or address is not None:
            guest.address = address.strip() if address else None
        if norm_gstin is not None:
            guest.gstin = norm_gstin
        if norm_gender is not None:
            guest.gender = norm_gender
    else:
        guest = Guest(
            id=f"guest-{uuid.uuid4().hex[:10]}",
            name=name,
            phone=phone,
            phone_digits=digits,
            address=address.strip() if address else None,
            gstin=norm_gstin,
            gender=norm_gender or "not_specified",
            created_at=date.today(),
        )
        db.add(guest)
        db.flush()
    return guest


def _resolve_rooms_or_404(db: Session, room_ids: list[str]) -> list[Room]:
    deduped = list(dict.fromkeys(rid.strip() for rid in room_ids if rid and rid.strip()))
    if not deduped:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please select at least one room.",
        )
    rooms = db.execute(select(Room).where(Room.id.in_(deduped))).scalars().all()
    if len(rooms) != len(deduped):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="One or more selected rooms were not found.",
        )
    return sorted(
        rooms,
        key=lambda r: ("".join(ch for ch in r.number if ch.isdigit()).zfill(6), r.number.lower()),
    )


def _sync_booking_rooms(
    db: Session,
    booking: Booking,
    rooms: list[Room],
    price_by_type_paise: Optional[dict[str, int]] = None,
) -> None:
    booking.assigned_rooms.clear()
    db.flush()
    total_paise = 0
    for room in rooms:
        unit_paise = (
            price_by_type_paise[room.type]
            if (price_by_type_paise and room.type in price_by_type_paise and price_by_type_paise[room.type] > 0)
            else room.price_per_night_paise
        )
        total_paise += unit_paise
        booking.assigned_rooms.append(
            BookingRoom(
                id=f"br-{uuid.uuid4().hex[:10]}",
                booking_id=booking.id,
                room_id=room.id,
                price_per_night_paise=unit_paise,
            )
        )
    booking.room_id = rooms[0].id
    booking.room_type = rooms[0].type
    booking.num_rooms = len(rooms)
    booking.price_per_night_paise = total_paise
    db.flush()


def _parse_type_price_map_paise(raw: Optional[dict[str, Decimal]]) -> dict[str, int]:
    if not raw:
        return {}
    result: dict[str, int] = {}
    for rtype, dec_val in raw.items():
        if dec_val is not None and dec_val > Decimal("0"):
            result[rtype.strip()] = rupees_to_paise(dec_val)
    return result


# ---------------------------------------------------------------------------
# Availability Calendar & Range Endpoints
# ---------------------------------------------------------------------------

@router.get("/api/availability/calendar")
def get_calendar_availability(
    month: Optional[str] = Query(default=None, description="YYYY-MM"),
    start_date: Optional[date] = Query(default=None, alias="startDate"),
    end_date: Optional[date] = Query(default=None, alias="endDate"),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if start_date and end_date:
        if end_date < start_date:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="End date cannot be before start date.",
            )
        if (end_date - start_date).days > 62:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Date window cannot exceed 62 days.",
            )
        days = compute_daily_availability(db, start_date, end_date)
        return {
            "month": f"{start_date.year:04d}-{start_date.month:02d}",
            "startDate": start_date.isoformat(),
            "endDate": end_date.isoformat(),
            "days": days,
        }

    today = date.today()
    if month:
        try:
            year_i, month_i = [int(x) for x in month.split("-")]
            if not (1 <= month_i <= 12):
                raise ValueError()
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Month must be in YYYY-MM format.",
            ) from exc
    else:
        year_i, month_i = today.year, today.month

    last_day = calendar.monthrange(year_i, month_i)[1]
    start = date(year_i, month_i, 1)
    end = date(year_i, month_i, last_day)
    days = compute_daily_availability(db, start, end)
    return {
        "month": f"{year_i:04d}-{month_i:02d}",
        "startDate": start.isoformat(),
        "endDate": end.isoformat(),
        "days": days,
    }


@router.get("/api/availability/range")
def get_range_availability(
    check_in_date: date = Query(..., alias="checkInDate"),
    check_out_date: date = Query(..., alias="checkOutDate"),
    exclude_booking_id: Optional[str] = Query(default=None, alias="excludeBookingId"),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if check_out_date <= check_in_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Check-out date must be after check-in date.",
        )
    by_type = compute_min_availability_for_range(
        db, check_in_date, check_out_date, exclude_booking_id=exclude_booking_id
    )
    return {
        "checkInDate": check_in_date.isoformat(),
        "checkOutDate": check_out_date.isoformat(),
        "nights": max(1, (check_out_date - check_in_date).days),
        "byType": by_type,
    }


# ---------------------------------------------------------------------------
# Bookings List & Detail
# ---------------------------------------------------------------------------

@router.get("/api/bookings", response_model=list[BookingOut])
def list_bookings(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BookingOut]:
    bookings = (
        db.execute(
            select(Booking)
            .options(*_booking_load_options())
            .order_by(Booking.check_in_date.desc(), Booking.created_at.desc())
        )
        .unique()
        .scalars()
        .all()
    )
    return [_to_booking_out(b) for b in bookings]


_GENDER_LABELS = {
    "male": "Male",
    "female": "Female",
    "other": "Other",
    "not_specified": "Not specified",
}
_STATUS_LABELS = {
    "inquiry": "Inquiry",
    "reserved": "Reserved",
    "checked_in": "Checked-in",
    "checked_out": "Checked-out",
    "cancelled": "Cancelled",
    "no_show": "No-show",
}


@router.get("/api/bookings/export")
def export_bookings_excel(
    from_date: Optional[date] = Query(default=None, alias="fromDate"),
    to_date: Optional[date] = Query(default=None, alias="toDate"),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    q: Optional[str] = Query(default=None),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    if from_date and to_date and to_date < from_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="To Date cannot be before From Date.",
        )

    bookings = (
        db.execute(
            select(Booking)
            .options(*_booking_load_options(), selectinload(Booking.stay_extensions))
            .order_by(Booking.check_in_date.desc(), Booking.created_at.desc())
        )
        .unique()
        .scalars()
        .all()
    )

    clean_status = (status_filter or "").strip().lower()
    if clean_status == "all":
        clean_status = ""
    query_str = (q or "").strip().lower()
    query_digits = phone_digits_only(query_str)

    export_rows: list[dict[str, object]] = []
    for bk in bookings:
        is_res = bk.booking_mode == "reservation"
        net_adv_paise = booking_net_advance_paise(bk)
        is_inquiry = is_res and bk.status == "reserved" and net_adv_paise <= 0
        display_status_key = "inquiry" if is_inquiry else bk.status

        if clean_status:
            if clean_status in ("inquiry", "enquiry") and not is_inquiry:
                continue
            if clean_status == "reserved" and (bk.status != "reserved" or is_inquiry):
                continue
            if clean_status not in ("inquiry", "enquiry", "reserved") and bk.status != clean_status:
                continue

        if from_date or to_date:
            if clean_status == "checked_in":
                if from_date and bk.check_in_date < from_date:
                    continue
                if to_date and bk.check_in_date > to_date:
                    continue
            else:
                if from_date and bk.check_out_date < from_date:
                    continue
                if to_date and bk.check_in_date > to_date:
                    continue

        bill = bk.bill
        invoice_no = bill.invoice_number if bill else ""
        room_label = booking_room_numbers_label(bk)
        room_type_label = booking_room_type_label(bk)

        if query_str:
            phone_digits = phone_digits_only(bk.guest.phone)
            matched = (
                query_str in bk.guest.name.lower()
                or query_str in bk.guest.phone.lower()
                or (len(query_digits) >= 3 and query_digits in phone_digits)
                or query_str in bk.booking_code.lower()
                or query_str in room_label.lower()
                or query_str in room_type_label.lower()
                or query_str in invoice_no.lower()
            )
            if not matched:
                continue

        history = build_room_stay_history(bk)
        if history:
            rooms_display = ", ".join(
                f"{seg.room_number} ({seg.check_in_date.strftime('%d/%m/%Y')} - {seg.check_out_date.strftime('%d/%m/%Y')})"
                for seg in history
            )
        else:
            rooms_display = room_label

        is_nb = is_non_bill_type(bk.booking_type)
        adv_paise = booking_total_advance_paise(bk)
        ref_paise = booking_total_refund_paise(bk)

        if bill and bk.status == "checked_out":
            total_dec = paise_to_rupees(bill.total_paise)
            bal_dec = paise_to_rupees(bill.balance_paise)
            pay_status = bill.payment_status.capitalize()
        elif is_res:
            total_dec = paise_to_rupees(bk.agreed_total_paise) if bk.agreed_total_paise is not None else Decimal("0.00")
            bal_dec = (
                paise_to_rupees(max(0, bk.agreed_total_paise - net_adv_paise))
                if bk.agreed_total_paise is not None
                else Decimal("0.00")
            )
            pay_status = "Paid" if bal_dec == 0 and total_dec > 0 else ("Pending" if total_dec > 0 else "—")
        else:
            total_dec = (
                paise_to_rupees(bill.total_paise)
                if bill
                else (paise_to_rupees(bk.agreed_total_paise) if bk.agreed_total_paise is not None else Decimal("0.00"))
            )
            bal_dec = (
                paise_to_rupees(bill.balance_paise)
                if bill
                else paise_to_rupees(max(0, (bk.agreed_total_paise or 0) - net_adv_paise))
            )
            pay_status = bill.payment_status.capitalize() if bill else "—"

        source_display = (
            f"Other: {bk.booked_through_other}"
            if bk.booked_through == "Other" and bk.booked_through_other
            else bk.booked_through
        )
        assigned = booking_assigned_rooms(bk)
        export_rows.append(
            {
                "booking_code": bk.booking_code,
                "invoice_number": invoice_no,
                "booking_date": bk.booking_date,
                "mode_label": "Reservation" if is_res else "Walk-in",
                "type_label": "Non-Bill (GST 0%)" if is_nb else "Billing",
                "guest_name": bk.guest.name,
                "guest_phone": bk.guest.phone,
                "gender_label": _GENDER_LABELS.get(bk.gender, "Not specified"),
                "guest_address": bk.guest.address or "",
                "guest_gstin": bk.guest_gstin or bk.guest.gstin or "",
                "num_persons": bk.num_persons,
                "source_label": source_display,
                "rooms_label": rooms_display,
                "room_type": room_type_label,
                "num_rooms": max(1, len(assigned) or bk.num_rooms),
                "check_in_date": bk.check_in_date,
                "check_in_time": bk.check_in_time or "",
                "check_out_date": bk.check_out_date,
                "check_out_time": bk.check_out_time or "",
                "nights": bill.nights if bill else max(1, (bk.check_out_date - bk.check_in_date).days),
                "status_key": display_status_key,
                "status_label": _STATUS_LABELS.get(display_status_key, bk.status),
                "total_amount": total_dec,
                "advance_total": paise_to_rupees(adv_paise),
                "refund_total": paise_to_rupees(ref_paise),
                "net_advance": paise_to_rupees(net_adv_paise),
                "balance": bal_dec,
                "payment_status": pay_status,
                "cancellation_reason": bk.cancellation_reason or "",
                "notes": bk.notes or "",
            }
        )

    xlsx_bytes = generate_bookings_xlsx(
        export_rows,
        from_date=from_date,
        to_date=to_date,
        status_filter=_STATUS_LABELS.get(clean_status, clean_status) if clean_status else "All",
        search_query=q.strip() if q and q.strip() else None,
    )
    if from_date and to_date:
        filename = f"bookings-{from_date.strftime('%d-%m-%Y')}_to_{to_date.strftime('%d-%m-%Y')}.xlsx"
    elif from_date:
        filename = f"bookings-from-{from_date.strftime('%d-%m-%Y')}.xlsx"
    elif to_date:
        filename = f"bookings-up-to-{to_date.strftime('%d-%m-%Y')}.xlsx"
    else:
        filename = f"bookings-all-{today_ist().strftime('%d-%m-%Y')}.xlsx"

    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/api/bookings/{booking_id}", response_model=BookingOut)
def get_booking(
    booking_id: str,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingOut:
    return _to_booking_out(_get_booking_or_404(db, booking_id))


# ---------------------------------------------------------------------------
# Phone Reservations (unassigned room numbers, optional advance & refund)
# ---------------------------------------------------------------------------

@router.post("/api/reservations", response_model=BookingOut, status_code=status.HTTP_201_CREATED)
def create_reservation(
    payload: CreateReservationInput,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingOut:
    if payload.check_out_date <= payload.check_in_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Check-out date must be after the check-in date.",
        )

    today = today_ist()
    if payload.check_in_date < today:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Past dates are not allowed for new reservations. Earliest check-in is {today.strftime('%d/%m/%Y')} (IST).",
        )

    counts_by_type = _normalize_reservation_counts(
        payload.room_counts, payload.room_type, payload.num_rooms
    )
    total_rooms = sum(counts_by_type.values())
    primary_type = next(iter(counts_by_type.keys()))

    acquire_sqlite_write_lock(db)
    try:
        assert_availability_for_stay(
            db,
            payload.check_in_date,
            payload.check_out_date,
            counts_by_type,
        )
    except AvailabilityConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc

    guest = _upsert_guest(
        db,
        name=payload.guest_name,
        phone=payload.guest_phone,
        preserve_existing_address=True,
    )
    agreed_paise = rupees_to_paise(payload.agreed_total)
    nights = max(1, (payload.check_out_date - payload.check_in_date).days)
    per_night_approx = agreed_paise // (nights * max(1, total_rooms))
    now = datetime.now(timezone.utc)

    res_booked_through, res_booked_through_other = _normalize_booked_through(
        payload.booked_through or "Phone call",
        payload.booked_through_other,
    )
    booking = Booking(
        id=f"bk-{uuid.uuid4().hex[:10]}",
        booking_code=_next_booking_code(db),
        booking_date=date.today(),
        booking_mode="reservation",
        room_id=None,
        room_type=primary_type,
        num_rooms=total_rooms,
        agreed_total_paise=agreed_paise,
        guest_id=guest.id,
        gender="not_specified",
        num_persons=total_rooms,
        id_checked=False,
        check_in_date=payload.check_in_date,
        check_in_time="12:00",
        check_out_date=payload.check_out_date,
        check_out_time="11:00",
        booked_through=res_booked_through,
        booked_through_other=res_booked_through_other,
        booking_type="billing",
        price_per_night_paise=per_night_approx,
        status="reserved",
        notes=payload.notes.strip() if payload.notes else None,
        created_at=now,
        updated_at=now,
    )
    db.add(booking)
    db.flush()
    _sync_reservation_room_types(db, booking, counts_by_type)

    adv_paise = 0
    if payload.advance_amount is not None and payload.advance_amount > Decimal("0"):
        adv_paise = rupees_to_paise(payload.advance_amount)
        if adv_paise > agreed_paise:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Advance amount cannot exceed the agreed total.",
            )
        db.add(
            BookingPayment(
                id=f"pay-{uuid.uuid4().hex[:10]}",
                booking_id=booking.id,
                entry_type="advance",
                amount_paise=adv_paise,
                payment_date=payload.advance_date or date.today(),
                payment_mode=payload.advance_mode or "cash",
                notes="Initial reservation advance",
                recorded_by_id=current_user.id,
                created_at=now,
            )
        )

    write_audit_log(
        db,
        actor=current_user,
        action="reservation.created",
        entity_type="booking",
        entity_id=booking.id,
        details={
            "bookingCode": booking.booking_code,
            "roomType": booking_room_type_label(booking),
            "numRooms": total_rooms,
            "roomCounts": counts_by_type,
            "agreedTotal": str(paise_to_rupees(agreed_paise)),
            "advance": str(paise_to_rupees(adv_paise)),
            "checkIn": payload.check_in_date.isoformat(),
            "checkOut": payload.check_out_date.isoformat(),
        },
    )
    db.commit()
    record_notification(
        db,
        kind="booking_created",
        icon="calendar",
        message=f"Reservation booked ({total_rooms} room{'s' if total_rooms != 1 else ''})",
        severity="info",
        link_url="/bookings",
        is_admin_only=False,
        actor_user_id=current_user.id,
    )
    return _to_booking_out(_get_booking_or_404(db, booking.id))


@router.put("/api/reservations/{booking_id}", response_model=BookingOut)
def update_reservation(
    booking_id: str,
    payload: UpdateReservationInput,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingOut:
    booking = _get_booking_or_404(db, booking_id)
    if booking.booking_mode != "reservation" or booking.status != "reserved":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only active unassigned reservations can be edited here.",
        )
    if payload.check_out_date <= payload.check_in_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Check-out date must be after the check-in date.",
        )

    counts_by_type = _normalize_reservation_counts(
        payload.room_counts, payload.room_type, payload.num_rooms
    )
    total_rooms = sum(counts_by_type.values())

    acquire_sqlite_write_lock(db)
    try:
        assert_availability_for_stay(
            db,
            payload.check_in_date,
            payload.check_out_date,
            counts_by_type,
            exclude_booking_id=booking.id,
        )
    except AvailabilityConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc

    if payload.guest_name:
        booking.guest.name = payload.guest_name.strip()
    if payload.guest_phone:
        digits = phone_digits_only(payload.guest_phone)
        candidates = phone_lookup_candidates(payload.guest_phone)
        other_guest = (
            db.execute(
                select(Guest).where(
                    Guest.phone_digits.in_(candidates),
                    Guest.id != booking.guest_id,
                )
            )
            .scalars()
            .first()
            if candidates
            else None
        )
        if other_guest:
            booking.guest_id = other_guest.id
        elif booking.guest.phone_digits not in candidates:
            booking.guest.phone = payload.guest_phone
            booking.guest.phone_digits = digits

    agreed_paise = rupees_to_paise(payload.agreed_total)
    booking.check_in_date = payload.check_in_date
    booking.check_out_date = payload.check_out_date
    _sync_reservation_room_types(db, booking, counts_by_type)
    booking.agreed_total_paise = agreed_paise
    nights = max(1, (payload.check_out_date - payload.check_in_date).days)
    booking.price_per_night_paise = agreed_paise // (nights * max(1, total_rooms))
    if payload.booked_through is not None and payload.booked_through.strip():
        bt, bt_other = _normalize_booked_through(
            payload.booked_through,
            payload.booked_through_other,
        )
        booking.booked_through = bt
        booking.booked_through_other = bt_other
    booking.notes = payload.notes.strip() if payload.notes else None
    booking.updated_at = datetime.now(timezone.utc)

    write_audit_log(
        db,
        actor=current_user,
        action="reservation.updated",
        entity_type="booking",
        entity_id=booking.id,
        details={
            "bookingCode": booking.booking_code,
            "roomType": booking_room_type_label(booking),
            "numRooms": total_rooms,
            "roomCounts": counts_by_type,
            "agreedTotal": str(paise_to_rupees(agreed_paise)),
        },
    )
    db.commit()
    return _to_booking_out(_get_booking_or_404(db, booking.id))


@router.get("/api/bookings/{booking_id}/payments", response_model=list[BookingPaymentOut])
def list_booking_payments(
    booking_id: str,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BookingPaymentOut]:
    booking = _get_booking_or_404(db, booking_id)
    return [_to_payment_out(p) for p in booking.payments]


@router.post(
    "/api/bookings/{booking_id}/payments",
    response_model=BookingOut,
    status_code=status.HTTP_201_CREATED,
)
def record_booking_payment(
    booking_id: str,
    payload: BookingPaymentInput,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingOut:
    booking = _get_booking_or_404(db, booking_id)
    if is_non_bill_type(booking.booking_type):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Non-Billing stays are free and cannot accept payments or advances.",
        )
    amt_paise = rupees_to_paise(payload.amount)

    if payload.entry_type == "refund":
        net_adv = booking_net_advance_paise(booking)
        if amt_paise > net_adv:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Refund amount exceeds net advance held (₹{paise_to_rupees(net_adv)}).",
            )
    elif booking.agreed_total_paise is not None:
        net_after = booking_net_advance_paise(booking) + amt_paise
        if booking.booking_mode == "reservation" and net_after > booking.agreed_total_paise:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Total advance cannot exceed the agreed reservation total.",
            )

    now = datetime.now(timezone.utc)
    db.add(
        BookingPayment(
            id=f"pay-{uuid.uuid4().hex[:10]}",
            booking_id=booking.id,
            entry_type=payload.entry_type,
            amount_paise=amt_paise,
            payment_date=payload.payment_date or date.today(),
            payment_mode=payload.payment_mode,
            notes=payload.notes.strip() if payload.notes else None,
            recorded_by_id=current_user.id,
            created_at=now,
        )
    )
    booking.updated_at = now
    write_audit_log(
        db,
        actor=current_user,
        action=f"booking.{payload.entry_type}_recorded",
        entity_type="booking",
        entity_id=booking.id,
        details={
            "bookingCode": booking.booking_code,
            "entryType": payload.entry_type,
            "amount": str(paise_to_rupees(amt_paise)),
            "paymentMode": payload.payment_mode,
        },
    )
    db.commit()
    record_notification(
        db,
        kind="payment_recorded",
        icon="wallet",
        message=(
            f"Refund recorded for {booking.booking_code}"
            if payload.entry_type == "refund"
            else f"Payment recorded for {booking.booking_code}"
        ),
        severity="success",
        link_url="/bookings",
        is_admin_only=False,
        actor_user_id=current_user.id,
    )
    return _to_booking_out(_get_booking_or_404(db, booking.id))


@router.post("/api/bookings/{booking_id}/no-show", response_model=BookingOut)
def mark_no_show(
    booking_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingOut:
    booking = _get_booking_or_404(db, booking_id)
    if booking.status != "reserved":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only reserved bookings can be marked as No-show.",
        )
    booking.status = "no_show"
    booking.updated_at = datetime.now(timezone.utc)
    write_audit_log(
        db,
        actor=current_user,
        action="booking.no_show",
        entity_type="booking",
        entity_id=booking.id,
        details={"bookingCode": booking.booking_code, "roomType": booking.room_type},
    )
    db.commit()
    return _to_booking_out(_get_booking_or_404(db, booking.id))


# ---------------------------------------------------------------------------
# Walk-in Creation (assigns one or multiple specific room numbers immediately)
# ---------------------------------------------------------------------------

@router.post("/api/bookings", response_model=BookingMutationOut, status_code=status.HTTP_201_CREATED)
def create_booking(
    payload: CreateBookingInput,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingMutationOut:
    today = today_ist()
    if payload.check_in_date != today:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Walk-in check-in must be today ({today.strftime('%d/%m/%Y')} IST). Use Reservation for future dates.",
        )
    if payload.check_out_date <= payload.check_in_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Check-out date must be after the check-in date.",
        )

    # Walk-in bookings are always direct desk arrivals.
    booked_through, booked_through_other = "Walk-in", None

    requested_ids = list(payload.room_ids or [])
    if not requested_ids and payload.room_id:
        requested_ids = [payload.room_id]
    rooms = _resolve_rooms_or_404(db, requested_ids)

    acquire_sqlite_write_lock(db)
    try:
        assert_specific_rooms_free(db, rooms, payload.check_in_date, payload.check_out_date)
    except AvailabilityConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc

    norm_gstin = _normalize_gstin(payload.guest_gstin)
    guest = _upsert_guest(
        db,
        name=payload.guest_name,
        phone=payload.guest_phone,
        address=payload.guest_address,
        gstin=norm_gstin,
        gender=payload.gender,
    )

    now = datetime.now(timezone.utc)
    is_nb = is_non_bill_type(payload.booking_type)
    stored_type = "non_bill" if is_nb else "billing"
    nb_reason: Optional[str] = (payload.non_chargeable_reason or "").strip() or None if is_nb else None
    nc_status: Optional[str] = "approved" if is_nb else None
    nc_approved_by: Optional[str] = current_user.id if is_nb else None
    nc_approved_at: Optional[datetime] = now if is_nb else None

    by_type_paise = _parse_type_price_map_paise(payload.price_per_night_by_type)
    if is_nb:
        # Non-Billing is strictly for free stays
        total_nightly_paise = 0
        by_type_paise = {}
    elif by_type_paise:
        total_nightly_paise = sum(
            by_type_paise.get(r.type, r.price_per_night_paise) for r in rooms
        )
    elif payload.price_per_night_override is not None:
        total_nightly_paise = rupees_to_paise(payload.price_per_night_override)
    else:
        total_nightly_paise = sum(r.price_per_night_paise for r in rooms)

    adv_paise = (
        rupees_to_paise(payload.advance_amount)
        if (payload.advance_amount is not None and payload.advance_amount > 0)
        else 0
    )
    if is_nb and adv_paise > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Non-Billing stays are free and cannot accept advance payments.",
        )
    expected_nights = max(1, (payload.check_out_date - payload.check_in_date).days)
    expected_total_paise = expected_nights * total_nightly_paise
    if adv_paise > expected_total_paise:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Advance amount cannot exceed the total bill amount.",
        )

    booking = Booking(
        id=f"bk-{uuid.uuid4().hex[:10]}",
        booking_code=_next_booking_code(db),
        booking_date=payload.booking_date or date.today(),
        booking_mode="walk_in",
        room_id=rooms[0].id,
        room_type=rooms[0].type,
        num_rooms=len(rooms),
        guest_id=guest.id,
        guest_gstin=norm_gstin,
        gender=payload.gender,
        num_persons=payload.num_persons,
        id_checked=payload.id_checked,
        check_in_date=payload.check_in_date,
        check_in_time=payload.check_in_time,
        check_out_date=payload.check_out_date,
        check_out_time=payload.check_out_time,
        booked_through=booked_through,
        booked_through_other=booked_through_other,
        booking_type=stored_type,
        non_chargeable_reason=nb_reason,
        nc_approval_status=nc_status,
        nc_approved_by_id=nc_approved_by,
        nc_approved_at=nc_approved_at,
        price_per_night_paise=total_nightly_paise,
        status="checked_in",
        notes=payload.notes.strip() if payload.notes else None,
        created_at=now,
        updated_at=now,
    )
    db.add(booking)
    db.flush()
    _sync_booking_rooms(db, booking, rooms, price_by_type_paise=by_type_paise or None)
    if is_nb:
        booking.price_per_night_paise = 0
    elif not by_type_paise and payload.price_per_night_override is not None:
        booking.price_per_night_paise = rupees_to_paise(payload.price_per_night_override)

    bill = create_bill_for_booking(db, booking)
    if adv_paise > 0:
        db.add(
            BookingPayment(
                id=f"pay-{uuid.uuid4().hex[:10]}",
                booking_id=booking.id,
                entry_type="advance",
                amount_paise=adv_paise,
                payment_date=payload.advance_date or today,
                payment_mode=payload.advance_mode or "cash",
                notes="Initial advance at walk-in check-in",
                recorded_by_id=current_user.id,
                created_at=now,
            )
        )
        bill.amount_received_paise = adv_paise
        bill.balance_paise = max(0, bill.total_paise - adv_paise)
        bill.payment_status = "paid" if bill.balance_paise == 0 and bill.total_paise > 0 else "unpaid"
        bill.paid_at = (payload.advance_date or today) if bill.payment_status == "paid" else None
        db.flush()
        sync_booking_track_record(db, booking)

    booking.agreed_total_paise = bill.total_paise
    write_audit_log(
        db,
        actor=current_user,
        action="booking.created",
        entity_type="booking",
        entity_id=booking.id,
        details={
            "bookingCode": booking.booking_code,
            "invoiceNumber": bill.invoice_number,
            "roomNumbers": [r.number for r in rooms],
            "numRooms": len(rooms),
            "bookingDate": booking.booking_date.isoformat(),
            "bookingType": booking.booking_type,
            "ncApprovalStatus": booking.nc_approval_status,
            "nonChargeableReason": nb_reason,
            "numPersons": booking.num_persons,
            "bookedThrough": booked_through_other or booked_through,
            "checkIn": f"{payload.check_in_date.isoformat()} {payload.check_in_time}",
            "checkOut": f"{payload.check_out_date.isoformat()} {payload.check_out_time}",
            "idChecked": payload.id_checked,
            "advanceAmount": str(paise_to_rupees(adv_paise)) if adv_paise > 0 else "0",
            "advanceMode": (payload.advance_mode or "cash") if adv_paise > 0 else None,
        },
    )
    db.commit()

    room_label = ", ".join(r.number for r in rooms)
    record_notification(
        db,
        kind="booking_created",
        icon="check_in",
        message=(
            f"Non-Billing stay checked in (Room {room_label})"
            if is_nb
            else f"Room {room_label} booked & checked in"
        ),
        severity="success",
        link_url="/bookings",
        is_admin_only=is_nb,
        actor_user_id=current_user.id,
    )

    created = _get_booking_or_404(db, booking.id)
    bill_out = serialize_bill(db, created.bill) if created.bill else None
    return BookingMutationOut(booking=_to_booking_out(created), bill=bill_out)


# ---------------------------------------------------------------------------
# Edit Dates / Rooms / Fields
# ---------------------------------------------------------------------------

@router.put("/api/bookings/{booking_id}/dates", response_model=BookingMutationOut)
def update_booking_dates(
    booking_id: str,
    payload: UpdateBookingDatesInput,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingMutationOut:
    booking = _get_booking_or_404(db, booking_id)
    if booking.status in ("cancelled", "no_show"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cancelled or no-show bookings cannot be edited.",
        )
    if payload.check_out_date <= payload.check_in_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Check-out date must be after the check-in date.",
        )

    acquire_sqlite_write_lock(db)

    # Unassigned reservation path
    if booking.booking_mode == "reservation" and not payload.room_ids and not payload.room_id:
        new_type = payload.room_type or booking.room_type
        new_count = payload.num_rooms or booking.num_rooms
        try:
            assert_availability_for_stay(
                db,
                payload.check_in_date,
                payload.check_out_date,
                {new_type: new_count},
                exclude_booking_id=booking.id,
            )
        except AvailabilityConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc

        booking.check_in_date = payload.check_in_date
        booking.check_out_date = payload.check_out_date
        booking.room_type = new_type
        booking.num_rooms = new_count
        if payload.agreed_total is not None:
            booking.agreed_total_paise = rupees_to_paise(payload.agreed_total)
        booking.updated_at = datetime.now(timezone.utc)
        write_audit_log(
            db,
            actor=current_user,
            action="reservation.dates_updated",
            entity_type="booking",
            entity_id=booking.id,
            details={
                "bookingCode": booking.booking_code,
                "newCheckIn": payload.check_in_date.isoformat(),
                "newCheckOut": payload.check_out_date.isoformat(),
                "roomType": new_type,
                "numRooms": new_count,
            },
        )
        db.commit()
        updated = _get_booking_or_404(db, booking.id)
        return BookingMutationOut(booking=_to_booking_out(updated), bill=None)

    # Assigned room(s) path (walk-in or legacy single-room booking)
    existing_rooms = booking_assigned_rooms(booking)
    if payload.room_ids:
        target_rooms = _resolve_rooms_or_404(db, payload.room_ids)
    elif payload.room_id:
        target_rooms = _resolve_rooms_or_404(db, [payload.room_id])
    else:
        target_rooms = existing_rooms

    try:
        assert_specific_rooms_free(
            db,
            target_rooms,
            payload.check_in_date,
            payload.check_out_date,
            exclude_booking_id=booking.id,
        )
    except AvailabilityConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc

    old_in = booking.check_in_date.isoformat()
    old_out = booking.check_out_date.isoformat()
    old_room_ids = {r.id for r in existing_rooms}
    new_room_ids = {r.id for r in target_rooms}
    rooms_changed = old_room_ids != new_room_ids

    if payload.booking_date is not None:
        booking.booking_date = payload.booking_date
    if payload.guest_phone is not None:
        new_phone = payload.guest_phone.strip()
        new_digits = phone_digits_only(new_phone)
        existing_by_phone = (
            db.execute(
                select(Guest).where(
                    Guest.phone_digits == new_digits,
                    Guest.id != booking.guest_id,
                )
            )
            .scalars()
            .first()
        )
        if existing_by_phone is not None:
            booking.guest_id = existing_by_phone.id
            booking.guest = existing_by_phone
        elif booking.guest is not None:
            booking.guest.phone = new_phone
            booking.guest.phone_digits = new_digits
    if payload.guest_name is not None and booking.guest is not None:
        clean_name = payload.guest_name.strip()
        if clean_name:
            booking.guest.name = clean_name
    if payload.guest_address is not None and booking.guest is not None:
        booking.guest.address = payload.guest_address.strip() or None
    if payload.guest_gstin is not None:
        norm_gstin = _normalize_gstin(payload.guest_gstin)
        booking.guest_gstin = norm_gstin
        if booking.guest is not None:
            booking.guest.gstin = norm_gstin
    if payload.id_checked is not None:
        booking.id_checked = payload.id_checked
    if payload.notes is not None:
        booking.notes = payload.notes.strip() or None
    if payload.gender is not None:
        booking.gender = payload.gender
        if booking.guest and payload.gender in ("male", "female", "other"):
            booking.guest.gender = payload.gender
    if payload.num_persons is not None:
        booking.num_persons = payload.num_persons
    if payload.check_in_time is not None:
        booking.check_in_time = payload.check_in_time
    if payload.check_out_time is not None:
        booking.check_out_time = payload.check_out_time
    if payload.booked_through is not None:
        bt, bt_other = _normalize_booked_through(
            payload.booked_through,
            payload.booked_through_other,
        )
        booking.booked_through = bt
        booking.booked_through_other = bt_other

    old_type = booking.booking_type
    if payload.booking_type is not None:
        if is_non_bill_type(payload.booking_type):
            booking.booking_type = "non_bill"
            if payload.non_chargeable_reason is not None:
                booking.non_chargeable_reason = payload.non_chargeable_reason.strip() or None
            booking.nc_approval_status = "approved"
        else:
            booking.booking_type = "billing"
            booking.non_chargeable_reason = None
            booking.nc_approval_status = None
            booking.nc_approved_by_id = None
            booking.nc_approved_at = None
    elif payload.non_chargeable_reason is not None and is_non_bill_type(booking.booking_type):
        booking.non_chargeable_reason = payload.non_chargeable_reason.strip() or None

    booking.check_in_date = payload.check_in_date
    booking.check_out_date = payload.check_out_date
    if rooms_changed:
        _sync_booking_rooms(db, booking, target_rooms)
    booking.updated_at = datetime.now(timezone.utc)

    updated_bill = sync_bill_for_booking_dates(db, booking)
    booking.agreed_total_paise = updated_bill.total_paise
    write_audit_log(
        db,
        actor=current_user,
        action="booking.dates_updated",
        entity_type="booking",
        entity_id=booking.id,
        details={
            "bookingCode": booking.booking_code,
            "bookingType": booking.booking_type,
            "oldCheckIn": old_in,
            "oldCheckOut": old_out,
            "newCheckIn": payload.check_in_date.isoformat(),
            "newCheckOut": payload.check_out_date.isoformat(),
            "roomNumbers": [r.number for r in target_rooms],
            "updatedTotal": str(paise_to_rupees(updated_bill.total_paise)),
        },
    )
    db.commit()

    updated = _get_booking_or_404(db, booking.id)
    bill_out = serialize_bill(db, updated.bill) if updated.bill else None
    return BookingMutationOut(booking=_to_booking_out(updated), bill=bill_out)


# ---------------------------------------------------------------------------
# Check-in (simple for assigned bookings; full walk-in conversion for reservations)
# ---------------------------------------------------------------------------

@router.post("/api/bookings/{booking_id}/check-in", response_model=BookingOut)
def check_in_booking(
    booking_id: str,
    payload: Optional[ReservationCheckInInput] = Body(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingOut:
    booking = _get_booking_or_404(db, booking_id)
    if booking.status != "reserved":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only reserved bookings can be checked in.",
        )

    now = datetime.now(timezone.utc)
    if payload is not None:
        if payload.check_out_date <= payload.check_in_date:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Check-out date must be after the check-in date.",
            )
        rooms = _resolve_rooms_or_404(db, payload.room_ids)
        acquire_sqlite_write_lock(db)
        try:
            assert_specific_rooms_free(
                db,
                rooms,
                payload.check_in_date,
                payload.check_out_date,
                exclude_booking_id=booking.id,
            )
        except AvailabilityConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc

        norm_gstin = _normalize_gstin(payload.guest_gstin)
        guest = _upsert_guest(
            db,
            name=payload.guest_name,
            phone=payload.guest_phone,
            address=payload.guest_address,
            gstin=norm_gstin,
            gender=payload.gender,
        )
        raw_src = (payload.booked_through or "").strip() or (booking.booked_through or "Phone call")
        if raw_src == "Phone":
            raw_src = "Phone call"
        booked_through, booked_through_other = _normalize_booked_through(
            raw_src,
            payload.booked_through_other,
        )
        booking.guest_id = guest.id
        booking.guest_gstin = norm_gstin
        booking.booking_date = payload.booking_date or booking.booking_date
        booking.gender = payload.gender
        booking.num_persons = payload.num_persons
        booking.id_checked = payload.id_checked
        booking.check_in_date = payload.check_in_date
        booking.check_in_time = payload.check_in_time
        booking.check_out_date = payload.check_out_date
        booking.check_out_time = payload.check_out_time
        booking.booked_through = booked_through
        booking.booked_through_other = booked_through_other
        booking.notes = payload.notes.strip() if payload.notes else booking.notes

        if is_non_bill_type(payload.booking_type):
            booking.booking_type = "non_bill"
            booking.non_chargeable_reason = (payload.non_chargeable_reason or "").strip() or None
            booking.nc_approval_status = "approved"
            booking.nc_approved_by_id = current_user.id
            booking.nc_approved_at = now
        else:
            booking.booking_type = "billing"

        by_type_paise = _parse_type_price_map_paise(payload.price_per_night_by_type)
        _sync_booking_rooms(db, booking, rooms, price_by_type_paise=by_type_paise or None)
        if not by_type_paise and payload.price_per_night_override is not None:
            booking.price_per_night_paise = rupees_to_paise(payload.price_per_night_override)
        booking.booking_mode = "walk_in"
        booking.status = "checked_in"
        booking.updated_at = now

        net_adv_paise = booking_net_advance_paise(booking)
        if not booking.bill:
            bill = create_bill_for_booking(db, booking, initial_received_paise=net_adv_paise)
        else:
            bill = sync_bill_for_booking_dates(db, booking)
            if net_adv_paise > bill.amount_received_paise:
                bill.amount_received_paise = min(net_adv_paise, bill.total_paise)
                bill.balance_paise = max(0, bill.total_paise - bill.amount_received_paise)
                bill.payment_status = "paid" if bill.balance_paise == 0 and bill.total_paise > 0 else "unpaid"
                sync_booking_track_record(db, booking)

        booking.agreed_total_paise = bill.total_paise
        write_audit_log(
            db,
            actor=current_user,
            action="booking.checked_in",
            entity_type="booking",
            entity_id=booking.id,
            details={
                "bookingCode": booking.booking_code,
                "roomNumbers": [r.number for r in rooms],
                "invoiceNumber": bill.invoice_number,
                "advanceApplied": str(paise_to_rupees(net_adv_paise)),
            },
        )
        db.commit()
        nb_flag = is_non_bill_type(booking.booking_type)
        r_label = ", ".join(r.number for r in rooms)
        record_notification(
            db,
            kind="checked_in",
            icon="check_in",
            message=(
                f"Non-Billing stay checked in (Room {r_label})"
                if nb_flag
                else f"Room {r_label} checked in"
            ),
            severity="success",
            link_url="/front-desk",
            is_admin_only=nb_flag,
            actor_user_id=current_user.id,
        )
        return _to_booking_out(_get_booking_or_404(db, booking.id))

    # Simple check-in requires room(s) already assigned
    assigned = booking_assigned_rooms(booking)
    if not assigned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please assign room number(s) using the Check-in form for this reservation.",
        )
    booking.status = "checked_in"
    booking.updated_at = now
    write_audit_log(
        db,
        actor=current_user,
        action="booking.checked_in",
        entity_type="booking",
        entity_id=booking.id,
        details={"bookingCode": booking.booking_code, "roomNumbers": [r.number for r in assigned]},
    )
    db.commit()
    nb_flag = is_non_bill_type(booking.booking_type)
    r_label = ", ".join(r.number for r in assigned)
    record_notification(
        db,
        kind="checked_in",
        icon="check_in",
        message=(
            f"Non-Billing stay checked in (Room {r_label})"
            if nb_flag
            else f"Room {r_label} checked in"
        ),
        severity="success",
        link_url="/front-desk",
        is_admin_only=nb_flag,
        actor_user_id=current_user.id,
    )
    return _to_booking_out(_get_booking_or_404(db, booking.id))


def compute_billable_nights_at_checkout(
    check_in_date: date,
    scheduled_check_out_date: date,
    actual_check_out_date: date,
    actual_check_out_time: str,
    cutoff_time: str = "11:00",
) -> int:
    """
    Calculate billable nights/days at check-out:
    - On or after scheduled check-out date: keep scheduled nights (late hours use extraAmount).
    - Early check-out (actual_check_out_date < scheduled_check_out_date):
      - Base elapsed nights = (actual_check_out_date - check_in_date).days.
      - Checking out after 11:00 AM (past check-in day) adds +1 day.
      - Clamped to [1, scheduled_nights].
    """
    scheduled_nights = max(1, (scheduled_check_out_date - check_in_date).days)
    if actual_check_out_date >= scheduled_check_out_date:
        return scheduled_nights

    base_nights = (actual_check_out_date - check_in_date).days
    norm_cutoff = (cutoff_time or "11:00").strip() or "11:00"
    norm_actual = (actual_check_out_time or "11:00").strip() or "11:00"
    if actual_check_out_date > check_in_date and norm_actual > norm_cutoff:
        billable = base_nights + 1
    else:
        billable = base_nights
    return max(1, min(scheduled_nights, billable))


@router.post("/api/bookings/{booking_id}/check-out", response_model=BookingOut)
def check_out_booking(
    booking_id: str,
    payload: Optional[CheckOutBookingInput] = Body(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingOut:
    booking = _get_booking_or_404(db, booking_id)
    if booking.status != "checked_in":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only checked-in guests can be checked out.",
        )

    ist_now = now_ist()
    actual_date = payload.actual_check_out_date if (payload and payload.actual_check_out_date) else ist_now.date()
    actual_time = (
        payload.actual_check_out_time
        if (payload and payload.actual_check_out_time)
        else ist_now.strftime("%H:%M")
    )
    if actual_date < booking.check_in_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Actual check-out date cannot be before the check-in date.",
        )
    extra_paise = (
        rupees_to_paise(payload.extra_amount)
        if (payload and payload.extra_amount is not None)
        else 0
    )
    is_nb_checkout = is_non_bill_type(booking.booking_type)
    if is_nb_checkout and extra_paise > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Non-Billing stays are free and cannot include late check-out charges.",
        )

    bill = booking.bill
    if bill is None:
        bill = create_bill_for_booking(db, booking)
        booking.bill = bill

    scheduled_check_out_date = booking.check_out_date
    scheduled_nights = max(1, (scheduled_check_out_date - booking.check_in_date).days)
    is_early_checkout = actual_date < scheduled_check_out_date
    billable_nights = (
        compute_billable_nights_at_checkout(
            check_in_date=booking.check_in_date,
            scheduled_check_out_date=scheduled_check_out_date,
            actual_check_out_date=actual_date,
            actual_check_out_time=actual_time,
            cutoff_time="11:00",
        )
        if is_early_checkout
        else bill.nights
    )

    if extra_paise > 0:
        bill.extra_charges.append(
            BillExtraCharge(
                id=f"chg-{uuid.uuid4().hex[:10]}",
                bill_id=bill.id,
                description="Late check-out charge",
                amount_paise=extra_paise,
                sac="996311",
            )
        )
        db.flush()

    if extra_paise > 0 or billable_nights != bill.nights:
        effective_tax_bps = 0 if is_nb_checkout else bill.tax_rate_bps
        amounts = compute_inclusive_bill_paise(
            nights=billable_nights,
            room_price_per_night_paise=bill.room_price_per_night_paise,
            extra_charges_paise=[c.amount_paise for c in bill.extra_charges],
            discount_paise=bill.discount_paise,
            tax_rate_bps=effective_tax_bps,
        )
        for key, val in amounts.items():
            setattr(bill, key, val)
        bill.nights = billable_nights

    # Full payment is required at check-out — no remaining balance on checked-out bills.
    bill.amount_received_paise = bill.total_paise
    bill.balance_paise = 0
    bill.payment_status = "paid"
    bill.paid_at = bill.paid_at or actual_date
    bill.updated_at = datetime.now(timezone.utc)
    booking.agreed_total_paise = bill.total_paise

    # Preserve PostgreSQL CHECK (check_out_date > check_in_date) on same-day check-outs;
    # actual check-out date/time is always stored in actual_check_out_date/time and shown on the bill.
    if is_early_checkout and actual_date > booking.check_in_date:
        booking.check_out_date = actual_date
        booking.check_out_time = actual_time
    booking.actual_check_out_date = actual_date
    booking.actual_check_out_time = actual_time
    booking.status = "checked_out"
    booking.updated_at = datetime.now(timezone.utc)
    db.flush()
    sync_booking_track_record(db, booking)
    write_audit_log(
        db,
        actor=current_user,
        action="booking.checked_out",
        entity_type="booking",
        entity_id=booking.id,
        details={
            "bookingCode": booking.booking_code,
            "roomNumbers": [r.number for r in booking_assigned_rooms(booking)],
            "scheduledCheckOutDate": scheduled_check_out_date.isoformat(),
            "actualCheckOutDate": actual_date.isoformat(),
            "actualCheckOutTime": actual_time,
            "earlyCheckOut": is_early_checkout,
            "scheduledNights": scheduled_nights,
            "billableNights": billable_nights,
            "lateCheckOutCharge": str(paise_to_rupees(extra_paise)),
        },
    )
    db.commit()
    room_label = booking_room_numbers_label(booking)
    record_notification(
        db,
        kind="checked_out",
        icon="check_out",
        message=(
            f"Non-Billing stay checked out (Room {room_label})"
            if is_nb_checkout
            else f"Room {room_label} checked out"
        ),
        severity="info",
        link_url="/bookings",
        is_admin_only=is_nb_checkout,
        actor_user_id=current_user.id,
    )
    return _to_booking_out(_get_booking_or_404(db, booking.id))


@router.get("/api/bookings/{booking_id}/extensions", response_model=list[StayExtensionOut])
def list_stay_extensions(
    booking_id: str,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[StayExtensionOut]:
    _get_booking_or_404(db, booking_id)
    rows = (
        db.execute(
            select(StayExtension)
            .where(StayExtension.booking_id == booking_id)
            .order_by(StayExtension.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [
        StayExtensionOut(
            id=row.id,
            booking_id=row.booking_id,
            previous_check_out_date=row.previous_check_out_date,
            previous_check_out_time=row.previous_check_out_time,
            new_check_out_date=row.new_check_out_date,
            new_check_out_time=row.new_check_out_time,
            extra_nights=row.extra_nights,
            previous_room_numbers=row.previous_room_numbers,
            new_room_numbers=row.new_room_numbers,
            room_changed=bool(row.room_changed),
            previous_total=paise_to_rupees(row.previous_total_paise),
            new_total=paise_to_rupees(row.new_total_paise),
            reason=row.reason,
            extended_by_id=row.extended_by_id,
            extended_by_name=row.extended_by_name,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.get("/api/bookings/{booking_id}/extend-availability")
def get_extend_availability(
    booking_id: str,
    new_check_out_date: date = Query(..., alias="newCheckOutDate"),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    booking = _get_booking_or_404(db, booking_id)
    if booking.status != "checked_in":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only checked-in guests can extend their stay.",
        )

    old_date = booking.check_out_date
    extra_nights = (new_check_out_date - old_date).days
    assigned_rooms = booking_assigned_rooms(booking)
    assigned_payload = [
        {
            "id": r.id,
            "number": r.number,
            "type": r.type,
            "floor": r.floor,
            "pricePerNight": str(paise_to_rupees(r.price_per_night_paise)),
        }
        for r in assigned_rooms
    ]

    if extra_nights < 0:
        return {
            "bookingId": booking.id,
            "currentCheckOutDate": old_date.isoformat(),
            "newCheckOutDate": new_check_out_date.isoformat(),
            "extraNights": extra_nights,
            "sameRoomsAvailable": False,
            "sameRoomsConflictMessage": "New check-out date cannot be before the current scheduled check-out date.",
            "assignedRooms": assigned_payload,
            "freeRooms": [],
            "byType": [],
        }

    if extra_nights == 0:
        return {
            "bookingId": booking.id,
            "currentCheckOutDate": old_date.isoformat(),
            "newCheckOutDate": new_check_out_date.isoformat(),
            "extraNights": 0,
            "sameRoomsAvailable": True,
            "sameRoomsConflictMessage": None,
            "assignedRooms": assigned_payload,
            "freeRooms": assigned_payload,
            "byType": [],
        }

    # For Extend Stay, include reservations starting ON new_check_out_date because
    # reserved guests can arrive at any time on that date (e.g. 1:00 AM).
    free_rooms, meta_by_type = compute_walk_in_selectable_rooms(
        db,
        old_date,
        new_check_out_date,
        exclude_booking_id=booking.id,
        include_checkout_day_reservations=True,
    )
    meta_map = {m["roomType"]: m for m in meta_by_type}

    # Check EACH currently assigned room individually so staff see clearly which rooms
    # can stay extended and which specific rooms are blocked (e.g. 2x 2BR free, 1x 3BR blocked).
    assigned_detailed: list[dict] = []
    kept_count_by_type: dict[str, int] = defaultdict(int)
    for r in assigned_rooms:
        r_avail = True
        r_msg: Optional[str] = None
        overlap = find_overlapping_booking(
            db, r.id, old_date, new_check_out_date, exclude_booking_id=booking.id
        )
        if overlap is not None:
            r_avail = False
            r_msg = f"Room {r.number} is already assigned to {overlap.booking_code} for overlapping dates."
        else:
            maint = find_maintenance_blocking_stay(db, r.id, old_date, new_check_out_date)
            if maint is not None:
                until_label = (
                    f"until {maint.expected_ready_date.strftime('%d/%m/%Y')}"
                    if maint.expected_ready_date and today_ist() < maint.expected_ready_date
                    else "until marked fixed"
                )
                r_avail = False
                r_msg = f"Room {r.number} is under maintenance {until_label}."
            else:
                meta = meta_map.get(r.type)
                allowed = meta["selectableCount"] if meta else 0
                held = meta["heldForReservations"] if meta else 0
                if kept_count_by_type[r.type] + 1 > allowed:
                    r_avail = False
                    r_msg = (
                        format_reserved_limit_message(r.type, held, allowed)
                        if held > 0
                        else f"No {r.type} rooms left for these dates."
                    )
                else:
                    kept_count_by_type[r.type] += 1

        assigned_detailed.append(
            {
                "id": r.id,
                "number": r.number,
                "type": r.type,
                "floor": r.floor,
                "pricePerNight": str(paise_to_rupees(r.price_per_night_paise)),
                "available": r_avail,
                "conflictMessage": r_msg,
            }
        )

    same_rooms_ok = all(a["available"] for a in assigned_detailed) if assigned_detailed else True
    conflict_msgs = [a["conflictMessage"] for a in assigned_detailed if not a["available"] and a["conflictMessage"]]
    conflict_msg: Optional[str] = " ".join(dict.fromkeys(conflict_msgs)) if conflict_msgs else None

    if not assigned_rooms:
        try:
            assert_availability_for_stay(
                db,
                old_date,
                new_check_out_date,
                _booking_room_counts_by_type(booking),
                exclude_booking_id=booking.id,
            )
        except AvailabilityConflictError as exc:
            same_rooms_ok = False
            conflict_msg = exc.message

    # Also detect incoming reservations checking IN on new_check_out_date (turnover day).
    # Half-open stay rules mean they don't block the night before, but staff need to know!
    turnover_res = (
        db.execute(
            select(Booking)
            .options(joinedload(Booking.reservation_room_types))
            .where(
                Booking.status == "reserved",
                Booking.check_in_date == new_check_out_date,
                Booking.id != booking.id,
            )
        )
        .unique()
        .scalars()
        .all()
    )
    turnover_counts: dict[str, int] = defaultdict(int)
    for tb in turnover_res:
        for rtype, cnt in _booking_room_counts_by_type(tb).items():
            turnover_counts[rtype] += cnt

    return {
        "bookingId": booking.id,
        "currentCheckOutDate": old_date.isoformat(),
        "newCheckOutDate": new_check_out_date.isoformat(),
        "extraNights": extra_nights,
        "sameRoomsAvailable": same_rooms_ok,
        "sameRoomsConflictMessage": conflict_msg,
        "assignedRooms": assigned_detailed,
        "freeRooms": [
            {
                "id": r.id,
                "number": r.number,
                "type": r.type,
                "floor": r.floor,
                "pricePerNight": str(paise_to_rupees(r.price_per_night_paise)),
            }
            for r in free_rooms
        ],
        "byType": meta_by_type,
        "totals": summarize_walk_in_meta(meta_by_type),
        "checkOutDayReservations": dict(turnover_counts),
    }


@router.post("/api/bookings/{booking_id}/extend", response_model=BookingMutationOut)
def extend_stay_booking(
    booking_id: str,
    payload: ExtendStayInput,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingMutationOut:
    acquire_sqlite_write_lock(db)
    booking = _get_booking_or_404(db, booking_id)
    if booking.status != "checked_in":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only checked-in guests can extend their stay.",
        )

    old_date = booking.check_out_date
    old_time = booking.check_out_time or "11:00"
    new_date = payload.new_check_out_date
    new_time = payload.new_check_out_time

    if new_date < old_date or (new_date == old_date and new_time <= old_time):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New check-out date and time must be later than the current scheduled check-out.",
        )

    extra_nights = max(0, (new_date - old_date).days)
    assigned_rooms = booking_assigned_rooms(booking)
    old_room_label = ", ".join(r.number for r in assigned_rooms) if assigned_rooms else booking_room_numbers_label(booking)

    target_rooms = assigned_rooms
    room_changed = False
    if payload.new_room_ids is not None and len(payload.new_room_ids) > 0:
        target_rooms = _resolve_rooms_or_404(db, payload.new_room_ids)
        expected_count = max(1, len(assigned_rooms))
        if len(target_rooms) != expected_count:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Please select exactly {expected_count} room{'s' if expected_count != 1 else ''} for this extension.",
            )
        room_changed = {r.id for r in target_rooms} != {r.id for r in assigned_rooms}

    if extra_nights > 0 or room_changed:
        check_start = old_date if extra_nights > 0 else booking.check_in_date
        try:
            if target_rooms:
                assert_specific_rooms_free(
                    db,
                    target_rooms,
                    check_start,
                    new_date,
                    exclude_booking_id=booking.id,
                    include_checkout_day_reservations=True,
                )
            else:
                assert_availability_for_stay(
                    db,
                    old_date,
                    new_date,
                    _booking_room_counts_by_type(booking),
                    exclude_booking_id=booking.id,
                )
        except AvailabilityConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc

    bill = booking.bill
    if bill is None:
        bill = create_bill_for_booking(db, booking)
        booking.bill = bill

    prev_total_paise = int(bill.total_paise or 0)
    old_rate_paise = int(bill.room_price_per_night_paise or 0)
    new_room_label = ", ".join(r.number for r in target_rooms) if target_rooms else old_room_label
    is_nb = is_non_bill_type(booking.booking_type)
    custom_rate_paise = (
        rupees_to_paise(payload.custom_rate_per_night)
        if (payload.custom_rate_per_night is not None and not is_nb)
        else None
    )

    if room_changed and target_rooms:
        _sync_booking_rooms(db, booking, target_rooms)

    if not is_nb and extra_nights > 0:
        if custom_rate_paise is not None:
            target_nightly_paise = custom_rate_paise
        elif room_changed and target_rooms:
            target_nightly_paise = sum(r.price_per_night_paise for r in target_rooms)
        else:
            target_nightly_paise = old_rate_paise

        rate_diff = target_nightly_paise - old_rate_paise
        if rate_diff > 0:
            if custom_rate_paise is not None:
                desc = (
                    f"Custom extension rate ({old_room_label} → {new_room_label}, {extra_nights}n)"
                    if room_changed
                    else f"Custom extension rate ({extra_nights}n)"
                )
            else:
                desc = f"Room change upgrade ({old_room_label} → {new_room_label}, {extra_nights}n)"
            bill.extra_charges.append(
                BillExtraCharge(
                    id=f"chg-{uuid.uuid4().hex[:10]}",
                    bill_id=bill.id,
                    description=desc,
                    amount_paise=rate_diff * extra_nights,
                    sac="996311",
                )
            )
            db.flush()
        elif rate_diff < 0:
            bill.discount_paise = int(bill.discount_paise or 0) + abs(rate_diff) * extra_nights

    booking.check_out_date = new_date
    booking.check_out_time = new_time
    booking.updated_at = datetime.now(timezone.utc)

    # Recalculate bill preserving amount_received_paise so added nights remain payable at check-out.
    new_nights = max(1, (new_date - booking.check_in_date).days)
    hotel_settings = ensure_default_settings(db)
    effective_tax_bps = (
        0
        if is_nb
        else (bill.tax_rate_bps if bill.tax_rate_bps > 0 else hotel_settings.default_tax_rate_bps)
    )
    amounts = compute_inclusive_bill_paise(
        nights=new_nights,
        room_price_per_night_paise=old_rate_paise,
        extra_charges_paise=[c.amount_paise for c in bill.extra_charges],
        discount_paise=bill.discount_paise,
        tax_rate_bps=effective_tax_bps,
    )
    for key, val in amounts.items():
        setattr(bill, key, val)

    bill.amount_received_paise = min(bill.amount_received_paise, bill.total_paise)
    bill.balance_paise = max(0, bill.total_paise - bill.amount_received_paise)
    if bill.balance_paise == 0 and bill.total_paise > 0:
        bill.payment_status = "paid"
    else:
        bill.payment_status = "unpaid"
        bill.paid_at = None
    bill.updated_at = datetime.now(timezone.utc)
    booking.agreed_total_paise = bill.total_paise

    clean_reason = (payload.reason or "").strip() or None
    ext_row = StayExtension(
        id=f"ext-{uuid.uuid4().hex[:10]}",
        booking_id=booking.id,
        previous_check_out_date=old_date,
        previous_check_out_time=old_time,
        new_check_out_date=new_date,
        new_check_out_time=new_time,
        extra_nights=extra_nights,
        previous_room_numbers=old_room_label,
        new_room_numbers=new_room_label,
        room_changed=room_changed,
        previous_total_paise=prev_total_paise,
        new_total_paise=bill.total_paise,
        reason=clean_reason,
        extended_by_id=current_user.id,
        extended_by_name=current_user.name,
        created_at=datetime.now(timezone.utc),
    )
    db.add(ext_row)
    db.flush()
    sync_booking_track_record(db, booking)

    write_audit_log(
        db,
        actor=current_user,
        action="booking.extended",
        entity_type="booking",
        entity_id=booking.id,
        details={
            "bookingCode": booking.booking_code,
            "previousRoomNumbers": old_room_label,
            "newRoomNumbers": new_room_label,
            "roomChanged": room_changed,
            "previousCheckOutDate": old_date.isoformat(),
            "previousCheckOutTime": old_time,
            "newCheckOutDate": new_date.isoformat(),
            "newCheckOutTime": new_time,
            "extraNights": extra_nights,
            "customRatePerNight": (
                str(paise_to_rupees(custom_rate_paise)) if custom_rate_paise is not None else None
            ),
            "previousTotal": str(paise_to_rupees(prev_total_paise)),
            "newTotal": str(paise_to_rupees(bill.total_paise)),
            "reason": clean_reason,
        },
    )
    db.commit()

    move_note = f" (moved to Room {new_room_label})" if room_changed else ""
    record_notification(
        db,
        kind="stay_extended",
        icon="check_in",
        message=(
            f"Non-Billing stay extended (Room {old_room_label}{move_note}) to {new_date.strftime('%d/%m/%Y')}"
            if is_nb
            else f"Room {old_room_label}{move_note} stay extended to {new_date.strftime('%d/%m/%Y')}"
        ),
        severity="info",
        link_url="/front-desk",
        is_admin_only=is_nb,
        actor_user_id=current_user.id,
    )
    updated = _get_booking_or_404(db, booking.id)
    bill_out = serialize_bill(db, updated.bill) if updated.bill else None
    return BookingMutationOut(booking=_to_booking_out(updated), bill=bill_out)


@router.post("/api/bookings/{booking_id}/non-chargeable-decision", response_model=BookingMutationOut)
def decide_non_chargeable(
    booking_id: str,
    payload: NcDecisionInput,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> BookingMutationOut:
    booking = _get_booking_or_404(db, booking_id)
    if booking.booking_type != "non_chargeable":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This booking is not marked as Non-chargeable.",
        )
    now = datetime.now(timezone.utc)
    if payload.approved:
        booking.nc_approval_status = "approved"
        booking.nc_approved_by_id = admin.id
        booking.nc_approved_at = now
        if payload.reason and payload.reason.strip():
            booking.non_chargeable_reason = payload.reason.strip()
        action = "booking.nc_approved"
    else:
        booking.nc_approval_status = "rejected"
        booking.nc_approved_by_id = admin.id
        booking.nc_approved_at = now
        booking.booking_type = "billing"
        action = "booking.nc_rejected"
    booking.updated_at = now
    if booking.bill:
        sync_bill_for_booking_dates(db, booking)
    write_audit_log(
        db,
        actor=admin,
        action=action,
        entity_type="booking",
        entity_id=booking.id,
        details={
            "bookingCode": booking.booking_code,
            "decision": "approved" if payload.approved else "rejected",
            "reason": (payload.reason or "").strip() or booking.non_chargeable_reason,
        },
    )
    db.commit()
    updated = _get_booking_or_404(db, booking.id)
    bill_out = serialize_bill(db, updated.bill) if updated.bill else None
    return BookingMutationOut(booking=_to_booking_out(updated), bill=bill_out)


@router.post("/api/bookings/{booking_id}/cancel", response_model=BookingOut)
def cancel_booking(
    booking_id: str,
    payload: CancelBookingInput,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookingOut:
    booking = _get_booking_or_404(db, booking_id)
    if booking.status == "checked_out":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Completed stays cannot be cancelled.",
        )
    now = datetime.now(timezone.utc)
    booking.status = "cancelled"
    booking.cancellation_reason = payload.reason
    booking.cancelled_by_id = current_user.id
    booking.cancelled_at = now
    booking.updated_at = now
    db.flush()
    sync_booking_track_record(db, booking)
    write_audit_log(
        db,
        actor=current_user,
        action="booking.cancelled",
        entity_type="booking",
        entity_id=booking.id,
        details={
            "bookingCode": booking.booking_code,
            "room": booking_room_numbers_label(booking),
            "cancellationReason": payload.reason,
        },
    )
    db.commit()
    nb_cancel = is_non_bill_type(booking.booking_type)
    record_notification(
        db,
        kind="booking_cancelled",
        icon="cancel",
        message=(
            f"Non-Billing booking {booking.booking_code} cancelled"
            if nb_cancel
            else f"Booking {booking.booking_code} cancelled"
        ),
        severity="warning",
        link_url="/bookings",
        is_admin_only=nb_cancel,
        actor_user_id=current_user.id,
    )
    return _to_booking_out(_get_booking_or_404(db, booking.id))


@router.delete("/api/bookings/{booking_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_booking(
    booking_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    booking = _get_booking_or_404(db, booking_id)
    if booking.status not in ("cancelled", "no_show"):
        raise HTTPException(
            status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
            detail="Only cancelled or no-show bookings can be permanently deleted. Please cancel the booking first.",
        )
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an Admin can permanently delete cancelled or no-show bookings.",
        )

    details = {
        "bookingCode": booking.booking_code,
        "guestName": booking.guest.name if booking.guest else "",
        "room": booking_room_numbers_label(booking),
        "status": booking.status,
        "cancellationReason": booking.cancellation_reason,
        "invoiceNumber": booking.bill.invoice_number if booking.bill else None,
        "checkInDate": booking.check_in_date.isoformat(),
        "checkOutDate": booking.check_out_date.isoformat(),
    }
    write_audit_log(
        db,
        actor=current_user,
        action="booking.deleted",
        entity_type="booking",
        entity_id=booking.id,
        details=details,
    )
    # Invoice number remains permanently registered in used_invoice_numbers so it is never recycled.
    db.delete(booking)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
