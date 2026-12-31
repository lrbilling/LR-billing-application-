from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    sessions: Mapped[list["UserSession"]] = relationship(
        "UserSession", back_populates="user", cascade="all, delete-orphan"
    )


class UserSession(Base):
    """Server-side opaque session table. Stores SHA-256 hash of cookie token only."""

    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)

    user: Mapped["User"] = relationship("User", back_populates="sessions")


class Room(Base):
    __tablename__ = "rooms"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    # Stored strictly as integer paise (e.g., ₹2,200.00 -> 220000). Never float.
    price_per_night_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    floor: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    bookings: Mapped[list["Booking"]] = relationship("Booking", back_populates="room")
    maintenances: Mapped[list["RoomMaintenance"]] = relationship(
        "RoomMaintenance", back_populates="room"
    )


class RoomMaintenance(Base):
    """
    Tracks room maintenance blocks.
    - status: 'open' | 'fixed' | 'cancelled'
    - expected_ready_date = NULL blocks all nights from start_date onward until marked fixed.
    - If expected_ready_date has passed and status is still 'open', room stays blocked until fixed.
    - expense_id is UNIQUE so retries on 'Mark as Fixed' can never create duplicate Expenses rows.
    """

    __tablename__ = "room_maintenances"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    room_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("rooms.id"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open", index=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    expected_ready_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    fixed_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    issue_description: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    expense_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("expenses.id"), unique=True, nullable=True
    )
    created_by_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id"), nullable=False
    )
    created_by_name: Mapped[str] = mapped_column(String(120), nullable=False)
    fixed_by_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id"), nullable=True
    )
    fixed_by_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    fixed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


    room: Mapped["Room"] = relationship("Room", back_populates="maintenances")
    expense: Mapped[Optional["Expense"]] = relationship("Expense")


class Guest(Base):
    """Privacy rule: never store Aadhaar numbers, government ID numbers, or ID scans."""

    __tablename__ = "guests"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    phone: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    phone_digits: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    gstin: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    # male | female | other | not_specified
    gender: Mapped[str] = mapped_column(String(20), default="not_specified", nullable=False)
    created_at: Mapped[date] = mapped_column(Date, nullable=False)

    bookings: Mapped[list["Booking"]] = relationship("Booking", back_populates="guest")


class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    booking_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    booking_date: Mapped[date] = mapped_column(Date, nullable=False, default=date.today, index=True)
    # reservation (unassigned phone hold) | walk_in (assigned room numbers)
    booking_mode: Mapped[str] = mapped_column(String(20), default="walk_in", nullable=False, index=True)
    # Nullable so phone reservations do not hold a specific room number until check-in.
    room_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("rooms.id"), nullable=True, index=True
    )
    room_type: Mapped[str] = mapped_column(String(32), default="2 Bedroom", nullable=False, index=True)
    num_rooms: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    agreed_total_paise: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    guest_id: Mapped[str] = mapped_column(String(64), ForeignKey("guests.id"), nullable=False, index=True)
    guest_gstin: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    # male | female | other | not_specified
    gender: Mapped[str] = mapped_column(String(20), default="not_specified", nullable=False)
    num_persons: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    id_checked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    check_in_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    check_in_time: Mapped[str] = mapped_column(String(5), default="12:00", nullable=False)
    check_out_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    check_out_time: Mapped[str] = mapped_column(String(5), default="11:00", nullable=False)
    actual_check_out_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    actual_check_out_time: Mapped[Optional[str]] = mapped_column(String(5), nullable=True)
    booked_through: Mapped[str] = mapped_column(String(64), default="Walk-in", nullable=False, index=True)
    booked_through_other: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    # billing | non_chargeable
    booking_type: Mapped[str] = mapped_column(String(24), default="billing", nullable=False, index=True)
    non_chargeable_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # pending | approved | rejected (used when booking_type == 'non_chargeable')
    nc_approval_status: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    nc_approved_by_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    nc_approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Cancellation audit metadata (no hard deletes allowed)
    cancellation_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    cancelled_by_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Snapshot of GST-inclusive price per night in integer paise at booking time.
    price_per_night_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="reserved", nullable=False, index=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


    room: Mapped[Optional["Room"]] = relationship("Room", back_populates="bookings")
    guest: Mapped["Guest"] = relationship("Guest", back_populates="bookings")
    bill: Mapped[Optional["Bill"]] = relationship(
        "Bill", back_populates="booking", uselist=False, cascade="all, delete-orphan"
    )
    assigned_rooms: Mapped[list["BookingRoom"]] = relationship(
        "BookingRoom",
        back_populates="booking",
        cascade="all, delete-orphan",
    )
    payments: Mapped[list["BookingPayment"]] = relationship(
        "BookingPayment",
        back_populates="booking",
        cascade="all, delete-orphan",
        order_by="BookingPayment.payment_date, BookingPayment.created_at",
    )
    reservation_room_types: Mapped[list["ReservationRoomType"]] = relationship(
        "ReservationRoomType",
        back_populates="booking",
        cascade="all, delete-orphan",
        order_by="ReservationRoomType.room_type",
    )
    stay_extensions: Mapped[list["StayExtension"]] = relationship(
        "StayExtension",
        back_populates="booking",
        cascade="all, delete-orphan",
        order_by="StayExtension.created_at.desc()",
    )


class StayExtension(Base):
    """Audit history of every stay extension performed for a checked-in booking."""

    __tablename__ = "stay_extensions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    booking_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    previous_check_out_date: Mapped[date] = mapped_column(Date, nullable=False)
    previous_check_out_time: Mapped[str] = mapped_column(String(5), nullable=False)
    new_check_out_date: Mapped[date] = mapped_column(Date, nullable=False)
    new_check_out_time: Mapped[str] = mapped_column(String(5), nullable=False)
    extra_nights: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    previous_room_numbers: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    new_room_numbers: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    room_changed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    previous_total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    new_total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    extended_by_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    extended_by_name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    booking: Mapped["Booking"] = relationship("Booking", back_populates="stay_extensions")


class ReservationRoomType(Base):
    """Unassigned reservation room counts per room type (allows multi-type reservations without assigning room numbers)."""

    __tablename__ = "reservation_room_types"
    __table_args__ = (UniqueConstraint("booking_id", "room_type", name="uq_res_booking_room_type"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    booking_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    room_type: Mapped[str] = mapped_column(String(32), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    booking: Mapped["Booking"] = relationship("Booking", back_populates="reservation_room_types")


class BookingRoom(Base):
    """Join table assigning one or more specific rooms to a walk-in / checked-in booking."""

    __tablename__ = "booking_rooms"
    __table_args__ = (UniqueConstraint("booking_id", "room_id", name="uq_booking_room"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    booking_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    room_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("rooms.id"), nullable=False, index=True
    )
    # Snapshot of room's GST-inclusive price per night in integer paise at assignment time.
    price_per_night_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)

    booking: Mapped["Booking"] = relationship("Booking", back_populates="assigned_rooms")
    room: Mapped["Room"] = relationship("Room")


class BookingPayment(Base):
    """Audit log of reservation advances and advance refunds (stored strictly as integer paise)."""

    __tablename__ = "booking_payments"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    booking_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # advance | refund
    entry_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    payment_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    # cash | upi | card | bank_transfer | other
    payment_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    recorded_by_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    booking: Mapped["Booking"] = relationship("Booking", back_populates="payments")


class Bill(Base):
    """All monetary amounts stored as INTEGER paise; tax rate as integer basis points (5% = 500)."""

    __tablename__ = "bills"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    invoice_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    booking_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("bookings.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    place_of_supply: Mapped[str] = mapped_column(String(120), nullable=False, default="Tamil Nadu")
    nights: Mapped[int] = mapped_column(Integer, nullable=False)
    room_price_per_night_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    room_subtotal_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    extra_charges_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    discount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    taxable_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Basis points: 5% = 500, 2.5% = 250, 12% = 1200, 18% = 1800
    tax_rate_bps: Mapped[int] = mapped_column(Integer, nullable=False, default=500)
    cgst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sgst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    tax_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    amount_received_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    balance_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    payment_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unpaid")
    paid_at: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    booking: Mapped["Booking"] = relationship("Booking", back_populates="bill")
    extra_charges: Mapped[list["BillExtraCharge"]] = relationship(
        "BillExtraCharge",
        back_populates="bill",
        cascade="all, delete-orphan",
        order_by="BillExtraCharge.id",
    )


class BillExtraCharge(Base):
    __tablename__ = "bill_extra_charges"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    bill_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("bills.id", ondelete="CASCADE"), nullable=False, index=True
    )
    description: Mapped[str] = mapped_column(String(200), nullable=False)
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sac: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)

    bill: Mapped["Bill"] = relationship("Bill", back_populates="extra_charges")


class InvoiceSequence(Base):
    """Per-financial-year monotonically increasing sequence."""

    __tablename__ = "invoice_sequences"

    financial_year: Mapped[str] = mapped_column(String(16), primary_key=True)
    next_seq: Mapped[int] = mapped_column(Integer, nullable=False)


class UsedInvoiceNumber(Base):
    """Permanent registry of allocated invoice numbers so numbers never repeat after deletions."""

    __tablename__ = "used_invoice_numbers"

    invoice_number: Mapped[str] = mapped_column(String(32), primary_key=True)
    financial_year: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    allocated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class HotelSettings(Base):
    __tablename__ = "hotel_settings"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default="default")
    hotel_name: Mapped[str] = mapped_column(String(160), nullable=False)
    tagline: Mapped[str] = mapped_column(String(200), nullable=False)
    hotel_pan: Mapped[str] = mapped_column(String(32), nullable=False)
    hotel_gstin: Mapped[str] = mapped_column(String(32), nullable=False)
    hotel_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    hotel_email: Mapped[str] = mapped_column(String(160), nullable=False)
    hotel_address: Mapped[str] = mapped_column(Text, nullable=False)
    place_of_supply: Mapped[str] = mapped_column(String(120), nullable=False)
    logo_url: Mapped[str] = mapped_column(String(255), nullable=False)
    signature_url: Mapped[str] = mapped_column(String(255), nullable=False)
    invoice_terms_json: Mapped[str] = mapped_column(Text, nullable=False)
    booking_sources_json: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default='["Walk-in", "Booking.com", "MakeMyTrip", "Goibibo", "Agoda", "Other"]',
    )
    default_tax_rate_bps: Mapped[int] = mapped_column(Integer, nullable=False, default=500)


class AuditLog(Base):
    """
    Append-only audit trail.
    Never store passwords, session cookies, ID photos, raw OCR text, or Aadhaar numbers.
    """

    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )
    actor_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    actor_username: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(16), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    entity_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    details_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


class SheetsSyncQueue(Base):
    """Offline retry queue for Google Sheets sync (SQLite stays primary)."""

    __tablename__ = "sheets_sync_queue"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    booking_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # pending | synced | failed
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    next_retry_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )



class MonthlyAuditRun(Base):
    """Tracks sent month-end audit emails so missed runs catch up on next startup without duplicates."""

    __tablename__ = "monthly_audit_runs"

    year_month: Mapped[str] = mapped_column(String(7), primary_key=True)  # e.g. 2026-11
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # sent | failed
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    triggered_by: Mapped[str] = mapped_column(String(32), default="scheduler", nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class AuditorReport(Base):
    """Persisted auditor report run with summary, validation snapshot, and approval lifecycle."""

    __tablename__ = "auditor_reports"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    report_code: Mapped[str] = mapped_column(String(48), unique=True, nullable=False, index=True)
    report_type: Mapped[str] = mapped_column(String(24), nullable=False, default="manual")
    year_month: Mapped[Optional[str]] = mapped_column(String(7), nullable=True, index=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending_approval", index=True)
    triggered_by: Mapped[str] = mapped_column(String(64), nullable=False, default="admin")
    approved_by_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    rejected_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    billing_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    excluded_nc_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_taxable_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_cgst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_sgst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_revenue_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    late_checkout_total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    validation_ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    validation_issues_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    excluded_nc_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    excel_filename: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    excel_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


    events: Mapped[list["ReportEvent"]] = relationship(
        "ReportEvent",
        back_populates="report",
        cascade="all, delete-orphan",
        order_by="ReportEvent.created_at",
    )


class ReportEvent(Base):
    """Chronological timeline entry for an auditor report."""

    __tablename__ = "report_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    report_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("auditor_reports.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    report: Mapped["AuditorReport"] = relationship("AuditorReport", back_populates="events")


class MockEmail(Base):
    """Local development mock email inbox (never sends externally)."""

    __tablename__ = "mock_emails"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    report_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("auditor_reports.id", ondelete="SET NULL"), nullable=True, index=True
    )
    recipient: Mapped[str] = mapped_column(String(160), nullable=False)
    subject: Mapped[str] = mapped_column(String(240), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    attachment_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    attachment_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="delivered")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class AdminNotification(Base):
    """Admin-only bell notification and login popup queue."""

    __tablename__ = "admin_notifications"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    link_url: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    show_popup: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    popup_dismissed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class AppNotification(Base):
    """Short activity notifications for Staff (Receptionist) and Admin (last 5 hours shown)."""

    __tablename__ = "app_notifications"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    icon: Mapped[str] = mapped_column(String(32), nullable=False, default="info")
    message: Mapped[str] = mapped_column(String(240), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    link_url: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    is_admin_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    actor_user_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )


class AppNotificationRead(Base):
    """Per-user read markers so 'Mark all as read' is independent for each Staff/Admin user."""

    __tablename__ = "app_notification_reads"

    notification_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("app_notifications.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class AppNotificationClear(Base):
    """Per-user cleared/hidden markers, kept strictly separate from read status."""

    __tablename__ = "app_notification_clears"

    notification_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("app_notifications.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    cleared_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ExpenseCategory(Base):
    """Reuses existing expense_categories table with additive Staff permission columns."""

    __tablename__ = "expense_categories"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default="operating")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    allow_staff: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class Expense(Base):
    """Reuses existing expenses table with additive verification, locking, and room-scope fields."""

    __tablename__ = "expenses"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    expense_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    expense_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    category_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("expense_categories.id"), nullable=False, index=True
    )
    room_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("rooms.id"), nullable=True, index=True
    )
    room_scope: Mapped[str] = mapped_column(String(20), nullable=False, default="general")
    custom_type: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    vendor_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    payment_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="cash")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active", index=True)
    verification_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="pending", index=True
    )
    is_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    verified_by_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    return_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    returned_by_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    returned_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    void_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    voided_by_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    voided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id"), nullable=False, index=True
    )
    created_by_name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_by_role: Mapped[str] = mapped_column(String(16), nullable=False, default="staff")
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fixed_asset_details_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


    category: Mapped["ExpenseCategory"] = relationship("ExpenseCategory")
    room: Mapped[Optional["Room"]] = relationship("Room")
    expense_rooms: Mapped[list["ExpenseRoom"]] = relationship(
        "ExpenseRoom",
        back_populates="expense",
        cascade="all, delete-orphan",
    )
    receipts: Mapped[list["ExpenseReceipt"]] = relationship(
        "ExpenseReceipt",
        back_populates="expense",
        cascade="all, delete-orphan",
        order_by="ExpenseReceipt.created_at",
    )
    events: Mapped[list["ExpenseEvent"]] = relationship(
        "ExpenseEvent",
        back_populates="expense",
        cascade="all, delete-orphan",
        order_by="ExpenseEvent.created_at",
    )


class ExpenseRoom(Base):
    """Join table linking one expense to one or more existing rooms (read-only room ref)."""

    __tablename__ = "expense_rooms"
    __table_args__ = (UniqueConstraint("expense_id", "room_id", name="uq_expense_room"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    expense_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("expenses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    room_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("rooms.id"), nullable=False, index=True
    )

    expense: Mapped["Expense"] = relationship("Expense", back_populates="expense_rooms")
    room: Mapped["Room"] = relationship("Room")


class ExpenseReceipt(Base):
    """Reuses existing expense_receipts table with additive history tracking."""

    __tablename__ = "expense_receipts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    expense_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("expenses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    stored_filename: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    original_filename: Mapped[str] = mapped_column(String(240), nullable=False)
    content_type: Mapped[str] = mapped_column(String(80), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    uploaded_by_id: Mapped[str] = mapped_column(String(64), nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    replaced_by_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    removed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    removed_by_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    expense: Mapped["Expense"] = relationship("Expense", back_populates="receipts")


class ExpenseEvent(Base):
    """Immutable audit timeline for every expense change."""

    __tablename__ = "expense_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    expense_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("expenses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_name: Mapped[str] = mapped_column(String(120), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(16), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    expense: Mapped["Expense"] = relationship("Expense", back_populates="events")


class BillingRecord(Base):
    """Separate storage table for regular Billing stays (with GST)."""

    __tablename__ = "billing_records"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    booking_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("bookings.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    bill_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    booking_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    invoice_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)
    record_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    check_in_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    check_out_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    nights: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    guest_name: Mapped[str] = mapped_column(String(160), nullable=False)
    guest_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    room_number: Mapped[str] = mapped_column(String(120), nullable=False)
    room_type: Mapped[str] = mapped_column(String(64), nullable=False)
    booked_through: Mapped[str] = mapped_column(String(120), nullable=False, default="Walk-in")
    booking_status: Mapped[str] = mapped_column(String(24), nullable=False, default="checked_in")
    room_subtotal_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    extra_charges_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    discount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    taxable_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    tax_rate_bps: Mapped[int] = mapped_column(Integer, nullable=False, default=500)
    cgst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    sgst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    tax_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    amount_received_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    balance_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    payment_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unpaid")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )



class NonBillingRecord(Base):
    """Separate Admin-only storage table for Non-Bill stays (same amounts, GST ALWAYS 0)."""

    __tablename__ = "non_billing_records"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    booking_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("bookings.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    bill_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    booking_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    invoice_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)
    record_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    check_in_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    check_out_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    nights: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    guest_name: Mapped[str] = mapped_column(String(160), nullable=False)
    guest_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    room_number: Mapped[str] = mapped_column(String(120), nullable=False)
    room_type: Mapped[str] = mapped_column(String(64), nullable=False)
    booked_through: Mapped[str] = mapped_column(String(120), nullable=False, default="Walk-in")
    booking_status: Mapped[str] = mapped_column(String(24), nullable=False, default="checked_in")
    room_subtotal_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    extra_charges_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    discount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    taxable_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    tax_rate_bps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cgst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    sgst_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    tax_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    amount_received_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    balance_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    payment_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unpaid")
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class DataRetentionState(Base):
    """Tracks the date up to which historical data has been permanently archived & purged from Neon."""

    __tablename__ = "data_retention_state"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default="default")
    archived_up_to_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    last_purge_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_purge_year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    last_purge_size_bytes: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    last_purge_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_purge_summary_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class UserDashboardPref(Base):
    """Per-admin pinned analytics widget IDs displayed on the main Dashboard."""

    __tablename__ = "user_dashboard_prefs"

    user_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    pinned_widgets_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
