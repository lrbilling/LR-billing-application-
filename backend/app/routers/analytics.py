"""
Admin-only Analytics suite + customizable Dashboard pinned widget preferences.

Provides rich real-data aggregations across bookings, bills, guests, rooms,
maintenance, payments, and expenses — strictly restricted to Admin (`require_admin`).
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.deps import require_admin
from app.models import (
    Bill,
    Booking,
    BookingPayment,
    BookingRoom,
    Expense,
    ExpenseCategory,
    Guest,
    Room,
    RoomMaintenance,
    User,
    UserDashboardPref,
)
from app.services.money import paise_to_rupees
from app.services.retention import raise_if_archived_for_device
from app.services.time_ist import today_ist

router = APIRouter(prefix="/api/admin/analytics", tags=["admin-analytics"])

VALID_WIDGET_IDS = (
    "booking_sources",
    "new_vs_returning",
    "customer_growth",
    "expense_categories",
    "expense_monthly_trend",
    "expense_room_vs_general",
    "expense_payment_modes",
    "expense_verification_status",
    "expense_top_vendors",
    "booking_trend",
    "payment_modes",
    "revenue_vs_expense",
    "cumulative_profit",
    "occupancy_trend",
    "room_revenue",
    "room_status",
    "room_performance",
    "weekly_occupancy_heatmap",
    "source_occupancy_trend",
    "stay_length_dist",
    "booking_outcomes",
)

DEFAULT_PINNED_WIDGETS = [
    "revenue_vs_expense",
    "occupancy_trend",
    "booking_sources",
]

DEFAULT_EXPENSE_PINNED_WIDGETS = [
    "expense_categories",
    "expense_monthly_trend",
    "expense_room_vs_general",
]

VALID_PREF_PAGES = ("dashboard", "expenses")

PAYMENT_MODE_LABELS = {
    "cash": "Cash",
    "upi": "UPI",
    "card": "Card",
    "bank_transfer": "Bank Transfer",
    "other": "Other",
}

WEEKDAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _rupees(paise: int) -> float:
    return float(paise_to_rupees(int(paise or 0)))


def _norm_source(raw: Optional[str], other: Optional[str]) -> str:
    src = (raw or "").strip() or "Walk-in"
    if src == "Phone":
        return "Phone call"
    if src.lower() == "other" and other and other.strip():
        return f"Other ({other.strip()})"
    return src


def _month_key(d: date) -> str:
    return d.strftime("%Y-%m")


def _month_label(ym: str) -> str:
    y, m = int(ym[:4]), int(ym[5:7])
    return date(y, m, 1).strftime("%b %y")


def _iter_months(start_d: date, end_d: date) -> list[str]:
    out: list[str] = []
    cur = date(start_d.year, start_d.month, 1)
    stop = date(end_d.year, end_d.month, 1)
    while cur <= stop:
        out.append(cur.strftime("%Y-%m"))
        if cur.month == 12:
            cur = date(cur.year + 1, 1, 1)
        else:
            cur = date(cur.year, cur.month + 1, 1)
    return out


class UpdateWidgetsInput(BaseModel):
    pinnedWidgets: list[str] = Field(default_factory=list)


def _default_for_page(page: str) -> list[str]:
    return list(DEFAULT_EXPENSE_PINNED_WIDGETS if page == "expenses" else DEFAULT_PINNED_WIDGETS)


def _load_prefs_map(db: Session, user_id: str) -> dict[str, list[str]]:
    pref = db.get(UserDashboardPref, user_id)
    if pref is None:
        return {}
    try:
        raw = json.loads(pref.pinned_widgets_json or "[]")
        # Backwards compatible: legacy list maps to "dashboard"
        if isinstance(raw, list):
            return {"dashboard": [w for w in raw if isinstance(w, str) and w in VALID_WIDGET_IDS]}
        if isinstance(raw, dict):
            out: dict[str, list[str]] = {}
            for k, v in raw.items():
                if k in VALID_PREF_PAGES and isinstance(v, list):
                    out[k] = [w for w in v if isinstance(w, str) and w in VALID_WIDGET_IDS]
            return out
    except Exception:
        pass
    return {}


def _get_saved_widgets(db: Session, user_id: str, page: str = "dashboard") -> list[str]:
    prefs = _load_prefs_map(db, user_id)
    if page not in prefs:
        return _default_for_page(page)
    seen: set[str] = set()
    unique: list[str] = []
    for w in prefs[page]:
        if w not in seen:
            seen.add(w)
            unique.append(w)
    return unique


@router.get("/dashboard-widgets")
def get_dashboard_widgets(
    page: str = Query(default="dashboard"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    target_page = page if page in VALID_PREF_PAGES else "dashboard"
    return {
        "page": target_page,
        "pinnedWidgets": _get_saved_widgets(db, admin.id, target_page),
        "availableWidgets": list(VALID_WIDGET_IDS),
    }


@router.put("/dashboard-widgets")
def save_dashboard_widgets(
    payload: UpdateWidgetsInput,
    page: str = Query(default="dashboard"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    target_page = page if page in VALID_PREF_PAGES else "dashboard"
    invalid = [w for w in payload.pinnedWidgets if w not in VALID_WIDGET_IDS]
    if invalid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown analytics widget ID(s): {', '.join(invalid)}",
        )
    deduped: list[str] = []
    for w in payload.pinnedWidgets:
        if w not in deduped:
            deduped.append(w)

    prefs_map = _load_prefs_map(db, admin.id)
    prefs_map[target_page] = deduped
    pref = db.get(UserDashboardPref, admin.id)
    now = datetime.now(timezone.utc)
    if pref is None:
        pref = UserDashboardPref(
            user_id=admin.id,
            pinned_widgets_json=json.dumps(prefs_map),
            updated_at=now,
        )
        db.add(pref)
    else:
        pref.pinned_widgets_json = json.dumps(prefs_map)
        pref.updated_at = now
    db.commit()
    return {"page": target_page, "pinnedWidgets": deduped}


@router.get("")
def get_admin_analytics(
    request: Request,
    start_date: date = Query(..., alias="startDate"),
    end_date: date = Query(..., alias="endDate"),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if end_date < start_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="End date cannot be before start date.",
        )
    if (end_date - start_date).days > 740:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please pick a date range of 2 years or less.",
        )

    raise_if_archived_for_device(db, request, start_date=start_date)

    today = today_ist()
    total_days = (end_date - start_date).days + 1
    months = _iter_months(start_date, end_date)

    # Load rooms
    rooms = list(db.execute(select(Room).order_by(Room.number)).scalars().all())
    room_by_id = {r.id: r for r in rooms}
    total_rooms = max(1, len(rooms))

    # Live room status snapshot (today IST)
    active_today_bookings = list(
        db.execute(
            select(Booking)
            .options(joinedload(Booking.assigned_rooms))
            .where(
                Booking.status == "checked_in",
                Booking.check_in_date <= today,
                Booking.check_out_date > today,
            )
        )
        .unique()
        .scalars()
        .all()
    )
    occupied_room_ids: set[str] = set()
    for bk in active_today_bookings:
        if bk.assigned_rooms:
            for br in bk.assigned_rooms:
                occupied_room_ids.add(br.room_id)
        elif bk.room_id:
            occupied_room_ids.add(bk.room_id)

    open_maints = list(
        db.execute(select(RoomMaintenance).where(RoomMaintenance.status == "open")).scalars().all()
    )
    maint_room_ids: set[str] = set()
    for m in open_maints:
        if m.start_date <= today and (m.expected_ready_date is None or m.expected_ready_date > today or True):
            # Per existing rule: if open and expected_ready_date passed, still blocked until marked fixed
            if m.expected_ready_date is None or m.start_date <= today:
                if m.expected_ready_date is not None and today >= m.expected_ready_date and m.status != "open":
                    continue
                maint_room_ids.add(m.room_id)

    free_room_count = 0
    occ_count = 0
    maint_count = 0
    room_status_by_type: dict[str, dict[str, int]] = defaultdict(
        lambda: {"occupied": 0, "maintenance": 0, "free": 0}
    )
    for r in rooms:
        if r.id in occupied_room_ids:
            occ_count += 1
            room_status_by_type[r.type]["occupied"] += 1
        elif r.id in maint_room_ids:
            maint_count += 1
            room_status_by_type[r.type]["maintenance"] += 1
        else:
            free_room_count += 1
            room_status_by_type[r.type]["free"] += 1

    # Load all bookings for customer history (returning vs new) + range slice
    all_bookings = list(
        db.execute(
            select(Booking)
            .options(joinedload(Booking.bill), joinedload(Booking.assigned_rooms), joinedload(Booking.guest))
            .order_by(Booking.check_in_date, Booking.created_at)
        )
        .unique()
        .scalars()
        .all()
    )

    guest_first_booking: dict[str, date] = {}
    guest_booking_counts: dict[str, int] = defaultdict(int)
    for bk in all_bookings:
        if bk.status in ("cancelled", "no_show"):
            continue
        guest_booking_counts[bk.guest_id] += 1
        prev_min = guest_first_booking.get(bk.guest_id)
        if prev_min is None or bk.check_in_date < prev_min:
            guest_first_booking[bk.guest_id] = bk.check_in_date

    # Bookings overlapping or starting in range
    range_bookings = [
        bk
        for bk in all_bookings
        if bk.check_in_date <= end_date and bk.check_out_date > start_date
    ]
    bookings_created_in_range = [
        bk for bk in all_bookings if start_date <= bk.check_in_date <= end_date
    ]

    # Outcomes breakdown (all bookings with check-in in range)
    outcome_counts = {"completed_active": 0, "cancelled": 0, "no_show": 0}
    source_stats: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"source": "", "bookings": 0, "roomNights": 0, "revenuePaise": 0}
    )
    booking_trend_map: dict[str, dict[str, int]] = {
        mk: {"walkIns": 0, "reservations": 0, "total": 0} for mk in months
    }
    stay_buckets = {"1 night": 0, "2 nights": 0, "3–4 nights": 0, "5+ nights": 0}

    new_guest_ids_in_range: set[str] = set()
    returning_guest_ids_in_range: set[str] = set()
    new_rev_paise = 0
    returning_rev_paise = 0
    total_revenue_paise = 0
    total_bookings_active = 0

    for bk in bookings_created_in_range:
        if bk.status == "cancelled":
            outcome_counts["cancelled"] += 1
            continue
        if bk.status == "no_show":
            outcome_counts["no_show"] += 1
            continue
        outcome_counts["completed_active"] += 1
        total_bookings_active += 1

        src = _norm_source(bk.booked_through, bk.booked_through_other)
        st = source_stats[src]
        st["source"] = src
        st["bookings"] += 1

        nights = max(1, (bk.check_out_date - bk.check_in_date).days)
        room_count = max(1, len(bk.assigned_rooms) if bk.assigned_rooms else (bk.num_rooms or 1))
        st["roomNights"] += nights * room_count

        is_billing = bk.booking_type == "billing"
        rev_paise = 0
        if is_billing and bk.bill is not None:
            rev_paise = int(bk.bill.total_paise or 0)
        elif is_billing and bk.agreed_total_paise is not None:
            rev_paise = int(bk.agreed_total_paise or 0)
        st["revenuePaise"] += rev_paise
        total_revenue_paise += rev_paise

        mk = _month_key(bk.check_in_date)
        if mk in booking_trend_map:
            booking_trend_map[mk]["total"] += 1
            if bk.booking_mode == "reservation":
                booking_trend_map[mk]["reservations"] += 1
            else:
                booking_trend_map[mk]["walkIns"] += 1

        first_d = guest_first_booking.get(bk.guest_id)
        is_returning = (first_d is not None and first_d < bk.check_in_date) or guest_booking_counts[bk.guest_id] > 1
        if is_returning:
            returning_guest_ids_in_range.add(bk.guest_id)
            returning_rev_paise += rev_paise
        else:
            new_guest_ids_in_range.add(bk.guest_id)
            new_rev_paise += rev_paise

        if nights == 1:
            stay_buckets["1 night"] += 1
        elif nights == 2:
            stay_buckets["2 nights"] += 1
        elif nights <= 4:
            stay_buckets["3–4 nights"] += 1
        else:
            stay_buckets["5+ nights"] += 1

    # Customer growth (monthly new + cumulative total guests up to end_date)
    all_guests = list(db.execute(select(Guest).order_by(Guest.created_at)).scalars().all())
    prior_guests = sum(1 for g in all_guests if g.created_at < start_date)
    guests_by_month: dict[str, int] = defaultdict(int)
    for g in all_guests:
        if start_date <= g.created_at <= end_date:
            guests_by_month[_month_key(g.created_at)] += 1
    running_guests = prior_guests
    customer_growth: list[dict[str, Any]] = []
    for mk in months:
        new_c = guests_by_month.get(mk, 0)
        running_guests += new_c
        customer_growth.append(
            {"month": _month_label(mk), "newGuests": new_c, "totalGuests": running_guests}
        )

    # Room-night occupancy, weekly weekday heatmap, per-room performance, source occupancy trend
    monthly_room_nights_sold: dict[str, int] = {mk: 0 for mk in months}
    monthly_rev_paise: dict[str, int] = {mk: 0 for mk in months}
    source_occ_by_month: dict[str, dict[str, int]] = {mk: defaultdict(int) for mk in months}
    weekday_sold = [0] * 7
    weekday_capacity = [0] * 7
    d_cursor = start_date
    while d_cursor <= end_date:
        weekday_capacity[d_cursor.weekday()] += total_rooms
        d_cursor += timedelta(days=1)

    room_nights_map: dict[str, int] = {r.id: 0 for r in rooms}
    room_rev_map: dict[str, int] = {r.id: 0 for r in rooms}
    total_room_nights_sold = 0

    for bk in range_bookings:
        if bk.status in ("cancelled", "no_show"):
            continue
        ov_start = max(bk.check_in_date, start_date)
        ov_end = min(bk.check_out_date, end_date + timedelta(days=1))
        if ov_end <= ov_start:
            continue
        src = _norm_source(bk.booked_through, bk.booked_through_other)
        assigned_ids = [br.room_id for br in bk.assigned_rooms] if bk.assigned_rooms else ([bk.room_id] if bk.room_id else [])
        room_count = max(1, len(assigned_ids) if assigned_ids else (bk.num_rooms or 1))

        cur_day = ov_start
        overlap_nights = 0
        while cur_day < ov_end:
            mk = _month_key(cur_day)
            if mk in monthly_room_nights_sold:
                monthly_room_nights_sold[mk] += room_count
                source_occ_by_month[mk][src] += room_count
            weekday_sold[cur_day.weekday()] += room_count
            total_room_nights_sold += room_count
            overlap_nights += 1
            cur_day += timedelta(days=1)

        # Attribute revenue across assigned rooms proportionally
        total_bk_nights = max(1, (bk.check_out_date - bk.check_in_date).days)
        if bk.booking_type == "billing" and bk.bill is not None and assigned_ids:
            per_room_night_share = int(bk.bill.total_paise or 0) // (len(assigned_ids) * total_bk_nights)
            for rid in assigned_ids:
                if rid in room_nights_map:
                    room_nights_map[rid] += overlap_nights
                    room_rev_map[rid] += per_room_night_share * overlap_nights

    # Monthly billing revenue (by bill invoice_date)
    bills_in_range = list(
        db.execute(
            select(Bill)
            .join(Booking, Bill.booking_id == Booking.id)
            .where(
                Booking.status.notin_(["cancelled", "no_show"]),
                Booking.booking_type == "billing",
                Bill.invoice_date >= start_date,
                Bill.invoice_date <= end_date,
            )
        )
        .scalars()
        .all()
    )
    for bill in bills_in_range:
        mk = _month_key(bill.invoice_date)
        if mk in monthly_rev_paise:
            monthly_rev_paise[mk] += int(bill.total_paise or 0)

    # Expenses (all in range for verification status chart; non-voided for financial totals)
    all_expenses_in_range = list(
        db.execute(
            select(Expense)
            .options(joinedload(Expense.category))
            .where(
                Expense.expense_date >= start_date,
                Expense.expense_date <= end_date,
            )
        )
        .unique()
        .scalars()
        .all()
    )
    expenses_in_range = [e for e in all_expenses_in_range if e.status != "voided"]
    monthly_exp_paise: dict[str, int] = {mk: 0 for mk in months}
    exp_by_cat: dict[str, int] = defaultdict(int)
    exp_by_scope: dict[str, int] = defaultdict(int)
    exp_by_mode: dict[str, int] = defaultdict(int)
    exp_by_vendor: dict[str, int] = defaultdict(int)
    exp_by_status: dict[str, dict[str, Any]] = {
        "Verified": {"status": "Verified", "count": 0, "amountPaise": 0},
        "Pending": {"status": "Pending", "count": 0, "amountPaise": 0},
        "Returned": {"status": "Returned", "count": 0, "amountPaise": 0},
        "Voided": {"status": "Voided", "count": 0, "amountPaise": 0},
    }
    total_expense_paise = 0

    scope_labels = {
        "general": "General Hotel",
        "single_room": "Single Room",
        "multiple_rooms": "Multiple Rooms",
    }
    for exp in all_expenses_in_range:
        amt = int(exp.amount_paise or 0)
        if exp.status == "voided":
            exp_by_status["Voided"]["count"] += 1
            exp_by_status["Voided"]["amountPaise"] += amt
            continue
        vs_key = (
            "Verified"
            if exp.verification_status == "verified"
            else "Returned"
            if exp.verification_status == "returned"
            else "Pending"
        )
        exp_by_status[vs_key]["count"] += 1
        exp_by_status[vs_key]["amountPaise"] += amt

        total_expense_paise += amt
        mk = _month_key(exp.expense_date)
        if mk in monthly_exp_paise:
            monthly_exp_paise[mk] += amt
        cat_name = exp.category.name if exp.category else "Uncategorized"
        exp_by_cat[cat_name] += amt
        exp_by_scope[scope_labels.get(exp.room_scope, "General Hotel")] += amt
        mode_lbl = PAYMENT_MODE_LABELS.get(exp.payment_mode, (exp.payment_mode or "Other").title())
        exp_by_mode[mode_lbl] += amt
        vendor_lbl = (exp.vendor_name or exp.custom_type or cat_name).strip()
        exp_by_vendor[vendor_lbl] += amt

    # Payment modes (from booking_payments in range; excluding refunds from volume mix)
    payments_in_range = list(
        db.execute(
            select(BookingPayment).where(
                BookingPayment.entry_type == "advance",
                BookingPayment.payment_date >= start_date,
                BookingPayment.payment_date <= end_date,
            )
        )
        .scalars()
        .all()
    )
    pay_mode_stats: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"mode": "", "count": 0, "amountPaise": 0}
    )
    for p in payments_in_range:
        label = PAYMENT_MODE_LABELS.get(p.payment_mode, p.payment_mode.title())
        ps = pay_mode_stats[label]
        ps["mode"] = label
        ps["count"] += 1
        ps["amountPaise"] += int(p.amount_paise or 0)

    # Build monthly trend series (Revenue vs Expense, Cumulative Profit, Occupancy Trend)
    rev_vs_exp: list[dict[str, Any]] = []
    cumulative_profit: list[dict[str, Any]] = []
    occupancy_trend: list[dict[str, Any]] = []
    running_profit_paise = 0

    for mk in months:
        y, m = int(mk[:4]), int(mk[5:7])
        m_start = date(y, m, 1)
        next_m = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
        ov_m_start = max(m_start, start_date)
        ov_m_end = min(next_m - timedelta(days=1), end_date)
        days_in_m = max(1, (ov_m_end - ov_m_start).days + 1)
        cap_m = total_rooms * days_in_m
        sold_m = monthly_room_nights_sold.get(mk, 0)
        occ_pct = round(min(100.0, (sold_m / cap_m) * 100.0), 1)

        rv = monthly_rev_paise.get(mk, 0)
        ex = monthly_exp_paise.get(mk, 0)
        running_profit_paise += rv - ex

        lbl = _month_label(mk)
        rev_vs_exp.append(
            {
                "month": lbl,
                "revenue": _rupees(rv),
                "expense": _rupees(ex),
                "profit": _rupees(rv - ex),
            }
        )
        cumulative_profit.append(
            {"month": lbl, "cumulativeProfit": _rupees(running_profit_paise)}
        )
        occupancy_trend.append(
            {"month": lbl, "occupancyPct": occ_pct, "roomNightsSold": sold_m}
        )

    # Source occupancy trend stacked series
    all_sources_seen = sorted(
        {src for m_dict in source_occ_by_month.values() for src in m_dict.keys()}
    )
    source_occupancy_trend: list[dict[str, Any]] = []
    for mk in months:
        row: dict[str, Any] = {"month": _month_label(mk)}
        for s in all_sources_seen:
            row[s] = source_occ_by_month[mk].get(s, 0)
        source_occupancy_trend.append(row)

    # Room performance & room revenue
    room_performance: list[dict[str, Any]] = []
    rev_by_type_paise: dict[str, int] = defaultdict(int)
    for r in rooms:
        sold = room_nights_map[r.id]
        rev_p = room_rev_map[r.id]
        rev_by_type_paise[r.type] += rev_p
        occ_r = round(min(100.0, (sold / max(1, total_days)) * 100.0), 1)
        adr_r = _rupees(rev_p // sold) if sold > 0 else 0.0
        room_performance.append(
            {
                "roomNumber": r.number,
                "roomType": r.type,
                "floor": r.floor or "",
                "nightsSold": sold,
                "occupancyPct": occ_r,
                "revenue": _rupees(rev_p),
                "adr": adr_r,
            }
        )

    room_revenue_sorted = sorted(
        room_performance, key=lambda x: x["revenue"], reverse=True
    )

    total_capacity_nights = total_rooms * total_days
    avg_occ_pct = round(min(100.0, (total_room_nights_sold / max(1, total_capacity_nights)) * 100.0), 1)
    bill_rev_total_paise = sum(monthly_rev_paise.values())
    adr = _rupees(bill_rev_total_paise // total_room_nights_sold) if total_room_nights_sold > 0 else 0.0
    revpar = _rupees(bill_rev_total_paise // max(1, total_capacity_nights))
    total_unique_guests_range = len(new_guest_ids_in_range | returning_guest_ids_in_range)
    repeat_rate = (
        round((len(returning_guest_ids_in_range) / total_unique_guests_range) * 100.0, 1)
        if total_unique_guests_range > 0
        else 0.0
    )

    return {
        "startDate": start_date.isoformat(),
        "endDate": end_date.isoformat(),
        "summary": {
            "totalRevenue": _rupees(bill_rev_total_paise),
            "totalExpenses": _rupees(total_expense_paise),
            "netProfit": _rupees(bill_rev_total_paise - total_expense_paise),
            "avgOccupancyPct": avg_occ_pct,
            "totalBookings": total_bookings_active,
            "repeatGuestRatePct": repeat_rate,
            "adr": adr,
            "revPar": revpar,
            "expenseCount": len(expenses_in_range),
        },
        "bookingSources": sorted(
            [
                {
                    "source": v["source"],
                    "bookings": v["bookings"],
                    "roomNights": v["roomNights"],
                    "revenue": _rupees(v["revenuePaise"]),
                }
                for v in source_stats.values()
            ],
            key=lambda x: x["bookings"],
            reverse=True,
        ),
        "newVsReturning": [
            {
                "segment": "New Guests",
                "guests": len(new_guest_ids_in_range),
                "revenue": _rupees(new_rev_paise),
            },
            {
                "segment": "Returning Guests",
                "guests": len(returning_guest_ids_in_range),
                "revenue": _rupees(returning_rev_paise),
            },
        ],
        "customerGrowth": customer_growth,
        "bookingTrend": [
            {"month": _month_label(mk), **booking_trend_map[mk]} for mk in months
        ],
        "paymentModes": sorted(
            [
                {
                    "mode": v["mode"],
                    "count": v["count"],
                    "amount": _rupees(v["amountPaise"]),
                }
                for v in pay_mode_stats.values()
            ],
            key=lambda x: x["amount"],
            reverse=True,
        ),
        "revenueVsExpense": rev_vs_exp,
        "cumulativeProfit": cumulative_profit,
        "occupancyTrend": occupancy_trend,
        "roomRevenue": room_revenue_sorted,
        "roomRevenueByType": [
            {"roomType": rt, "revenue": _rupees(paise)}
            for rt, paise in sorted(rev_by_type_paise.items())
        ],
        "roomStatus": {
            "total": len(rooms),
            "occupied": occ_count,
            "maintenance": maint_count,
            "free": free_room_count,
            "chart": [
                {"status": "Occupied", "count": occ_count},
                {"status": "Free", "count": free_room_count},
                {"status": "Maintenance", "count": maint_count},
            ],
            "byType": [
                {"roomType": rt, **vals} for rt, vals in sorted(room_status_by_type.items())
            ],
        },
        "roomPerformance": room_performance,
        "weeklyOccupancyHeatmap": [
            {
                "day": WEEKDAY_LABELS[i],
                "roomNightsSold": weekday_sold[i],
                "capacity": weekday_capacity[i],
                "occupancyPct": round(min(100.0, (weekday_sold[i] / max(1, weekday_capacity[i])) * 100.0), 1),
            }
            for i in range(7)
        ],
        "sourceOccupancyTrend": source_occupancy_trend,
        "sourceOccupancyKeys": all_sources_seen,
        "expenseCategories": sorted(
            [
                {"category": cat, "amount": _rupees(paise)}
                for cat, paise in exp_by_cat.items()
            ],
            key=lambda x: x["amount"],
            reverse=True,
        ),
        "expenseMonthlyTrend": [
            {"month": _month_label(mk), "amount": _rupees(monthly_exp_paise.get(mk, 0))}
            for mk in months
        ],
        "expenseRoomVsGeneral": [
            {"scope": scope, "amount": _rupees(paise)}
            for scope, paise in sorted(exp_by_scope.items(), key=lambda x: x[1], reverse=True)
        ],
        "expensePaymentModes": [
            {"mode": mode, "amount": _rupees(paise)}
            for mode, paise in sorted(exp_by_mode.items(), key=lambda x: x[1], reverse=True)
        ],
        "expenseVerificationStatus": [
            {
                "status": v["status"],
                "count": v["count"],
                "amount": _rupees(v["amountPaise"]),
            }
            for v in exp_by_status.values()
        ],
        "expenseTopVendors": [
            {"vendor": v, "amount": _rupees(paise)}
            for v, paise in sorted(exp_by_vendor.items(), key=lambda x: x[1], reverse=True)[:8]
        ],
        "stayLengthDist": [
            {"bucket": k, "bookings": v} for k, v in stay_buckets.items()
        ],
        "bookingOutcomes": [
            {"outcome": "Completed / Active", "count": outcome_counts["completed_active"]},
            {"outcome": "Cancelled", "count": outcome_counts["cancelled"]},
            {"outcome": "No-show", "count": outcome_counts["no_show"]},
        ],
    }
