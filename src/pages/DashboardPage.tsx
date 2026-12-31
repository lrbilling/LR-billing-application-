import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  BarChart3,
  BedDouble,
  CalendarArrowDown,
  CalendarArrowUp,
  CalendarPlus,
  CheckCircle2,
  Clock,
  IndianRupee,
  Loader2,
  ReceiptText,
  RefreshCw,
  SlidersHorizontal,
} from 'lucide-react';
import {
  fetchAdminAnalytics,
  fetchDashboardWidgets,
  saveDashboardWidgets,
  type AdminAnalyticsResponse,
  type AnalyticsWidgetId,
} from '../services/analyticsApi';
import {
  ANALYTICS_WIDGET_CATALOG,
  AnalyticsWidgetChart,
  WIDGET_BY_ID,
} from '../components/analytics/AnalyticsWidgets';
import { Modal } from '../components/ui/Modal';
import { api } from '../services/api';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import {
  DEFAULT_BOOKING_SOURCES,
  type AppSettings,
  type Booking,
  type DashboardSummary,
} from '../types';
import { formatINR } from '../utils/currency';
import { addDaysISO, calculateNights, formatDateDDMMYYYY, getTodayISO } from '../utils/dates';
import { CheckOutModal } from '../components/bookings/CheckOutModal';
import { WalkInModal } from '../components/bookings/WalkInModal';
import { Card } from '../components/ui/Card';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { DateInput } from '../components/ui/DateInput';
import { ErrorBanner } from '../components/ui/ErrorBanner';
import { EmptyState } from '../components/ui/EmptyState';

function bookingStatusBadge(status: Booking['status']) {
  switch (status) {
    case 'checked_in':
      return <Badge tone="blue">Checked In</Badge>;
    case 'checked_out':
      return <Badge tone="slate">Checked Out</Badge>;
    case 'reserved':
      return <Badge tone="amber">Reserved</Badge>;
    case 'cancelled':
      return <Badge tone="rose">Cancelled</Badge>;
    case 'no_show':
      return <Badge tone="slate">No-show</Badge>;
  }
}

export function DashboardPage() {
  const { isAdmin } = useAuth();
  const { showToast } = useToast();
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionBookingId, setActionBookingId] = useState<string | null>(null);
  const [checkOutTarget, setCheckOutTarget] = useState<Booking | null>(null);
  const [walkInModalOpen, setWalkInModalOpen] = useState(false);
  const [checkInTarget, setCheckInTarget] = useState<Booking | null>(null);
  const [settings, setSettings] = useState<AppSettings | null>(null);

  // Admin-only customizable analytics widgets state
  const todayISO = getTodayISO();
  const [analyticsStart, setAnalyticsStart] = useState(addDaysISO(todayISO, -180));
  const [analyticsEnd, setAnalyticsEnd] = useState(todayISO);
  const [analyticsData, setAnalyticsData] = useState<AdminAnalyticsResponse | null>(null);
  const [pinnedWidgets, setPinnedWidgets] = useState<AnalyticsWidgetId[]>([
    'revenue_vs_expense',
    'occupancy_trend',
    'booking_sources',
  ]);
  const [maxPinned, setMaxPinned] = useState(3);
  const [customizeOpen, setCustomizeOpen] = useState(false);
  const [draftWidgets, setDraftWidgets] = useState<AnalyticsWidgetId[]>([]);
  const [savingWidgets, setSavingWidgets] = useState(false);
  const [loadingAnalytics, setLoadingAnalytics] = useState(false);

  const loadAnalytics = useCallback(async (start: string, end: string) => {
    if (!isAdmin || !start || !end || end < start) return;
    setLoadingAnalytics(true);
    try {
      const [data, prefs] = await Promise.all([
        fetchAdminAnalytics(start, end),
        fetchDashboardWidgets(),
      ]);
      setAnalyticsData(data);
      setPinnedWidgets(prefs.pinnedWidgets);
      setMaxPinned(prefs.maxPinned || 3);
    } catch {
      setAnalyticsData(null);
    } finally {
      setLoadingAnalytics(false);
    }
  }, [isAdmin]);

  const handleOpenCustomize = () => {
    setDraftWidgets([...pinnedWidgets]);
    setCustomizeOpen(true);
  };

  const handleToggleDraftWidget = (id: AnalyticsWidgetId) => {
    setDraftWidgets((prev) => {
      if (prev.includes(id)) return prev.filter((x) => x !== id);
      if (prev.length >= maxPinned) {
        showToast(`You can select up to ${maxPinned} widgets for the Dashboard.`, 'warning');
        return prev;
      }
      return [...prev, id];
    });
  };

  const handleSaveWidgets = async () => {
    setSavingWidgets(true);
    try {
      const res = await saveDashboardWidgets(draftWidgets);
      setPinnedWidgets(res.pinnedWidgets);
      setCustomizeOpen(false);
      showToast('Dashboard widgets updated.', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Unable to save widgets.', 'error');
    } finally {
      setSavingWidgets(false);
    }
  };

  useEffect(() => {
    if (isAdmin) {
      void loadAnalytics(analyticsStart, analyticsEnd);
    }
  }, [isAdmin, analyticsStart, analyticsEnd, loadAnalytics]);

  const loadSummary = useCallback(async (isRefresh = false) => {
    if (isRefresh) {
      setRefreshing(true);
    } else {
      setLoading(true);
    }
    setError(null);
    try {
      const [data, settingsData] = await Promise.all([
        api.getDashboardSummary(),
        api.getSettings().catch(() => null),
      ]);
      setSummary(data);
      if (settingsData) setSettings(settingsData);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load dashboard data.');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void loadSummary();
  }, [loadSummary]);

  const handleCheckIn = async (booking: Booking) => {
    // Reservations (or any unassigned booking) open the prefilled Walk-in check-in form,
    // matching the Bookings page flow (assign rooms, ID autofill, details, then check in).
    if (booking.bookingMode === 'reservation' || booking.roomIds.length === 0) {
      setCheckInTarget(booking);
      setWalkInModalOpen(true);
      return;
    }
    setActionBookingId(booking.id);
    try {
      await api.checkInBooking(booking.id);
      showToast(`Checked in ${booking.guestName} (Room ${booking.roomNumber}).`, 'success');
      await loadSummary(true);
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not check in guest.', 'error');
    } finally {
      setActionBookingId(null);
    }
  };

  const handleCheckOut = (booking: Booking) => {
    setCheckOutTarget(booking);
  };

  const todayDisplay = formatDateDDMMYYYY(getTodayISO());

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Dashboard</h1>
          <p className="mt-1 text-sm text-slate-500">
            Front-desk overview for <span className="tabular-nums font-medium text-slate-700">{todayDisplay}</span>
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <Button
            variant="secondary"
            size="md"
            onClick={() => void loadSummary(true)}
            isLoading={refreshing}
          >
            {!refreshing && <RefreshCw className="h-4 w-4" />}
            Refresh
          </Button>
          <Link
            to="/bookings/new"
            className="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg bg-teal-700 px-4 py-2 text-sm font-medium text-white shadow-xs transition hover:bg-teal-800 focus-visible:ring-2 focus-visible:ring-teal-600 focus-visible:ring-offset-2 focus-visible:outline-none"
          >
            <CalendarPlus className="h-4 w-4" />
            New Booking
          </Link>
        </div>
      </div>

      {error && <ErrorBanner message={error} onRetry={() => void loadSummary()} />}

      {loading && !summary ? (
        <Card className="flex min-h-60 items-center justify-center p-10">
          <div className="flex items-center gap-2.5 text-sm font-medium text-slate-600">
            <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
            Loading today&apos;s front-desk status...
          </div>
        </Card>
      ) : summary ? (
        <>
          {/* KPI Summary Cards */}
          <section
            aria-label="Room status summary"
            className={`grid grid-cols-1 gap-4 sm:grid-cols-2 ${
              isAdmin && summary.unpaidAmount !== undefined ? 'xl:grid-cols-4' : 'xl:grid-cols-3'
            }`}
          >
            <Link to="/rooms" className="group block">
              <Card className="p-5 transition hover:border-emerald-300 hover:shadow-sm">
                <div className="flex items-center justify-between">
                  <p className="text-sm font-medium text-slate-600">Available Rooms</p>
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200/70">
                    <CheckCircle2 className="h-5 w-5" />
                  </div>
                </div>
                <p className="mt-3 text-3xl font-bold tabular-nums text-slate-900">
                  {summary.availableRooms}
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  of {summary.totalRooms} total rooms ready
                  {(summary.maintenanceRooms ?? 0) > 0 ? ` · ${summary.maintenanceRooms} in maintenance` : ''}
                </p>
              </Card>
            </Link>

            <Link to="/rooms" className="group block">
              <Card className="p-5 transition hover:border-blue-300 hover:shadow-sm">
                <div className="flex items-center justify-between">
                  <p className="text-sm font-medium text-slate-600">Occupied Rooms</p>
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-blue-50 text-blue-700 ring-1 ring-blue-200/70">
                    <BedDouble className="h-5 w-5" />
                  </div>
                </div>
                <p className="mt-3 text-3xl font-bold tabular-nums text-slate-900">
                  {summary.occupiedRooms}
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  Guests currently checked in
                </p>
              </Card>
            </Link>

            <Link to="/rooms" className="group block">
              <Card className="p-5 transition hover:border-amber-300 hover:shadow-sm">
                <div className="flex items-center justify-between">
                  <p className="text-sm font-medium text-slate-600">Reserved Rooms</p>
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-amber-50 text-amber-700 ring-1 ring-amber-200/70">
                    <Clock className="h-5 w-5" />
                  </div>
                </div>
                <p className="mt-3 text-3xl font-bold tabular-nums text-slate-900">
                  {summary.reservedRooms}
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  Confirmed arrivals for today
                </p>
              </Card>
            </Link>

            {isAdmin && summary.unpaidAmount !== undefined && (
              <Link to="/bookings" className="group block">
                <Card className="p-5 transition hover:border-rose-300 hover:shadow-sm">
                  <div className="flex items-center justify-between">
                    <p className="text-sm font-medium text-slate-600">Unpaid Bills</p>
                    <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-rose-50 text-rose-700 ring-1 ring-rose-200/70">
                      <IndianRupee className="h-5 w-5" />
                    </div>
                  </div>
                  <p className="mt-3 text-3xl font-bold tabular-nums text-slate-900">
                    {formatINR(summary.unpaidAmount)}
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    Across {summary.unpaidBillsCount ?? 0} active{' '}
                    {(summary.unpaidBillsCount ?? 0) === 1 ? 'bill' : 'bills'}
                  </p>
                </Card>
              </Link>
            )}
          </section>

          {/* Occupancy distribution bar */}
          {summary.totalRooms > 0 && (
            <Card className="p-4 sm:p-5">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-medium text-slate-600">
                <span>
                  Occupancy today:{' '}
                  <strong className="tabular-nums text-slate-900">
                    {Math.round(((summary.occupiedRooms + summary.reservedRooms) / summary.totalRooms) * 100)}%
                  </strong>{' '}
                  allocated
                </span>
                <div className="flex flex-wrap items-center gap-4">
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2.5 w-2.5 rounded-full bg-emerald-500" />
                    Available ({summary.availableRooms})
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2.5 w-2.5 rounded-full bg-blue-500" />
                    Occupied ({summary.occupiedRooms})
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2.5 w-2.5 rounded-full bg-amber-500" />
                    Reserved ({summary.reservedRooms})
                  </span>
                </div>
              </div>
              <div className="mt-3 flex h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
                <div
                  className="bg-blue-500 transition-all duration-300"
                  style={{ width: `${(summary.occupiedRooms / summary.totalRooms) * 100}%` }}
                />
                <div
                  className="bg-amber-500 transition-all duration-300"
                  style={{ width: `${(summary.reservedRooms / summary.totalRooms) * 100}%` }}
                />
                <div
                  className="bg-emerald-500 transition-all duration-300"
                  style={{ width: `${(summary.availableRooms / summary.totalRooms) * 100}%` }}
                />
              </div>
            </Card>
          )}

          {/* Today's Check-ins & Check-outs */}
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            {/* Today's Check-ins */}
            <Card className="flex flex-col overflow-hidden">
              <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
                <div className="flex items-center gap-2.5">
                  <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-teal-50 text-teal-700">
                    <CalendarArrowDown className="h-5 w-5" />
                  </div>
                  <div>
                    <h2 className="text-base font-semibold text-slate-900">Today&apos;s Check-ins</h2>
                    <p className="text-xs text-slate-500">Guests arriving on {todayDisplay}</p>
                  </div>
                </div>
                <Badge tone="teal">{summary.todayCheckIns.length}</Badge>
              </div>

              <div className="flex-1 p-5">
                {summary.todayCheckIns.length === 0 ? (
                  <EmptyState
                    icon={CalendarArrowDown}
                    title="No check-ins scheduled today"
                    description="New bookings arriving today will appear here automatically."
                  />
                ) : (
                  <ul className="divide-y divide-slate-100">
                    {summary.todayCheckIns.map((booking) => {
                      const nights = calculateNights(booking.checkInDate, booking.checkOutDate);
                      const isBusy = actionBookingId === booking.id;
                      return (
                        <li key={booking.id} className="flex flex-col gap-3 py-3.5 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between">
                          <div className="min-w-0 space-y-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="text-sm font-semibold text-slate-900">
                                {booking.guestName}
                              </span>
                              <Badge tone="slate">Room {booking.roomNumber}</Badge>
                              {bookingStatusBadge(booking.status)}
                            </div>
                            <p className="text-xs text-slate-500 tabular-nums">
                              {booking.guestPhone} · {nights} {nights === 1 ? 'night' : 'nights'} (until{' '}
                              {formatDateDDMMYYYY(booking.checkOutDate)})
                            </p>
                          </div>

                          <div className="flex shrink-0 items-center gap-2">
                            {booking.status === 'reserved' && (
                              <Button
                                size="sm"
                                isLoading={isBusy}
                                onClick={() => void handleCheckIn(booking)}
                              >
                                Check In
                              </Button>
                            )}
                            <Link
                              to={`/bookings?date=${encodeURIComponent(booking.checkInDate)}&q=${encodeURIComponent(booking.bookingCode)}`}
                              className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
                            >
                              Show in Booking
                            </Link>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            </Card>

            {/* Today's Check-outs */}
            <Card className="flex flex-col overflow-hidden">
              <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
                <div className="flex items-center gap-2.5">
                  <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-amber-50 text-amber-700">
                    <CalendarArrowUp className="h-5 w-5" />
                  </div>
                  <div>
                    <h2 className="text-base font-semibold text-slate-900">Today&apos;s Check-outs</h2>
                    <p className="text-xs text-slate-500">Guests departing on {todayDisplay}</p>
                  </div>
                </div>
                <Badge tone="amber">{summary.todayCheckOuts.length}</Badge>
              </div>

              <div className="flex-1 p-5">
                {summary.todayCheckOuts.length === 0 ? (
                  <EmptyState
                    icon={CalendarArrowUp}
                    title="No check-outs due today"
                    description="Departures scheduled for today will show up here."
                  />
                ) : (
                  <ul className="divide-y divide-slate-100">
                    {summary.todayCheckOuts.map((booking) => {
                      const nights = calculateNights(booking.checkInDate, booking.checkOutDate);
                      const isBusy = actionBookingId === booking.id;
                      return (
                        <li key={booking.id} className="flex flex-col gap-3 py-3.5 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between">
                          <div className="min-w-0 space-y-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="text-sm font-semibold text-slate-900">
                                {booking.guestName}
                              </span>
                              <Badge tone="slate">Room {booking.roomNumber}</Badge>
                              {bookingStatusBadge(booking.status)}
                            </div>
                            <p className="text-xs text-slate-500 tabular-nums">
                              {booking.guestPhone} · {nights} {nights === 1 ? 'night' : 'nights'} (from{' '}
                              {formatDateDDMMYYYY(booking.checkInDate)})
                            </p>
                          </div>

                          <div className="flex shrink-0 items-center gap-2">
                            {booking.status === 'checked_in' ? (
                              <Button
                                size="sm"
                                variant="secondary"
                                isLoading={isBusy}
                                onClick={() => void handleCheckOut(booking)}
                              >
                                Check Out
                              </Button>
                            ) : booking.status === 'checked_out' ? (
                              <Link
                                to={`/bookings/${booking.id}/bill`}
                                className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
                              >
                                <ReceiptText className="h-3.5 w-3.5" />
                                Bill
                              </Link>
                            ) : null}
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            </Card>
          </div>

          {/* Admin-only Customizable Analytics Widgets */}
          {isAdmin && (
            <section aria-label="Admin analytics" className="space-y-4">
              <Card className="p-4 sm:p-5">
                <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <BarChart3 className="h-4 w-4 text-teal-700" />
                      <h2 className="text-base font-semibold text-slate-900">Admin Analytics</h2>
                      <Badge tone="slate">
                        {pinnedWidgets.length} / {maxPinned} pinned
                      </Badge>
                    </div>
                    <p className="mt-0.5 text-xs text-slate-500">
                      Your chosen live widgets from the full Admin Analytics suite.
                    </p>
                  </div>
                  <div className="flex flex-wrap items-end gap-2">
                    <div className="w-36">
                      <DateInput label="From" value={analyticsStart} onChange={setAnalyticsStart} />
                    </div>
                    <div className="w-36">
                      <DateInput
                        label="To"
                        value={analyticsEnd}
                        min={analyticsStart || undefined}
                        onChange={setAnalyticsEnd}
                      />
                    </div>
                    {([
                      { label: '3M', days: 90 },
                      { label: '6M', days: 180 },
                      { label: '1Y', days: 365 },
                    ] as const).map((p) => (
                      <button
                        key={p.label}
                        type="button"
                        onClick={() => {
                          setAnalyticsStart(addDaysISO(todayISO, -p.days));
                          setAnalyticsEnd(todayISO);
                        }}
                        className="mb-0.5 min-h-9 cursor-pointer rounded-lg bg-slate-100 px-3 text-xs font-semibold text-slate-700 hover:bg-slate-200"
                      >
                        {p.label}
                      </button>
                    ))}
                    <Button
                      size="sm"
                      variant="secondary"
                      className="mb-0.5"
                      onClick={handleOpenCustomize}
                    >
                      <SlidersHorizontal className="h-3.5 w-3.5" />
                      Customize
                    </Button>
                    <Link
                      to="/analytics"
                      className="mb-0.5 inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-teal-700 px-3 text-xs font-semibold text-white hover:bg-teal-800"
                    >
                      <BarChart3 className="h-3.5 w-3.5" />
                      View All
                    </Link>
                  </div>
                </div>
              </Card>

              {loadingAnalytics && !analyticsData ? (
                <Card className="flex min-h-48 items-center justify-center p-8">
                  <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
                </Card>
              ) : analyticsData && pinnedWidgets.length > 0 ? (
                <div
                  className={`grid grid-cols-1 gap-6 ${
                    pinnedWidgets.length === 1
                      ? ''
                      : pinnedWidgets.length === 2
                        ? 'lg:grid-cols-2'
                        : 'xl:grid-cols-3'
                  }`}
                >
                  {pinnedWidgets.map((wid) => {
                    const meta = WIDGET_BY_ID[wid];
                    if (!meta) return null;
                    return (
                      <Card key={wid} className="p-4 sm:p-5">
                        <div className="mb-3 flex items-start justify-between gap-2">
                          <div>
                            <h3 className="text-sm font-semibold text-slate-900">{meta.title}</h3>
                            <p className="text-[11px] text-slate-500">{meta.description}</p>
                          </div>
                        </div>
                        <AnalyticsWidgetChart id={wid} data={analyticsData} compact />
                      </Card>
                    );
                  })}
                </div>
              ) : (
                <Card className="p-6 text-center text-sm text-slate-500">
                  No widgets pinned yet. Click <strong>Customize</strong> or open{' '}
                  <Link to="/analytics" className="font-semibold text-teal-700 hover:underline">
                    Admin Analytics
                  </Link>{' '}
                  to pin up to {maxPinned} charts here.
                </Card>
              )}

              <Modal
                open={customizeOpen}
                onClose={() => !savingWidgets && setCustomizeOpen(false)}
                title="Customize Dashboard Widgets"
                description={`Select up to ${maxPinned} charts from Admin Analytics to pin on your main Dashboard.`}
                maxWidthClass="max-w-2xl"
              >
                <div className="space-y-4">
                  <div className="flex items-center justify-between text-xs text-slate-600">
                    <span>
                      Selected: <strong className="text-teal-800">{draftWidgets.length}</strong> /{' '}
                      {maxPinned}
                    </span>
                    <button
                      type="button"
                      onClick={() => setDraftWidgets([])}
                      className="cursor-pointer font-medium text-slate-500 hover:text-slate-800"
                    >
                      Clear all
                    </button>
                  </div>
                  <div className="grid max-h-96 grid-cols-1 gap-2 overflow-y-auto pr-1 sm:grid-cols-2">
                    {ANALYTICS_WIDGET_CATALOG.map((w) => {
                      const active = draftWidgets.includes(w.id);
                      return (
                        <button
                          key={w.id}
                          type="button"
                          onClick={() => handleToggleDraftWidget(w.id)}
                          className={`flex cursor-pointer items-start gap-2.5 rounded-xl border p-3 text-left transition ${
                            active
                              ? 'border-teal-600 bg-teal-50/70 ring-1 ring-teal-500/40'
                              : 'border-slate-200 bg-white hover:bg-slate-50'
                          }`}
                        >
                          <div
                            className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border text-[10px] font-bold ${
                              active
                                ? 'border-teal-700 bg-teal-700 text-white'
                                : 'border-slate-300 bg-white'
                            }`}
                          >
                            {active ? '✓' : ''}
                          </div>
                          <div>
                            <p className="text-xs font-semibold text-slate-900">{w.title}</p>
                            <p className="mt-0.5 text-[11px] text-slate-500">{w.description}</p>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                  <div className="flex justify-end gap-2 border-t border-slate-200 pt-3">
                    <Button
                      variant="secondary"
                      onClick={() => setCustomizeOpen(false)}
                      disabled={savingWidgets}
                    >
                      Cancel
                    </Button>
                    <Button
                      variant="primary"
                      isLoading={savingWidgets}
                      onClick={() => void handleSaveWidgets()}
                    >
                      Save Widgets
                    </Button>
                  </div>
                </div>
              </Modal>
            </section>
          )}
        </>
      ) : null}

      <CheckOutModal
        booking={checkOutTarget}
        onClose={() => setCheckOutTarget(null)}
        onCheckedOut={() => void loadSummary(true)}
      />

      <WalkInModal
        open={walkInModalOpen}
        onClose={() => {
          setWalkInModalOpen(false);
          setCheckInTarget(null);
        }}
        onSaved={() => void loadSummary(true)}
        bookingSources={
          settings?.bookingSources?.length ? settings.bookingSources : DEFAULT_BOOKING_SOURCES
        }
        defaultTaxRate={settings?.defaultTaxRate}
        checkInReservation={checkInTarget}
      />
    </div>
  );
}
