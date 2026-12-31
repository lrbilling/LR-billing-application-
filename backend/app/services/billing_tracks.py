"""
Separate storage & Admin-only reporting for Billing vs Non-Bill (GST = 0) stays.

Two separate paths:
- Regular Billing stays (`booking_type == 'billing'`) -> stored in `billing_records` (with GST)
- Non-Bill stays (`booking_type in ('non_bill', 'non_chargeable')`) -> stored in `non_billing_records`
  (same room price, extra charges, discount, total, payments & balance; GST ALWAYS 0).
"""

from datetime import date, datetime, timezone
from decimal import Decimal
from io import BytesIO
from typing import Literal, Optional
import uuid

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import Bill, BillingRecord, Booking, BookingRoom, NonBillingRecord
from app.services.availability import booking_room_numbers_label, booking_room_type_label
from app.services.money import paise_to_rupees

TrackKind = Literal["billing", "non_bill"]


def is_non_bill_type(booking_type: Optional[str]) -> bool:
    return (booking_type or "").strip().lower() in ("non_bill", "non_chargeable")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _source_label(booking: Booking) -> str:
    if booking.booked_through == "Other" and booking.booked_through_other:
        return f"Other: {booking.booked_through_other}"
    return booking.booked_through or "Walk-in"


def sync_booking_track_record(db: Session, booking: Booking) -> None:
    """
    Mirrors `booking` (and its `bill` if present) into EXACTLY ONE of:
    - `billing_records` (for regular Billing stays, with GST)
    - `non_billing_records` (for Non-Bill stays, with GST strictly 0)
    Removes any stale row from the opposite table if booking type changed.
    """
    loaded = (
        db.execute(
            select(Booking)
            .execution_options(populate_existing=True)
            .options(
                joinedload(Booking.guest),
                joinedload(Booking.room),
                joinedload(Booking.assigned_rooms).joinedload(BookingRoom.room),
                joinedload(Booking.bill).joinedload(Bill.extra_charges),
            )
            .where(Booking.id == booking.id)
        )
        .unique()
        .scalar_one_or_none()
    )
    if loaded is None:
        return

    bill = loaded.bill
    non_bill = is_non_bill_type(loaded.booking_type)
    nights = bill.nights if bill else max(1, (loaded.check_out_date - loaded.check_in_date).days)
    record_date = bill.invoice_date if bill else loaded.booking_date

    if bill:
        room_sub_p = bill.room_subtotal_paise
        extra_p = bill.extra_charges_paise
        disc_p = bill.discount_paise
        total_p = bill.total_paise
        recv_p = bill.amount_received_paise
        bal_p = bill.balance_paise
        pay_status = bill.payment_status
        tax_rate_bps = 0 if non_bill else bill.tax_rate_bps
        cgst_p = 0 if non_bill else bill.cgst_paise
        sgst_p = 0 if non_bill else bill.sgst_paise
        tax_p = 0 if non_bill else bill.tax_paise
        taxable_p = total_p if non_bill else bill.taxable_paise
    else:
        room_sub_p = loaded.agreed_total_paise if loaded.agreed_total_paise is not None else (nights * loaded.price_per_night_paise)
        extra_p = 0
        disc_p = 0
        total_p = room_sub_p
        recv_p = 0
        bal_p = total_p
        pay_status = "unpaid"
        tax_rate_bps = 0
        cgst_p = 0
        sgst_p = 0
        tax_p = 0
        taxable_p = total_p

    common_values = {
        "bill_id": bill.id if bill else None,
        "booking_code": loaded.booking_code,
        "invoice_number": bill.invoice_number if bill else None,
        "record_date": record_date,
        "check_in_date": loaded.check_in_date,
        "check_out_date": loaded.check_out_date,
        "nights": nights,
        "guest_name": loaded.guest.name if loaded.guest else "",
        "guest_phone": loaded.guest.phone if loaded.guest else "",
        "room_number": booking_room_numbers_label(loaded),
        "room_type": booking_room_type_label(loaded),
        "booked_through": _source_label(loaded),
        "booking_status": loaded.status,
        "room_subtotal_paise": room_sub_p,
        "extra_charges_paise": extra_p,
        "discount_paise": disc_p,
        "taxable_paise": taxable_p,
        "tax_rate_bps": tax_rate_bps,
        "cgst_paise": cgst_p,
        "sgst_paise": sgst_p,
        "tax_paise": tax_p,
        "total_paise": total_p,
        "amount_received_paise": recv_p,
        "balance_paise": bal_p,
        "payment_status": pay_status,
        "updated_at": _utc_now(),
    }

    existing_b = db.execute(
        select(BillingRecord).where(BillingRecord.booking_id == loaded.id)
    ).scalar_one_or_none()
    existing_nb = db.execute(
        select(NonBillingRecord).where(NonBillingRecord.booking_id == loaded.id)
    ).scalar_one_or_none()

    if non_bill:
        if existing_b is not None:
            db.delete(existing_b)
            db.flush()
        if existing_nb is None:
            existing_nb = NonBillingRecord(
                id=f"nbr-{uuid.uuid4().hex[:10]}",
                booking_id=loaded.id,
                reason=loaded.non_chargeable_reason,
                created_at=_utc_now(),
                **common_values,
            )
            db.add(existing_nb)
        else:
            for k, v in common_values.items():
                setattr(existing_nb, k, v)
            existing_nb.reason = loaded.non_chargeable_reason
    else:
        if existing_nb is not None:
            db.delete(existing_nb)
            db.flush()
        if existing_b is None:
            existing_b = BillingRecord(
                id=f"blr-{uuid.uuid4().hex[:10]}",
                booking_id=loaded.id,
                created_at=_utc_now(),
                **common_values,
            )
            db.add(existing_b)
        else:
            for k, v in common_values.items():
                setattr(existing_b, k, v)

    db.flush()


def backfill_all_billing_tracks(db: Session) -> dict[str, int]:
    """Idempotently populates `billing_records` and `non_billing_records` from existing bookings."""
    bookings = (
        db.execute(
            select(Booking).options(
                joinedload(Booking.guest),
                joinedload(Booking.room),
                joinedload(Booking.assigned_rooms).joinedload(BookingRoom.room),
                joinedload(Booking.bill).joinedload(Bill.extra_charges),
            )
        )
        .unique()
        .scalars()
        .all()
    )
    b_cnt = 0
    nb_cnt = 0
    for bk in bookings:
        sync_booking_track_record(db, bk)
        if is_non_bill_type(bk.booking_type):
            nb_cnt += 1
        else:
            b_cnt += 1
    db.commit()
    return {"billing": b_cnt, "non_bill": nb_cnt}


def _serialize_record(row: BillingRecord | NonBillingRecord, *, is_non_bill: bool) -> dict:
    return {
        "id": row.id,
        "bookingId": row.booking_id,
        "billId": row.bill_id,
        "bookingCode": row.booking_code,
        "invoiceNumber": row.invoice_number,
        "recordDate": row.record_date.isoformat(),
        "checkInDate": row.check_in_date.isoformat(),
        "checkOutDate": row.check_out_date.isoformat(),
        "nights": row.nights,
        "guestName": row.guest_name,
        "guestPhone": row.guest_phone,
        "roomNumber": row.room_number,
        "roomType": row.room_type,
        "bookedThrough": row.booked_through,
        "bookingStatus": row.booking_status,
        "roomSubtotal": str(paise_to_rupees(row.room_subtotal_paise)),
        "extraCharges": str(paise_to_rupees(row.extra_charges_paise)),
        "discount": str(paise_to_rupees(row.discount_paise)),
        "taxableAmount": str(paise_to_rupees(row.taxable_paise)),
        "taxRate": f"{Decimal(row.tax_rate_bps) / Decimal('100'):.2f}",
        "cgstAmount": str(paise_to_rupees(row.cgst_paise)),
        "sgstAmount": str(paise_to_rupees(row.sgst_paise)),
        "taxAmount": str(paise_to_rupees(row.tax_paise)),
        "totalAmount": str(paise_to_rupees(row.total_paise)),
        "amountReceived": str(paise_to_rupees(row.amount_received_paise)),
        "balance": str(paise_to_rupees(row.balance_paise)),
        "paymentStatus": row.payment_status,
        "reason": getattr(row, "reason", None) if is_non_bill else None,
        "updatedAt": row.updated_at.isoformat() if row.updated_at else None,
    }


def query_track_records(
    db: Session,
    track: TrackKind,
    *,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> dict:
    model = NonBillingRecord if track == "non_bill" else BillingRecord
    stmt = select(model).where(model.booking_status.notin_(["cancelled", "no_show"]))
    if start_date:
        stmt = stmt.where(model.check_out_date >= start_date)
    if end_date:
        stmt = stmt.where(model.check_in_date <= end_date)
    rows = list(
        db.execute(stmt.order_by(model.check_in_date.desc(), model.booking_code.desc()))
        .scalars()
        .all()
    )

    t_room = sum(r.room_subtotal_paise for r in rows)
    t_extra = sum(r.extra_charges_paise for r in rows)
    t_disc = sum(r.discount_paise for r in rows)
    t_taxable = sum(r.taxable_paise for r in rows)
    t_cgst = sum(r.cgst_paise for r in rows)
    t_sgst = sum(r.sgst_paise for r in rows)
    t_tax = sum(r.tax_paise for r in rows)
    t_total = sum(r.total_paise for r in rows)
    t_recv = sum(r.amount_received_paise for r in rows)
    t_bal = sum(r.balance_paise for r in rows)

    return {
        "track": track,
        "startDate": start_date.isoformat() if start_date else None,
        "endDate": end_date.isoformat() if end_date else None,
        "count": len(rows),
        "records": [_serialize_record(r, is_non_bill=(track == "non_bill")) for r in rows],
        "totals": {
            "roomSubtotal": str(paise_to_rupees(t_room)),
            "extraCharges": str(paise_to_rupees(t_extra)),
            "discount": str(paise_to_rupees(t_disc)),
            "taxableAmount": str(paise_to_rupees(t_taxable)),
            "cgstAmount": str(paise_to_rupees(t_cgst)),
            "sgstAmount": str(paise_to_rupees(t_sgst)),
            "taxAmount": str(paise_to_rupees(t_tax)),
            "totalAmount": str(paise_to_rupees(t_total)),
            "amountReceived": str(paise_to_rupees(t_recv)),
            "balance": str(paise_to_rupees(t_bal)),
        },
    }


def generate_track_xlsx(data: dict) -> bytes:
    track: str = data["track"]
    is_non_bill = track == "non_bill"
    wb = Workbook()
    ws = wb.active
    ws.title = "Non-Bill (GST 0%)" if is_non_bill else "Billing"

    header_fill = PatternFill(
        start_color=("FEF3C7" if is_non_bill else "E6F4F1"),
        end_color=("FEF3C7" if is_non_bill else "E6F4F1"),
        fill_type="solid",
    )
    header_font = Font(bold=True, color="0F172A")

    headers = [
        "Invoice No.",
        "Booking Code",
        "Check-in",
        "Check-out",
        "Days",
        "Guest Name",
        "Phone",
        "Room",
        "Room Type",
        "Source",
        "Room Subtotal (INR)",
        "Extra Charges (INR)",
        "Discount (INR)",
        "Taxable (INR)",
        "GST %",
        "Included GST Amount (INR)",
        "CGST (INR)",
        "SGST (INR)",
        "Total (INR)",
        "Received (INR)",
        "Balance (INR)",
        "Payment Status",
    ]
    if is_non_bill:
        headers.append("Reason / Notes")
    ws.append(headers)
    for c in ws[1]:
        c.font = header_font
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center")

    for rec in data["records"]:
        row_vals = [
            rec["invoiceNumber"] or "",
            rec["bookingCode"],
            rec["checkInDate"],
            rec["checkOutDate"],
            rec["nights"],
            rec["guestName"],
            rec["guestPhone"],
            rec["roomNumber"],
            rec["roomType"],
            rec["bookedThrough"],
            Decimal(rec["roomSubtotal"]),
            Decimal(rec["extraCharges"]),
            Decimal(rec["discount"]),
            Decimal(rec["taxableAmount"]),
            Decimal(rec["taxRate"]),
            Decimal(rec["taxAmount"]),
            Decimal(rec["cgstAmount"]),
            Decimal(rec["sgstAmount"]),
            Decimal(rec["totalAmount"]),
            Decimal(rec["amountReceived"]),
            Decimal(rec["balance"]),
            rec["paymentStatus"],
        ]
        if is_non_bill:
            row_vals.append(rec.get("reason") or "")
        ws.append(row_vals)

    totals = data["totals"]
    tot_row = [
        "TOTAL",
        f"{data['count']} records",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        Decimal(totals["roomSubtotal"]),
        Decimal(totals["extraCharges"]),
        Decimal(totals["discount"]),
        Decimal(totals["taxableAmount"]),
        Decimal("0.00") if is_non_bill else "",
        Decimal(totals["taxAmount"]),
        Decimal(totals["cgstAmount"]),
        Decimal(totals["sgstAmount"]),
        Decimal(totals["totalAmount"]),
        Decimal(totals["amountReceived"]),
        Decimal(totals["balance"]),
        "",
    ]
    if is_non_bill:
        tot_row.append("")
    ws.append(tot_row)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=ws.max_row, column=col_idx)
        cell.font = Font(bold=True)
        cell.fill = header_fill

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
