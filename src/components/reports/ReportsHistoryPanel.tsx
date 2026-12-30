import { useCallback, useEffect, useState } from 'react';
import { History, Loader2, Mail } from 'lucide-react';
import { env } from '../../config/env';
import { auditorApi, type AuditorReport } from '../../services/auditorApi';
import { formatDateDDMMYYYY } from '../../utils/dates';
import { Badge } from '../ui/Badge';
import { Card } from '../ui/Card';
import { EmptyState } from '../ui/EmptyState';
import { ErrorBanner } from '../ui/ErrorBanner';

interface AuditLogEntry {
  id: string;
  createdAt: string;
  actorUsername: string;
  actorRole: string;
  action: string;
  entityType: string;
  details: {
    track?: string;
    startDate?: string | null;
    endDate?: string | null;
    count?: number;
    recipients?: string[];
  };
}

export function ReportsHistoryPanel() {
  const [emailLogs, setEmailLogs] = useState<AuditLogEntry[]>([]);
  const [pastReports, setPastReports] = useState<AuditorReport[]>([]);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (env.useMockApi) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [logsRes, repList] = await Promise.all([
        fetch(`${env.apiBaseUrl}/api/audit-logs?limit=200`, { credentials: 'include' }).then(
          async (r) => {
            if (!r.ok) throw new Error(`Failed to load history (${r.status}).`);
            return (await r.json()) as AuditLogEntry[];
          },
        ),
        auditorApi.listReports().catch(() => [] as AuditorReport[]),
      ]);
      const sentLogs = logsRes.filter(
        (l) =>
          l.action === 'billing.emailed_to_admin' ||
          l.action === 'non-billing.emailed_to_admin',
      );
      setEmailLogs(sentLogs);
      setPastReports(repList);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load history.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (env.useMockApi) {
    return (
      <Card className="p-6 text-sm text-slate-600">
        History &amp; Timeline runs on the local FastAPI backend. Start with{' '}
        <code className="rounded bg-slate-100 px-1.5 py-0.5">VITE_USE_MOCK_API=false</code>.
      </Card>
    );
  }

  return (
    <div className="space-y-4">
      {error && <ErrorBanner message={error} onRetry={() => void load()} />}

      <Card className="overflow-hidden">
        <div className="flex items-center gap-2 border-b border-slate-200 bg-slate-50 px-5 py-3.5">
          <Mail className="h-4 w-4 text-teal-700" />
          <h2 className="text-sm font-bold text-slate-900">
            Sent to Admin — Date Range History
          </h2>
        </div>

        {loading ? (
          <div className="flex min-h-32 items-center justify-center p-8">
            <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
          </div>
        ) : emailLogs.length === 0 ? (
          <div className="p-8">
            <EmptyState
              icon={History}
              title="No reports emailed yet"
              description="Whenever you email Billing or Non-Bill data for a date range to yourself, it will be logged here so you know which dates you already collected."
            />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-xs">
              <thead className="bg-white text-left font-semibold tracking-wide text-slate-500 uppercase">
                <tr>
                  <th className="px-4 py-3">Type</th>
                  <th className="px-4 py-3">Date Range Covered</th>
                  <th className="px-4 py-3 text-right">Records</th>
                  <th className="px-4 py-3">Sent To</th>
                  <th className="px-4 py-3">Sent By / Time</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {emailLogs.map((log) => {
                  const isNonBill = log.action === 'non-billing.emailed_to_admin';
                  const rangeLabel =
                    log.details.startDate && log.details.endDate
                      ? `${formatDateDDMMYYYY(log.details.startDate)} → ${formatDateDDMMYYYY(log.details.endDate)}`
                      : 'All dates';
                  return (
                    <tr key={log.id} className="hover:bg-slate-50/70">
                      <td className="px-4 py-3">
                        <Badge tone={isNonBill ? 'amber' : 'teal'}>
                          {isNonBill ? 'Non-Bill (GST 0%)' : 'Billing'}
                        </Badge>
                      </td>
                      <td className="px-4 py-3 font-medium tabular-nums text-slate-900">
                        {rangeLabel}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                        {log.details.count ?? 0}
                      </td>
                      <td className="px-4 py-3 text-slate-600">
                        {log.details.recipients?.join(', ') || '—'}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap tabular-nums text-slate-500">
                        {log.actorUsername} · {new Date(log.createdAt).toLocaleString()}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {pastReports.length > 0 && (
        <Card className="overflow-hidden">
          <div className="flex items-center gap-2 border-b border-slate-200 bg-slate-50 px-5 py-3.5">
            <History className="h-4 w-4 text-slate-600" />
            <h2 className="text-sm font-bold text-slate-900">Previous Report Timeline</h2>
          </div>
          <div className="divide-y divide-slate-100">
            {pastReports.map((rep) => {
              const isOpen = expandedId === rep.id;
              return (
                <div key={rep.id} className="p-4 sm:px-5">
                  <button
                    type="button"
                    onClick={() => setExpandedId(isOpen ? null : rep.id)}
                    className="flex w-full cursor-pointer flex-wrap items-center justify-between gap-2 text-left"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-bold tabular-nums text-slate-900">
                        {rep.reportCode}
                      </span>
                      <span className="text-xs tabular-nums text-slate-500">
                        {formatDateDDMMYYYY(rep.startDate)} – {formatDateDDMMYYYY(rep.endDate)}
                      </span>
                    </div>
                    <span className="text-xs font-semibold text-teal-700">
                      {isOpen ? 'Hide timeline' : `View timeline (${rep.events.length})`}
                    </span>
                  </button>
                  {isOpen && (
                    <ol className="mt-3 space-y-2 border-l-2 border-teal-200 pl-4 text-xs">
                      {rep.events.map((ev) => (
                        <li key={ev.id}>
                          <p className="font-semibold text-slate-900">
                            <span className="uppercase text-teal-800">{ev.eventType}</span> ·{' '}
                            {ev.actor}
                          </p>
                          <p className="text-slate-600">{ev.message}</p>
                          <p className="text-[11px] tabular-nums text-slate-400">
                            {new Date(ev.createdAt).toLocaleString()}
                          </p>
                        </li>
                      ))}
                    </ol>
                  )}
                </div>
              );
            })}
          </div>
        </Card>
      )}
    </div>
  );
}
