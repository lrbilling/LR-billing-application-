import type {
  AppSettings,
  Bill,
  Booking,
  BookingPayment,
  BookingPaymentInput,
  CalendarAvailability,
  CheckOutBookingInput,
  CreateBookingInput,
  CreateReservationInput,
  DashboardAnalytics,
  DashboardSummary,
  ExtendAvailabilityResponse,
  ExtendStayInput,
  Guest,
  IdAutofillInput,
  IdAutofillResult,
  LoginCredentials,
  RangeAvailability,
  ReportFilter,
  ReportResult,
  ReservationCheckInInput,
  Room,
  RoomInput,
  RoomMaintenance,
  RoomMaintenanceCreateInput,
  RoomMaintenanceFixInput,
  StayExtension,
  UpdateBillInput,
  UpdateBookingDatesInput,
  UpdateReservationInput,
  User,
  WalkInSelectableRoomsResponse,
} from '../types';

export interface ApiService {
  // Auth
  login(credentials: LoginCredentials): Promise<User>;
  logout(): Promise<void>;
  getCurrentUser(): Promise<User | null>;

  // Dashboard
  getDashboardSummary(): Promise<DashboardSummary>;
  getDashboardAnalytics(startDate: string, endDate: string): Promise<DashboardAnalytics>;

  // Rooms
  getRooms(): Promise<Room[]>;
  getAvailableRooms(
    checkInDate: string,
    checkOutDate: string,
    excludeBookingId?: string,
  ): Promise<Room[]>;
  getWalkInSelectableRooms(
    checkInDate: string,
    checkOutDate: string,
    excludeBookingId?: string,
  ): Promise<WalkInSelectableRoomsResponse>;
  createRoom(input: RoomInput): Promise<Room>;
  updateRoom(roomId: string, input: RoomInput): Promise<Room>;
  deleteRoom(roomId: string): Promise<void>;

  // Room Maintenance
  getMaintenances(status?: string): Promise<RoomMaintenance[]>;
  getRoomMaintenances(roomId: string): Promise<RoomMaintenance[]>;
  startRoomMaintenance(roomId: string, input: RoomMaintenanceCreateInput): Promise<RoomMaintenance>;
  markMaintenanceFixed(
    roomId: string,
    maintenanceId: string,
    input: RoomMaintenanceFixInput,
  ): Promise<RoomMaintenance>;

  // Guests
  lookupGuestByPhone(phone: string): Promise<Guest | null>;
  lookupGuestByGstin(gstin: string): Promise<Guest | null>;
  getGuests(query?: string): Promise<Guest[]>;

  // Availability Calendar & Range
  getCalendarAvailability(month: string): Promise<CalendarAvailability>;
  getCalendarRange(startDate: string, endDate: string): Promise<CalendarAvailability>;
  getRangeAvailability(
    checkInDate: string,
    checkOutDate: string,
    excludeBookingId?: string,
  ): Promise<RangeAvailability>;

  // Bookings & Reservations
  getBookings(): Promise<Booking[]>;
  getBookingById(bookingId: string): Promise<Booking>;
  createReservation(input: CreateReservationInput): Promise<Booking>;
  updateReservation(bookingId: string, input: UpdateReservationInput): Promise<Booking>;
  getBookingPayments(bookingId: string): Promise<BookingPayment[]>;
  recordBookingPayment(bookingId: string, input: BookingPaymentInput): Promise<Booking>;
  markNoShow(bookingId: string): Promise<Booking>;
  createBooking(input: CreateBookingInput): Promise<{ booking: Booking; bill: Bill }>;
  updateBookingDates(
    bookingId: string,
    input: UpdateBookingDatesInput,
  ): Promise<{ booking: Booking; bill: Bill | null }>;
  checkInBooking(bookingId: string, input?: ReservationCheckInInput): Promise<Booking>;
  checkOutBooking(bookingId: string, input?: CheckOutBookingInput): Promise<Booking>;
  extendBooking(
    bookingId: string,
    input: ExtendStayInput,
  ): Promise<{ booking: Booking; bill: Bill | null }>;
  getExtendAvailability(
    bookingId: string,
    newCheckOutDate: string,
  ): Promise<ExtendAvailabilityResponse>;
  getBookingExtensions(bookingId: string): Promise<StayExtension[]>;
  decideNonChargeable(
    bookingId: string,
    approved: boolean,
    reason?: string,
  ): Promise<{ booking: Booking; bill: Bill }>;
  cancelBooking(bookingId: string, reason: string): Promise<Booking>;
  deleteBooking(bookingId: string): Promise<void>;
  exportBookingsExcel(params: {
    fromDate?: string;
    toDate?: string;
    status?: string;
    q?: string;
  }): Promise<void>;

  // Bills
  getBills(): Promise<Bill[]>;
  getBillByBookingId(bookingId: string): Promise<Bill>;
  updateBill(bookingId: string, input: UpdateBillInput): Promise<Bill>;

  // Reports
  getReport(filter: ReportFilter): Promise<ReportResult>;

  // Settings
  getSettings(): Promise<AppSettings>;
  updateSettings(settings: AppSettings): Promise<AppSettings>;

  // Local offline ID Autofill (front/back photos, returns only name, address, source)
  extractIdAutofill(input: IdAutofillInput): Promise<IdAutofillResult>;

  // Utility (useful during testing/demo in mock mode)
  resetDemoData?(): Promise<void>;
}
