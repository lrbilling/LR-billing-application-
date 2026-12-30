import json
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from sqlalchemy import select
from sqlalchemy import text
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.migrations import DEFAULT_BOOKING_SOURCES_JSON
from app.services.billing_tracks import is_non_bill_type, sync_booking_track_record
from app.models import (
    Bill,
    BillExtraCharge,
    Booking,
    HotelSettings,
    InvoiceSequence,
    UsedInvoiceNumber,
)

RUPEE_QUANT = Decimal("0.01")
BPS_FACTOR = Decimal("100")
DEFAULT_STARTING_SEQ_BY_FY = {"2026-2027": 851}

DEFAULT_INVOICE_TERMS = [
    "Any damages caused by the guest to our property will be charged accordingly.",
    "Any stains in our cloths(such as bed sheet, blankets, pillow cover, etc., will be charged accordingly.",
    "Guests are requested to look after their valuable things carefully.",
]


def tax_rate_to_bps(rate: Decimal | str | int) -> int:
    if isinstance(rate, float):
        raise TypeError("Floats are not allowed for tax rates; pass Decimal, int, or str.")
    dec = rate if isinstance(rate, Decimal) else Decimal(str(rate))
    if dec < 0 or dec > 100:
        raise ValueError("Tax rate must be between 0% and 100%.")
    return int((dec * BPS_FACTOR).to_integral_exact(rounding=ROUND_HALF_UP))


def bps_to_tax_rate(bps: int) -> Decimal:
    return (Decimal(bps) / BPS_FACTOR).quantize(RUPEE_QUANT, rounding=ROUND_HALF_UP)


def compute_inclusive_bill_paise(
    *,
    nights: int,
    room_price_per_night_paise: int,
    extra_charges_paise: list[int],
    discount_paise: int,
    tax_rate_bps: int,
) -> dict[str, int]:
    """
    GST-inclusive calculation using strictly integer paise and Decimal (ROUND_HALF_UP):
    - Total = price * nights + extra charges - discount
    - CGST = SGST = round(Total * rate / (100 + rate) / 2, 2)
    - Taxable Amount = Total - CGST - SGST

    Check: 1 night @ 220000 paise (₹2,200), 500 bps (5%):
    - total_paise = 220000
    - cgst_paise = 5238 (₹52.38)
    - sgst_paise = 5238 (₹52.38)
    - tax_paise = 10476 (₹104.76)
    - taxable_paise = 209524 (₹2,095.24)
    """
    safe_nights = max(1, nights)
    room_subtotal_paise = safe_nights * room_price_per_night_paise
    extras_total_paise = sum(max(0, amt) for amt in extra_charges_paise)
    gross_paise = room_subtotal_paise + extras_total_paise
    clamped_discount_paise = max(0, min(discount_paise, gross_paise))
    total_paise = gross_paise - clamped_discount_paise

    safe_bps = max(0, min(10000, tax_rate_bps))
    if safe_bps > 0 and total_paise > 0:
        rate_dec = Decimal(safe_bps) / BPS_FACTOR
        total_rupees = Decimal(total_paise) / Decimal("100")
        half_tax_rupees = (
            total_rupees * rate_dec / (Decimal("100") + rate_dec) / Decimal("2")
        ).quantize(RUPEE_QUANT, rounding=ROUND_HALF_UP)
        half_tax_paise = int((half_tax_rupees * Decimal("100")).to_integral_exact())
    else:
        half_tax_paise = 0

    cgst_paise = half_tax_paise
    sgst_paise = half_tax_paise
    tax_paise = cgst_paise + sgst_paise
    taxable_paise = total_paise - tax_paise

    return {
        "nights": safe_nights,
        "room_subtotal_paise": room_subtotal_paise,
        "extra_charges_paise": extras_total_paise,
        "discount_paise": clamped_discount_paise,
        "taxable_paise": taxable_paise,
        "tax_rate_bps": safe_bps,
        "cgst_paise": cgst_paise,
        "sgst_paise": sgst_paise,
        "tax_paise": tax_paise,
        "total_paise": total_paise,
    }


def get_financial_year(target_date: date) -> str:
    """April–March Indian financial year label (e.g., 2026-12-26 -> '2026-2027')."""
    if target_date.month >= 4:
        return f"{target_date.year}-{target_date.year + 1}"
    return f"{target_date.year - 1}-{target_date.year}"


def allocate_invoice_number(db: Session, invoice_date: date) -> str:
    """
    Allocates a unique financial-year invoice number (e.g. 2026-2027/851).
    Uses a PostgreSQL transaction-scoped advisory lock + row lock on invoice_sequences
    and checks the permanent used_invoice_numbers table so numbers never repeat.
    """
    bind = db.get_bind()
    if bind is not None and str(bind.url).startswith("postgresql"):
        db.execute(text("SELECT pg_advisory_xact_lock(74291048322)"))

    fy = get_financial_year(invoice_date)
    seq_row = db.get(InvoiceSequence, fy)
    if not seq_row:
        start_seq = DEFAULT_STARTING_SEQ_BY_FY.get(fy, 1)
        seq_row = InvoiceSequence(financial_year=fy, next_seq=start_seq)
        db.add(seq_row)
        db.flush()

    candidate_num = seq_row.next_seq
    candidate_str = f"{fy}/{candidate_num}"
    while db.get(UsedInvoiceNumber, candidate_str) is not None:
        candidate_num += 1
        candidate_str = f"{fy}/{candidate_num}"

    seq_row.next_seq = candidate_num + 1
    db.add(
        UsedInvoiceNumber(
            invoice_number=candidate_str,
            financial_year=fy,
            allocated_at=datetime.now(timezone.utc),
        )
    )
    db.flush()
    return candidate_str


def ensure_default_settings(db: Session) -> HotelSettings:
    row = db.get(HotelSettings, "default")
    if row:
        return row
    row = HotelSettings(
        id="default",
        hotel_name="L. R RESIDENCY",
        tagline="WHERE COMFORT MEETS HOSPITALITY",
        hotel_pan="CDZPJ4834M",
        hotel_gstin="33CDZPJ4834M1ZT",
        hotel_phone="9445111360",
        hotel_email="residency.lr@gmail.com",
        hotel_address="7ab, C. N. Annadurai Street, Kanchipuram., Kanchipuram, Tamil Nadu, 631502",
        place_of_supply="Tamil Nadu",
        logo_url="./assets/logo-placeholder.svg",
        signature_url="./assets/signature-placeholder.svg",
        invoice_terms_json=json.dumps(DEFAULT_INVOICE_TERMS),
        booking_sources_json=DEFAULT_BOOKING_SOURCES_JSON,
        default_tax_rate_bps=tax_rate_to_bps(settings.default_tax_rate),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def create_bill_for_booking(
    db: Session,
    booking: Booking,
    invoice_date: Optional[date] = None,
    initial_received_paise: int = 0,
) -> Bill:
    hotel_settings = ensure_default_settings(db)
    inv_date = invoice_date or date.today()
    nights = max(1, (booking.check_out_date - booking.check_in_date).days)
    is_non_bill = is_non_bill_type(booking.booking_type)
    # Non-Bill keeps the exact same room price, extras, discount, total, and payments —
    # ONLY GST is forced to zero (tax_rate_bps=0, cgst=0, sgst=0, tax=0).
    effective_tax_bps = 0 if is_non_bill else hotel_settings.default_tax_rate_bps
    amounts = compute_inclusive_bill_paise(
        nights=nights,
        room_price_per_night_paise=booking.price_per_night_paise,
        extra_charges_paise=[],
        discount_paise=0,
        tax_rate_bps=effective_tax_bps,
    )
    received_paise = max(0, min(initial_received_paise, amounts["total_paise"]))
    balance_paise = max(0, amounts["total_paise"] - received_paise)
    pay_status = "paid" if balance_paise == 0 and amounts["total_paise"] > 0 else "unpaid"
    invoice_number = allocate_invoice_number(db, inv_date)

    bill = Bill(
        id=f"bill-{uuid.uuid4().hex[:10]}",
        invoice_number=invoice_number,
        invoice_date=inv_date,
        booking_id=booking.id,
        place_of_supply=hotel_settings.place_of_supply,
        room_price_per_night_paise=booking.price_per_night_paise,
        **amounts,
        amount_received_paise=received_paise,
        balance_paise=balance_paise,
        payment_status=pay_status,
        paid_at=inv_date if pay_status == "paid" else None,
        updated_at=datetime.now(timezone.utc),
    )
    db.add(bill)
    db.flush()
    sync_booking_track_record(db, booking)
    return bill


def sync_bill_for_booking_dates(db: Session, booking: Booking) -> Bill:
    bill = db.execute(
        select(Bill).options(joinedload(Bill.extra_charges)).where(Bill.booking_id == booking.id)
    ).unique().scalar_one_or_none()
    if not bill:
        return create_bill_for_booking(db, booking)

    nights = max(1, (booking.check_out_date - booking.check_in_date).days)
    is_non_bill = is_non_bill_type(booking.booking_type)
    hotel_settings = ensure_default_settings(db)
    effective_tax_bps = (
        0
        if is_non_bill
        else (bill.tax_rate_bps if bill.tax_rate_bps > 0 else hotel_settings.default_tax_rate_bps)
    )

    amounts = compute_inclusive_bill_paise(
        nights=nights,
        room_price_per_night_paise=booking.price_per_night_paise,
        extra_charges_paise=[c.amount_paise for c in bill.extra_charges],
        discount_paise=bill.discount_paise,
        tax_rate_bps=effective_tax_bps,
    )
    bill.room_price_per_night_paise = booking.price_per_night_paise
    for key, val in amounts.items():
        setattr(bill, key, val)

    if bill.payment_status == "paid":
        bill.amount_received_paise = bill.total_paise
    else:
        bill.amount_received_paise = min(bill.amount_received_paise, bill.total_paise)
    bill.balance_paise = max(0, bill.total_paise - bill.amount_received_paise)
    bill.payment_status = "paid" if bill.balance_paise == 0 and bill.total_paise > 0 else "unpaid"
    bill.updated_at = datetime.now(timezone.utc)
    db.flush()
    sync_booking_track_record(db, booking)
    return bill


def compute_guest_previous_balance_paise(db: Session, target_bill: Bill) -> int:
    """Sum of unpaid balances on earlier non-cancelled bills belonging to the same guest."""
    guest_id = target_bill.booking.guest_id
    stmt = (
        select(Bill)
        .join(Booking, Bill.booking_id == Booking.id)
        .where(
            Booking.guest_id == guest_id,
            Booking.status.notin_(["cancelled", "no_show"]),
            Bill.id != target_bill.id,
            Bill.balance_paise > 0,
        )
    )
    others = db.execute(stmt).scalars().all()
    prev_total = 0
    for other in others:
        if other.invoice_date < target_bill.invoice_date or (
            other.invoice_date == target_bill.invoice_date
            and other.invoice_number < target_bill.invoice_number
        ):
            prev_total += other.balance_paise
    return prev_total
