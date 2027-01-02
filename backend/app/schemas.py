import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, Optional

import phonenumbers
from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator
from pydantic.alias_generators import to_camel

UserRole = Literal["admin", "staff"]
RoomType = Literal["2 Bedroom", "3 Bedroom"]
RoomStatus = Literal["available", "occupied", "reserved", "maintenance"]
BookingStatus = Literal["reserved", "checked_in", "checked_out", "cancelled", "no_show"]
BookingMode = Literal["reservation", "walk_in"]
PaymentStatus = Literal["paid", "unpaid"]
PaymentEntryType = Literal["advance", "refund"]
PaymentMode = Literal["cash", "upi", "card", "bank_transfer", "other"]
Gender = Literal["male", "female", "other", "not_specified"]
BookingType = Literal["billing", "non_bill", "non_chargeable"]
NcApprovalStatus = Literal["pending", "approved", "rejected"]

_TIME_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class CamelModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )


def normalize_phone(raw: str) -> str:
    return "".join(ch for ch in raw if ch.isdigit() or ch == "+").strip()


def phone_digits_only(raw: str) -> str:
    return "".join(ch for ch in raw if ch.isdigit())


def phone_lookup_candidates(raw: str) -> list[str]:
    """
    Returns normalized digit candidates so lookup/upsert matches BOTH old 10-digit
    Indian numbers (e.g. '9876543210') and new E.164 international numbers ('919876543210')
    without rewriting or deleting existing records.
    """
    cleaned = raw.strip().replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
    digits = phone_digits_only(cleaned)
    if not digits:
        return []

    candidates: list[str] = []

    def _add(val: str) -> None:
        if val and val not in candidates:
            candidates.append(val)

    _add(digits)

    # Indian shorthand matching (old 10-digit <-> +91 E.164)
    if cleaned.startswith("+91") and len(digits) == 12:
        _add(digits[2:])
    elif digits.startswith("91") and len(digits) == 12:
        _add(digits[2:])
    elif not cleaned.startswith("+") and len(digits) == 10:
        _add(f"91{digits}")

    try:
        parsed = phonenumbers.parse(cleaned, None if cleaned.startswith("+") else "IN")
        if phonenumbers.is_valid_number(parsed):
            e164_digits = phone_digits_only(
                phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
            )
            _add(e164_digits)
            if parsed.country_code == 91:
                _add(str(parsed.national_number))
    except phonenumbers.NumberParseException:
        pass

    return candidates


def validate_mobile_number(raw: str) -> str:
    """
    Validates phone numbers using phonenumbers (offline libphonenumber port):
    - With leading '+': validates against the number's country rules and returns E.164.
    - Without leading '+': validates as an Indian ('IN') number and returns E.164 (+91...).
    """
    cleaned = raw.strip().replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
    if not cleaned:
        raise ValueError("Mobile number is required.")

    default_region = None if cleaned.startswith("+") else "IN"
    try:
        parsed = phonenumbers.parse(cleaned, default_region)
    except phonenumbers.NumberParseException as exc:
        raise ValueError("Enter a valid phone number with country code.") from exc

    if not phonenumbers.is_valid_number(parsed):
        region_hint = phonenumbers.region_code_for_number(parsed)
        if region_hint:
            raise ValueError(f"Enter a valid phone number for {region_hint}.")
        raise ValueError("Enter a valid phone number for the selected country.")

    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def validate_hhmm(raw: str) -> str:
    val = raw.strip()
    if not _TIME_HHMM_RE.match(val):
        raise ValueError("Time must be in 24-hour HH:MM format (e.g. 12:00).")
    return val


def _fmt_dec(value: Decimal) -> str:
    return format(value, "f")


class LoginCredentials(CamelModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=256)


class UserOut(CamelModel):
    id: str
    username: str
    name: str
    role: UserRole


class RoomInput(CamelModel):
    number: str = Field(..., min_length=1, max_length=32)
    type: RoomType
    price_per_night: Decimal = Field(..., gt=0)
    floor: Optional[str] = Field(default=None, max_length=64)
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("number")
    @classmethod
    def strip_number(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Room number is required.")
        return trimmed


class RoomOut(CamelModel):
    id: str
    number: str
    type: RoomType
    price_per_night: Decimal
    status: RoomStatus
    floor: Optional[str] = None
    notes: Optional[str] = None

    @field_serializer("price_per_night")
    def serialize_price(self, value: Decimal) -> str:
        return _fmt_dec(value)


class GuestOut(CamelModel):
    id: str
    name: str
    phone: str
    address: Optional[str] = None
    gstin: Optional[str] = None
    gender: Gender = "not_specified"
    created_at: date


class BookingPaymentInput(CamelModel):
    entry_type: PaymentEntryType = "advance"
    amount: Decimal = Field(..., gt=0)
    payment_date: Optional[date] = None
    payment_mode: PaymentMode = "cash"
    notes: Optional[str] = Field(default=None, max_length=300)


class BookingPaymentOut(CamelModel):
    id: str
    booking_id: str
    entry_type: PaymentEntryType
    amount: Decimal
    payment_date: date
    payment_mode: PaymentMode
    notes: Optional[str] = None
    recorded_by_id: Optional[str] = None
    created_at: datetime

    @field_serializer("amount")
    def serialize_amount(self, value: Decimal) -> str:
        return _fmt_dec(value)


class RoomTypeCountInput(CamelModel):
    room_type: RoomType
    count: int = Field(..., ge=1, le=50)


class CreateReservationInput(CamelModel):
    guest_name: str = Field(..., min_length=1, max_length=160)
    guest_phone: str = Field(..., min_length=7, max_length=32)
    check_in_date: date
    check_out_date: date
    num_rooms: Optional[int] = Field(default=None, ge=1, le=50)
    room_type: Optional[RoomType] = None
    room_counts: Optional[list[RoomTypeCountInput]] = None
    agreed_total: Decimal = Field(..., ge=0)
    booked_through: str = Field(default="Phone call", min_length=1, max_length=64)
    booked_through_other: Optional[str] = Field(default=None, max_length=120)
    advance_amount: Optional[Decimal] = Field(default=None, ge=0)
    advance_date: Optional[date] = None
    advance_mode: Optional[PaymentMode] = "cash"
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("guest_name")
    @classmethod
    def strip_guest_name(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Guest name is required.")
        return trimmed

    @field_validator("guest_phone")
    @classmethod
    def check_phone(cls, value: str) -> str:
        return validate_mobile_number(value)


class UpdateReservationInput(CamelModel):
    guest_name: Optional[str] = Field(default=None, min_length=1, max_length=160)
    guest_phone: Optional[str] = Field(default=None, min_length=7, max_length=32)
    check_in_date: date
    check_out_date: date
    num_rooms: Optional[int] = Field(default=None, ge=1, le=50)
    room_type: Optional[RoomType] = None
    room_counts: Optional[list[RoomTypeCountInput]] = None
    agreed_total: Decimal = Field(..., ge=0)
    booked_through: Optional[str] = Field(default=None, min_length=1, max_length=64)
    booked_through_other: Optional[str] = Field(default=None, max_length=120)
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("guest_phone")
    @classmethod
    def check_optional_phone(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return validate_mobile_number(value)


class CreateBookingInput(CamelModel):
    booking_date: Optional[date] = None
    guest_name: str = Field(..., min_length=1, max_length=160)
    guest_phone: str = Field(..., min_length=7, max_length=32)
    guest_address: Optional[str] = Field(default=None, max_length=500)
    guest_gstin: Optional[str] = Field(default=None, max_length=32)
    gender: Gender = "not_specified"
    num_persons: int = Field(default=1, ge=1, le=50)
    id_checked: bool = False
    # Single legacy room_id OR multiple room_ids (walk-in supports multiple rooms per booking)
    room_id: Optional[str] = None
    room_ids: Optional[list[str]] = None
    check_in_date: date
    check_in_time: str = Field(default="12:00")
    check_out_date: date
    check_out_time: str = Field(default="11:00")
    booked_through: str = Field(default="Walk-in", min_length=1, max_length=64)
    booked_through_other: Optional[str] = Field(default=None, max_length=120)
    booking_type: BookingType = "billing"
    non_chargeable_reason: Optional[str] = Field(default=None, max_length=500)
    price_per_night_override: Optional[Decimal] = Field(default=None, gt=0)
    price_per_night_by_type: Optional[dict[str, Decimal]] = None
    advance_amount: Optional[Decimal] = Field(default=None, ge=0)
    advance_date: Optional[date] = None
    advance_mode: Optional[PaymentMode] = "cash"
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("guest_name")
    @classmethod
    def strip_guest_name(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Guest name is required.")
        return trimmed

    @field_validator("guest_phone")
    @classmethod
    def check_phone(cls, value: str) -> str:
        return validate_mobile_number(value)

    @field_validator("check_in_time", "check_out_time")
    @classmethod
    def check_time(cls, value: str) -> str:
        return validate_hhmm(value)

    @field_validator("booked_through")
    @classmethod
    def strip_source(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Booked through is required.")
        return trimmed


class ReservationCheckInInput(CamelModel):
    booking_date: Optional[date] = None
    guest_name: str = Field(..., min_length=1, max_length=160)
    guest_phone: str = Field(..., min_length=7, max_length=32)
    guest_address: Optional[str] = Field(default=None, max_length=500)
    guest_gstin: Optional[str] = Field(default=None, max_length=32)
    gender: Gender = "not_specified"
    num_persons: int = Field(default=1, ge=1, le=50)
    id_checked: bool = False
    room_ids: list[str] = Field(..., min_length=1)
    check_in_date: date
    check_in_time: str = Field(default="12:00")
    check_out_date: date
    check_out_time: str = Field(default="11:00")
    booked_through: str = Field(default="Walk-in", min_length=1, max_length=64)
    booked_through_other: Optional[str] = Field(default=None, max_length=120)
    booking_type: BookingType = "billing"
    non_chargeable_reason: Optional[str] = Field(default=None, max_length=500)
    price_per_night_override: Optional[Decimal] = Field(default=None, gt=0)
    price_per_night_by_type: Optional[dict[str, Decimal]] = None
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("guest_phone")
    @classmethod
    def check_phone(cls, value: str) -> str:
        return validate_mobile_number(value)

    @field_validator("check_in_time", "check_out_time")
    @classmethod
    def check_time(cls, value: str) -> str:
        return validate_hhmm(value)


class UpdateBookingDatesInput(CamelModel):
    booking_date: Optional[date] = None
    guest_name: Optional[str] = Field(default=None, min_length=1, max_length=160)
    guest_phone: Optional[str] = Field(default=None, min_length=7, max_length=32)
    guest_address: Optional[str] = Field(default=None, max_length=500)
    guest_gstin: Optional[str] = Field(default=None, max_length=32)
    check_in_date: date
    check_in_time: Optional[str] = None
    check_out_date: date
    check_out_time: Optional[str] = None
    gender: Optional[Gender] = None
    num_persons: Optional[int] = Field(default=None, ge=1, le=50)
    id_checked: Optional[bool] = None
    notes: Optional[str] = Field(default=None, max_length=500)
    booked_through: Optional[str] = Field(default=None, min_length=1, max_length=64)
    booked_through_other: Optional[str] = Field(default=None, max_length=120)
    booking_type: Optional[BookingType] = None
    non_chargeable_reason: Optional[str] = Field(default=None, max_length=500)
    room_id: Optional[str] = None
    room_ids: Optional[list[str]] = None
    room_type: Optional[RoomType] = None
    num_rooms: Optional[int] = Field(default=None, ge=1, le=50)
    agreed_total: Optional[Decimal] = Field(default=None, ge=0)

    @field_validator("guest_phone")
    @classmethod
    def check_optional_edit_phone(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return validate_mobile_number(value)

    @field_validator("check_in_time", "check_out_time")
    @classmethod
    def check_optional_time(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return validate_hhmm(value)


class CheckOutBookingInput(CamelModel):
    actual_check_out_date: Optional[date] = None
    actual_check_out_time: Optional[str] = None
    extra_amount: Decimal = Field(default=Decimal("0"), ge=0)

    @field_validator("actual_check_out_time")
    @classmethod
    def check_optional_actual_time(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return validate_hhmm(value)


class ExtendStayInput(CamelModel):
    new_check_out_date: date
    new_check_out_time: str = Field(default="11:00")
    new_room_ids: Optional[list[str]] = None
    custom_rate_per_night: Optional[Decimal] = Field(default=None, gt=0)
    reason: Optional[str] = Field(default=None, max_length=500)

    @field_validator("new_check_out_time")
    @classmethod
    def check_extend_time(cls, value: str) -> str:
        return validate_hhmm(value)


class StayExtensionOut(CamelModel):
    id: str
    booking_id: str
    previous_check_out_date: date
    previous_check_out_time: str
    new_check_out_date: date
    new_check_out_time: str
    extra_nights: int
    previous_room_numbers: Optional[str] = None
    new_room_numbers: Optional[str] = None
    room_changed: bool = False
    previous_total: Decimal
    new_total: Decimal
    reason: Optional[str] = None
    extended_by_id: Optional[str] = None
    extended_by_name: str
    created_at: datetime

    @field_serializer("previous_total", "new_total")
    def serialize_extension_totals(self, value: Decimal) -> str:
        return _fmt_dec(value)


class BookingOut(CamelModel):
    id: str
    booking_code: str
    bill_number: Optional[str] = None
    booking_date: date
    booking_mode: BookingMode = "walk_in"
    room_id: Optional[str] = None
    room_ids: list[str] = Field(default_factory=list)
    room_number: str
    room_numbers: list[str] = Field(default_factory=list)
    room_type: str
    num_rooms: int = 1
    room_counts: list[RoomTypeCountInput] = Field(default_factory=list)
    agreed_total: Optional[Decimal] = None
    advance_total: Decimal = Decimal("0.00")
    refund_total: Decimal = Decimal("0.00")
    net_advance: Decimal = Decimal("0.00")
    agreed_balance: Optional[Decimal] = None
    payments: list[BookingPaymentOut] = Field(default_factory=list)
    guest_id: str
    guest_name: str
    guest_phone: str
    guest_address: Optional[str] = None
    guest_gstin: Optional[str] = None
    gender: Gender = "not_specified"
    num_persons: int
    id_checked: bool
    check_in_date: date
    check_in_time: str
    check_out_date: date
    check_out_time: str
    actual_check_out_date: Optional[date] = None
    actual_check_out_time: Optional[str] = None
    num_days: int
    booked_through: str
    booked_through_other: Optional[str] = None
    booking_type: BookingType = "billing"
    non_chargeable_reason: Optional[str] = None
    nc_approval_status: Optional[NcApprovalStatus] = None
    nc_approved_by_id: Optional[str] = None
    nc_approved_at: Optional[datetime] = None
    cancellation_reason: Optional[str] = None
    cancelled_by_id: Optional[str] = None
    cancelled_at: Optional[datetime] = None
    price_per_night: Decimal
    status: BookingStatus
    notes: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    @field_serializer(
        "price_per_night",
        "agreed_total",
        "advance_total",
        "refund_total",
        "net_advance",
        "agreed_balance",
    )
    def serialize_price(self, value: Optional[Decimal]) -> Optional[str]:
        return _fmt_dec(value) if value is not None else None


class ExtraChargeSchema(CamelModel):
    id: Optional[str] = None
    description: str = Field(..., min_length=1, max_length=200)
    amount: Decimal = Field(..., ge=0)
    sac: Optional[str] = Field(default=None, max_length=16)

    @field_serializer("amount")
    def serialize_amount(self, value: Decimal) -> str:
        return _fmt_dec(value)


class RoomStaySegmentOut(CamelModel):
    room_number: str
    check_in_date: date
    check_out_date: date
    nights: int


class BillOut(CamelModel):
    id: str
    invoice_number: str
    invoice_date: date
    booking_id: str
    booking_code: str
    booking_date: date
    guest_id: str
    guest_name: str
    guest_phone: str
    guest_address: Optional[str] = None
    guest_gstin: Optional[str] = None
    gender: Gender = "not_specified"
    num_persons: int
    booked_through: str
    booked_through_other: Optional[str] = None
    booking_type: BookingType = "billing"
    non_chargeable_reason: Optional[str] = None
    nc_approval_status: Optional[NcApprovalStatus] = None
    cancellation_reason: Optional[str] = None
    place_of_supply: str
    booking_mode: BookingMode = "walk_in"
    room_number: str
    room_numbers: list[str] = Field(default_factory=list)
    room_stay_history: list[RoomStaySegmentOut] = Field(default_factory=list)
    room_type: str
    num_rooms: int = 1
    room_counts: list[RoomTypeCountInput] = Field(default_factory=list)
    net_advance: Decimal = Decimal("0.00")
    check_in_date: date
    check_in_time: str
    check_out_date: date
    check_out_time: str
    nights: int
    room_price_per_night: Decimal
    room_subtotal: Decimal
    extra_charges: list[ExtraChargeSchema]
    extra_charges_total: Decimal
    discount: Decimal
    taxable_amount: Decimal
    tax_rate: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    amount_received: Decimal
    balance: Decimal
    previous_balance: Decimal
    current_balance: Decimal
    payment_status: PaymentStatus
    paid_at: Optional[date] = None
    updated_at: datetime

    @field_serializer(
        "room_price_per_night",
        "room_subtotal",
        "extra_charges_total",
        "discount",
        "taxable_amount",
        "tax_rate",
        "cgst_amount",
        "sgst_amount",
        "tax_amount",
        "total_amount",
        "amount_received",
        "balance",
        "previous_balance",
        "current_balance",
        "net_advance",
    )
    def serialize_money(self, value: Decimal) -> str:
        return _fmt_dec(value)


class UpdateBillInput(CamelModel):
    extra_charges: list[ExtraChargeSchema] = Field(default_factory=list)
    discount: Decimal = Field(default=Decimal("0"), ge=0)
    tax_rate: Decimal = Field(..., ge=0, le=100)
    payment_status: PaymentStatus
    amount_received: Optional[Decimal] = Field(default=None, ge=0)
    place_of_supply: Optional[str] = Field(default=None, max_length=120)
    room_price_per_night: Optional[Decimal] = Field(default=None, ge=0)
    nights: Optional[int] = Field(default=None, ge=1, le=365)
    guest_name: Optional[str] = Field(default=None, min_length=1, max_length=160)
    guest_phone: Optional[str] = Field(default=None, min_length=7, max_length=32)
    guest_address: Optional[str] = Field(default=None, max_length=500)
    guest_gstin: Optional[str] = Field(default=None, max_length=32)

    @field_validator("guest_phone")
    @classmethod
    def check_optional_bill_phone(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return validate_mobile_number(value)


class BookingMutationOut(CamelModel):
    booking: BookingOut
    bill: Optional[BillOut] = None


class RoomMaintenanceCreateInput(CamelModel):
    start_date: date
    expected_ready_date: Optional[date] = None
    issue_description: str = Field(..., min_length=1, max_length=1000)
    notes: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("issue_description")
    @classmethod
    def strip_issue(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Issue description is required.")
        return trimmed


class RoomMaintenanceUpdateInput(CamelModel):
    expected_ready_date: Optional[date] = None
    clear_expected_ready_date: bool = False
    issue_description: Optional[str] = Field(default=None, min_length=1, max_length=1000)
    notes: Optional[str] = Field(default=None, max_length=1000)


class RoomMaintenanceFixInput(CamelModel):
    fixed_date: date
    repair_cost: Decimal = Field(default=Decimal("0"), ge=0)
    payment_mode: PaymentMode = "cash"
    vendor_name: Optional[str] = Field(default=None, max_length=160)
    description: Optional[str] = Field(default=None, max_length=1000)
    notes: Optional[str] = Field(default=None, max_length=1000)


class RoomMaintenanceOut(CamelModel):
    id: str
    room_id: str
    room_number: str
    room_type: str
    room_floor: Optional[str] = None
    status: Literal["open", "fixed", "cancelled"]
    start_date: date
    expected_ready_date: Optional[date] = None
    fixed_date: Optional[date] = None
    issue_description: str
    notes: Optional[str] = None
    expense_id: Optional[str] = None
    expense_code: Optional[str] = None
    expense_amount: Optional[str] = None
    expense_verification_status: Optional[str] = None
    created_by_id: str
    created_by_name: str
    fixed_by_id: Optional[str] = None
    fixed_by_name: Optional[str] = None
    fixed_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    warnings: list[str] = Field(default_factory=list)


class RoomTypeFreeTonightOut(CamelModel):
    room_type: str
    total: int
    occupied: int
    maintenance: int
    free: int
    reserved: int
    bookable: int


class DashboardSummaryOut(CamelModel):
    total_rooms: int
    available_rooms: int
    occupied_rooms: int
    reserved_rooms: int
    maintenance_rooms: int = 0
    today_check_ins: list[BookingOut]
    today_check_outs: list[BookingOut]
    arrivals_pending_count: int = 0
    due_today_count: int = 0
    overdue_count: int = 0
    overdue_check_outs: list[BookingOut] = Field(default_factory=list)
    due_today_check_outs: list[BookingOut] = Field(default_factory=list)
    rooms_free_tonight: list[RoomTypeFreeTonightOut] = Field(default_factory=list)
    # Admin-only fields: omitted from JSON response when caller is Staff!
    unpaid_bills_count: Optional[int] = None
    unpaid_amount: Optional[Decimal] = None

    @field_serializer("unpaid_amount")
    def serialize_unpaid(self, value: Optional[Decimal]) -> Optional[str]:
        if value is None:
            return None
        return _fmt_dec(value)


class AppSettingsSchema(CamelModel):
    hotel_name: str = Field(..., min_length=1, max_length=160)
    tagline: str = Field(default="", max_length=200)
    hotel_pan: str = Field(default="", max_length=32)
    hotel_gstin: str = Field(default="", max_length=32)
    hotel_phone: str = Field(default="", max_length=32)
    hotel_email: str = Field(default="", max_length=160)
    hotel_address: str = Field(default="", max_length=500)
    place_of_supply: str = Field(default="Tamil Nadu", max_length=120)
    logo_url: str = Field(default="./assets/logo-placeholder.svg", max_length=255)
    signature_url: str = Field(default="./assets/signature-placeholder.svg", max_length=255)
    invoice_terms: list[str] = Field(default_factory=list)
    booking_sources: list[str] = Field(default_factory=list)
    default_tax_rate: Decimal = Field(default=Decimal("5.00"), ge=0, le=100)

    @field_serializer("default_tax_rate")
    def serialize_tax_rate(self, value: Decimal) -> str:
        return _fmt_dec(value)


class AuditLogOut(CamelModel):
    id: str
    created_at: datetime
    actor_id: Optional[str] = None
    actor_username: str
    actor_role: str
    action: str
    entity_type: str
    entity_id: Optional[str] = None
    details: dict[str, Any]


class ReportResultOut(CamelModel):
    start_date: date
    end_date: date
    bills: list[BillOut]
    total_bills: int
    total_room_revenue: Decimal
    total_extra_charges: Decimal
    total_discounts: Decimal
    total_tax: Decimal
    grand_total: Decimal
    paid_total: Decimal
    unpaid_total: Decimal

    @field_serializer(
        "total_room_revenue",
        "total_extra_charges",
        "total_discounts",
        "total_tax",
        "grand_total",
        "paid_total",
        "unpaid_total",
    )
    def serialize_totals(self, value: Decimal) -> str:
        return _fmt_dec(value)


class CancelBookingInput(CamelModel):
    reason: str = Field(..., min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Cancellation reason is required.")
        return trimmed


class NcDecisionInput(CamelModel):
    approved: bool
    reason: Optional[str] = Field(default=None, max_length=500)


class MonthlyRevenuePoint(CamelModel):
    month: str
    revenue: str


class OccupancyPoint(CamelModel):
    month: str
    occupied_room_days: int
    capacity_room_days: int
    occupancy_pct: float


class WebsiteBreakdownPoint(CamelModel):
    website: str
    billing: int
    non_chargeable: int
    total: int


class AnalyticsOut(CamelModel):
    start_date: str
    end_date: str
    total_rooms: int
    monthly_revenue: list[MonthlyRevenuePoint]
    occupancy: list[OccupancyPoint]
    bookings_by_website: list[WebsiteBreakdownPoint]


class IdAutofillFieldSources(CamelModel):
    name: Optional[Literal["qr", "ocr"]] = None
    address: Optional[Literal["qr", "ocr"]] = None
    gender: Optional[Literal["qr", "ocr"]] = None


class IdAutofillOut(CamelModel):
    name: Optional[str] = None
    address: Optional[str] = None
    gender: Optional[Literal["male", "female", "other"]] = None
    last4: Optional[str] = None
    source: Literal["qr", "ocr", "none"]
    field_sources: IdAutofillFieldSources = Field(default_factory=IdAutofillFieldSources)
    conflict: bool = False
    conflict_reason: Optional[str] = None
    merged: bool = True
