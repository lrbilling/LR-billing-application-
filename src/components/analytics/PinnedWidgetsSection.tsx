import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { BarChart3, Loader2, SlidersHorizontal } from 'lucide-react';
import { useToast } from '../../context/ToastContext';
import {
  fetchAdminAnalytics,
  fetchDashboardWidgets,
  saveDashboardWidgets,
  type AdminAnalyticsResponse,
  type AnalyticsWidgetId,
  type WidgetPage,
} from '../../services/analyticsApi';
import {
  ANALYTICS_CATEGORIES,
  ANALYTICS_WIDGET_CATALOG,
  AnalyticsWidgetChart,
  WIDGET_BY_ID,
  type AnalyticsCategory,
} from './AnalyticsWidgets';
import { addDaysISO, getTodayISO } from '../../utils/dates';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { Card } from '../ui/Card';
import { DateInput } from '../ui/DateInput';
import { Modal } from '../ui/Modal';

interface PinnedWidgetsSectionProps {
  page: WidgetPage;
  title: string;
  subtitle: string;
  analyticsLinkTo: string;
  analyticsLinkLabel?: string;
  defaultCategoryFilter?: 'all' | AnalyticsCategory;
}

export function PinnedWidgetsSection({
  page,
  title,
  subtitle,
  analyticsLinkTo,
  analyticsLinkLabel = 'View All',
  defaultCategoryFilter = 'all',
}: PinnedWidgetsSectionProps) {
  const { showToast } = useToast();
  const todayISO = getTodayISO();

  const [startDate, setStartDate] = useState(addDaysISO(todayISO, -180));
  const [endDate, setEndDate] = useState(todayISO);
  const [analyticsData, setAnalyticsData] = useState<AdminAnalyticsResponse | null>(null);
  const [pinned, setPinned] = useState<AnalyticsWidgetId[]>([]);
  const [loading, setLoading] = useState(false);

  const [customizeOpen, setCustomizeOpen] = useState(false);
  const [modalCat, setModalCat] = useState<'all' | AnalyticsCategory>(defaultCategoryFilter);
  const [draft, setDraft] = useState<AnalyticsWidgetId[]>([]);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async (start: string, end: string) => {
    if (!start || !end || end < start) return;
    setLoading(true);
    try {
      const [data, pref] = await Promise.all([
        fetchAdminAnalytics(start, end),
        fetchDashboardWidgets(page),
      ]);
      setAnalyticsData(data);
      setPinned(pref.pinnedWidgets);
    } catch {
      setAnalyticsData(null);
    } finally {
      setLoading(false);
    }
  }, [page]);

  useEffect(() => {
    void load(startDate, endDate);
  }, [startDate, endDate, load]);

  const handleOpenCustomize = () => {
    setDraft([...pinned]);
    setModalCat(defaultCategoryFilter);
    setCustomizeOpen(true);
  };

  const toggleDraft = (id: AnalyticsWidgetId) => {
    setDraft((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const res = await saveDashboardWidgets(draft, page);
      setPinned(res.pinnedWidgets);
      setCustomizeOpen(false);
      showToast('Pinned widgets updated.', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Unable to save widgets.', 'error');
    } finally {
      setSaving(false);
    }
  };

  const catalogInModal = ANALYTICS_WIDGET_CATALOG.filter(
    (w) => modalCat === 'all' || w.category === modalCat,
  );

  return (
    <section aria-label={title} className="space-y-4">
      <Card className="p-4 sm:p-5">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <BarChart3 className="h-4 w-4 text-teal-700" />
              <h2 className="text-base font-semibold text-slate-900">{title}</h2>
              <Badge tone="slate">{pinned.length} pinned</Badge>
            </div>
            <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>
          </div>
          <div className="flex flex-wrap items-end gap-2">
            <div className="w-36">
              <DateInput label="From" value={startDate} onChange={setStartDate} />
            </div>
            <div className="w-36">
              <DateInput
                label="To"
                value={endDate}
                min={startDate || undefined}
                onChange={setEndDate}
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
                  setStartDate(addDaysISO(todayISO, -p.days));
                  setEndDate(todayISO);
                }}
                className="mb-0.5 min-h-9 cursor-pointer rounded-lg bg-slate-100 px-3 text-xs font-semibold text-slate-700 hover:bg-slate-200"
              >
                {p.label}
              </button>
            ))}
            <Button size="sm" variant="secondary" className="mb-0.5" onClick={handleOpenCustomize}>
              <SlidersHorizontal className="h-3.5 w-3.5" />
              Customize Widgets
            </Button>
            <Link
              to={analyticsLinkTo}
              className="mb-0.5 inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-teal-700 px-3 text-xs font-semibold text-white hover:bg-teal-800"
            >
              <BarChart3 className="h-3.5 w-3.5" />
              {analyticsLinkLabel}
            </Link>
          </div>
        </div>
      </Card>

      {loading && !analyticsData ? (
        <Card className="flex min-h-44 items-center justify-center p-8">
          <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
        </Card>
      ) : analyticsData && pinned.length > 0 ? (
        <div
          className={`grid grid-cols-1 gap-5 ${
            pinned.length === 1
              ? ''
              : pinned.length === 2
                ? 'lg:grid-cols-2'
                : 'xl:grid-cols-3'
          }`}
        >
          {pinned.map((wid) => {
            const meta = WIDGET_BY_ID[wid];
            if (!meta) return null;
            return (
              <Card key={wid} className="p-4 sm:p-5">
                <div className="mb-3">
                  <h3 className="text-sm font-semibold text-slate-900">{meta.title}</h3>
                  <p className="text-[11px] text-slate-500">{meta.description}</p>
                </div>
                <AnalyticsWidgetChart id={wid} data={analyticsData} compact />
              </Card>
            );
          })}
        </div>
      ) : (
        <Card className="p-6 text-center text-sm text-slate-500">
          No widgets pinned yet. Click <strong>Customize Widgets</strong> or open{' '}
          <Link to={analyticsLinkTo} className="font-semibold text-teal-700 hover:underline">
            Admin Analytics
          </Link>{' '}
          to add any charts you like.
        </Card>
      )}

      <Modal
        open={customizeOpen}
        onClose={() => !saving && setCustomizeOpen(false)}
        title={`Customize ${page === 'expenses' ? 'Expenses' : 'Dashboard'} Widgets`}
        description="Select any number of analytics charts to display here."
        maxWidthClass="max-w-2xl"
      >
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap gap-1.5">
              {ANALYTICS_CATEGORIES.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => setModalCat(c.id)}
                  className={`cursor-pointer rounded-lg px-2.5 py-1 text-[11px] font-semibold transition ${
                    modalCat === c.id
                      ? 'bg-teal-700 text-white'
                      : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                  }`}
                >
                  {c.label}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => setDraft([])}
              className="cursor-pointer text-xs font-medium text-slate-500 hover:text-slate-800"
            >
              Clear all ({draft.length})
            </button>
          </div>

          <div className="grid max-h-96 grid-cols-1 gap-2 overflow-y-auto pr-1 sm:grid-cols-2">
            {catalogInModal.map((w) => {
              const active = draft.includes(w.id);
              return (
                <button
                  key={w.id}
                  type="button"
                  onClick={() => toggleDraft(w.id)}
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
            <Button variant="secondary" onClick={() => setCustomizeOpen(false)} disabled={saving}>
              Cancel
            </Button>
            <Button variant="primary" isLoading={saving} onClick={() => void handleSave()}>
              Save Widgets ({draft.length})
            </Button>
          </div>
        </div>
      </Modal>
    </section>
  );
}
