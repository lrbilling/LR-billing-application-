import json
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.database import get_db
from app.deps import get_current_user, require_admin
from app.migrations import DEFAULT_BOOKING_SOURCES
from app.models import AuditLog, Bill, BillExtraCharge, Booking, BookingRoom, Guest, Room, User
from app.schemas import (
    AnalyticsOut,
    AppSettingsSchema,
    AuditLogOut,
    BillOut,
    DashboardSummaryOut,
    ExtraChargeSchema,
    RoomStaySegmentOut,
    RoomTypeFreeTonightOut,
    UpdateBillInput,
    phone_digits_only,
)
from app.services.analytics import build_admin_analytics
from app.services.audit import write_audit_log
from app.services.availability import (
    booking_assigned_rooms,
    booking_net_advance_paise,
    booking_room_numbers_label,
    booking_room_type_label,
    compute_daily_availability,
    compute_room_status_map,
)
from app.services.time_ist import now_ist, today_ist
from app.services.billing import (
    bps_to_tax_rate,
    compute_guest_previous_balance_paise,
    compute_inclusive_bill_paise,
    ensure_default_settings,
    tax_rate_to_bps,
)
from app.services.billing_tracks import is_non_bill_type, sync_booking_track_record
from app.services.money import paise_to_rupees, rupees_to_paise
from app.services.notifications import record_notification
from app.services.retention import raise_if_archived_for_device

router = APIRouter(tags=["billing"])


def _split_room_labels(label: Optional[str]) -> list[str]:
    if not label:
        return []
    return [part.strip() for part in label.split(",") if part.strip()]


def build_room_stay_history(booking: Booking) -> list[RoomStaySegmentOut]:
    """
    Build chronological per-room stay periods from recorded stay_extensions.
    Returns an empty list when no room change occurred during the stay.
    """
    extensions = sorted(
        list(booking.stay_extensions or []),
        key=lambda e: (
            e.created_at.astimezone(timezone.utc).replace(tzinfo=None)
            if e.created_at and e.created_at.tzinfo is not None
            else (e.created_at or datetime.min),
            e.previous_check_out_date,
            e.new_check_out_date,
            e.id,
        ),
    )
    changed_exts = [e for e in extensions if e.room_changed]
    if not changed_exts:
        return []

    current_fallback = booking_room_numbers_label(booking)
    raw_periods: list[tuple[list[str], date, date]] = []
    seg_start = booking.check_in_date
    seg_rooms = _split_room_labels(extensions[0].previous_room_numbers or current_fallback)

    for ext in changed_exts:
        prev_rooms = _split_room_labels(ext.previous_room_numbers) or seg_rooms
        new_rooms = _split_room_labels(ext.new_room_numbers) or prev_rooms
        if ext.previous_check_out_date > seg_start and prev_rooms:
            raw_periods.append((prev_rooms, seg_start, ext.previous_check_out_date))
        elif not raw_periods and prev_rooms:
            raw_periods.append((prev_rooms, seg_start, ext.previous_check_out_date))
        seg_rooms = new_rooms
        seg_start = ext.previous_check_out_date

    final_rooms = _split_room_labels(current_fallback) or seg_rooms
    if booking.check_out_date > seg_start and final_rooms:
        raw_periods.append((final_rooms, seg_start, booking.check_out_date))
    elif not raw_periods and final_rooms:
        raw_periods.append((final_rooms, seg_start, booking.check_out_date))

    # Expand per room in order of first appearance, merging consecutive spans for the same room.
    spans_by_room: dict[str, list[list[date]]] = {}
    room_order: list[str] = []
    for rooms_list, p_start, p_end in raw_periods:
        for room_num in rooms_list:
            if room_num not in spans_by_room:
                spans_by_room[room_num] = [[p_start, p_end]]
                room_order.append(room_num)
            else:
                last = spans_by_room[room_num][-1]
                if last[1] == p_start:
                    last[1] = max(last[1], p_end)
                else:
                    spans_by_room[room_num].append([p_start, p_end])

    out: list[RoomStaySegmentOut] = []
    for room_num in room_order:
        for s_date, e_date in spans_by_room[room_num]:
            out.append(
                RoomStaySegmentOut(
                    room_number=room_num,
                    check_in_date=s_date,
                    check_out_date=e_date,
                    nights=max(0, (e_date - s_date).days),
                )
            )
    return out


def serialize_bill(db: Session, bill: Bill) -> BillOut:
    booking = bill.booking
    previous_balance_paise = compute_guest_previous_balance_paise(db, bill)
    current_balance_paise = previous_balance_paise + bill.balance_paise

    return BillOut(
        id=bill.id,
        invoice_number=bill.invoice_number,
        invoice_date=bill.invoice_date,
        booking_id=bill.booking_id,
        booking_code=booking.booking_code,
        booking_date=booking.booking_date,
        guest_id=booking.guest_id,
        guest_name=booking.guest.name,
        guest_phone=booking.guest.phone,
        guest_address=booking.guest.address,
        guest_gstin=booking.guest_gstin or booking.guest.gstin,
        gender=booking.gender,  # type: ignore[arg-type]
        num_persons=booking.num_persons,
        booked_through=booking.booked_through,
        booked_through_other=booking.booked_through_other,
        booking_type=booking.booking_type,  # type: ignore[arg-type]
        non_chargeable_reason=booking.non_chargeable_reason,
        nc_approval_status=booking.nc_approval_status,  # type: ignore[arg-type]
        cancellation_reason=booking.cancellation_reason,
        place_of_supply=bill.place_of_supply,
        booking_mode=booking.booking_mode,  # type: ignore[arg-type]
        room_number=booking_room_numbers_label(booking),
        room_numbers=[r.number for r in booking_assigned_rooms(booking)],
        room_stay_history=build_room_stay_history(booking),
        room_type=booking_room_type_label(booking),
        num_rooms=max(1, len(booking_assigned_rooms(booking)) or booking.num_rooms),
        net_advance=paise_to_rupees(booking_net_advance_paise(booking)),
        check_in_date=booking.check_in_date,
        check_in_time=booking.check_in_time,
        check_out_date=(
            booking.actual_check_out_date
            if (booking.status == "checked_out" and booking.actual_check_out_date is not None)
            else booking.check_out_date
        ),
        check_out_time=(
            (booking.actual_check_out_time or booking.check_out_time)
            if (booking.status == "checked_out" and booking.actual_check_out_date is not None)
            else booking.check_out_time
        ),
        nights=bill.nights,
        room_price_per_night=paise_to_rupees(bill.room_price_per_night_paise),
        room_subtotal=paise_to_rupees(bill.room_subtotal_paise),
        extra_charges=[
            ExtraChargeSchema(
                id=c.id,
                description=c.description,
                amount=paise_to_rupees(c.amount_paise),
                sac=c.sac,
            )
            for c in bill.extra_charges
        ],
        extra_charges_total=paise_to_rupees(bill.extra_charges_paise),
        discount=paise_to_rupees(bill.discount_paise),
        taxable_amount=paise_to_rupees(bill.taxable_paise),
        tax_rate=bps_to_tax_rate(bill.tax_rate_bps),
        cgst_amount=paise_to_rupees(bill.cgst_paise),
        sgst_amount=paise_to_rupees(bill.sgst_paise),
        tax_amount=paise_to_rupees(bill.tax_paise),
        total_amount=paise_to_rupees(bill.total_paise),
        amount_received=paise_to_rupees(bill.amount_received_paise),
        balance=paise_to_rupees(bill.balance_paise),
        previous_balance=paise_to_rupees(previous_balance_paise),
        current_balance=paise_to_rupees(current_balance_paise),
        payment_status=bill.payment_status,  # type: ignore[arg-type]
        paid_at=bill.paid_at,
        updated_at=bill.updated_at,
    )


def _load_bill_by_booking_id(db: Session, booking_id: str) -> Bill:
    bill = db.execute(
        select(Bill)
        .options(
            joinedload(Bill.extra_charges),
            joinedload(Bill.booking).joinedload(Booking.guest),
            joinedload(Bill.booking).joinedload(Booking.room),
            joinedload(Bill.booking).joinedload(Booking.assigned_rooms).joinedload(BookingRoom.room),
            joinedload(Bill.booking).joinedload(Booking.payments),
            joinedload(Bill.booking).selectinload(Booking.stay_extensions),
        )
        .where(Bill.booking_id == booking_id)
    ).unique().scalar_one_or_none()
    if not bill:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Bill not found for this booking.",
        )
    return bill


@router.get("/api/bills", response_model=list[BillOut])
def list_bills(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BillOut]:
    bills = (
        db.execute(
            select(Bill)
            .options(
                joinedload(Bill.extra_charges),
                joinedload(Bill.booking).joinedload(Booking.guest),
                joinedload(Bill.booking).joinedload(Booking.room),
                joinedload(Bill.booking).joinedload(Booking.assigned_rooms).joinedload(BookingRoom.room),
                joinedload(Bill.booking).joinedload(Booking.payments),
                joinedload(Bill.booking).selectinload(Booking.stay_extensions),
            )
            .order_by(Bill.invoice_date.desc(), Bill.invoice_number.desc())
        )
        .scalars()
        .unique()
        .all()
    )
    return [serialize_bill(db, b) for b in bills]


@router.get("/api/bookings/{booking_id}/bill", response_model=BillOut)
def get_bill_by_booking(
    booking_id: str,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BillOut:
    bill = _load_bill_by_booking_id(db, booking_id)
    return serialize_bill(db, bill)


@router.put("/api/bookings/{booking_id}/bill", response_model=BillOut)
def update_bill(
    booking_id: str,
    payload: UpdateBillInput,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BillOut:
    bill = _load_bill_by_booking_id(db, booking_id)
    is_non_bill = is_non_bill_type(bill.booking.booking_type)

    # Non-Billing stays are free only: refuse any positive extra charges or payments
    if is_non_bill:
        if any(rupees_to_paise(item.amount) > 0 for item in payload.extra_charges):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Non-Billing stays are free and cannot include extra charges.",
            )
        if payload.amount_received is not None and rupees_to_paise(payload.amount_received) > 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Non-Billing stays are free and cannot accept payments.",
            )

    # Update guest details if provided (even on checked-out bills)
    booking = bill.booking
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
        norm_gstin = payload.guest_gstin.strip().upper() or None
        booking.guest_gstin = norm_gstin
        if booking.guest is not None:
            booking.guest.gstin = norm_gstin

    # Replace extra charges atomically
    bill.extra_charges.clear()
    db.flush()
    extra_paise_list: list[int] = []
    for item in payload.extra_charges:
        amt_paise = rupees_to_paise(item.amount)
        extra_paise_list.append(amt_paise)
        bill.extra_charges.append(
            BillExtraCharge(
                id=item.id or f"ex-{uuid.uuid4().hex[:10]}",
                description=item.description.strip() or "Extra charge",
                amount_paise=amt_paise,
                sac=item.sac.strip() if item.sac else None,
            )
        )

    eff_nights = payload.nights if payload.nights is not None else bill.nights
    eff_price_paise = (
        0
        if is_non_bill
        else (
            rupees_to_paise(payload.room_price_per_night)
            if payload.room_price_per_night is not None
            else bill.room_price_per_night_paise
        )
    )
    discount_paise = rupees_to_paise(payload.discount)
    tax_rate_bps = 0 if is_non_bill else tax_rate_to_bps(payload.tax_rate)

    amounts = compute_inclusive_bill_paise(
        nights=eff_nights,
        room_price_per_night_paise=eff_price_paise,
        extra_charges_paise=extra_paise_list,
        discount_paise=discount_paise,
        tax_rate_bps=tax_rate_bps,
    )
    for key, val in amounts.items():
        setattr(bill, key, val)
    bill.nights = eff_nights
    bill.room_price_per_night_paise = eff_price_paise
    booking.agreed_total_paise = bill.total_paise
    booking.updated_at = datetime.now(timezone.utc)

    if bill.booking.status == "checked_out":
        # Checked-out bills must always remain settled in full (no balance).
        received_paise = bill.total_paise
        balance_paise = 0
        derived_status = "paid"
    elif payload.amount_received is not None:
        received_paise = min(rupees_to_paise(payload.amount_received), bill.total_paise)
        balance_paise = max(0, bill.total_paise - received_paise)
        derived_status = "paid" if balance_paise == 0 and bill.total_paise > 0 else "unpaid"
    else:
        derived_status = payload.payment_status
        received_paise = bill.total_paise if derived_status == "paid" else 0
        balance_paise = max(0, bill.total_paise - received_paise)

    prev_received_paise = bill.amount_received_paise
    bill.amount_received_paise = received_paise
    bill.balance_paise = balance_paise
    bill.payment_status = derived_status
    bill.paid_at = (bill.paid_at or date.today()) if derived_status == "paid" else None
    if payload.place_of_supply and payload.place_of_supply.strip():
        bill.place_of_supply = payload.place_of_supply.strip()
    bill.updated_at = datetime.now(timezone.utc)
    db.flush()
    sync_booking_track_record(db, bill.booking)

    write_audit_log(
        db,
        actor=current_user,
        action="bill.updated",
        entity_type="bill",
        entity_id=bill.id,
        details={
            "invoiceNumber": bill.invoice_number,
            "bookingType": bill.booking.booking_type,
            "nights": eff_nights,
            "roomPricePerNight": str(paise_to_rupees(eff_price_paise)),
            "total": str(paise_to_rupees(bill.total_paise)),
            "received": str(paise_to_rupees(bill.amount_received_paise)),
            "balance": str(paise_to_rupees(bill.balance_paise)),
            "taxRate": str(bps_to_tax_rate(bill.tax_rate_bps)),
            "paymentStatus": bill.payment_status,
        },
    )

    db.commit()
    if received_paise > prev_received_paise and not is_non_bill:
        record_notification(
            db,
            kind="payment_recorded",
            icon="wallet",
            message=f"Payment recorded for {bill.booking.booking_code}",
            severity="success",
            link_url="/bookings",
            is_admin_only=False,
            actor_user_id=current_user.id,
        )
    return serialize_bill(db, _load_bill_by_booking_id(db, booking_id))


def _scheduled_checkout_ist(b: Booking) -> datetime:
    """Builds timezone-aware IST datetime for a booking's scheduled check-out (default 11:00 AM)."""
    t_str = (b.check_out_time or "11:00").strip()
    try:
        parts = t_str.split(":")
        hh = max(0, min(23, int(parts[0])))
        mm = max(0, min(59, int(parts[1]))) if len(parts) > 1 else 0
    except (ValueError, IndexError):
        hh, mm = 11, 0
    return datetime(
        b.check_out_date.year,
        b.check_out_date.month,
        b.check_out_date.day,
        hh,
        mm,
        tzinfo=now_ist().tzinfo,
    )


@router.get("/api/dashboard", response_model=DashboardSummaryOut, response_model_exclude_none=True)
def get_dashboard(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DashboardSummaryOut:
    from app.routers.bookings import _to_booking_out

    ist_now = now_ist()
    today = today_ist()
    rooms = db.execute(select(Room)).scalars().all()
    status_map = compute_room_status_map(db, today)
    statuses = [status_map.get(r.id, "available") for r in rooms]

    # Reuse exact per-night, per-type availability rules for tonight
    tonight_days = compute_daily_availability(db, today, today, today=today)
    tonight_by_type = tonight_days[0]["byType"] if tonight_days else []
    rooms_free_tonight = [
        RoomTypeFreeTonightOut(
            room_type=item["roomType"],
            total=item["total"],
            occupied=item["occupied"],
            maintenance=item.get("maintenance", 0),
            free=item.get("free", item["total"] - item["occupied"] - item.get("maintenance", 0)),
            reserved=item["reserved"],
            bookable=item.get("bookable", item["available"]),
        )
        for item in tonight_by_type
    ]

    bookings = (
        db.execute(
            select(Booking)
            .options(
                joinedload(Booking.room),
                joinedload(Booking.guest),
                joinedload(Booking.assigned_rooms).joinedload(BookingRoom.room),
                joinedload(Booking.payments),
                joinedload(Booking.bill),
            )
            .where(Booking.status.notin_(["cancelled", "no_show"]))
        )
        .unique()
        .scalars()
        .all()
    )

    # Today's check-ins (exclude checked-out guests)
    check_ins = sorted(
        [b for b in bookings if b.check_in_date == today and b.status != "checked_out"],
        key=lambda b: booking_room_numbers_label(b),
    )
    arrivals_pending = [b for b in check_ins if b.status == "reserved"]

    # Today's check-outs list (for Dashboard check-out + post-checkout Bill visibility)
    check_outs = sorted(
        [b for b in bookings if b.check_out_date == today],
        key=lambda b: booking_room_numbers_label(b),
    )

    # Split currently checked-in guests by scheduled IST check-out (never adds late charges automatically)
    due_today_list = sorted(
        [
            b
            for b in bookings
            if b.status == "checked_in"
            and b.check_out_date == today
            and _scheduled_checkout_ist(b) >= ist_now
        ],
        key=lambda b: (_scheduled_checkout_ist(b), booking_room_numbers_label(b)),
    )
    overdue_list = sorted(
        [
            b
            for b in bookings
            if b.status == "checked_in" and _scheduled_checkout_ist(b) < ist_now
        ],
        key=lambda b: (_scheduled_checkout_ist(b), booking_room_numbers_label(b)),
    )

    # Unpaid balance: Billing records ONLY, and NEVER sent to Staff!
    unpaid_bills_count: Optional[int] = None
    unpaid_amount: Optional[Decimal] = None
    if current_user.role == "admin":
        unpaid_bills = (
            db.execute(
                select(Bill)
                .join(Booking, Bill.booking_id == Booking.id)
                .where(
                    Booking.status.notin_(["cancelled", "no_show"]),
                    Booking.booking_type == "billing",
                    Bill.balance_paise > 0,
                )
            )
            .scalars()
            .all()
        )
        unpaid_bills_count = len(unpaid_bills)
        unpaid_amount = paise_to_rupees(sum(b.balance_paise for b in unpaid_bills))

    return DashboardSummaryOut(
        total_rooms=len(rooms),
        available_rooms=statuses.count("available"),
        occupied_rooms=statuses.count("occupied"),
        reserved_rooms=statuses.count("reserved"),
        maintenance_rooms=statuses.count("maintenance"),
        today_check_ins=[_to_booking_out(b) for b in check_ins],
        today_check_outs=[_to_booking_out(b) for b in check_outs],
        arrivals_pending_count=len(arrivals_pending),
        due_today_count=len(due_today_list),
        overdue_count=len(overdue_list),
        overdue_check_outs=[_to_booking_out(b) for b in overdue_list],
        due_today_check_outs=[_to_booking_out(b) for b in due_today_list],
        rooms_free_tonight=rooms_free_tonight,
        unpaid_bills_count=unpaid_bills_count,
        unpaid_amount=unpaid_amount,
    )


@router.get("/api/dashboard/analytics", response_model=AnalyticsOut)
def get_dashboard_analytics(
    request: Request,
    start_date: date | None = Query(default=None, alias="startDate"),
    end_date: date | None = Query(default=None, alias="endDate"),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AnalyticsOut:
    today = date.today()
    resolved_end = end_date or today
    resolved_start = start_date or (resolved_end - timedelta(days=180))
    raise_if_archived_for_device(db, request, start_date=resolved_start)
    resolved_start = start_date or (resolved_end - timedelta(days=180))
    if resolved_end < resolved_start:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="End date cannot be before start date.",
        )
    data = build_admin_analytics(db, resolved_start, resolved_end)
    return AnalyticsOut.model_validate(data)


def _parse_booking_sources(raw_json: str | None) -> list[str]:
    try:
        parsed = json.loads(raw_json or "[]")
        if isinstance(parsed, list):
            cleaned = [str(item).strip() for item in parsed if str(item).strip()]
            if cleaned:
                if not any(s.lower() == "other" for s in cleaned):
                    cleaned.append("Other")
                return cleaned
    except Exception:
        pass
    return list(DEFAULT_BOOKING_SOURCES)


@router.get("/api/settings", response_model=AppSettingsSchema)
def get_settings(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AppSettingsSchema:
    row = ensure_default_settings(db)
    return AppSettingsSchema(
        hotel_name=row.hotel_name,
        tagline=row.tagline,
        hotel_pan=row.hotel_pan,
        hotel_gstin=row.hotel_gstin,
        hotel_phone=row.hotel_phone,
        hotel_email=row.hotel_email,
        hotel_address=row.hotel_address,
        place_of_supply=row.place_of_supply,
        logo_url=row.logo_url,
        signature_url=row.signature_url,
        invoice_terms=json.loads(row.invoice_terms_json),
        booking_sources=_parse_booking_sources(row.booking_sources_json),
        default_tax_rate=bps_to_tax_rate(row.default_tax_rate_bps),
    )


@router.put("/api/settings", response_model=AppSettingsSchema)
def update_settings(
    payload: AppSettingsSchema,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AppSettingsSchema:
    row = ensure_default_settings(db)
    row.hotel_name = payload.hotel_name
    row.tagline = payload.tagline
    row.hotel_pan = payload.hotel_pan
    row.hotel_gstin = payload.hotel_gstin
    row.hotel_phone = payload.hotel_phone
    row.hotel_email = payload.hotel_email
    row.hotel_address = payload.hotel_address
    row.place_of_supply = payload.place_of_supply
    row.logo_url = payload.logo_url
    row.signature_url = payload.signature_url
    row.invoice_terms_json = json.dumps(payload.invoice_terms)

    # Deduplicate & ensure 'Other' stays available when Admin updates sources
    seen: set[str] = set()
    cleaned_sources: list[str] = []
    for item in payload.booking_sources:
        val = item.strip()
        if not val or val.lower() in seen:
            continue
        seen.add(val.lower())
        cleaned_sources.append(val)
    if not cleaned_sources:
        cleaned_sources = list(DEFAULT_BOOKING_SOURCES)
    elif "other" not in seen:
        cleaned_sources.append("Other")
    row.booking_sources_json = json.dumps(cleaned_sources)
    row.default_tax_rate_bps = tax_rate_to_bps(payload.default_tax_rate)

    write_audit_log(
        db,
        actor=admin,
        action="settings.updated",
        entity_type="settings",
        entity_id="default",
        details={
            "defaultTaxRate": str(bps_to_tax_rate(row.default_tax_rate_bps)),
            "bookingSourcesCount": len(cleaned_sources),
        },
    )
    db.commit()
    return payload.model_copy(update={"booking_sources": cleaned_sources})


@router.get("/api/audit-logs", response_model=list[AuditLogOut])
def list_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[AuditLogOut]:
    logs = (
        db.execute(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit))
        .scalars()
        .all()
    )
    return [
        AuditLogOut(
            id=log.id,
            created_at=log.created_at,
            actor_id=log.actor_id,
            actor_username=log.actor_username,
            actor_role=log.actor_role,
            action=log.action,
            entity_type=log.entity_type,
            entity_id=log.entity_id,
            details=json.loads(log.details_json),
        )
        for log in logs
    ]
