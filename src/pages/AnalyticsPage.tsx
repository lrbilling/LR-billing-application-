import { useCallback, useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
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

const VALID_CAT_IDS = new Set(['all', 'revenue', 'occupancy', 'guests', 'expenses']);
const CATEGORY_SECTION_ORDER: Array<{ id: AnalyticsCategory; label: string; subtitle: string }> = [
  { id: 'revenue', label: 'Revenue & Profit', subtitle: 'Billing income, profit trends & room revenue' },
  { id: 'occupancy', label: 'Occupancy & Rooms', subtitle: 'Room utilization, live status & weekday heatmap' },
  { id: 'guests', label: 'Guests & Bookings', subtitle: 'Sources, repeat visitors, growth & cancellations' },
  { id: 'expenses', label: 'Expenses & Payments', subtitle: 'Payment modes & placeholder expense analytics suite' },
];

export function AnalyticsPage() {
  const { isAdmin } = useAuth();
  const { showToast } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const todayISO = getTodayISO();

  const initialCatParam = (searchParams.get('category') || 'all').toLowerCase();
  const category: 'all' | AnalyticsCategory = VALID_CAT_IDS.has(initialCatParam)
    ? (initialCatParam as 'all' | AnalyticsCategory)
    : 'all';

  const setCategory = (next: 'all' | AnalyticsCategory) => {
    const params = new URLSearchParams(searchParams);
    if (next === 'all') params.delete('category');
    else params.set('category', next);
    setSearchParams(params, { replace: true });
  };

  const [startDate, setStartDate] = useState(addDaysISO(todayISO, -180));
  const [endDate, setEndDate] = useState(todayISO);
  const [data, setData] = useState<AdminAnalyticsResponse | null>(null);
  const [pinnedDashboard, setPinnedDashboard] = useState<AnalyticsWidgetId[]>([]);
  const [pinnedExpenses, setPinnedExpenses] = useState<AnalyticsWidgetId[]>([]);
  const [loading, setLoading] = useState(true);
  const [savingKey, setSavingKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!isAdmin || !startDate || !endDate || endDate < startDate) return;
    setLoading(true);
    setError(null);
    try {
      const [analyticsRes, dashPref, expPref] = await Promise.all([
        fetchAdminAnalytics(startDate, endDate),
        fetchDashboardWidgets('dashboard'),
        fetchDashboardWidgets('expenses'),
      ]);
      setData(analyticsRes);
      setPinnedDashboard(dashPref.pinnedWidgets);
      setPinnedExpenses(expPref.pinnedWidgets);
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

  const togglePin = async (widgetId: AnalyticsWidgetId, page: 'dashboard' | 'expenses') => {
    const currentList = page === 'expenses' ? pinnedExpenses : pinnedDashboard;
    const isPinned = currentList.includes(widgetId);
    const next = isPinned ? currentList.filter((id) => id !== widgetId) : [...currentList, widgetId];

    setSavingKey(`${page}:${widgetId}`);
    try {
      const res = await saveDashboardWidgets(next, page);
      if (page === 'expenses') {
        setPinnedExpenses(res.pinnedWidgets);
        showToast(isPinned ? 'Removed widget from Expenses.' : 'Pinned widget to Expenses.', 'success');
      } else {
        setPinnedDashboard(res.pinnedWidgets);
        showToast(isPinned ? 'Removed widget from Dashboard.' : 'Pinned widget to Dashboard.', 'success');
      }
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Failed to save widget choice.', 'error');
    } finally {
      setSavingKey(null);
    }
  };

  if (!isAdmin) {
    return (
      <Card className="mx-auto max-w-lg p-8 text-center">
        <ShieldAlert className="mx-auto h-10 w-10 text-rose-600" />
        <h1 className="mt-3 text-lg font-bold text-slate-900">Admin Access Only</h1>
        <p className="mt-1 text-sm text-slate-500">
          Analytics insights and widget customization are restricted to Admin accounts.
        </p>
        <Link to="/dashboard" className="mt-4 inline-flex items-center gap-1.5 text-sm font-medium text-teal-700 hover:underline">
          <ArrowLeft className="h-4 w-4" /> Back to Dashboard
        </Link>
      </Card>
    );
  }

  const sectionsToRender =
    category === 'all'
      ? CATEGORY_SECTION_ORDER
      : CATEGORY_SECTION_ORDER.filter((s) => s.id === category);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <BarChart3 className="h-5 w-5 text-teal-700" />
            <h1 className="text-2xl font-bold tracking-tight text-slate-900">Admin Analytics</h1>
            <Badge tone="teal">Dashboard: {pinnedDashboard.length} pinned</Badge>
            <Badge tone="amber">Expenses: {pinnedExpenses.length} pinned</Badge>
          </div>
          <p className="mt-1 text-sm text-slate-500">
            Browse graphs by category and pin any number of widgets to your <strong>Dashboard</strong> or <strong>Expenses</strong> page.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/expenses"
            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            Expenses Page
          </Link>
          <Link
            to="/dashboard"
            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Dashboard
          </Link>
          <Button size="sm" variant="secondary" isLoading={loading} onClick={() => void load()}>
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </Button>
        </div>
      </div>

      {/* Filters & Category Tabs */}
      <Card className="space-y-3 p-4">
        {/* Row 1: Date range + quick presets in a single row */}
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="flex flex-nowrap items-end gap-2.5 overflow-x-auto pb-0.5">
            <div className="w-36 shrink-0 sm:w-40">
              <DateInput label="From" value={startDate} onChange={setStartDate} />
            </div>
            <div className="w-36 shrink-0 sm:w-40">
              <DateInput
                label="To"
                value={endDate}
                min={startDate || undefined}
                onChange={setEndDate}
              />
            </div>
            <div className="flex shrink-0 items-center gap-1.5 pb-0.5">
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
                  className="min-h-9 shrink-0 cursor-pointer whitespace-nowrap rounded-lg bg-slate-100 px-3 text-xs font-semibold text-slate-700 hover:bg-slate-200"
                >
                  {preset.label}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Row 2: Category tabs in a single row */}
        <div className="flex flex-nowrap items-center gap-1.5 overflow-x-auto border-t border-slate-100 pt-3">
          {ANALYTICS_CATEGORIES.map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setCategory(tab.id)}
              className={`min-h-8 shrink-0 cursor-pointer whitespace-nowrap rounded-lg px-3 text-xs font-semibold transition ${
                category === tab.id
                  ? 'bg-teal-700 text-white'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
              }`}
            >
              {tab.label}
            </button>
          ))}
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

          {/* Categorized Sections */}
          {sectionsToRender.map((sec) => {
            const widgets = ANALYTICS_WIDGET_CATALOG.filter((w) => w.category === sec.id);
            return (
              <section key={sec.id} className="space-y-3">
                <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-slate-200 pb-2">
                  <div>
                    <h2 className="text-lg font-bold text-slate-900">{sec.label}</h2>
                    <p className="text-xs text-slate-500">{sec.subtitle}</p>
                  </div>
                  <Badge tone="slate">{widgets.length} graphs</Badge>
                </div>

                <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
                  {widgets.map((widget) => {
                    const onDash = pinnedDashboard.includes(widget.id);
                    const onExp = pinnedExpenses.includes(widget.id);
                    return (
                      <Card
                        key={widget.id}
                        className={`flex flex-col p-4 sm:p-5 ${
                          onDash || onExp ? 'ring-1 ring-teal-500/40' : ''
                        }`}
                      >
                        <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
                          <div className="min-w-0 flex-1">
                            <h3 className="text-sm font-semibold text-slate-900">{widget.title}</h3>
                            <p className="mt-0.5 text-xs text-slate-500">{widget.description}</p>
                          </div>
                          <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                            <button
                              type="button"
                              disabled={savingKey === `dashboard:${widget.id}`}
                              onClick={() => void togglePin(widget.id, 'dashboard')}
                              className={`inline-flex cursor-pointer items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-semibold transition ${
                                onDash
                                  ? 'bg-teal-700 text-white hover:bg-teal-800'
                                  : 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                              }`}
                            >
                              {onDash ? <PinOff className="h-3 w-3" /> : <Pin className="h-3 w-3" />}
                              {onDash ? 'Dashboard' : '+ Dashboard'}
                            </button>
                            <button
                              type="button"
                              disabled={savingKey === `expenses:${widget.id}`}
                              onClick={() => void togglePin(widget.id, 'expenses')}
                              className={`inline-flex cursor-pointer items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-semibold transition ${
                                onExp
                                  ? 'bg-amber-600 text-white hover:bg-amber-700'
                                  : 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                              }`}
                            >
                              {onExp ? <PinOff className="h-3 w-3" /> : <Pin className="h-3 w-3" />}
                              {onExp ? 'Expenses' : '+ Expenses'}
                            </button>
                          </div>
                        </div>
                        <AnalyticsWidgetChart id={widget.id} data={data} />
                      </Card>
                    );
                  })}
                </div>
              </section>
            );
          })}
        </>
      ) : null}
    </div>
  );
}
