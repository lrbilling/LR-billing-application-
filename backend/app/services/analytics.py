from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import Booking, BookingRoom, Room
from app.services.availability import booking_assigned_rooms
from app.services.money import paise_to_rupees


def build_admin_analytics(db: Session, start_date: date, end_date: date) -> dict:
    total_rooms = len(db.execute(select(Room.id)).all())

    bookings = (
        db.execute(
            select(Booking)
            .options(
                joinedload(Booking.bill),
                joinedload(Booking.room),
                joinedload(Booking.assigned_rooms).joinedload(BookingRoom.room),
            )
            .where(
                Booking.status.notin_(["cancelled", "no_show"]),
                Booking.check_out_date >= start_date,
                Booking.check_in_date <= end_date,
            )
        )
        .unique()
        .scalars()
        .all()
    )

    # 1. Monthly Revenue (Billing bookings only; Non-chargeable is always ₹0)
    monthly_rev_paise: dict[str, int] = defaultdict(int)
    monthly_room_days: dict[str, int] = defaultdict(int)
    website_stats: dict[str, dict[str, int]] = defaultdict(
        lambda: {"billing": 0, "nonChargeable": 0}
    )

    # Enumerate all months in range so charts have continuous axes
    cursor = date(start_date.year, start_date.month, 1)
    end_month = date(end_date.year, end_date.month, 1)
    while cursor <= end_month:
        key = f"{cursor.year:04d}-{cursor.month:02d}"
        _ = monthly_rev_paise[key]
        _ = monthly_room_days[key]
        if cursor.month == 12:
            cursor = date(cursor.year + 1, 1, 1)
        else:
            cursor = date(cursor.year, cursor.month + 1, 1)

    for bk in bookings:
        # Monthly revenue by check-in month
        m_key = f"{bk.check_in_date.year:04d}-{bk.check_in_date.month:02d}"
        if bk.booking_type != "non_chargeable" and bk.bill:
            monthly_rev_paise[m_key] += bk.bill.total_paise

        # Occupied room-days clipped to [start_date, end_date] (multi-room aware, no double count)
        rooms_held = len(booking_assigned_rooms(bk)) or max(1, bk.num_rooms)
        clip_start = max(bk.check_in_date, start_date)
        clip_end = min(bk.check_out_date, end_date + timedelta(days=1))
        d = clip_start
        while d < clip_end:
            dm_key = f"{d.year:04d}-{d.month:02d}"
            monthly_room_days[dm_key] += rooms_held
            d += timedelta(days=1)

        # Website breakdown
        website = (
            bk.booked_through_other
            if bk.booked_through == "Other" and bk.booked_through_other
            else bk.booked_through
        )
        if bk.booking_type == "non_chargeable":
            website_stats[website]["nonChargeable"] += 1
        else:
            website_stats[website]["billing"] += 1

    monthly_revenue = [
        {"month": k, "revenue": str(paise_to_rupees(monthly_rev_paise[k]))}
        for k in sorted(monthly_rev_paise.keys())
    ]

    # Occupancy % per month clipped to selected date window
    occupancy: list[dict[str, object]] = []
    for k in sorted(monthly_room_days.keys()):
        year_i, month_i = int(k[:4]), int(k[5:7])
        m_first = date(year_i, month_i, 1)
        if month_i == 12:
            m_last = date(year_i, 12, 31)
        else:
            m_last = date(year_i, month_i + 1, 1) - timedelta(days=1)
        win_start = max(m_first, start_date)
        win_end = min(m_last, end_date)
        days_in_window = max(1, (win_end - win_start).days + 1)
        capacity = total_rooms * days_in_window
        used = monthly_room_days[k]
        pct = round((used / capacity) * 100, 1) if capacity > 0 else 0.0
        occupancy.append(
            {
                "month": k,
                "occupiedRoomDays": used,
                "capacityRoomDays": capacity,
                "occupancyPct": pct,
            }
        )

    by_website = [
        {
            "website": site,
            "billing": vals["billing"],
            "nonChargeable": vals["nonChargeable"],
            "total": vals["billing"] + vals["nonChargeable"],
        }
        for site, vals in sorted(
            website_stats.items(),
            key=lambda kv: kv[1]["billing"] + kv[1]["nonChargeable"],
            reverse=True,
        )
    ]

    return {
        "startDate": start_date.isoformat(),
        "endDate": end_date.isoformat(),
        "totalRooms": total_rooms,
        "monthlyRevenue": monthly_revenue,
        "occupancy": occupancy,
        "bookingsByWebsite": by_website,
    }
