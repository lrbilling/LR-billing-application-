export type UserRole = 'admin' | 'staff';

export interface User {
  id: string;
  username: string;
  name: string;
  role: UserRole;
}

export interface LoginCredentials {
  username: string;
  password: string;
}

export type RoomType = '2 Bedroom' | '3 Bedroom';

export const ROOM_TYPES: RoomType[] = ['2 Bedroom', '3 Bedroom'];

export const FLOOR_ORDER = ['Ground floor', 'First floor', 'Second floor'] as const;

export type RoomStatus = 'available' | 'occupied' | 'maintenance';

export type MaintenanceStatus = 'open' | 'fixed' | 'cancelled';

export interface RoomMaintenance {
  id: string;
  roomId: string;
  roomNumber: string;
  roomType: string;
  roomFloor?: string | null;
  status: MaintenanceStatus;
  startDate: string;
  expectedReadyDate?: string | null;
  fixedDate?: string | null;
  issueDescription: string;
  notes?: string | null;
  expenseId?: string | null;
  expenseCode?: string | null;
  expenseAmount?: string | null;
  expenseVerificationStatus?: string | null;
  createdById: string;
  createdByName: string;
  fixedById?: string | null;
  fixedByName?: string | null;
  fixedAt?: string | null;
  createdAt: string;
  updatedAt: string;
  warnings: string[];
}

export interface RoomMaintenanceCreateInput {
  startDate: string;
  expectedReadyDate?: string | null;
  issueDescription: string;
  notes?: string;
}

export interface RoomMaintenanceFixInput {
  fixedDate: string;
  repairCost: number;
  paymentMode: PaymentMode;
  vendorName?: string;
  description?: string;
  notes?: string;
}

export interface Room {
  id: string;
  number: string;
  type: RoomType;
  pricePerNight: number;
  status: RoomStatus;
  floor?: string;
  notes?: string;
}

export interface RoomInput {
  number: string;
  type: RoomType;
  pricePerNight: number;
  floor?: string;
  notes?: string;
}

/**
 * Privacy rule: do NOT store Aadhaar numbers, government ID numbers, or ID scans.
 * Only track a boolean `idChecked` flag on bookings.
 */
export interface Guest {
  id: string;
  name: string;
  phone: string;
  address?: string;
  gstin?: string;
  gender?: Gender;
  createdAt: string;
}

export type BookingStatus = 'reserved' | 'checked_in' | 'checked_out' | 'cancelled' | 'no_show';

export type BookingMode = 'reservation' | 'walk_in';

export type PaymentEntryType = 'advance' | 'refund';

export type PaymentMode = 'cash' | 'upi' | 'card' | 'bank_transfer' | 'other';

export const PAYMENT_MODE_LABELS: Record<PaymentMode, string> = {
  cash: 'Cash',
  upi: 'UPI',
  card: 'Card',
  bank_transfer: 'Bank Transfer',
  other: 'Other',
};

export interface BookingPayment {
  id: string;
  bookingId: string;
  entryType: PaymentEntryType;
  amount: number;
  paymentDate: string;
  paymentMode: PaymentMode;
  notes?: string;
  recordedById?: string;
  createdAt: string;
}

export interface BookingPaymentInput {
  entryType: PaymentEntryType;
  amount: number;
  paymentDate?: string;
  paymentMode: PaymentMode;
  notes?: string;
}

export interface RoomTypeCount {
  roomType: RoomType;
  count: number;
}

export interface CreateReservationInput {
  guestName: string;
  guestPhone: string;
  checkInDate: string;
  checkOutDate: string;
  numRooms?: number;
  roomType?: RoomType;
  roomCounts?: RoomTypeCount[];
  agreedTotal: number;
  bookedThrough?: string;
  bookedThroughOther?: string;
  advanceAmount?: number;
  advanceDate?: string;
  advanceMode?: PaymentMode;
  notes?: string;
}

export interface UpdateReservationInput {
  guestName?: string;
  guestPhone?: string;
  checkInDate: string;
  checkOutDate: string;
  numRooms?: number;
  roomType?: RoomType;
  roomCounts?: RoomTypeCount[];
  agreedTotal: number;
  bookedThrough?: string;
  bookedThroughOther?: string;
  notes?: string;
}

export interface ReservationCheckInInput {
  bookingDate?: string;
  guestName: string;
  guestPhone: string;
  guestAddress?: string;
  guestGstin?: string;
  gender?: Gender;
  numPersons: number;
  idChecked: boolean;
  roomIds: string[];
  checkInDate: string;
  checkInTime: string;
  checkOutDate: string;
  checkOutTime: string;
  bookedThrough: string;
  bookedThroughOther?: string;
  bookingType?: BookingType;
  nonChargeableReason?: string;
  pricePerNightOverride?: number;
  pricePerNightByType?: Record<string, number>;
  notes?: string;
}

export interface DayRoomTypeAvailability {
  roomType: string;
  total: number;
  occupied: number;
  maintenance?: number;
  free?: number;
  reserved: number;
  available: number;
  bookable?: number;
  rawAvailable?: number;
}

export interface DayAvailability {
  date: string;
  total: number;
  occupied: number;
  maintenance?: number;
  free?: number;
  reserved: number;
  available: number;
  bookable?: number;
  byType: DayRoomTypeAvailability[];
}

export interface CalendarAvailability {
  month: string;
  startDate: string;
  endDate: string;
  days: DayAvailability[];
}

export interface RangeRoomTypeAvailability {
  roomType: string;
  total: number;
  minAvailable: number;
  maxOccupied: number;
  maxReserved: number;
  maxMaintenance?: number;
  checkingOutOnCheckIn?: number;
  availableAllDay?: number;
  latestCheckOutTime?: string | null;
  departingRoomNumbers?: string[];
}

export interface RangeAvailability {
  checkInDate: string;
  checkOutDate: string;
  nights: number;
  byType: RangeRoomTypeAvailability[];
}

export interface WalkInRoomTypeMeta {
  roomType: string;
  totalFree: number;
  maintenanceCount?: number;
  heldForReservations: number;
  selectableCount: number;
}

export interface WalkInRoomTypeTotals {
  totalFree: number;
  maintenanceCount?: number;
  heldForReservations: number;
  selectableCount: number;
}

export interface WalkInSelectableRoomsResponse {
  rooms: Room[];
  byType: WalkInRoomTypeMeta[];
  totals?: WalkInRoomTypeTotals;
}

export type Gender = 'male' | 'female' | 'other' | 'not_specified';

export const GENDER_LABELS: Record<Gender, string> = {
  male: 'Male',
  female: 'Female',
  other: 'Other',
  not_specified: 'Not specified',
};

export type BookingType = 'billing' | 'non_bill' | 'non_chargeable';

export type NcApprovalStatus = 'pending' | 'approved' | 'rejected';

export const OTA_BOOKING_SOURCES = ['MakeMyTrip', 'Goibibo', 'Agoda', 'Booking.com'];

export const RESERVATION_BOOKING_SOURCES = ['Phone call', ...OTA_BOOKING_SOURCES, 'Other'];

export const WALKIN_BOOKING_SOURCES = ['Walk-in', ...OTA_BOOKING_SOURCES, 'Other'];

export const DEFAULT_BOOKING_SOURCES = [
  'Walk-in',
  'Phone call',
  ...OTA_BOOKING_SOURCES,
  'Other',
];

export interface Booking {
  id: string;
  bookingCode: string;
  /** Read-only backend-generated bill/invoice number (e.g. 2026-2027/851) */
  billNumber?: string;
  /** Internal ISO date YYYY-MM-DD; displayed as DD/MM/YYYY */
  bookingDate: string;
  bookingMode: BookingMode;
  roomId?: string | null;
  roomIds: string[];
  roomNumber: string;
  roomNumbers: string[];
  roomType: string;
  numRooms: number;
  roomCounts?: RoomTypeCount[];
  agreedTotal?: number | null;
  advanceTotal: number;
  refundTotal: number;
  netAdvance: number;
  agreedBalance?: number | null;
  payments: BookingPayment[];
  guestId: string;
  guestName: string;
  guestPhone: string;
  guestAddress?: string;
  guestGstin?: string;
  gender: Gender;
  numPersons: number;
  idChecked: boolean;
  /** Internal ISO date format YYYY-MM-DD; displayed as DD/MM/YYYY */
  checkInDate: string;
  /** 24-hour HH:MM */
  checkInTime: string;
  /** Internal ISO date format YYYY-MM-DD; displayed as DD/MM/YYYY */
  checkOutDate: string;
  /** 24-hour HH:MM */
  checkOutTime: string;
  actualCheckOutDate?: string | null;
  actualCheckOutTime?: string | null;
  /** Auto-calculated from dates, minimum 1 */
  numDays: number;
  bookedThrough: string;
  bookedThroughOther?: string;
  bookingType: BookingType;
  nonChargeableReason?: string;
  ncApprovalStatus?: NcApprovalStatus;
  ncApprovedById?: string;
  ncApprovedAt?: string;
  cancellationReason?: string;
  cancelledById?: string;
  cancelledAt?: string;
  /** Tax-inclusive room rate per night (INR) */
  pricePerNight: number;
  status: BookingStatus;
  notes?: string;
  createdAt: string;
  updatedAt: string;
}

export interface CreateBookingInput {
  bookingDate?: string;
  guestName: string;
  guestPhone: string;
  guestAddress?: string;
  guestGstin?: string;
  gender?: Gender;
  numPersons: number;
  idChecked: boolean;
  roomId?: string;
  roomIds?: string[];
  checkInDate: string;
  checkInTime: string;
  checkOutDate: string;
  checkOutTime: string;
  bookedThrough: string;
  bookedThroughOther?: string;
  bookingType?: BookingType;
  nonChargeableReason?: string;
  pricePerNightOverride?: number;
  pricePerNightByType?: Record<string, number>;
  advanceAmount?: number;
  advanceDate?: string;
  advanceMode?: PaymentMode;
  notes?: string;
}

export interface CheckOutBookingInput {
  actualCheckOutDate?: string;
  actualCheckOutTime?: string;
  extraAmount?: number;
}

export interface ExtendStayInput {
  newCheckOutDate: string;
  newCheckOutTime: string;
  newRoomIds?: string[];
  customRatePerNight?: number;
  reason?: string;
}

export interface StayExtension {
  id: string;
  bookingId: string;
  previousCheckOutDate: string;
  previousCheckOutTime: string;
  newCheckOutDate: string;
  newCheckOutTime: string;
  extraNights: number;
  previousRoomNumbers?: string | null;
  newRoomNumbers?: string | null;
  roomChanged?: boolean;
  previousTotal: number;
  newTotal: number;
  reason?: string | null;
  extendedById?: string | null;
  extendedByName: string;
  createdAt: string;
}

export interface ExtendAvailabilityRoom {
  id: string;
  number: string;
  type: RoomType;
  floor?: string | null;
  pricePerNight?: number;
  available?: boolean;
  conflictMessage?: string | null;
}

export interface ExtendAvailabilityResponse {
  bookingId: string;
  currentCheckOutDate: string;
  newCheckOutDate: string;
  extraNights: number;
  sameRoomsAvailable: boolean;
  sameRoomsConflictMessage?: string | null;
  assignedRooms: ExtendAvailabilityRoom[];
  freeRooms: ExtendAvailabilityRoom[];
  byType: WalkInRoomTypeMeta[];
  totals?: WalkInRoomTypeTotals;
  checkOutDayReservations?: Record<string, number>;
}

export interface UpdateBookingDatesInput {
  bookingDate?: string;
  guestName?: string;
  guestPhone?: string;
  guestAddress?: string;
  guestGstin?: string;
  checkInDate: string;
  checkInTime?: string;
  checkOutDate: string;
  checkOutTime?: string;
  gender?: Gender;
  numPersons?: number;
  idChecked?: boolean;
  notes?: string;
  bookedThrough?: string;
  bookedThroughOther?: string;
  bookingType?: BookingType;
  nonChargeableReason?: string;
  roomId?: string;
  roomIds?: string[];
  roomType?: RoomType;
  numRooms?: number;
  agreedTotal?: number;
}

export interface ExtraCharge {
  id: string;
  description: string;
  amount: number;
  sac?: string;
}

export type PaymentStatus = 'paid' | 'unpaid';

export interface RoomStaySegment {
  roomNumber: string;
  checkInDate: string;
  checkOutDate: string;
  nights: number;
}

export interface Bill {
  id: string;
  /** Financial-year format, e.g. 2026-2027/851 */
  invoiceNumber: string;
  /** Internal ISO date format YYYY-MM-DD; displayed as DD/MM/YYYY */
  invoiceDate: string;
  bookingId: string;
  bookingCode: string;
  bookingDate: string;
  guestId?: string;
  guestName: string;
  guestPhone: string;
  guestAddress?: string;
  guestGstin?: string;
  gender?: Gender;
  numPersons: number;
  bookedThrough: string;
  bookedThroughOther?: string;
  bookingType?: BookingType;
  nonChargeableReason?: string;
  ncApprovalStatus?: NcApprovalStatus;
  cancellationReason?: string;
  placeOfSupply: string;
  bookingMode?: BookingMode;
  roomNumber: string;
  roomNumbers?: string[];
  roomStayHistory?: RoomStaySegment[];
  roomType: string;
  numRooms?: number;
  netAdvance?: number;
  checkInDate: string;
  checkInTime: string;
  checkOutDate: string;
  checkOutTime: string;
  nights: number;
  /** GST-inclusive price per night */
  roomPricePerNight: number;
  /** pricePerNight * nights (GST-inclusive) */
  roomSubtotal: number;
  extraCharges: ExtraCharge[];
  extraChargesTotal: number;
  discount: number;
  /** Total minus CGST minus SGST */
  taxableAmount: number;
  taxRate: number;
  cgstAmount: number;
  sgstAmount: number;
  /** CGST + SGST */
  taxAmount: number;
  /** GST-inclusive grand total = price * nights + extra charges - discount */
  totalAmount: number;
  amountReceived: number;
  balance: number;
  previousBalance: number;
  currentBalance: number;
  paymentStatus: PaymentStatus;
  paidAt?: string;
  updatedAt: string;
}

export interface UpdateBillInput {
  extraCharges: ExtraCharge[];
  discount: number;
  taxRate: number;
  paymentStatus: PaymentStatus;
  amountReceived?: number;
  placeOfSupply?: string;
  roomPricePerNight?: number;
  nights?: number;
  guestName?: string;
  guestPhone?: string;
  guestAddress?: string;
  guestGstin?: string;
}

export interface RoomTypeFreeTonight {
  roomType: string;
  total: number;
  occupied: number;
  maintenance: number;
  free: number;
  reserved: number;
  bookable: number;
}

export interface DashboardSummary {
  totalRooms: number;
  availableRooms: number;
  occupiedRooms: number;
  reservedRooms: number;
  maintenanceRooms?: number;
  todayCheckIns: Booking[];
  todayCheckOuts: Booking[];
  arrivalsPendingCount?: number;
  dueTodayCount?: number;
  overdueCount?: number;
  overdueCheckOuts?: Booking[];
  dueTodayCheckOuts?: Booking[];
  roomsFreeTonight?: RoomTypeFreeTonight[];
  /** Admin-only: omitted from server response for Staff */
  unpaidBillsCount?: number;
  unpaidAmount?: number;
}

export interface ReportFilter {
  startDate: string;
  endDate: string;
}

export interface ReportResult {
  startDate: string;
  endDate: string;
  bills: Bill[];
  totalBills: number;
  totalRoomRevenue: number;
  totalExtraCharges: number;
  totalDiscounts: number;
  totalTax: number;
  grandTotal: number;
  paidTotal: number;
  unpaidTotal: number;
}

export interface AppSettings {
  hotelName: string;
  tagline: string;
  hotelPan: string;
  hotelGstin: string;
  hotelPhone: string;
  hotelEmail: string;
  hotelAddress: string;
  placeOfSupply: string;
  logoUrl: string;
  signatureUrl: string;
  invoiceTerms: string[];
  bookingSources: string[];
  defaultTaxRate: number;
}

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(message: string, status = 400, code = 'API_ERROR') {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

export type IdAutofillSource = 'qr' | 'ocr' | 'none';
export type IdAutofillFieldSource = 'qr' | 'ocr' | null;

export interface IdAutofillFieldSources {
  name: IdAutofillFieldSource;
  address: IdAutofillFieldSource;
  gender: IdAutofillFieldSource;
}

export interface IdAutofillResult {
  name: string | null;
  address: string | null;
  gender: 'male' | 'female' | 'other' | null;
  last4: string | null;
  source: IdAutofillSource;
  fieldSources: IdAutofillFieldSources;
  conflict: boolean;
  conflictReason: string | null;
  merged: boolean;
}

export interface IdAutofillInput {
  files: File[];
  consent: boolean;
}

export interface MonthlyRevenuePoint {
  month: string;
  revenue: number;
}

export interface OccupancyPoint {
  month: string;
  occupiedRoomDays: number;
  capacityRoomDays: number;
  occupancyPct: number;
}

export interface WebsiteBreakdownPoint {
  website: string;
  billing: number;
  nonChargeable: number;
  total: number;
}

export interface DashboardAnalytics {
  startDate: string;
  endDate: string;
  totalRooms: number;
  monthlyRevenue: MonthlyRevenuePoint[];
  occupancy: OccupancyPoint[];
  bookingsByWebsite: WebsiteBreakdownPoint[];
}
