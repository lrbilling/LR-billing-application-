import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, Archive, Database, Loader2, ShieldCheck } from 'lucide-react';
import { env } from '../../config/env';
import { useToast } from '../../context/ToastContext';
import {
  retentionApi,
  type RetentionPreview,
  type RetentionStatus,
} from '../../services/retentionApi';
import { formatDateDDMMYYYY } from '../../utils/dates';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { Card } from '../ui/Card';
import { ErrorBanner } from '../ui/ErrorBanner';
import { Input } from '../ui/Input';
import { Modal } from '../ui/Modal';

export function DataRetentionPanel() {
  const { showToast } = useToast();
  const [status, setStatus] = useState<RetentionStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [previewLoading, setPreviewLoading] = useState(false);
  const [preview, setPreview] = useState<RetentionPreview | null>(null);
  const [confirmText, setConfirmText] = useState('');
  const [purging, setPurging] = useState(false);

  const load = useCallback(async () => {
    if (env.useMockApi) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      setStatus(await retentionApi.getStatus());
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load retention status.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleOpenPreview = async () => {
    setPreviewLoading(true);
    setConfirmText('');
    try {
      const data = await retentionApi.preview();
      setPreview(data);
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not build purge preview.', 'error');
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleExecutePurge = async () => {
    if (!preview?.confirmPhrase || purging) return;
    if (confirmText.trim() !== preview.confirmPhrase) {
      showToast(`Type "${preview.confirmPhrase}" exactly to confirm.`, 'warning');
      return;
    }
    setPurging(true);
    try {
      const res = await retentionApi.execute(confirmText.trim());
      showToast(
        `Archived & purged year ${res.year} (${res.totalDeleted} rows).`,
        'success',
      );
      setPreview(null);
      setConfirmText('');
      await load();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Purge failed.', 'error');
    } finally {
      setPurging(false);
    }
  };

  if (env.useMockApi) {
    return (
      <Card className="p-6 text-sm text-slate-600">
        Cloud data retention requires the FastAPI backend connected to Neon PostgreSQL.
      </Card>
    );
  }

  if (loading) {
    return (
      <Card className="flex min-h-40 items-center justify-center p-8">
        <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
      </Card>
    );
  }

  if (error || !status) {
    return <ErrorBanner message={error ?? 'Retention status unavailable.'} onRetry={() => void load()} />;
  }

  const pct = Math.min(100, Math.round((status.dbSizeMb / status.sizeThresholdMb) * 100));

  return (
    <div className="space-y-4">
      <Card className="space-y-4 p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <Archive className="h-4 w-4 text-teal-700" />
              <h2 className="text-base font-bold text-slate-900">Cloud Data Retention</h2>
              <Badge tone={status.triggered ? 'amber' : 'green'}>
                {status.triggered ? 'Review Recommended' : 'Healthy'}
              </Badge>
              <Badge tone="slate">Manual Only (No Auto-Delete)</Badge>
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Triggers when Neon holds more than {status.ageThresholdYears} full years of data or exceeds{' '}
              {status.sizeThresholdMb} MB. Always keeps the latest 12 months, users, rooms, settings, active bookings, unpaid bills, and invoice numbering.
            </p>
          </div>
          {status.isPrimaryPc ? (
            <Button
              size="sm"
              variant="secondary"
              isLoading={previewLoading}
              onClick={() => void handleOpenPreview()}
            >
              <Archive className="h-3.5 w-3.5" />
              Preview Oldest Year Purge
            </Button>
          ) : (
            <Badge tone="blue">Purge available on Primary PC only</Badge>
          )}
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <p className="flex items-center gap-1.5 text-xs font-semibold text-slate-500 uppercase">
              <Database className="h-3.5 w-3.5" /> Neon DB Size
            </p>
            <p className="mt-1.5 text-2xl font-bold tabular-nums text-slate-900">
              {status.dbSizeMb.toFixed(1)} MB
            </p>
            <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-200">
              <div
                className={`h-full transition-all ${pct >= 100 ? 'bg-amber-500' : 'bg-teal-600'}`}
                style={{ width: `${pct}%` }}
              />
            </div>
            <p className="mt-1 text-[11px] text-slate-500 tabular-nums">
              Threshold: {status.sizeThresholdMb} MB ({pct}%)
            </p>
          </div>

          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <p className="text-xs font-semibold text-slate-500 uppercase">Oldest Eligible Record</p>
            <p className="mt-1.5 text-xl font-bold tabular-nums text-slate-900">
              {status.oldestEligibleDate ? formatDateDDMMYYYY(status.oldestEligibleDate) : 'None'}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              Age trigger: &gt; {status.ageThresholdYears} full years
            </p>
          </div>

          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <p className="text-xs font-semibold text-slate-500 uppercase">Archived Up To</p>
            <p className="mt-1.5 text-xl font-bold tabular-nums text-slate-900">
              {status.archivedUpToDate ? formatDateDDMMYYYY(status.archivedUpToDate) : 'Not purged yet'}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              {status.isPrimaryPc ? 'Viewing combined Neon + Archive' : 'Primary PC required for older data'}
            </p>
          </div>
        </div>

        {status.triggered && status.triggerReasons.length > 0 && (
          <div className="rounded-xl border border-amber-300 bg-amber-50 p-3.5 text-xs text-amber-950">
            <p className="flex items-center gap-1.5 font-bold">
              <AlertTriangle className="h-4 w-4 text-amber-700" />
              Retention Review Triggered
            </p>
            <ul className="mt-1 list-disc space-y-0.5 pl-5">
              {status.triggerReasons.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          </div>
        )}

        {status.sizeSuppressedAfterPurge && (
          <div className="rounded-xl border border-blue-200 bg-blue-50 p-3.5 text-xs text-blue-900">
            {status.postPurgeSizeNote}
          </div>
        )}
      </Card>

      <Modal
        open={Boolean(preview)}
        onClose={() => !purging && setPreview(null)}
        title={preview?.eligible ? `Preview Purge — Year ${preview.year}` : 'No Eligible Data to Purge'}
        description={
          preview?.eligible
            ? `Moves eligible records up to ${formatDateDDMMYYYY(preview.archiveUpToDate!)} into your permanent local archive DB first.`
            : undefined
        }
        maxWidthClass="max-w-lg"
      >
        {preview && !preview.eligible ? (
          <div className="space-y-4 text-sm text-slate-700">
            <p className="flex items-start gap-2">
              <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" />
              <span>{preview.reason || 'All current data is within the protected retention window.'}</span>
            </p>
            <div className="flex justify-end">
              <Button variant="secondary" onClick={() => setPreview(null)}>
                Close
              </Button>
            </div>
          </div>
        ) : preview ? (
          <div className="space-y-4 text-xs">
            <div className="max-h-48 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50 p-3">
              <p className="mb-2 font-bold text-slate-900">
                Records to Archive &amp; Remove from Neon ({preview.totalRowsToDelete} total)
              </p>
              <dl className="grid grid-cols-2 gap-x-4 gap-y-1 tabular-nums">
                {Object.entries(preview.countsByTable ?? {}).map(([tbl, cnt]) => (
                  <div key={tbl} className="flex justify-between">
                    <dt className="text-slate-600">{tbl}</dt>
                    <dd className="font-semibold text-slate-900">{cnt}</dd>
                  </div>
                ))}
              </dl>
            </div>

            {preview.protectedKept && (
              <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-emerald-950">
                <strong>Always kept in Neon:</strong> {preview.protectedKept.activeBookings} active bookings,{' '}
                {preview.protectedKept.unpaidBills} unpaid bills, latest 12 months (from{' '}
                {formatDateDDMMYYYY(preview.protectedKept.latest12MonthsCutoff)}), users, rooms, settings &amp; invoice numbering.
              </div>
            )}

            <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-amber-950">
              {preview.postPurgeSizeNote}
            </p>

            <Input
              label={`Type "${preview.confirmPhrase}" to confirm`}
              value={confirmText}
              onChange={(e) => setConfirmText(e.target.value)}
              placeholder={preview.confirmPhrase}
            />

            <div className="flex justify-end gap-2 border-t border-slate-200 pt-3">
              <Button variant="secondary" onClick={() => setPreview(null)} disabled={purging}>
                Cancel
              </Button>
              <Button
                variant="danger"
                isLoading={purging}
                disabled={confirmText.trim() !== preview.confirmPhrase || purging}
                onClick={() => void handleExecutePurge()}
              >
                Backup, Archive &amp; Purge
              </Button>
            </div>
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
