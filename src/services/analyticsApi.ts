import { env } from '../config/env';

export type AnalyticsWidgetId =
  | 'booking_sources'
  | 'new_vs_returning'
  | 'customer_growth'
  | 'expense_categories'
  | 'booking_trend'
  | 'payment_modes'
  | 'revenue_vs_expense'
  | 'cumulative_profit'
  | 'occupancy_trend'
  | 'room_revenue'
  | 'room_status'
  | 'room_performance'
  | 'weekly_occupancy_heatmap'
  | 'source_occupancy_trend'
  | 'stay_length_dist'
  | 'booking_outcomes';

export interface AdminAnalyticsResponse {
  startDate: string;
  endDate: string;
  summary: {
    totalRevenue: number;
    totalExpenses: number;
    netProfit: number;
    avgOccupancyPct: number;
    totalBookings: number;
    repeatGuestRatePct: number;
    adr: number;
    revPar: number;
    expenseCount: number;
  };
  bookingSources: Array<{
    source: string;
    bookings: number;
    roomNights: number;
    revenue: number;
  }>;
  newVsReturning: Array<{
    segment: string;
    guests: number;
    revenue: number;
  }>;
  customerGrowth: Array<{
    month: string;
    newGuests: number;
    totalGuests: number;
  }>;
  bookingTrend: Array<{
    month: string;
    walkIns: number;
    reservations: number;
    total: number;
  }>;
  paymentModes: Array<{
    mode: string;
    count: number;
    amount: number;
  }>;
  revenueVsExpense: Array<{
    month: string;
    revenue: number;
    expense: number;
    profit: number;
  }>;
  cumulativeProfit: Array<{
    month: string;
    cumulativeProfit: number;
  }>;
  occupancyTrend: Array<{
    month: string;
    occupancyPct: number;
    roomNightsSold: number;
  }>;
  roomRevenue: Array<{
    roomNumber: string;
    roomType: string;
    floor: string;
    nightsSold: number;
    occupancyPct: number;
    revenue: number;
    adr: number;
  }>;
  roomRevenueByType: Array<{
    roomType: string;
    revenue: number;
  }>;
  roomStatus: {
    total: number;
    occupied: number;
    maintenance: number;
    free: number;
    chart: Array<{ status: string; count: number }>;
    byType: Array<{ roomType: string; occupied: number; maintenance: number; free: number }>;
  };
  roomPerformance: Array<{
    roomNumber: string;
    roomType: string;
    floor: string;
    nightsSold: number;
    occupancyPct: number;
    revenue: number;
    adr: number;
  }>;
  weeklyOccupancyHeatmap: Array<{
    day: string;
    roomNightsSold: number;
    capacity: number;
    occupancyPct: number;
  }>;
  sourceOccupancyTrend: Array<Record<string, string | number>>;
  sourceOccupancyKeys: string[];
  expenseCategories: Array<{ category: string; amount: number }>;
  stayLengthDist: Array<{ bucket: string; bookings: number }>;
  bookingOutcomes: Array<{ outcome: string; count: number }>;
}

export interface DashboardWidgetsPref {
  pinnedWidgets: AnalyticsWidgetId[];
  maxPinned: number;
  availableWidgets?: AnalyticsWidgetId[];
}

async function jsonRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${env.apiBaseUrl}${path}`, {
    credentials: 'include',
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body?.detail) msg = body.detail;
    } catch {
      // ignore parse failure
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export function fetchAdminAnalytics(startDate: string, endDate: string): Promise<AdminAnalyticsResponse> {
  const params = new URLSearchParams({ startDate, endDate });
  return jsonRequest<AdminAnalyticsResponse>(`/api/admin/analytics?${params.toString()}`);
}

export function fetchDashboardWidgets(): Promise<DashboardWidgetsPref> {
  return jsonRequest<DashboardWidgetsPref>('/api/admin/analytics/dashboard-widgets');
}

export function saveDashboardWidgets(pinnedWidgets: AnalyticsWidgetId[]): Promise<DashboardWidgetsPref> {
  return jsonRequest<DashboardWidgetsPref>('/api/admin/analytics/dashboard-widgets', {
    method: 'PUT',
    body: JSON.stringify({ pinnedWidgets }),
  });
}
