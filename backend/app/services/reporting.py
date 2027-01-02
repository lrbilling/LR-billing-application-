from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import Bill, Booking, BookingRoom
from app.routers.bills import serialize_bill
from app.schemas import ReportResultOut
from app.services.money import paise_to_rupees


def build_report(db: Session, start_date: date, end_date: date) -> ReportResultOut:
    bills = (
        db.execute(
            select(Bill)
            .join(Booking, Bill.booking_id == Booking.id)
            .options(
                joinedload(Bill.extra_charges),
                joinedload(Bill.booking).joinedload(Booking.guest),
                joinedload(Bill.booking).joinedload(Booking.room),
                joinedload(Bill.booking).joinedload(Booking.assigned_rooms).joinedload(BookingRoom.room),
                joinedload(Bill.booking).joinedload(Booking.payments),
            )
            .where(
                Booking.booking_type == "billing",
                Booking.status.notin_(["cancelled", "no_show"]),
                Booking.check_out_date >= start_date,
                Booking.check_in_date <= end_date,
            )
            .order_by(Booking.check_in_date.asc(), Bill.invoice_number.asc())
        )
        .scalars()
        .unique()
        .all()
    )

    total_room_paise = sum(b.room_subtotal_paise for b in bills)
    total_extras_paise = sum(b.extra_charges_paise for b in bills)
    total_discounts_paise = sum(b.discount_paise for b in bills)
    total_tax_paise = sum(b.tax_paise for b in bills)
    grand_total_paise = sum(b.total_paise for b in bills)
    paid_total_paise = sum(b.amount_received_paise for b in bills)
    unpaid_total_paise = sum(b.balance_paise for b in bills)

    return ReportResultOut(
        start_date=start_date,
        end_date=end_date,
        bills=[serialize_bill(db, b) for b in bills],
        total_bills=len(bills),
        total_room_revenue=paise_to_rupees(total_room_paise),
        total_extra_charges=paise_to_rupees(total_extras_paise),
        total_discounts=paise_to_rupees(total_discounts_paise),
        total_tax=paise_to_rupees(total_tax_paise),
        grand_total=paise_to_rupees(grand_total_paise),
        paid_total=paise_to_rupees(paid_total_paise),
        unpaid_total=paise_to_rupees(unpaid_total_paise),
    )
