import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowLeft,
  BarChart3,
  Loader2,
  Pin,
  PinOff,
  RefreshCw,
  ShieldAlert,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import {
  fetchAdminAnalytics,
  fetchDashboardWidgets,
  saveDashboardWidgets,
  type AdminAnalyticsResponse,
  type AnalyticsWidgetId,
} from '../services/analyticsApi';
import {
  ANALYTICS_CATEGORIES,
  ANALYTICS_WIDGET_CATALOG,
  AnalyticsWidgetChart,
  type AnalyticsCategory,
} from '../components/analytics/AnalyticsWidgets';
import { formatINR } from '../utils/currency';
import { addDaysISO, getTodayISO } from '../utils/dates';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { DateInput } from '../components/ui/DateInput';
import { ErrorBanner } from '../components/ui/ErrorBanner';

export function AnalyticsPage() {
  const { isAdmin } = useAuth();
  const { showToast } = useToast();
  const todayISO = getTodayISO();

  const [startDate, setStartDate] = useState(addDaysISO(todayISO, -180));
  const [endDate, setEndDate] = useState(todayISO);
  const [category, setCategory] = useState<'all' | AnalyticsCategory>('all');
  const [data, setData] = useState<AdminAnalyticsResponse | null>(null);
  const [pinned, setPinned] = useState<AnalyticsWidgetId[]>([]);
  const [maxPinned, setMaxPinned] = useState(3);
  const [loading, setLoading] = useState(true);
  const [savingPin, setSavingPin] = useState<AnalyticsWidgetId | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!isAdmin || !startDate || !endDate || endDate < startDate) return;
    setLoading(true);
    setError(null);
    try {
      const [analyticsRes, prefRes] = await Promise.all([
        fetchAdminAnalytics(startDate, endDate),
        fetchDashboardWidgets(),
      ]);
      setData(analyticsRes);
      setPinned(prefRes.pinnedWidgets);
      setMaxPinned(prefRes.maxPinned || 3);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load admin analytics.');
      setData(null);
    } finally {
      setLoading(false);
    }
  }, [isAdmin, startDate, endDate]);

  useEffect(() => {
    void load();
  }, [load]);

  const togglePin = async (widgetId: AnalyticsWidgetId) => {
    const isCurrentlyPinned = pinned.includes(widgetId);
    let next: AnalyticsWidgetId[];
    if (isCurrentlyPinned) {
      next = pinned.filter((id) => id !== widgetId);
    } else {
      if (pinned.length >= maxPinned) {
        showToast(
          `Dashboard supports up to ${maxPinned} pinned widgets. Unpin one first.`,
          'warning',
        );
        return;
      }
      next = [...pinned, widgetId];
    }

    setSavingPin(widgetId);
    try {
      const res = await saveDashboardWidgets(next);
      setPinned(res.pinnedWidgets);
      showToast(
        isCurrentlyPinned ? 'Removed widget from Dashboard.' : 'Pinned widget to Dashboard.',
        'success',
      );
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Failed to save widget choice.', 'error');
    } finally {
      setSavingPin(null);
    }
  };

  if (!isAdmin) {
    return (
      <Card className="mx-auto max-w-lg p-8 text-center">
        <ShieldAlert className="mx-auto h-10 w-10 text-rose-600" />
        <h1 className="mt-3 text-lg font-bold text-slate-900">Admin Access Only</h1>
        <p className="mt-1 text-sm text-slate-500">
          Analytics insights and Dashboard widget customization are restricted to Admin accounts.
        </p>
        <Link to="/dashboard" className="mt-4 inline-flex items-center gap-1.5 text-sm font-medium text-teal-700 hover:underline">
          <ArrowLeft className="h-4 w-4" /> Back to Dashboard
        </Link>
      </Card>
    );
  }

  const visibleWidgets = ANALYTICS_WIDGET_CATALOG.filter(
    (w) => category === 'all' || w.category === category,
  );

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <BarChart3 className="h-5 w-5 text-teal-700" />
            <h1 className="text-2xl font-bold tracking-tight text-slate-900">Admin Analytics</h1>
            <Badge tone="teal">
              Pinned on Dashboard: {pinned.length} / {maxPinned}
            </Badge>
          </div>
          <p className="mt-1 text-sm text-slate-500">
            Click <strong>Pin</strong> on any chart (up to {maxPinned}) to display it as a live widget on your main Dashboard.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/dashboard"
            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> View Dashboard
          </Link>
          <Button size="sm" variant="secondary" isLoading={loading} onClick={() => void load()}>
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </Button>
        </div>
      </div>

      {/* Filters */}
      <Card className="p-4">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
          <div className="flex flex-wrap items-end gap-2.5">
            <div className="w-40">
              <DateInput label="From" value={startDate} onChange={setStartDate} />
            </div>
            <div className="w-40">
              <DateInput
                label="To"
                value={endDate}
                min={startDate || undefined}
                onChange={setEndDate}
              />
            </div>
            {([
              { label: '30D', days: 30 },
              { label: '3M', days: 90 },
              { label: '6M', days: 180 },
              { label: '1Y', days: 365 },
            ] as const).map((preset) => (
              <button
                key={preset.label}
                type="button"
                onClick={() => {
                  setStartDate(addDaysISO(todayISO, -preset.days));
                  setEndDate(todayISO);
                }}
                className="mb-0.5 min-h-9 cursor-pointer rounded-lg bg-slate-100 px-3 text-xs font-semibold text-slate-700 hover:bg-slate-200"
              >
                {preset.label}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap gap-1.5">
            {ANALYTICS_CATEGORIES.map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setCategory(tab.id)}
                className={`min-h-8 cursor-pointer rounded-lg px-3 text-xs font-semibold transition ${
                  category === tab.id
                    ? 'bg-teal-700 text-white'
                    : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>
      </Card>

      {error && <ErrorBanner message={error} onRetry={() => void load()} />}

      {loading && !data ? (
        <Card className="flex min-h-56 items-center justify-center p-8">
          <Loader2 className="h-6 w-6 animate-spin text-teal-700" />
        </Card>
      ) : data ? (
        <>
          {/* KPI Summary Bar */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-8">
            <Card className="p-3.5">
              <p className="text-[11px] font-medium text-slate-500 uppercase">Revenue</p>
              <p className="mt-1 text-base font-bold tabular-nums text-teal-800">
                {formatINR(data.summary.totalRevenue)}
              </p>
            </Card>
            <Card className="p-3.5">
              <p className="text-[11px] font-medium text-slate-500 uppercase">Expenses</p>
              <p className="mt-1 text-base font-bold tabular-nums text-rose-700">
                {formatINR(data.summary.totalExpenses)}
              </p>
            </Card>
            <Card className="p-3.5">
              <p className="text-[11px] font-medium text-slate-500 uppercase">Net Profit</p>
              <p
                className={`mt-1 text-base font-bold tabular-nums ${
                  data.summary.netProfit >= 0 ? 'text-emerald-700' : 'text-rose-700'
                }`}
              >
                {formatINR(data.summary.netProfit)}
              </p>
            </Card>
            <Card className="p-3.5">
              <p className="text-[11px] font-medium text-slate-500 uppercase">Occupancy</p>
              <p className="mt-1 text-base font-bold tabular-nums text-blue-700">
                {data.summary.avgOccupancyPct}%
              </p>
            </Card>
            <Card className="p-3.5">
              <p className="text-[11px] font-medium text-slate-500 uppercase">Bookings</p>
              <p className="mt-1 text-base font-bold tabular-nums text-slate-900">
                {data.summary.totalBookings}
              </p>
            </Card>
            <Card className="p-3.5">
              <p className="text-[11px] font-medium text-slate-500 uppercase">Repeat %</p>
              <p className="mt-1 text-base font-bold tabular-nums text-violet-700">
                {data.summary.repeatGuestRatePct}%
              </p>
            </Card>
            <Card className="p-3.5">
              <p className="text-[11px] font-medium text-slate-500 uppercase">ADR</p>
              <p className="mt-1 text-base font-bold tabular-nums text-slate-900">
                {formatINR(data.summary.adr)}
              </p>
            </Card>
            <Card className="p-3.5">
              <p className="text-[11px] font-medium text-slate-500 uppercase">RevPAR</p>
              <p className="mt-1 text-base font-bold tabular-nums text-slate-900">
                {formatINR(data.summary.revPar)}
              </p>
            </Card>
          </div>

          {/* All Analytics Charts */}
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            {visibleWidgets.map((widget) => {
              const isPinned = pinned.includes(widget.id);
              const isBusy = savingPin === widget.id;
              return (
                <Card
                  key={widget.id}
                  className={`flex flex-col p-4 sm:p-5 ${
                    isPinned ? 'ring-2 ring-teal-500/40' : ''
                  }`}
                >
                  <div className="mb-3 flex items-start justify-between gap-2">
                    <div>
                      <h2 className="text-sm font-semibold text-slate-900">{widget.title}</h2>
                      <p className="mt-0.5 text-xs text-slate-500">{widget.description}</p>
                    </div>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => void togglePin(widget.id)}
                      className={`inline-flex shrink-0 cursor-pointer items-center gap-1 rounded-lg px-2.5 py-1.5 text-[11px] font-semibold transition ${
                        isPinned
                          ? 'bg-teal-700 text-white hover:bg-teal-800'
                          : 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                      }`}
                    >
                      {isPinned ? (
                        <>
                          <PinOff className="h-3 w-3" /> Pinned
                        </>
                      ) : (
                        <>
                          <Pin className="h-3 w-3" /> Pin
                        </>
                      )}
                    </button>
                  </div>
                  <AnalyticsWidgetChart id={widget.id} data={data} />
                </Card>
              );
            })}
          </div>
        </>
      ) : null}
    </div>
  );
}
