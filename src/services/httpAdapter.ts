import { env } from '../config/env';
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
  type StayExtension,
  type UpdateBillInput,
  type UpdateBookingDatesInput,
  type UpdateReservationInput,
  type User,
  type WalkInSelectableRoomsResponse,
} from '../types';
import type { ApiService } from './types';

function apiUrl(path: string): string {
  return `${env.apiBaseUrl}${path}`;
}

function toNumber(val: unknown): number {
  const n = Number(val);
  return Number.isFinite(n) ? n : 0;
}

function normalizeRoom(raw: Room): Room {
  return { ...raw, pricePerNight: toNumber(raw.pricePerNight) };
}

function normalizeBooking(raw: Booking): Booking {
  return {
    ...raw,
    pricePerNight: toNumber(raw.pricePerNight),
    bookingMode: raw.bookingMode ?? 'walk_in',
    roomIds: raw.roomIds ?? (raw.roomId ? [raw.roomId] : []),
    roomNumbers: raw.roomNumbers ?? [],
    numRooms: raw.numRooms ?? 1,
    roomCounts: raw.roomCounts ?? [],
    agreedTotal: raw.agreedTotal !== undefined && raw.agreedTotal !== null ? toNumber(raw.agreedTotal) : null,
    advanceTotal: toNumber(raw.advanceTotal),
    refundTotal: toNumber(raw.refundTotal),
    netAdvance: toNumber(raw.netAdvance),
    agreedBalance: raw.agreedBalance !== undefined && raw.agreedBalance !== null ? toNumber(raw.agreedBalance) : null,
    payments: (raw.payments ?? []).map((p) => ({ ...p, amount: toNumber(p.amount) })),
  };
}

function normalizeBill(raw: Bill): Bill {
  return {
    ...raw,
    roomPricePerNight: toNumber(raw.roomPricePerNight),
    roomSubtotal: toNumber(raw.roomSubtotal),
    extraCharges: (raw.extraCharges ?? []).map((c) => ({ ...c, amount: toNumber(c.amount) })),
    extraChargesTotal: toNumber(raw.extraChargesTotal),
    discount: toNumber(raw.discount),
    taxableAmount: toNumber(raw.taxableAmount),
    taxRate: toNumber(raw.taxRate),
    cgstAmount: toNumber(raw.cgstAmount),
    sgstAmount: toNumber(raw.sgstAmount),
    taxAmount: toNumber(raw.taxAmount),
    totalAmount: toNumber(raw.totalAmount),
    amountReceived: toNumber(raw.amountReceived),
    balance: toNumber(raw.balance),
    previousBalance: toNumber(raw.previousBalance),
    currentBalance: toNumber(raw.currentBalance),
  };
}

function normalizeSettings(raw: AppSettings): AppSettings {
  return { ...raw, defaultTaxRate: toNumber(raw.defaultTaxRate) };
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (!(init.body instanceof FormData) && init.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const res = await fetch(apiUrl(path), {
    ...init,
    headers,
    credentials: 'include', // Send/receive HttpOnly session cookie
  });

  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const errBody = (await res.json()) as { detail?: unknown };
      if (typeof errBody.detail === 'string') {
        message = errBody.detail;
      } else if (Array.isArray(errBody.detail) && errBody.detail.length > 0) {
        const formatted = errBody.detail
          .map((item) => {
            if (typeof item === 'string') return item;
            if (item && typeof item === 'object' && 'msg' in item) {
              const msg = String((item as { msg?: unknown }).msg ?? '').replace(
                /^Value error,\s*/i,
                '',
              );
              const loc = Array.isArray((item as { loc?: unknown[] }).loc)
                ? (item as { loc: unknown[] }).loc.filter((x) => x !== 'body').join(' → ')
                : '';
              return loc ? `${loc}: ${msg}` : msg;
            }
            return '';
          })
          .filter(Boolean)
          .join(' · ');
        if (formatted) message = formatted;
      } else if (errBody.detail && typeof errBody.detail === 'object') {
        message = JSON.stringify(errBody.detail);
      }
    } catch {
      // keep default message
    }
    throw new ApiError(message, res.status);
  }

  if (res.status === 204) {
    return undefined as T;
  }

  return (await res.json()) as T;
}

/**
 * HTTP adapter connected to the local FastAPI + SQLite backend.
 * Uses relative paths when VITE_API_BASE_URL is empty, or env.apiBaseUrl when configured.
 */
export const httpAdapter: ApiService = {
  async login(credentials: LoginCredentials): Promise<User> {
    return request<User>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify(credentials),
    });
  },

  async logout(): Promise<void> {
    await request<void>('/api/auth/logout', { method: 'POST' });
  },

  async getCurrentUser(): Promise<User | null> {
    return request<User | null>('/api/auth/me');
  },

  async getDashboardSummary(): Promise<DashboardSummary> {
    const raw = await request<DashboardSummary>('/api/dashboard');
    return {
      ...raw,
      todayCheckIns: raw.todayCheckIns.map(normalizeBooking),
      todayCheckOuts: raw.todayCheckOuts.map(normalizeBooking),
      overdueCheckOuts: (raw.overdueCheckOuts ?? []).map(normalizeBooking),
      dueTodayCheckOuts: (raw.dueTodayCheckOuts ?? []).map(normalizeBooking),
      roomsFreeTonight: raw.roomsFreeTonight ?? [],
      unpaidAmount: raw.unpaidAmount !== undefined ? toNumber(raw.unpaidAmount) : undefined,
    };
  },

  async getDashboardAnalytics(startDate: string, endDate: string): Promise<DashboardAnalytics> {
    const params = new URLSearchParams({ startDate, endDate });
    const raw = await request<DashboardAnalytics>(`/api/dashboard/analytics?${params.toString()}`);
    return {
      ...raw,
      monthlyRevenue: (raw.monthlyRevenue ?? []).map((p) => ({
        month: p.month,
        revenue: toNumber(p.revenue),
      })),
    };
  },

  async getRooms(): Promise<Room[]> {
    const rows = await request<Room[]>('/api/rooms');
    return rows.map(normalizeRoom);
  },

  async getAvailableRooms(
    checkInDate: string,
    checkOutDate: string,
    excludeBookingId?: string,
  ): Promise<Room[]> {
    const params = new URLSearchParams({ checkInDate, checkOutDate });
    if (excludeBookingId) params.set('excludeBookingId', excludeBookingId);
    const rows = await request<Room[]>(`/api/rooms/available?${params.toString()}`);
    return rows.map(normalizeRoom);
  },

  async getWalkInSelectableRooms(
    checkInDate: string,
    checkOutDate: string,
    excludeBookingId?: string,
  ): Promise<WalkInSelectableRoomsResponse> {
    const params = new URLSearchParams({
      checkInDate,
      checkOutDate,
      includeMeta: 'true',
    });
    if (excludeBookingId) params.set('excludeBookingId', excludeBookingId);
    const raw = await request<WalkInSelectableRoomsResponse>(
      `/api/rooms/available?${params.toString()}`,
    );
    return {
      rooms: (raw.rooms ?? []).map(normalizeRoom),
      byType: raw.byType ?? [],
      totals: raw.totals,
    };
  },

  async createRoom(input: RoomInput): Promise<Room> {
    const raw = await request<Room>('/api/rooms', {
      method: 'POST',
      body: JSON.stringify({ ...input, pricePerNight: String(input.pricePerNight) }),
    });
    return normalizeRoom(raw);
  },

  async updateRoom(roomId: string, input: RoomInput): Promise<Room> {
    const raw = await request<Room>(`/api/rooms/${encodeURIComponent(roomId)}`, {
      method: 'PUT',
      body: JSON.stringify({ ...input, pricePerNight: String(input.pricePerNight) }),
    });
    return normalizeRoom(raw);
  },

  async deleteRoom(roomId: string): Promise<void> {
    await request<void>(`/api/rooms/${encodeURIComponent(roomId)}`, { method: 'DELETE' });
  },

  async getMaintenances(status?: string): Promise<RoomMaintenance[]> {
    const qs = status ? `?status=${encodeURIComponent(status)}` : '';
    return request<RoomMaintenance[]>(`/api/maintenance${qs}`);
  },

  async getRoomMaintenances(roomId: string): Promise<RoomMaintenance[]> {
    return request<RoomMaintenance[]>(`/api/rooms/${encodeURIComponent(roomId)}/maintenance`);
  },

  async startRoomMaintenance(
    roomId: string,
    input: RoomMaintenanceCreateInput,
  ): Promise<RoomMaintenance> {
    return request<RoomMaintenance>(`/api/rooms/${encodeURIComponent(roomId)}/maintenance`, {
      method: 'POST',
      body: JSON.stringify({
        startDate: input.startDate,
        expectedReadyDate: input.expectedReadyDate || null,
        issueDescription: input.issueDescription,
        notes: input.notes || null,
      }),
    });
  },

  async markMaintenanceFixed(
    roomId: string,
    maintenanceId: string,
    input: RoomMaintenanceFixInput,
  ): Promise<RoomMaintenance> {
    return request<RoomMaintenance>(
      `/api/rooms/${encodeURIComponent(roomId)}/maintenance/${encodeURIComponent(maintenanceId)}/fix`,
      {
        method: 'POST',
        body: JSON.stringify({
          fixedDate: input.fixedDate,
          repairCost: String(input.repairCost ?? 0),
          paymentMode: input.paymentMode,
          vendorName: input.vendorName || null,
          description: input.description || null,
          notes: input.notes || null,
        }),
      },
    );
  },

  async lookupGuestByPhone(phone: string): Promise<Guest | null> {
    const params = new URLSearchParams({ phone });
    return request<Guest | null>(`/api/guests/lookup?${params.toString()}`);
  },

  async lookupGuestByGstin(gstin: string): Promise<Guest | null> {
    const params = new URLSearchParams({ gstin });
    return request<Guest | null>(`/api/guests/lookup-gstin?${params.toString()}`);
  },

  async getGuests(query?: string): Promise<Guest[]> {
    const suffix = query && query.trim() ? `?q=${encodeURIComponent(query.trim())}` : '';
    return request<Guest[]>(`/api/guests${suffix}`);
  },

  async getCalendarAvailability(month: string): Promise<CalendarAvailability> {
    const params = new URLSearchParams({ month });
    return request<CalendarAvailability>(`/api/availability/calendar?${params.toString()}`);
  },

  async getCalendarRange(startDate: string, endDate: string): Promise<CalendarAvailability> {
    const params = new URLSearchParams({ startDate, endDate });
    return request<CalendarAvailability>(`/api/availability/calendar?${params.toString()}`);
  },

  async getRangeAvailability(
    checkInDate: string,
    checkOutDate: string,
    excludeBookingId?: string,
  ): Promise<RangeAvailability> {
    const params = new URLSearchParams({ checkInDate, checkOutDate });
    if (excludeBookingId) params.set('excludeBookingId', excludeBookingId);
    return request<RangeAvailability>(`/api/availability/range?${params.toString()}`);
  },

  async getBookings(): Promise<Booking[]> {
    const rows = await request<Booking[]>('/api/bookings');
    return rows.map(normalizeBooking);
  },

  async getBookingById(bookingId: string): Promise<Booking> {
    const raw = await request<Booking>(`/api/bookings/${encodeURIComponent(bookingId)}`);
    return normalizeBooking(raw);
  },

  async createReservation(input: CreateReservationInput): Promise<Booking> {
    const raw = await request<Booking>('/api/reservations', {
      method: 'POST',
      body: JSON.stringify({
        ...input,
        agreedTotal: String(input.agreedTotal),
        advanceAmount: input.advanceAmount !== undefined ? String(input.advanceAmount) : undefined,
      }),
    });
    return normalizeBooking(raw);
  },

  async updateReservation(bookingId: string, input: UpdateReservationInput): Promise<Booking> {
    const raw = await request<Booking>(`/api/reservations/${encodeURIComponent(bookingId)}`, {
      method: 'PUT',
      body: JSON.stringify({
        ...input,
        agreedTotal: String(input.agreedTotal),
      }),
    });
    return normalizeBooking(raw);
  },

  async getBookingPayments(bookingId: string): Promise<BookingPayment[]> {
    const rows = await request<BookingPayment[]>(
      `/api/bookings/${encodeURIComponent(bookingId)}/payments`,
    );
    return rows.map((p) => ({ ...p, amount: toNumber(p.amount) }));
  },

  async recordBookingPayment(bookingId: string, input: BookingPaymentInput): Promise<Booking> {
    const raw = await request<Booking>(`/api/bookings/${encodeURIComponent(bookingId)}/payments`, {
      method: 'POST',
      body: JSON.stringify({ ...input, amount: String(input.amount) }),
    });
    return normalizeBooking(raw);
  },

  async markNoShow(bookingId: string): Promise<Booking> {
    const raw = await request<Booking>(`/api/bookings/${encodeURIComponent(bookingId)}/no-show`, {
      method: 'POST',
    });
    return normalizeBooking(raw);
  },

  async createBooking(input: CreateBookingInput): Promise<{ booking: Booking; bill: Bill }> {
    const raw = await request<{ booking: Booking; bill: Bill }>('/api/bookings', {
      method: 'POST',
      body: JSON.stringify(input),
    });
    return { booking: normalizeBooking(raw.booking), bill: normalizeBill(raw.bill) };
  },

  async updateBookingDates(
    bookingId: string,
    input: UpdateBookingDatesInput,
  ): Promise<{ booking: Booking; bill: Bill | null }> {
    const raw = await request<{ booking: Booking; bill: Bill | null }>(
      `/api/bookings/${encodeURIComponent(bookingId)}/dates`,
      {
        method: 'PUT',
        body: JSON.stringify({
          ...input,
          agreedTotal: input.agreedTotal !== undefined ? String(input.agreedTotal) : undefined,
        }),
      },
    );
    return {
      booking: normalizeBooking(raw.booking),
      bill: raw.bill ? normalizeBill(raw.bill) : null,
    };
  },

  async checkInBooking(bookingId: string, input?: ReservationCheckInInput): Promise<Booking> {
    const raw = await request<Booking>(`/api/bookings/${encodeURIComponent(bookingId)}/check-in`, {
      method: 'POST',
      body: input ? JSON.stringify(input) : undefined,
    });
    return normalizeBooking(raw);
  },

  async checkOutBooking(bookingId: string, input?: CheckOutBookingInput): Promise<Booking> {
    const raw = await request<Booking>(`/api/bookings/${encodeURIComponent(bookingId)}/check-out`, {
      method: 'POST',
      body: input ? JSON.stringify(input) : undefined,
    });
    return normalizeBooking(raw);
  },

  async extendBooking(
    bookingId: string,
    input: ExtendStayInput,
  ): Promise<{ booking: Booking; bill: Bill | null }> {
    const raw = await request<{ booking: Booking; bill: Bill | null }>(
      `/api/bookings/${encodeURIComponent(bookingId)}/extend`,
      {
        method: 'POST',
        body: JSON.stringify(input),
      },
    );
    return {
      booking: normalizeBooking(raw.booking),
      bill: raw.bill ? normalizeBill(raw.bill) : null,
    };
  },

  async getBookingExtensions(bookingId: string): Promise<StayExtension[]> {
    const raw = await request<StayExtension[]>(
      `/api/bookings/${encodeURIComponent(bookingId)}/extensions`,
    );
    return raw.map((item) => ({
      ...item,
      previousTotal: toNumber(item.previousTotal),
      newTotal: toNumber(item.newTotal),
    }));
  },

  async getExtendAvailability(
    bookingId: string,
    newCheckOutDate: string,
  ): Promise<ExtendAvailabilityResponse> {
    const params = new URLSearchParams({ newCheckOutDate });
    const raw = await request<ExtendAvailabilityResponse>(
      `/api/bookings/${encodeURIComponent(bookingId)}/extend-availability?${params.toString()}`,
      { cache: 'no-store' },
    );
    return {
      ...raw,
      assignedRooms: (raw.assignedRooms ?? []).map((r) => ({
        ...r,
        pricePerNight: r.pricePerNight !== undefined ? toNumber(r.pricePerNight) : undefined,
      })),
      freeRooms: (raw.freeRooms ?? []).map((r) => ({
        ...r,
        pricePerNight: r.pricePerNight !== undefined ? toNumber(r.pricePerNight) : undefined,
      })),
    };
  },

  async decideNonChargeable(
    bookingId: string,
    approved: boolean,
    reason?: string,
  ): Promise<{ booking: Booking; bill: Bill }> {
    const raw = await request<{ booking: Booking; bill: Bill }>(
      `/api/bookings/${encodeURIComponent(bookingId)}/non-chargeable-decision`,
      {
        method: 'POST',
        body: JSON.stringify({ approved, reason }),
      },
    );
    return { booking: normalizeBooking(raw.booking), bill: normalizeBill(raw.bill) };
  },

  async cancelBooking(bookingId: string, reason: string): Promise<Booking> {
    const raw = await request<Booking>(`/api/bookings/${encodeURIComponent(bookingId)}/cancel`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    });
    return normalizeBooking(raw);
  },

  async deleteBooking(bookingId: string): Promise<void> {
    await request<void>(`/api/bookings/${encodeURIComponent(bookingId)}`, {
      method: 'DELETE',
    });
  },

  async exportBookingsExcel(params: {
    fromDate?: string;
    toDate?: string;
    status?: string;
    q?: string;
  }): Promise<void> {
    const sp = new URLSearchParams();
    if (params.fromDate) sp.set('fromDate', params.fromDate);
    if (params.toDate) sp.set('toDate', params.toDate);
    if (params.status) sp.set('status', params.status);
    if (params.q) sp.set('q', params.q);
    const qs = sp.toString();
    const res = await fetch(`${env.apiBaseUrl}/api/bookings/export${qs ? `?${qs}` : ''}`, {
      credentials: 'include',
    });
    if (!res.ok) {
      let msg = `Export failed (${res.status})`;
      try {
        const body = (await res.json()) as { detail?: string };
        if (body?.detail) msg = body.detail;
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    const cd = res.headers.get('Content-Disposition') || '';
    const match = /filename="?([^";]+)"?/i.exec(cd);
    const filename = match?.[1] || 'bookings-export.xlsx';
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },

  async getBills(): Promise<Bill[]> {
    const rows = await request<Bill[]>('/api/bills');
    return rows.map(normalizeBill);
  },

  async getBillByBookingId(bookingId: string): Promise<Bill> {
    const raw = await request<Bill>(`/api/bookings/${encodeURIComponent(bookingId)}/bill`);
    return normalizeBill(raw);
  },

  async updateBill(bookingId: string, input: UpdateBillInput): Promise<Bill> {
    const raw = await request<Bill>(`/api/bookings/${encodeURIComponent(bookingId)}/bill`, {
      method: 'PUT',
      body: JSON.stringify({
        ...input,
        extraCharges: input.extraCharges.map((c) => ({ ...c, amount: String(c.amount) })),
        discount: String(input.discount),
        taxRate: String(input.taxRate),
        amountReceived:
          input.amountReceived !== undefined ? String(input.amountReceived) : undefined,
      }),
    });
    return normalizeBill(raw);
  },

  async getReport(filter: ReportFilter): Promise<ReportResult> {
    const params = new URLSearchParams({
      startDate: filter.startDate,
      endDate: filter.endDate,
    });
    const raw = await request<ReportResult>(`/api/reports?${params.toString()}`);
    return {
      ...raw,
      bills: raw.bills.map(normalizeBill),
      totalRoomRevenue: toNumber(raw.totalRoomRevenue),
      totalExtraCharges: toNumber(raw.totalExtraCharges),
      totalDiscounts: toNumber(raw.totalDiscounts),
      totalTax: toNumber(raw.totalTax),
      grandTotal: toNumber(raw.grandTotal),
      paidTotal: toNumber(raw.paidTotal),
      unpaidTotal: toNumber(raw.unpaidTotal),
    };
  },

  async getSettings(): Promise<AppSettings> {
    const raw = await request<AppSettings>('/api/settings');
    return normalizeSettings(raw);
  },

  async updateSettings(settings: AppSettings): Promise<AppSettings> {
    const raw = await request<AppSettings>('/api/settings', {
      method: 'PUT',
      body: JSON.stringify({ ...settings, defaultTaxRate: String(settings.defaultTaxRate) }),
    });
    return normalizeSettings(raw);
  },

  async extractIdAutofill(input: IdAutofillInput): Promise<IdAutofillResult> {
    const formData = new FormData();
    for (const file of input.files) {
      formData.append('files', file);
    }
    formData.append('consent', String(input.consent));
    return request<IdAutofillResult>('/api/id-autofill', {
      method: 'POST',
      body: formData,
    });
  },
};
