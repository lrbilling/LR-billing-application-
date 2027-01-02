import {
  ApiError,
  type AppSettings,
  type Bill,
  type Booking,
  type BookingPayment,
  type BookingPaymentInput,
  type CalendarAvailability,
  type CheckOutBookingInput,
  type CreateBookingInput,
  type CreateReservationInput,
  type DashboardAnalytics,
  type DashboardSummary,
  type ExtendAvailabilityResponse,
  type ExtendStayInput,
  type Guest,
  type IdAutofillInput,
  type IdAutofillResult,
  type LoginCredentials,
  type RangeAvailability,
  type ReportFilter,
  type ReportResult,
  type ReservationCheckInInput,
  type Room,
  type RoomInput,
  type RoomMaintenance,
  type RoomMaintenanceCreateInput,
  type RoomMaintenanceFixInput,
  type RoomStatus,
  type RoomType,
  type StayExtension,
  type UpdateBillInput,
  type UpdateBookingDatesInput,
  type UpdateReservationInput,
  type User,
  type WalkInSelectableRoomsResponse,
} from '../types';
import { computeBillAmounts, formatInvoiceNumber, getFinancialYear } from '../utils/billing';
import { roundMoney } from '../utils/currency';
import { addDaysISO, calculateNights, datesOverlap, getTodayISO, isValidISODate } from '../utils/dates';
import { getPhoneLookupCandidates, isValidPhone, normalizePhone } from '../utils/validation';
import { createSeedDatabase, type MockDatabase } from './seedData';
import type { ApiService } from './types';

// Bumped to v2 for GST-inclusive pricing & April–March financial year invoice numbering.
const DB_STORAGE_KEY = 'atithi_desk_mock_db_v2';
const SESSION_STORAGE_KEY = 'atithi_desk_session_v1';

const delay = (ms = 100) => new Promise((resolve) => setTimeout(resolve, ms));

function loadDb(): MockDatabase {
  try {
    const raw = localStorage.getItem(DB_STORAGE_KEY);
    if (raw) {
      return JSON.parse(raw) as MockDatabase;
    }
  } catch {
    // Fallback to clean seed if storage is corrupted
  }
  const seeded = createSeedDatabase();
  saveDb(seeded);
  return seeded;
}

function saveDb(db: MockDatabase): void {
  localStorage.setItem(DB_STORAGE_KEY, JSON.stringify(db));
}

function getSessionUser(): User | null {
  try {
    const raw = localStorage.getItem(SESSION_STORAGE_KEY);
    return raw ? (JSON.parse(raw) as User) : null;
  } catch {
    return null;
  }
}

function requireAuth(): User {
  const user = getSessionUser();
  if (!user) {
    throw new ApiError('Please sign in to continue.', 401, 'UNAUTHORIZED');
  }
  return user;
}

function requireAdmin(): User {
  const user = requireAuth();
  if (user.role !== 'admin') {
    throw new ApiError('Only Admins can perform this action.', 403, 'FORBIDDEN');
  }
  return user;
}

function computeRoomStatus(roomId: string, bookings: Booking[], today = getTodayISO()): RoomStatus {
  const active = bookings.filter((b) => b.roomId === roomId && b.status !== 'cancelled');

  const isOccupied = active.some(
    (b) => b.status === 'checked_in' && b.checkInDate <= today && b.checkOutDate >= today,
  );
  if (isOccupied) return 'occupied';

  return 'available';
}

function withDerivedStatus(
  room: Omit<Room, 'status'>,
  bookings: Booking[],
  today = getTodayISO(),
): Room {
  return {
    ...room,
    status: computeRoomStatus(room.id, bookings, today),
  };
}

function hasOverlapConflict(
  bookings: Booking[],
  roomId: string,
  checkInDate: string,
  checkOutDate: string,
  excludeBookingId?: string,
): Booking | undefined {
  return bookings.find((b) => {
    if (b.roomId !== roomId) return false;
    if (b.status === 'cancelled') return false;
    if (excludeBookingId && b.id === excludeBookingId) return false;
    return datesOverlap(b.checkInDate, b.checkOutDate, checkInDate, checkOutDate);
  });
}

/**
 * Generates a unique financial-year invoice number (April–March), e.g. 2026-2027/858.
 * Tracks used numbers so deleted bookings never cause an invoice number to repeat.
 */
function allocateInvoiceNumber(db: MockDatabase, invoiceDate: string): string {
  const fy = getFinancialYear(invoiceDate);
  if (!db.invoiceSeqByFY) db.invoiceSeqByFY = {};
  if (!db.usedInvoiceNumbers) db.usedInvoiceNumbers = [];

  const used = new Set(db.usedInvoiceNumbers);
  let seq = db.invoiceSeqByFY[fy] ?? 1;
  let candidate = formatInvoiceNumber(fy, seq);

  while (used.has(candidate)) {
    seq += 1;
    candidate = formatInvoiceNumber(fy, seq);
  }

  db.invoiceSeqByFY[fy] = seq + 1;
  db.usedInvoiceNumbers.push(candidate);
  return candidate;
}

/** Recalculates previousBalance & currentBalance for all active bills belonging to a guest. */
function hydrateBillBalances(db: MockDatabase, bill: Bill): Bill {
  const cancelledBookingIds = new Set(
    db.bookings.filter((b) => b.status === 'cancelled').map((b) => b.id),
  );
  const billPhoneDigits = bill.guestPhone.replace(/\D/g, '');
  const previousBalance = roundMoney(
    db.bills
      .filter((other) => {
        if (other.id === bill.id) return false;
        if (cancelledBookingIds.has(other.bookingId)) return false;
        if (other.guestPhone.replace(/\D/g, '') !== billPhoneDigits) return false;
        if (other.balance <= 0) return false;
        return (
          other.invoiceDate < bill.invoiceDate ||
          (other.invoiceDate === bill.invoiceDate && other.invoiceNumber < bill.invoiceNumber)
        );
      })
      .reduce((sum, other) => sum + other.balance, 0),
  );

  const balance = roundMoney(Math.max(0, bill.totalAmount - bill.amountReceived));
  return {
    ...bill,
    balance,
    previousBalance,
    currentBalance: roundMoney(previousBalance + balance),
  };
}

export const mockAdapter: ApiService = {
  async login(credentials: LoginCredentials): Promise<User> {
    await delay(160);
    const db = loadDb();
    const username = credentials.username.trim().toLowerCase();
    const found = db.users.find(
      (u) => u.username.toLowerCase() === username && u.password === credentials.password,
    );

    if (!found) {
      throw new ApiError(
        'Invalid username or password. Please check and try again.',
        401,
        'INVALID_CREDENTIALS',
      );
    }

    const user: User = {
      id: found.id,
      username: found.username,
      name: found.name,
      role: found.role,
    };
    localStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(user));
    return user;
  },

  async logout(): Promise<void> {
    await delay(60);
    localStorage.removeItem(SESSION_STORAGE_KEY);
  },

  async getCurrentUser(): Promise<User | null> {
    return getSessionUser();
  },

  async getDashboardSummary(): Promise<DashboardSummary> {
    await delay(90);
    requireAuth();
    const db = loadDb();
    const today = getTodayISO();

    const roomsWithStatus = db.rooms.map((r) => withDerivedStatus(r, db.bookings, today));
    const availableRooms = roomsWithStatus.filter((r) => r.status === 'available').length;
    const occupiedRooms = roomsWithStatus.filter((r) => r.status === 'occupied').length;
    const reservedRooms = db.bookings
      .filter((b) => b.status === 'reserved' && b.checkInDate <= today && b.checkOutDate > today)
      .reduce((sum, b) => sum + Math.max(1, b.numRooms || 1), 0);

    const todayCheckIns = db.bookings
      .filter(
        (b) =>
          b.checkInDate === today &&
          b.status !== 'cancelled' &&
          b.status !== 'no_show' &&
          b.status !== 'checked_out',
      )
      .sort((a, b) => a.roomNumber.localeCompare(b.roomNumber, undefined, { numeric: true }));

    const todayCheckOuts = db.bookings
      .filter((b) => b.checkOutDate === today && b.status !== 'cancelled')
      .sort((a, b) => a.roomNumber.localeCompare(b.roomNumber, undefined, { numeric: true }));

    const activeBookingIds = new Set(
      db.bookings.filter((b) => b.status !== 'cancelled').map((b) => b.id),
    );
    const unpaidBills = db.bills.filter(
      (bill) => bill.balance > 0 && activeBookingIds.has(bill.bookingId),
    );
    const unpaidAmount = roundMoney(unpaidBills.reduce((sum, bill) => sum + bill.balance, 0));

    const arrivalsPendingCount = todayCheckIns.filter((b) => b.status === 'reserved').length;
    const dueTodayCheckOuts = db.bookings.filter(
      (b) => b.status === 'checked_in' && b.checkOutDate === today,
    );
    const overdueCheckOuts = db.bookings.filter(
      (b) => b.status === 'checked_in' && b.checkOutDate < today,
    );
    const authUser = getSessionUser();
    const isAdm = authUser?.role === 'admin';

    return {
      totalRooms: roomsWithStatus.length,
      availableRooms,
      occupiedRooms,
      reservedRooms,
      maintenanceRooms: 0,
      todayCheckIns,
      todayCheckOuts,
      arrivalsPendingCount,
      dueTodayCount: dueTodayCheckOuts.length,
      overdueCount: overdueCheckOuts.length,
      dueTodayCheckOuts,
      overdueCheckOuts,
      roomsFreeTonight: [],
      ...(isAdm ? { unpaidBillsCount: unpaidBills.length, unpaidAmount } : {}),
    };
  },

  async getDashboardAnalytics(startDate: string, endDate: string): Promise<DashboardAnalytics> {
    await delay(90);
    requireAdmin();
    const db = loadDb();
    const active = db.bookings.filter(
      (b) => b.status !== 'cancelled' && b.checkOutDate >= startDate && b.checkInDate <= endDate,
    );
    const revByMonth: Record<string, number> = {};
    const occByMonth: Record<string, number> = {};
    const siteMap: Record<string, { billing: number; nonChargeable: number }> = {};

    for (const bk of active) {
      const m = bk.checkInDate.slice(0, 7);
      const bill = db.bills.find((x) => x.bookingId === bk.id);
      if (bk.bookingType !== 'non_chargeable' && bill) {
        revByMonth[m] = roundMoney((revByMonth[m] ?? 0) + bill.totalAmount);
      }
      occByMonth[m] = (occByMonth[m] ?? 0) + (bk.numDays || 1);
      const site =
        bk.bookedThrough === 'Other' && bk.bookedThroughOther
          ? bk.bookedThroughOther
          : bk.bookedThrough || 'Walk-in';
      if (!siteMap[site]) siteMap[site] = { billing: 0, nonChargeable: 0 };
      if (bk.bookingType === 'non_chargeable') siteMap[site].nonChargeable += 1;
      else siteMap[site].billing += 1;
    }

    const totalRooms = db.rooms.length;
    return {
      startDate,
      endDate,
      totalRooms,
      monthlyRevenue: Object.keys(revByMonth)
        .sort()
        .map((month) => ({ month, revenue: revByMonth[month] })),
      occupancy: Object.keys(occByMonth)
        .sort()
        .map((month) => {
          const cap = Math.max(1, totalRooms * 30);
          const used = occByMonth[month];
          return {
            month,
            occupiedRoomDays: used,
            capacityRoomDays: cap,
            occupancyPct: Math.round((used / cap) * 1000) / 10,
          };
        }),
      bookingsByWebsite: Object.entries(siteMap).map(([website, v]) => ({
        website,
        billing: v.billing,
        nonChargeable: v.nonChargeable,
        total: v.billing + v.nonChargeable,
      })),
    };
  },

  async getRooms(): Promise<Room[]> {
    await delay(80);
    requireAuth();
    const db = loadDb();
    const today = getTodayISO();
    return db.rooms
      .slice()
      .sort((a, b) => a.number.localeCompare(b.number, undefined, { numeric: true }))
      .map((r) => withDerivedStatus(r, db.bookings, today));
  },

  async getAvailableRooms(
    checkInDate: string,
    checkOutDate: string,
    excludeBookingId?: string,
  ): Promise<Room[]> {
    await delay(70);
    requireAuth();
    if (!isValidISODate(checkInDate) || !isValidISODate(checkOutDate) || checkOutDate <= checkInDate) {
      return [];
    }
    const db = loadDb();
    const today = getTodayISO();
    return db.rooms
      .filter((room) => !hasOverlapConflict(db.bookings, room.id, checkInDate, checkOutDate, excludeBookingId))
      .sort((a, b) => a.number.localeCompare(b.number, undefined, { numeric: true }))
      .map((r) => withDerivedStatus(r, db.bookings, today));
  },

  async getWalkInSelectableRooms(
    checkInDate: string,
    checkOutDate: string,
    excludeBookingId?: string,
  ): Promise<WalkInSelectableRoomsResponse> {
    const db = loadDb();
    const rooms = await this.getAvailableRooms(checkInDate, checkOutDate, excludeBookingId);
    const activeRes = db.bookings.filter(
      (b) =>
        b.status === 'reserved' &&
        b.id !== excludeBookingId &&
        (!b.roomIds || b.roomIds.length === 0) &&
        b.checkInDate < checkOutDate &&
        b.checkOutDate > checkInDate,
    );
    const types: RoomType[] = ['2 Bedroom', '3 Bedroom'];
    const nights = Math.max(1, calculateNights(checkInDate, checkOutDate));
    const byType = types.map((rt) => {
      const totalFree = rooms.filter((r) => r.type === rt).length;
      let peakHeld = 0;
      for (let i = 0; i < nights; i += 1) {
        const d = addDaysISO(checkInDate, i);
        let sum = 0;
        for (const bk of activeRes) {
          if (bk.checkInDate <= d && bk.checkOutDate > d) {
            if (bk.roomCounts && bk.roomCounts.length > 0) {
              sum += bk.roomCounts
                .filter((rc) => rc.roomType === rt)
                .reduce((acc, rc) => acc + rc.count, 0);
            } else if (bk.roomType === rt) {
              sum += Math.max(1, bk.numRooms || 1);
            }
          }
        }
        if (sum > peakHeld) peakHeld = sum;
      }
      return {
        roomType: rt,
        totalFree,
        heldForReservations: peakHeld,
        selectableCount: Math.max(0, totalFree - peakHeld),
      };
    });
    const totals = {
      totalFree: byType.reduce((s, m) => s + m.totalFree, 0),
      heldForReservations: byType.reduce((s, m) => s + m.heldForReservations, 0),
      selectableCount: byType.reduce((s, m) => s + m.selectableCount, 0),
    };
    return { rooms, byType, totals };
  },

  async createRoom(input: RoomInput): Promise<Room> {
    await delay(120);
    requireAdmin();
    const db = loadDb();

    const roomNumber = input.number.trim();
    if (!roomNumber) throw new ApiError('Room number is required.', 400);
    if (!Number.isFinite(input.pricePerNight) || input.pricePerNight <= 0) {
      throw new ApiError('Price per night must be greater than ₹0.', 400);
    }
    if (db.rooms.some((r) => r.number.toLowerCase() === roomNumber.toLowerCase())) {
      throw new ApiError(`Room ${roomNumber} already exists.`, 409);
    }

    const newRoom: Omit<Room, 'status'> = {
      id: `room-${Date.now()}`,
      number: roomNumber,
      type: input.type,
      pricePerNight: roundMoney(input.pricePerNight),
      floor: input.floor?.trim() || undefined,
      notes: input.notes?.trim() || undefined,
    };

    db.rooms.push(newRoom);
    saveDb(db);
    return withDerivedStatus(newRoom, db.bookings);
  },

  async updateRoom(roomId: string, input: RoomInput): Promise<Room> {
    await delay(120);
    requireAdmin();
    const db = loadDb();

    const idx = db.rooms.findIndex((r) => r.id === roomId);
    if (idx === -1) throw new ApiError('Room not found.', 404);

    const roomNumber = input.number.trim();
    if (!roomNumber) throw new ApiError('Room number is required.', 400);
    if (!Number.isFinite(input.pricePerNight) || input.pricePerNight <= 0) {
      throw new ApiError('Price per night must be greater than ₹0.', 400);
    }
    if (
      db.rooms.some(
        (r) => r.id !== roomId && r.number.toLowerCase() === roomNumber.toLowerCase(),
      )
    ) {
      throw new ApiError(`Room ${roomNumber} already exists.`, 409);
    }

    const updated: Omit<Room, 'status'> = {
      ...db.rooms[idx],
      number: roomNumber,
      type: input.type,
      pricePerNight: roundMoney(input.pricePerNight),
      floor: input.floor?.trim() || undefined,
      notes: input.notes?.trim() || undefined,
    };
    db.rooms[idx] = updated;

    for (const booking of db.bookings) {
      if (booking.roomId === roomId) {
        booking.roomNumber = updated.number;
        booking.roomType = updated.type;
      }
    }
    for (const bill of db.bills) {
      const bk = db.bookings.find((b) => b.id === bill.bookingId);
      if (bk && bk.roomId === roomId) {
        bill.roomNumber = updated.number;
        bill.roomType = updated.type;
      }
    }

    saveDb(db);
    return withDerivedStatus(updated, db.bookings);
  },

  async deleteRoom(roomId: string): Promise<void> {
    await delay(120);
    requireAdmin();
    const db = loadDb();

    const hasActiveBookings = db.bookings.some(
      (b) => b.roomId === roomId && b.status !== 'cancelled',
    );
    if (hasActiveBookings) {
      throw new ApiError('Cannot delete a room that has active or past bookings.', 409);
    }

    db.rooms = db.rooms.filter((r) => r.id !== roomId);
    saveDb(db);
  },

  async getMaintenances(): Promise<RoomMaintenance[]> {
    return [];
  },

  async getRoomMaintenances(): Promise<RoomMaintenance[]> {
    return [];
  },

  async startRoomMaintenance(
    _roomId: string,
    _input: RoomMaintenanceCreateInput,
  ): Promise<RoomMaintenance> {
    throw new ApiError(
      'Room maintenance runs on the FastAPI backend. Start with VITE_USE_MOCK_API=false.',
      503,
    );
  },

  async markMaintenanceFixed(
    _roomId: string,
    _maintenanceId: string,
    _input: RoomMaintenanceFixInput,
  ): Promise<RoomMaintenance> {
    throw new ApiError(
      'Room maintenance runs on the FastAPI backend. Start with VITE_USE_MOCK_API=false.',
      503,
    );
  },

  async lookupGuestByPhone(phone: string): Promise<Guest | null> {
    await delay(60);
    requireAuth();
    const candidates = getPhoneLookupCandidates(phone);
    if (candidates.length === 0 || Math.max(...candidates.map((c) => c.length)) < 7) return null;

    const db = loadDb();
    const candidateSet = new Set(candidates);
    return db.guests.find((g) => candidateSet.has(g.phone.replace(/\D/g, ''))) ?? null;
  },

  async lookupGuestByGstin(gstin: string): Promise<Guest | null> {
    await delay(60);
    requireAuth();
    const norm = gstin.replace(/\s+/g, '').toUpperCase();
    if (norm.length < 10) return null;
    const db = loadDb();
    return db.guests.find((g) => (g.gstin ?? '').toUpperCase() === norm) ?? null;
  },

  async getGuests(query?: string): Promise<Guest[]> {
    await delay(70);
    requireAuth();
    const db = loadDb();
    if (query && query.trim()) {
      const digits = query.replace(/\D/g, '');
      if (!digits) return [];
      const patterns = [digits];
      if (digits.startsWith('91') && digits.length > 4) patterns.push(digits.slice(2));
      else if (digits.length >= 3) patterns.push(`91${digits}`);
      return db.guests
        .filter((g) => {
          const gd = g.phone.replace(/\D/g, '');
          return patterns.some((p) => gd.includes(p));
        })
        .slice(0, 8);
    }
    return db.guests.slice();
  },

  async getCalendarAvailability(month: string): Promise<CalendarAvailability> {
    await delay(60);
    requireAuth();
    return { month, startDate: `${month}-01`, endDate: `${month}-28`, days: [] };
  },

  async getCalendarRange(startDate: string, endDate: string): Promise<CalendarAvailability> {
    await delay(60);
    requireAuth();
    return { month: startDate.slice(0, 7), startDate, endDate, days: [] };
  },

  async getRangeAvailability(
    checkInDate: string,
    checkOutDate: string,
  ): Promise<RangeAvailability> {
    await delay(60);
    requireAuth();
    const db = loadDb();
    const types = ['2 Bedroom', '3 Bedroom'];
    return {
      checkInDate,
      checkOutDate,
      nights: Math.max(1, calculateNights(checkInDate, checkOutDate)),
      byType: types.map((roomType) => {
        const total = db.rooms.filter((r) => r.type === roomType).length;
        return { roomType, total, minAvailable: total, maxOccupied: 0, maxReserved: 0 };
      }),
    };
  },

  async getBookings(): Promise<Booking[]> {
    await delay(90);
    requireAuth();
    const db = loadDb();
    return db.bookings
      .slice()
      .sort((a, b) => b.checkInDate.localeCompare(a.checkInDate) || b.createdAt.localeCompare(a.createdAt));
  },

  async getBookingById(bookingId: string): Promise<Booking> {
    await delay(60);
    requireAuth();
    const booking = loadDb().bookings.find((b) => b.id === bookingId);
    if (!booking) throw new ApiError('Booking not found.', 404);
    return booking;
  },

  async createReservation(_input: CreateReservationInput): Promise<Booking> {
    await delay(100);
    requireAuth();
    throw new ApiError('Reservations require the FastAPI backend (VITE_USE_MOCK_API=false).', 503);
  },

  async updateReservation(_bookingId: string, _input: UpdateReservationInput): Promise<Booking> {
    requireAuth();
    throw new ApiError('Reservations require the FastAPI backend (VITE_USE_MOCK_API=false).', 503);
  },

  async getBookingPayments(): Promise<BookingPayment[]> {
    requireAuth();
    return [];
  },

  async recordBookingPayment(_bookingId: string, _input: BookingPaymentInput): Promise<Booking> {
    requireAuth();
    throw new ApiError('Payments require the FastAPI backend (VITE_USE_MOCK_API=false).', 503);
  },

  async markNoShow(bookingId: string): Promise<Booking> {
    await delay(90);
    requireAuth();
    const db = loadDb();
    const booking = db.bookings.find((b) => b.id === bookingId);
    if (!booking) throw new ApiError('Booking not found.', 404);
    booking.status = 'no_show';
    booking.updatedAt = new Date().toISOString();
    saveDb(db);
    return booking;
  },

  async createBooking(input: CreateBookingInput): Promise<{ booking: Booking; bill: Bill }> {
    await delay(140);
    requireAuth();
    const db = loadDb();

    const guestName = input.guestName.trim();
    const guestPhone = normalizePhone(input.guestPhone);
    const guestAddress = input.guestAddress?.trim() || undefined;

    if (!guestName) throw new ApiError('Guest name is required.', 400);
    if (!isValidPhone(guestPhone)) {
      throw new ApiError('Enter a valid phone number (at least 10 digits).', 400);
    }
    if (!isValidISODate(input.checkInDate) || !isValidISODate(input.checkOutDate)) {
      throw new ApiError('Please select valid check-in and check-out dates.', 400);
    }
    if (input.checkOutDate <= input.checkInDate) {
      throw new ApiError('Check-out date must be after the check-in date.', 400);
    }

    const targetRoomId = input.roomIds?.[0] ?? input.roomId;
    const room = db.rooms.find((r) => r.id === targetRoomId);
    if (!room) throw new ApiError('Selected room was not found.', 404);

    const conflict = hasOverlapConflict(db.bookings, room.id, input.checkInDate, input.checkOutDate);
    if (conflict) {
      throw new ApiError(
        `Room ${room.number} is already booked (${conflict.bookingCode}) for overlapping dates.`,
        409,
        'BOOKING_OVERLAP',
      );
    }

    const nowISO = new Date().toISOString();
    const today = getTodayISO();
    const phoneDigits = guestPhone.replace(/\D/g, '');
    let guest = db.guests.find((g) => g.phone.replace(/\D/g, '') === phoneDigits);
    if (guest) {
      guest.name = guestName;
      guest.address = guestAddress;
    } else {
      guest = {
        id: `guest-${Date.now()}`,
        name: guestName,
        phone: guestPhone,
        address: guestAddress,
        createdAt: today,
      };
      db.guests.push(guest);
    }

    const bookingSeq = db.bookingSeq++;
    const bookingId = `bk-${bookingSeq}`;
    const invoiceNumber = allocateInvoiceNumber(db, today);
    const numDays = Math.max(1, calculateNights(input.checkInDate, input.checkOutDate));
    const bookedThrough = input.bookedThrough?.trim() || 'Walk-in';
    const bookedThroughOther =
      bookedThrough.toLowerCase() === 'other' ? input.bookedThroughOther?.trim() || undefined : undefined;

    const nowUser = requireAuth();
    const isNc = input.bookingType === 'non_chargeable';
    const ncReason = isNc ? input.nonChargeableReason?.trim() : undefined;
    if (isNc && !ncReason) {
      throw new ApiError('A reason is required for Non-chargeable bookings.', 400);
    }

    const booking: Booking = {
      id: bookingId,
      bookingCode: `BK-${bookingSeq}`,
      billNumber: invoiceNumber,
      bookingDate: input.bookingDate || today,
      bookingMode: 'walk_in',
      roomId: room.id,
      roomIds: [room.id],
      roomNumber: room.number,
      roomNumbers: [room.number],
      roomType: room.type,
      numRooms: 1,
      agreedTotal: isNc ? 0 : room.pricePerNight * numDays,
      advanceTotal: 0,
      refundTotal: 0,
      netAdvance: 0,
      agreedBalance: isNc ? 0 : room.pricePerNight * numDays,
      payments: [],
      guestId: guest.id,
      guestName: guest.name,
      guestPhone: guest.phone,
      guestAddress: guest.address,
      gender: input.gender ?? 'not_specified',
      numPersons: Math.max(1, Number(input.numPersons) || 1),
      idChecked: Boolean(input.idChecked),
      checkInDate: input.checkInDate,
      checkInTime: input.checkInTime || '12:00',
      checkOutDate: input.checkOutDate,
      checkOutTime: input.checkOutTime || '11:00',
      numDays,
      bookedThrough,
      bookedThroughOther,
      bookingType: isNc ? 'non_chargeable' : 'billing',
      nonChargeableReason: ncReason,
      ncApprovalStatus: isNc ? (nowUser.role === 'admin' ? 'approved' : 'pending') : undefined,
      ncApprovedById: isNc && nowUser.role === 'admin' ? nowUser.id : undefined,
      ncApprovedAt: isNc && nowUser.role === 'admin' ? nowISO : undefined,
      pricePerNight: room.pricePerNight,
      status: 'checked_in',
      notes: input.notes?.trim() || undefined,
      createdAt: nowISO,
      updatedAt: nowISO,
    };

    const nights = numDays;
    const amounts = isNc
      ? {
          nights,
          roomSubtotal: 0,
          extraChargesTotal: 0,
          discount: 0,
          taxableAmount: 0,
          taxRate: db.settings.defaultTaxRate,
          cgstAmount: 0,
          sgstAmount: 0,
          taxAmount: 0,
          totalAmount: 0,
        }
      : computeBillAmounts({
          nights,
          roomPricePerNight: booking.pricePerNight,
          extraCharges: [],
          discount: 0,
          taxRate: db.settings.defaultTaxRate,
        });

    const rawBill: Bill = {
      id: `bill-${bookingId}`,
      invoiceNumber,
      invoiceDate: today,
      bookingId,
      bookingCode: booking.bookingCode,
      bookingDate: booking.bookingDate,
      guestId: guest.id,
      guestName: booking.guestName,
      guestPhone: booking.guestPhone,
      guestAddress: booking.guestAddress,
      gender: booking.gender,
      numPersons: booking.numPersons,
      bookedThrough: booking.bookedThrough,
      bookedThroughOther: booking.bookedThroughOther,
      bookingType: booking.bookingType,
      nonChargeableReason: booking.nonChargeableReason,
      ncApprovalStatus: booking.ncApprovalStatus,
      placeOfSupply: db.settings.placeOfSupply,
      roomNumber: booking.roomNumber,
      roomType: booking.roomType,
      checkInDate: booking.checkInDate,
      checkInTime: booking.checkInTime,
      checkOutDate: booking.checkOutDate,
      checkOutTime: booking.checkOutTime,
      roomPricePerNight: isNc ? 0 : booking.pricePerNight,
      extraCharges: [],
      ...amounts,
      amountReceived: 0,
      balance: isNc ? 0 : amounts.totalAmount,
      previousBalance: 0,
      currentBalance: isNc ? 0 : amounts.totalAmount,
      paymentStatus: isNc ? 'paid' : 'unpaid',
      updatedAt: nowISO,
    };

    const hydratedBill = hydrateBillBalances(db, rawBill);
    db.bookings.push(booking);
    db.bills.push(hydratedBill);
    saveDb(db);
    return { booking, bill: hydratedBill };
  },

  async updateBookingDates(
    bookingId: string,
    input: UpdateBookingDatesInput,
  ): Promise<{ booking: Booking; bill: Bill }> {
    await delay(120);
    requireAuth();
    const db = loadDb();

    const booking = db.bookings.find((b) => b.id === bookingId);
    if (!booking) throw new ApiError('Booking not found.', 404);
    if (booking.status === 'cancelled') {
      throw new ApiError('Cancelled bookings cannot be edited.', 400);
    }
    if (!isValidISODate(input.checkInDate) || !isValidISODate(input.checkOutDate)) {
      throw new ApiError('Please select valid check-in and check-out dates.', 400);
    }
    if (input.checkOutDate <= input.checkInDate) {
      throw new ApiError('Check-out date must be after the check-in date.', 400);
    }

    const targetRoomId = input.roomId ?? booking.roomId;
    const room = db.rooms.find((r) => r.id === targetRoomId);
    if (!room) throw new ApiError('Selected room not found.', 404);

    const conflict = hasOverlapConflict(
      db.bookings,
      room.id,
      input.checkInDate,
      input.checkOutDate,
      booking.id,
    );
    if (conflict) {
      throw new ApiError(
        `Room ${room.number} is already booked (${conflict.bookingCode}) for overlapping dates.`,
        409,
        'BOOKING_OVERLAP',
      );
    }

    const nowUser = requireAuth();
    const nowISO = new Date().toISOString();
    const roomChanged = room.id !== booking.roomId;
    if (input.bookingDate) booking.bookingDate = input.bookingDate;
    if (input.gender) booking.gender = input.gender;
    if (input.numPersons) booking.numPersons = Math.max(1, Number(input.numPersons) || 1);
    if (input.checkInTime) booking.checkInTime = input.checkInTime;
    if (input.checkOutTime) booking.checkOutTime = input.checkOutTime;
    if (input.bookedThrough) {
      booking.bookedThrough = input.bookedThrough.trim() || 'Walk-in';
      booking.bookedThroughOther =
        booking.bookedThrough.toLowerCase() === 'other'
          ? input.bookedThroughOther?.trim() || undefined
          : undefined;
    }

    const billIdx = db.bills.findIndex((b) => b.bookingId === booking.id);
    if (billIdx === -1) throw new ApiError('Linked bill not found.', 404);
    const bill = db.bills[billIdx];

    if (input.bookingType === 'non_chargeable') {
      if (bill.amountReceived > 0 || bill.extraCharges.length > 0) {
        throw new ApiError('A booking with any payment or extra charge must remain Billing.', 400);
      }
      const r = (input.nonChargeableReason ?? booking.nonChargeableReason ?? '').trim();
      if (!r) throw new ApiError('A reason is required for Non-chargeable bookings.', 400);
      booking.bookingType = 'non_chargeable';
      booking.nonChargeableReason = r;
      if (!booking.ncApprovalStatus) {
        booking.ncApprovalStatus = nowUser.role === 'admin' ? 'approved' : 'pending';
      }
    } else if (input.bookingType === 'billing') {
      booking.bookingType = 'billing';
      booking.nonChargeableReason = undefined;
      booking.ncApprovalStatus = undefined;
    }

    booking.checkInDate = input.checkInDate;
    booking.checkOutDate = input.checkOutDate;
    booking.numDays = Math.max(1, calculateNights(input.checkInDate, input.checkOutDate));
    booking.roomId = room.id;
    booking.roomNumber = room.number;
    booking.roomType = room.type;
    if (roomChanged) {
      booking.pricePerNight = room.pricePerNight;
    }
    booking.updatedAt = nowISO;

    const nights = booking.numDays;
    const isNc = booking.bookingType === 'non_chargeable';
    const amounts = isNc
      ? {
          nights,
          roomSubtotal: 0,
          extraChargesTotal: 0,
          discount: 0,
          taxableAmount: 0,
          taxRate: bill.taxRate,
          cgstAmount: 0,
          sgstAmount: 0,
          taxAmount: 0,
          totalAmount: 0,
        }
      : computeBillAmounts({
          nights,
          roomPricePerNight: booking.pricePerNight,
          extraCharges: bill.extraCharges,
          discount: bill.discount,
          taxRate: bill.taxRate,
        });

    const amountReceived = isNc
      ? 0
      : bill.paymentStatus === 'paid'
        ? amounts.totalAmount
        : Math.min(bill.amountReceived, amounts.totalAmount);

    const updatedBill = hydrateBillBalances(db, {
      ...bill,
      bookingDate: booking.bookingDate,
      gender: booking.gender,
      numPersons: booking.numPersons,
      bookedThrough: booking.bookedThrough,
      bookedThroughOther: booking.bookedThroughOther,
      bookingType: booking.bookingType,
      nonChargeableReason: booking.nonChargeableReason,
      ncApprovalStatus: booking.ncApprovalStatus,
      roomNumber: booking.roomNumber,
      roomType: booking.roomType,
      checkInDate: booking.checkInDate,
      checkInTime: booking.checkInTime,
      checkOutDate: booking.checkOutDate,
      checkOutTime: booking.checkOutTime,
      roomPricePerNight: isNc ? 0 : booking.pricePerNight,
      extraCharges: isNc ? [] : bill.extraCharges,
      ...amounts,
      amountReceived,
      balance: isNc ? 0 : roundMoney(Math.max(0, amounts.totalAmount - amountReceived)),
      paymentStatus: isNc || (amountReceived >= amounts.totalAmount && amounts.totalAmount > 0) ? 'paid' : 'unpaid',
      updatedAt: nowISO,
    });
    db.bills[billIdx] = updatedBill;

    saveDb(db);
    return { booking, bill: updatedBill };
  },

  async checkInBooking(bookingId: string, _input?: ReservationCheckInInput): Promise<Booking> {
    await delay(90);
    requireAuth();
    const db = loadDb();
    const booking = db.bookings.find((b) => b.id === bookingId);
    if (!booking) throw new ApiError('Booking not found.', 404);
    if (booking.status !== 'reserved') {
      throw new ApiError('Only reserved bookings can be checked in.', 400);
    }
    booking.status = 'checked_in';
    booking.updatedAt = new Date().toISOString();
    saveDb(db);
    return booking;
  },

  async checkOutBooking(bookingId: string, input?: CheckOutBookingInput): Promise<Booking> {
    await delay(90);
    requireAuth();
    const db = loadDb();
    const booking = db.bookings.find((b) => b.id === bookingId);
    if (!booking) throw new ApiError('Booking not found.', 404);
    if (booking.status !== 'checked_in') {
      throw new ApiError('Only checked-in guests can be checked out.', 400);
    }
    const extraAmt = roundMoney(Math.max(0, Number(input?.extraAmount) || 0));
    if (input?.extraAmount !== undefined && Number(input.extraAmount) < 0) {
      throw new ApiError('Extra amount cannot be negative.', 400);
    }
    if (extraAmt > 0) {
      if (booking.bookingType === 'non_chargeable') {
        throw new ApiError(
          'Non-chargeable bookings cannot have a late check-out charge. Enter 0 or switch to Billing first.',
          400,
        );
      }
      const bill = db.bills.find((b) => b.bookingId === booking.id);
      if (bill) {
        bill.extraCharges.push({
          id: `chg-${Date.now()}`,
          description: 'Late check-out charge',
          amount: extraAmt,
          sac: '996311',
        });
        const amounts = computeBillAmounts({
          nights: bill.nights,
          roomPricePerNight: bill.roomPricePerNight,
          extraCharges: bill.extraCharges,
          discount: bill.discount,
          taxRate: bill.taxRate,
        });
        Object.assign(bill, amounts);
        bill.balance = roundMoney(Math.max(0, bill.totalAmount - bill.amountReceived));
        bill.paymentStatus = bill.balance === 0 && bill.totalAmount > 0 ? 'paid' : 'unpaid';
        bill.updatedAt = new Date().toISOString();
      }
    }
    booking.actualCheckOutDate = input?.actualCheckOutDate || getTodayISO();
    booking.actualCheckOutTime = input?.actualCheckOutTime || '11:00';
    booking.status = 'checked_out';
    booking.updatedAt = new Date().toISOString();
    saveDb(db);
    return booking;
  },

  async extendBooking(
    bookingId: string,
    input: ExtendStayInput,
  ): Promise<{ booking: Booking; bill: Bill | null }> {
    await delay(90);
    const user = requireAuth();
    const db = loadDb();
    const booking = db.bookings.find((b) => b.id === bookingId);
    if (!booking) throw new ApiError('Booking not found.', 404);
    if (booking.status !== 'checked_in') {
      throw new ApiError('Only checked-in guests can extend their stay.', 400);
    }
    const oldDate = booking.checkOutDate;
    const oldTime = booking.checkOutTime || '11:00';
    if (
      input.newCheckOutDate < oldDate ||
      (input.newCheckOutDate === oldDate && input.newCheckOutTime <= oldTime)
    ) {
      throw new ApiError(
        'New check-out date and time must be later than the current scheduled check-out.',
        400,
      );
    }
    const conflict = db.bookings.find(
      (b) =>
        b.id !== booking.id &&
        (b.status === 'reserved' || b.status === 'checked_in') &&
        booking.roomIds.some((rid) => b.roomIds.includes(rid)) &&
        datesOverlap(oldDate, input.newCheckOutDate, b.checkInDate, b.checkOutDate),
    );
    if (conflict) {
      throw new ApiError(
        `Room is already assigned to ${conflict.bookingCode} for overlapping dates.`,
        409,
      );
    }
    booking.checkOutDate = input.newCheckOutDate;
    booking.checkOutTime = input.newCheckOutTime;
    booking.numDays = Math.max(1, calculateNights(booking.checkInDate, booking.checkOutDate));
    booking.updatedAt = new Date().toISOString();
    const bill = db.bills.find((b) => b.bookingId === booking.id) ?? null;
    if (bill) {
      const isNonBill =
        booking.bookingType === 'non_bill' || booking.bookingType === 'non_chargeable';
      const amounts = computeBillAmounts({
        nights: booking.numDays,
        roomPricePerNight: bill.roomPricePerNight,
        extraCharges: bill.extraCharges,
        discount: bill.discount,
        taxRate: isNonBill ? 0 : bill.taxRate,
      });
      Object.assign(bill, amounts);
      bill.checkOutDate = input.newCheckOutDate;
      bill.checkOutTime = input.newCheckOutTime;
      bill.balance = roundMoney(Math.max(0, bill.totalAmount - bill.amountReceived));
      bill.paymentStatus = bill.balance === 0 && bill.totalAmount > 0 ? 'paid' : 'unpaid';
      bill.updatedAt = new Date().toISOString();
    }
    const key = `${DB_STORAGE_KEY}_ext_${bookingId}`;
    const existing: StayExtension[] = JSON.parse(localStorage.getItem(key) || '[]');
    existing.unshift({
      id: `ext-${Date.now()}`,
      bookingId,
      previousCheckOutDate: oldDate,
      previousCheckOutTime: oldTime,
      newCheckOutDate: input.newCheckOutDate,
      newCheckOutTime: input.newCheckOutTime,
      extraNights: calculateNights(oldDate, input.newCheckOutDate),
      previousTotal: bill ? bill.totalAmount : 0,
      newTotal: bill ? bill.totalAmount : 0,
      reason: input.reason?.trim() || null,
      extendedById: user.id,
      extendedByName: user.name,
      createdAt: new Date().toISOString(),
    });
    localStorage.setItem(key, JSON.stringify(existing));
    saveDb(db);
    return { booking, bill };
  },

  async getBookingExtensions(bookingId: string): Promise<StayExtension[]> {
    await delay(50);
    requireAuth();
    const key = `${DB_STORAGE_KEY}_ext_${bookingId}`;
    return JSON.parse(localStorage.getItem(key) || '[]');
  },

  async getExtendAvailability(
    bookingId: string,
    newCheckOutDate: string,
  ): Promise<ExtendAvailabilityResponse> {
    await delay(60);
    requireAuth();
    const db = loadDb();
    const booking = db.bookings.find((b) => b.id === bookingId);
    if (!booking) throw new ApiError('Booking not found.', 404);
    const extraNights = calculateNights(booking.checkOutDate, newCheckOutDate);
    const assigned = db.rooms
      .filter((r) => booking.roomIds.includes(r.id))
      .map((r) => ({ id: r.id, number: r.number, type: r.type, floor: r.floor ?? null }));
    if (extraNights === 0) {
      return {
        bookingId,
        currentCheckOutDate: booking.checkOutDate,
        newCheckOutDate,
        extraNights: 0,
        sameRoomsAvailable: true,
        sameRoomsConflictMessage: null,
        assignedRooms: assigned,
        freeRooms: assigned,
        byType: [],
      };
    }
    const conflict = db.bookings.find(
      (b) =>
        b.id !== booking.id &&
        (b.status === 'reserved' || b.status === 'checked_in') &&
        booking.roomIds.some((rid) => b.roomIds.includes(rid)) &&
        datesOverlap(booking.checkOutDate, newCheckOutDate, b.checkInDate, b.checkOutDate),
    );
    const freeRooms = db.rooms
      .filter(
        (r) =>
          !db.bookings.some(
            (b) =>
              b.id !== booking.id &&
              (b.status === 'reserved' || b.status === 'checked_in') &&
              b.roomIds.includes(r.id) &&
              datesOverlap(booking.checkOutDate, newCheckOutDate, b.checkInDate, b.checkOutDate),
          ),
      )
      .map((r) => ({ id: r.id, number: r.number, type: r.type, floor: r.floor ?? null }));
    return {
      bookingId,
      currentCheckOutDate: booking.checkOutDate,
      newCheckOutDate,
      extraNights,
      sameRoomsAvailable: !conflict,
      sameRoomsConflictMessage: conflict
        ? `Room is already assigned to ${conflict.bookingCode} for overlapping dates.`
        : null,
      assignedRooms: assigned,
      freeRooms,
      byType: [],
    };
  },

  async decideNonChargeable(
    bookingId: string,
    approved: boolean,
    reason?: string,
  ): Promise<{ booking: Booking; bill: Bill }> {
    await delay(100);
    const admin = requireAdmin();
    const db = loadDb();
    const booking = db.bookings.find((b) => b.id === bookingId);
    if (!booking) throw new ApiError('Booking not found.', 404);
    booking.ncApprovalStatus = approved ? 'approved' : 'rejected';
    booking.ncApprovedById = admin.id;
    booking.ncApprovedAt = new Date().toISOString();
    if (!approved) {
      booking.bookingType = 'billing';
    } else if (reason?.trim()) {
      booking.nonChargeableReason = reason.trim();
    }
    const bill = db.bills.find((b) => b.bookingId === bookingId)!;
    saveDb(db);
    return { booking, bill: hydrateBillBalances(db, bill) };
  },

  async cancelBooking(bookingId: string, reason: string): Promise<Booking> {
    await delay(100);
    const user = requireAuth();
    const trimmed = reason.trim();
    if (!trimmed) throw new ApiError('Cancellation reason is required.', 400);
    const db = loadDb();
    const booking = db.bookings.find((b) => b.id === bookingId);
    if (!booking) throw new ApiError('Booking not found.', 404);
    if (booking.status === 'checked_out') {
      throw new ApiError('Completed stays cannot be cancelled.', 400);
    }
    const now = new Date().toISOString();
    booking.status = 'cancelled';
    booking.cancellationReason = trimmed;
    booking.cancelledById = user.id;
    booking.cancelledAt = now;
    booking.updatedAt = now;
    saveDb(db);
    return booking;
  },

  async deleteBooking(bookingId: string): Promise<void> {
    await delay(100);
    requireAuth();
    const db = loadDb();
    const idx = db.bookings.findIndex((b) => b.id === bookingId);
    if (idx === -1) throw new ApiError('Booking not found.', 404);
    const bk = db.bookings[idx];
    if (bk.status !== 'cancelled' && bk.status !== 'no_show') {
      throw new ApiError(
        'Only cancelled or no-show bookings can be permanently deleted. Please cancel first.',
        405,
      );
    }
    db.bookings.splice(idx, 1);
    db.bills = db.bills.filter((bill) => bill.bookingId !== bookingId);
    saveDb(db);
  },

  async exportBookingsExcel(): Promise<void> {
    throw new ApiError('Excel export requires the live FastAPI backend.', 400);
  },

  async getBills(): Promise<Bill[]> {
    await delay(80);
    requireAuth();
    const db = loadDb();
    return db.bills
      .map((bill) => hydrateBillBalances(db, bill))
      .sort((a, b) => b.checkInDate.localeCompare(a.checkInDate));
  },

  async getBillByBookingId(bookingId: string): Promise<Bill> {
    await delay(70);
    requireAuth();
    const db = loadDb();
    const bill = db.bills.find((b) => b.bookingId === bookingId);
    if (!bill) throw new ApiError('Bill not found for this booking.', 404);
    return hydrateBillBalances(db, bill);
  },

  async updateBill(bookingId: string, input: UpdateBillInput): Promise<Bill> {
    await delay(110);
    requireAuth();
    const db = loadDb();
    const idx = db.bills.findIndex((b) => b.bookingId === bookingId);
    if (idx === -1) throw new ApiError('Bill not found.', 404);
    const existing = db.bills[idx];

    const sanitizedExtras = input.extraCharges.map((c) => ({
      id: c.id || `ex-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      description: c.description.trim() || 'Extra charge',
      amount: roundMoney(Math.max(0, Number(c.amount) || 0)),
      sac: c.sac?.trim() || undefined,
    }));

    const amounts = computeBillAmounts({
      nights: existing.nights,
      roomPricePerNight: existing.roomPricePerNight,
      extraCharges: sanitizedExtras,
      discount: input.discount,
      taxRate: input.taxRate,
    });

    const amountReceived =
      input.amountReceived !== undefined
        ? roundMoney(Math.max(0, Math.min(input.amountReceived, amounts.totalAmount)))
        : input.paymentStatus === 'paid'
          ? amounts.totalAmount
          : 0;

    const balance = roundMoney(Math.max(0, amounts.totalAmount - amountReceived));
    const derivedStatus =
      input.amountReceived !== undefined
        ? balance === 0
          ? 'paid'
          : 'unpaid'
        : input.paymentStatus;

    const nowISO = new Date().toISOString();
    const updated = hydrateBillBalances(db, {
      ...existing,
      extraCharges: sanitizedExtras,
      ...amounts,
      placeOfSupply: input.placeOfSupply?.trim() || existing.placeOfSupply || db.settings.placeOfSupply,
      amountReceived,
      balance,
      paymentStatus: derivedStatus,
      paidAt: derivedStatus === 'paid' ? (existing.paidAt ?? getTodayISO()) : undefined,
      updatedAt: nowISO,
    });

    db.bills[idx] = updated;
    saveDb(db);
    return updated;
  },

  async getReport(filter: ReportFilter): Promise<ReportResult> {
    await delay(100);
    requireAuth();
    const db = loadDb();

    if (!isValidISODate(filter.startDate) || !isValidISODate(filter.endDate)) {
      throw new ApiError('Please select a valid date range.', 400);
    }
    if (filter.endDate < filter.startDate) {
      throw new ApiError('End date cannot be before start date.', 400);
    }

    const cancelledBookingIds = new Set(
      db.bookings.filter((b) => b.status === 'cancelled').map((b) => b.id),
    );

    const bills = db.bills
      .filter((bill) => {
        if (cancelledBookingIds.has(bill.bookingId)) return false;
        return bill.checkOutDate >= filter.startDate && bill.checkInDate <= filter.endDate;
      })
      .map((bill) => hydrateBillBalances(db, bill))
      .sort((a, b) => a.checkInDate.localeCompare(b.checkInDate));

    const totalRoomRevenue = roundMoney(bills.reduce((s, b) => s + b.roomSubtotal, 0));
    const totalExtraCharges = roundMoney(bills.reduce((s, b) => s + b.extraChargesTotal, 0));
    const totalDiscounts = roundMoney(bills.reduce((s, b) => s + b.discount, 0));
    const totalTax = roundMoney(bills.reduce((s, b) => s + b.taxAmount, 0));
    const grandTotal = roundMoney(bills.reduce((s, b) => s + b.totalAmount, 0));
    const paidTotal = roundMoney(bills.reduce((s, b) => s + b.amountReceived, 0));
    const unpaidTotal = roundMoney(bills.reduce((s, b) => s + b.balance, 0));

    return {
      startDate: filter.startDate,
      endDate: filter.endDate,
      bills,
      totalBills: bills.length,
      totalRoomRevenue,
      totalExtraCharges,
      totalDiscounts,
      totalTax,
      grandTotal,
      paidTotal,
      unpaidTotal,
    };
  },

  async getSettings(): Promise<AppSettings> {
    await delay(50);
    requireAuth();
    return loadDb().settings;
  },

  async updateSettings(settings: AppSettings): Promise<AppSettings> {
    await delay(90);
    requireAdmin();
    const db = loadDb();
    db.settings = {
      ...settings,
      defaultTaxRate: Math.max(0, Math.min(100, Number(settings.defaultTaxRate) || 0)),
    };
    saveDb(db);
    return db.settings;
  },

  async extractIdAutofill(input: IdAutofillInput): Promise<IdAutofillResult> {
    await delay(120);
    requireAuth();
    if (!input.consent) {
      throw new ApiError('Guest consent is required before scanning an ID image.', 400);
    }
    throw new ApiError(
      'Offline QR + RapidOCR extraction runs on the FastAPI backend. Start the backend with VITE_USE_MOCK_API=false or enter guest details manually.',
      503,
      'OCR_BACKEND_REQUIRED',
    );
  },

  async resetDemoData(): Promise<void> {
    await delay(90);
    const seeded = createSeedDatabase();
    saveDb(seeded);
  },
};
