import { env } from '../config/env';

export type TrackKind = 'billing' | 'non_bill';

export interface BillingTrackRecord {
  id: string;
  bookingId: string;
  billId: string | null;
  bookingCode: string;
  invoiceNumber: string | null;
  recordDate: string;
  checkInDate: string;
  checkOutDate: string;
  nights: number;
  guestName: string;
  guestPhone: string;
  roomNumber: string;
  roomType: string;
  bookedThrough: string;
  bookingStatus: string;
  roomSubtotal: string;
  extraCharges: string;
  discount: string;
  taxableAmount: string;
  taxRate: string;
  cgstAmount: string;
  sgstAmount: string;
  taxAmount: string;
  totalAmount: string;
  amountReceived: string;
  balance: string;
  paymentStatus: string;
  reason: string | null;
  updatedAt: string | null;
}

export interface BillingTrackResponse {
  track: TrackKind;
  startDate: string | null;
  endDate: string | null;
  count: number;
  records: BillingTrackRecord[];
  totals: {
    roomSubtotal: string;
    extraCharges: string;
    discount: string;
    taxableAmount: string;
    cgstAmount: string;
    sgstAmount: string;
    taxAmount: string;
    totalAmount: string;
    amountReceived: string;
    balance: string;
  };
}

function trackBase(track: TrackKind): string {
  return track === 'non_bill' ? '/api/admin/non-billing-records' : '/api/admin/billing-records';
}

function buildRangeQs(startDate?: string, endDate?: string): string {
  const params = new URLSearchParams();
  if (startDate) params.set('startDate', startDate);
  if (endDate) params.set('endDate', endDate);
  const qs = params.toString();
  return qs ? `?${qs}` : '';
}

async function reqJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${env.apiBaseUrl}${path}`, {
    ...init,
    credentials: 'include',
  });
  if (!res.ok) {
    let msg = `Request failed (${res.status}).`;
    try {
      const body = await res.json();
      if (body?.detail) msg = String(body.detail);
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export const billingTracksApi = {
  getRecords(track: TrackKind, startDate?: string, endDate?: string) {
    return reqJson<BillingTrackResponse>(`${trackBase(track)}${buildRangeQs(startDate, endDate)}`);
  },
  async downloadExcel(track: TrackKind, startDate?: string, endDate?: string): Promise<Blob> {
    const res = await fetch(
      `${env.apiBaseUrl}${trackBase(track)}/export${buildRangeQs(startDate, endDate)}`,
      { credentials: 'include' },
    );
    if (!res.ok) {
      let msg = `Export failed (${res.status}).`;
      try {
        const body = await res.json();
        if (body?.detail) msg = String(body.detail);
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    return res.blob();
  },
  sendEmail(track: TrackKind, startDate?: string, endDate?: string) {
    return reqJson<{ ok: boolean; track: TrackKind; count: number; recipient: string; filename: string }>(
      `${trackBase(track)}/send-email${buildRangeQs(startDate, endDate)}`,
      { method: 'POST' },
    );
  },
  sendCombinedEmail(startDate: string, endDate: string) {
    return reqJson<{
      ok: boolean;
      message: string;
      includedBilling?: boolean;
      includedNonBill?: boolean;
      note?: string | null;
    }>(`/api/reports/send-combined-email${buildRangeQs(startDate, endDate)}`, {
      method: 'POST',
    });
  },
};
