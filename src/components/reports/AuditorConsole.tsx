import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  FileSpreadsheet,
  FlaskConical,
  History,
  Inbox,
  Loader2,
  Mail,
  PlugZap,
  Send,
  ShieldAlert,
  ShieldCheck,
  ThumbsDown,
  ThumbsUp,
} from 'lucide-react';
import { env } from '../../config/env';
import { useToast } from '../../context/ToastContext';
import {
  auditorApi,
  type AuditorHealth,
  type AuditorInsights,
  type AuditorReport,
  type AuditorValidationIssue,
  type MockEmailItem,
  type SmtpStatus,
} from '../../services/auditorApi';
import { addDaysISO, formatDateDDMMYYYY, getMonthStartISO, getTodayIST } from '../../utils/dates';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { Card } from '../ui/Card';
import { DateInput } from '../ui/DateInput';
import { EmptyState } from '../ui/EmptyState';
import { ErrorBanner } from '../ui/ErrorBanner';
import { Modal } from '../ui/Modal';

export type AuditorTabKey = 'console' | 'history' | 'inbox' | 'insights';

function statusBadge(status: string) {
  switch (status) {
    case 'sent':
      return <Badge tone="green">Sent to Auditor</Badge>;
    case 'approved':
      return <Badge tone="teal">Approved (Ready to Send)</Badge>;
    case 'pending_approval':
      return <Badge tone="amber">Pending Approval</Badge>;
    case 'rejected':
      return <Badge tone="rose">Rejected</Badge>;
    case 'failed':
      return <Badge tone="rose">Failed</Badge>;
    default:
      return <Badge tone="slate">{status}</Badge>;
  }
}

export function AuditorConsole({ tab }: { tab: AuditorTabKey }) {
  const { showToast } = useToast();
  const today = getTodayIST();

  const [genStart, setGenStart] = useState(getMonthStartISO(today));
  const [genEnd, setGenEnd] = useState(addDaysISO(today, 0));
  const [reports, setReports] = useState<AuditorReport[]>([]);
  const [inbox, setInbox] = useState<MockEmailItem[]>([]);
  const [insights, setInsights] = useState<AuditorInsights | null>(null);
  const [health, setHealth] = useState<AuditorHealth | null>(null);
  const [smtpStatus, setSmtpStatus] = useState<SmtpStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  // Email diagnostics state
  const [emailBusy, setEmailBusy] = useState<'conn' | 'test' | null>(null);
  const [emailFeedback, setEmailFeedback] = useState<{ tone: 'ok' | 'err'; text: string } | null>(null);

  // Expanded history timeline
  const [expandedId, setExpandedId] = useState<string | null>(null);

  // Reject modal
  const [rejectTarget, setRejectTarget] = useState<AuditorReport | null>(null);
  const [rejectReason, setRejectReason] = useState('');

  // Testing Lab state
  const [labResult, setLabResult] = useState<string | null>(null);
  const [labIssues, setLabIssues] = useState<AuditorValidationIssue[]>([]);
  const [labBusy, setLabBusy] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    if (env.useMockApi) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [repList, mailList, ins, hlt, smtp] = await Promise.all([
        auditorApi.listReports(),
        auditorApi.listMockInbox(),
        auditorApi.getInsights(),
        auditorApi.getHealth(),
        auditorApi.getEmailStatus(),
      ]);
      setReports(repList);
      setInbox(mailList);
      setInsights(ins);
      setHealth(hlt);
      setSmtpStatus(smtp);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load auditor data.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  if (env.useMockApi) {
    return (
      <Card className="p-6 text-sm text-slate-600">
        Auditor reporting runs on the local FastAPI backend. Start the frontend with{' '}
        <code className="rounded bg-slate-100 px-1.5 py-0.5">VITE_USE_MOCK_API=false</code> to use
        manual validation, SMTP email diagnostics, approval workflow, notifications, recovery, and Testing Lab.
      </Card>
    );
  }

  const handleTestConnection = async () => {
    setEmailBusy('conn');
    setEmailFeedback(null);
    try {
      const res = await auditorApi.testEmailConnection();
      setEmailFeedback({ tone: 'ok', text: res.message });
      showToast('SMTP connection and login verified.', 'success');
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'SMTP connection failed.';
      setEmailFeedback({ tone: 'err', text: msg });
      showToast(msg, 'error');
    } finally {
      setEmailBusy(null);
    }
  };

  const handleSendTestEmail = async () => {
    setEmailBusy('test');
    setEmailFeedback(null);
    try {
      const res = await auditorApi.sendTestEmail();
      setEmailFeedback({ tone: 'ok', text: res.message });
      showToast(res.message, 'success');
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to send test email.';
      setEmailFeedback({ tone: 'err', text: msg });
      showToast(msg, 'error');
    } finally {
      setEmailBusy(null);
    }
  };

  const handleGenerate = async () => {
    if (!genStart || !genEnd || genEnd < genStart) {
      setError('Select a valid date range.');
      return;
    }
    setGenerating(true);
    setError(null);
    try {
      const rep = await auditorApi.generateReport(genStart, genEnd);
      showToast(
        `Generated billing-only report ${rep.reportCode} (${rep.billingCount} billing, ${rep.excludedNcCount} excluded NC).`,
        'success',
      );
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to generate report.');
    } finally {
      setGenerating(false);
    }
  };

  const handleDownload = async (rep: AuditorReport) => {
    setBusyKey(`dl:${rep.id}`);
    try {
      const blob = await auditorApi.downloadReport(rep.id);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = rep.excelFilename || `auditor-${rep.reportCode}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
      showToast(`Downloaded ${rep.excelFilename || rep.reportCode}.xlsx`, 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Download failed.', 'error');
    } finally {
      setBusyKey(null);
    }
  };

  const handleSendAdmin = async (rep: AuditorReport) => {
    setBusyKey(`adm:${rep.id}`);
    try {
      const res = await auditorApi.sendToAdmin(rep.id);
      showToast(`Sent ${rep.reportCode} to Admin (${res.recipient}).`, 'success');
      await loadAll();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Failed to send report to Admin.', 'error');
      await loadAll();
    } finally {
      setBusyKey(null);
    }
  };

  const handleApprove = async (rep: AuditorReport) => {
    setBusyKey(`app:${rep.id}`);
    try {
      await auditorApi.approveReport(rep.id);
      showToast(`Approved ${rep.reportCode}. Click "Send to Auditor" when ready.`, 'success');
      await loadAll();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Approval failed.', 'error');
    } finally {
      setBusyKey(null);
    }
  };

  const handleSendAuditor = async (rep: AuditorReport) => {
    setBusyKey(`aud:${rep.id}`);
    try {
      const res = await auditorApi.sendToAuditor(rep.id);
      showToast(`Sent approved report ${rep.reportCode} to Auditor (${res.recipient}).`, 'success');
      await loadAll();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Failed to send report to Auditor.', 'error');
      await loadAll();
    } finally {
      setBusyKey(null);
    }
  };

  const handleConfirmReject = async () => {
    if (!rejectTarget) return;
    if (!rejectReason.trim()) {
      showToast('Enter a rejection reason.', 'error');
      return;
    }
    setBusyKey(`rej:${rejectTarget.id}`);
    try {
      await auditorApi.rejectReport(rejectTarget.id, rejectReason.trim());
      showToast(`Rejected ${rejectTarget.reportCode}.`, 'info');
      setRejectTarget(null);
      setRejectReason('');
      await loadAll();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Rejection failed.', 'error');
    } finally {
      setBusyKey(null);
    }
  };

  const runLabValidation = async () => {
    setLabBusy('validation');
    setLabResult(null);
    setLabIssues([]);
    try {
      const res = await auditorApi.runTestValidation(genStart, genEnd);
      setLabIssues(res.issues);
      setLabResult(
        `Read-only check (${res.startDate} → ${res.endDate}): ${res.billingCount} billing, ${res.excludedNcCount} excluded NC, ${res.errorCount} error(s), ${res.warningCount} warning(s).`,
      );
    } catch (err) {
      setLabResult(err instanceof Error ? err.message : 'Validation check failed.');
    } finally {
      setLabBusy(null);
    }
  };

  const runLabRecovery = async () => {
    setLabBusy('recovery');
    setLabResult(null);
    try {
      const res = await auditorApi.simulateRecovery();
      setLabResult(
        res.status === 'recovered' && res.report
          ? `Recovered missed report ${res.report.reportCode} (${res.report.yearMonth}). Pending Admin approval.`
          : res.message || 'Previous month report already exists.',
      );
      await loadAll();
    } catch (err) {
      setLabResult(err instanceof Error ? err.message : 'Recovery simulation failed.');
    } finally {
      setLabBusy(null);
    }
  };

  const runLabMockEmail = async () => {
    setLabBusy('email');
    setLabResult(null);
    try {
      const res = await auditorApi.sendTestMockEmail();
      setLabResult(`Delivered test email to local mock inbox (ID: ${res.mockEmailId}).`);
      await loadAll();
    } catch (err) {
      setLabResult(err instanceof Error ? err.message : 'Mock email test failed.');
    } finally {
      setLabBusy(null);
    }
  };

  return (
    <div className="space-y-5">
      {error && <ErrorBanner message={error} onRetry={() => void loadAll()} />}

      {/* TAB: Auditor Console */}
      {tab === 'console' && (
        <>
          <Card className="space-y-3 p-5">
            <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <Mail className="h-4 w-4 text-teal-700" />
                  <h2 className="text-sm font-bold text-slate-900">SMTP Email Delivery (Gmail / STARTTLS)</h2>
                  {smtpStatus && (
                    <Badge tone={smtpStatus.configured ? 'green' : 'rose'}>
                      {smtpStatus.configured ? 'Configured' : 'Missing Settings'}
                    </Badge>
                  )}
                </div>
                {smtpStatus && (
                  <p className="text-xs text-slate-600">
                    Host: <strong>{smtpStatus.host || '(not set)'}</strong>:{smtpStatus.port}{' '}
                    ({smtpStatus.useTls ? 'STARTTLS' : 'Plain'}) · Sender:{' '}
                    <strong>{smtpStatus.sender || '(not set)'}</strong> · App Password:{' '}
                    <strong>
                      {smtpStatus.passwordLoaded ? `loaded (${smtpStatus.passwordLength} chars)` : 'not set'}
                    </strong>{' '}
                    · Recipient: <strong>{smtpStatus.reportRecipient || '(not set)'}</strong>
                  </p>
                )}
                {smtpStatus && smtpStatus.missingFields.length > 0 && (
                  <p className="text-xs font-medium text-rose-700">
                    Missing in <code className="rounded bg-rose-50 px-1">backend/.env</code>:{' '}
                    {smtpStatus.missingFields.join(', ')}
                  </p>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  isLoading={emailBusy === 'conn'}
                  onClick={() => void handleTestConnection()}
                >
                  <PlugZap className="h-3.5 w-3.5" />
                  Test Email Connection
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  isLoading={emailBusy === 'test'}
                  onClick={() => void handleSendTestEmail()}
                >
                  <Send className="h-3.5 w-3.5" />
                  Send Test Email
                </Button>
              </div>
            </div>
            <p className="text-[11px] text-slate-500">
              “Send Test Email” sends a plain-text check message without any confidential billing attachments.
              Auditor reports are strictly locked until explicitly approved by an Admin.
            </p>
            {emailFeedback && (
              <div
                className={`rounded-lg border px-3 py-2 text-xs font-medium ${
                  emailFeedback.tone === 'ok'
                    ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                    : 'border-rose-200 bg-rose-50 text-rose-900'
                }`}
              >
                {emailFeedback.text}
              </div>
            )}
          </Card>

          <Card className="p-5">
            <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
              <div className="space-y-1">
                <h2 className="text-base font-bold text-slate-900">
                  Billing-Only Auditor Report &amp; Validation
                </h2>
                <p className="text-xs text-slate-500">
                  Exports <strong>Billing</strong> and <strong>Summary &amp; Validation</strong> (with count &amp; dates of excluded zero-amount non-chargeable stays). Validation is read-only and never blocks billing.
                </p>
              </div>
              <div className="flex flex-wrap items-end gap-3">
                <div className="w-40">
                  <DateInput label="From Date" value={genStart} onChange={setGenStart} />
                </div>
                <div className="w-40">
                  <DateInput label="To Date" value={genEnd} min={genStart} onChange={setGenEnd} />
                </div>
                <Button isLoading={generating} onClick={() => void handleGenerate()}>
                  <ShieldAlert className="h-4 w-4" />
                  Generate &amp; Validate
                </Button>
              </div>
            </div>
          </Card>

          {loading ? (
            <Card className="flex min-h-40 items-center justify-center p-8">
              <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
            </Card>
          ) : reports.length === 0 ? (
            <Card className="p-8">
              <EmptyState
                icon={FileSpreadsheet}
                title="No auditor reports generated yet"
                description="Generate a billing-only report above to validate totals, review excluded zero-amount non-chargeable stays, send to Admin for review, approve, and send to the Auditor."
              />
            </Card>
          ) : (
            <div className="space-y-4">
              {reports.map((rep) => {
                const isApprovedForAuditor = Boolean(rep.approvedAt) && rep.status !== 'rejected' && rep.status !== 'pending_approval';
                return (
                  <Card key={rep.id} className="space-y-4 p-5">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="text-base font-bold text-slate-900 tabular-nums">
                            {rep.reportCode}
                          </h3>
                          {statusBadge(rep.status)}
                          <Badge tone={rep.validationOk ? 'green' : 'rose'}>
                            {rep.validationOk ? 'Validation OK' : `${rep.validationIssues.length} issue(s)`}
                          </Badge>
                        </div>
                        <p className="mt-1 text-xs text-slate-500 tabular-nums">
                          {formatDateDDMMYYYY(rep.startDate)} – {formatDateDDMMYYYY(rep.endDate)} · Type: {rep.reportType} · Triggered by: {rep.triggeredBy}
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <Button
                          size="sm"
                          variant="secondary"
                          isLoading={busyKey === `dl:${rep.id}`}
                          onClick={() => void handleDownload(rep)}
                        >
                          <FileSpreadsheet className="h-3.5 w-3.5" />
                          Excel
                        </Button>
                        <Button
                          size="sm"
                          variant="secondary"
                          isLoading={busyKey === `adm:${rep.id}`}
                          onClick={() => void handleSendAdmin(rep)}
                        >
                          <Mail className="h-3.5 w-3.5" />
                          Send to Admin
                        </Button>
                        {!isApprovedForAuditor && rep.status !== 'sent' && (
                          <Button
                            size="sm"
                            isLoading={busyKey === `app:${rep.id}`}
                            onClick={() => void handleApprove(rep)}
                          >
                            <ThumbsUp className="h-3.5 w-3.5" />
                            Approve
                          </Button>
                        )}
                        <Button
                          size="sm"
                          disabled={!isApprovedForAuditor}
                          title={
                            isApprovedForAuditor
                              ? 'Send approved billing-only report to the auditor'
                              : 'Explicit Admin approval is required before sending to the auditor'
                          }
                          isLoading={busyKey === `aud:${rep.id}`}
                          onClick={() => void handleSendAuditor(rep)}
                        >
                          <ShieldCheck className="h-3.5 w-3.5" />
                          {rep.status === 'sent' ? 'Resend to Auditor' : 'Send to Auditor'}
                        </Button>
                        {rep.status !== 'sent' && rep.status !== 'rejected' && (
                          <Button
                            size="sm"
                            variant="danger"
                            onClick={() => {
                              setRejectTarget(rep);
                              setRejectReason('');
                            }}
                          >
                            <ThumbsDown className="h-3.5 w-3.5" />
                            Reject
                          </Button>
                        )}
                      </div>
                    </div>

                    {!isApprovedForAuditor && (
                      <p className="text-[11px] font-medium text-amber-800">
                        Approval gate active: click <strong>Approve</strong> before “Send to Auditor” is unlocked.
                      </p>
                    )}

                    <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-5">
                      <div className="rounded-lg bg-slate-50 p-3">
                        <p className="text-slate-500">Billing Stays</p>
                        <p className="mt-1 text-base font-bold tabular-nums text-slate-900">{rep.billingCount}</p>
                      </div>
                      <div className="rounded-lg bg-amber-50 p-3">
                        <p className="text-amber-800">Excluded NC (₹0)</p>
                        <p className="mt-1 text-base font-bold tabular-nums text-amber-900">{rep.excludedNcCount}</p>
                      </div>
                      <div className="rounded-lg bg-slate-50 p-3">
                        <p className="text-slate-500">Taxable (INR)</p>
                        <p className="mt-1 text-base font-bold tabular-nums text-slate-900">₹{rep.totalTaxable}</p>
                      </div>
                      <div className="rounded-lg bg-slate-50 p-3">
                        <p className="text-slate-500">Late Check-out</p>
                        <p className="mt-1 text-base font-bold tabular-nums text-slate-900">₹{rep.lateCheckoutTotal}</p>
                      </div>
                      <div className="rounded-lg bg-teal-50 p-3">
                        <p className="text-teal-800">Total Revenue</p>
                        <p className="mt-1 text-base font-bold tabular-nums text-teal-900">₹{rep.totalRevenue}</p>
                      </div>
                    </div>

                    {rep.errorMessage && (
                      <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-900">
                        Last email error: {rep.errorMessage}
                      </div>
                    )}

                    {rep.excludedNcStays.length > 0 && (
                      <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3 text-xs">
                        <p className="font-semibold text-amber-900">
                          Excluded Zero-Amount Non-Chargeable Stays ({rep.excludedNcStays.length}):
                        </p>
                        <ul className="mt-1.5 space-y-1 text-amber-900/90 tabular-nums">
                          {rep.excludedNcStays.map((s) => (
                            <li key={s.bookingCode}>
                              <strong>{s.bookingCode}</strong> · {formatDateDDMMYYYY(s.checkInDate)} → {formatDateDDMMYYYY(s.checkOutDate)}
                              {s.reason ? ` (${s.reason})` : ''}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {rep.validationIssues.length > 0 && (
                      <div className="rounded-xl border border-rose-200 bg-rose-50/70 p-3 text-xs">
                        <p className="flex items-center gap-1.5 font-semibold text-rose-800">
                          <AlertTriangle className="h-3.5 w-3.5" />
                          Read-only Validation Findings ({rep.validationIssues.length})
                        </p>
                        <ul className="mt-1.5 space-y-1 text-rose-900">
                          {rep.validationIssues.map((iss, idx) => (
                            <li key={`${iss.code}-${idx}`}>
                              <strong className="uppercase">[{iss.severity}]</strong> {iss.message}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {rep.rejectedReason && (
                      <p className="text-xs text-rose-700">
                        <strong>Rejection reason:</strong> {rep.rejectedReason}
                      </p>
                    )}
                  </Card>
                );
              })}
            </div>
          )}
        </>
      )}

      {/* TAB: History & Timeline */}
      {tab === 'history' && (
        <Card className="overflow-hidden">
          <div className="flex items-center gap-2 border-b border-slate-200 bg-slate-50 px-5 py-3.5">
            <History className="h-4 w-4 text-teal-700" />
            <h2 className="text-sm font-bold text-slate-900">Auditor Report History &amp; Timeline</h2>
          </div>
          {reports.length === 0 ? (
            <div className="p-8">
              <EmptyState icon={History} title="No history yet" description="Generated auditor reports and their event timelines will appear here." />
            </div>
          ) : (
            <div className="divide-y divide-slate-100">
              {reports.map((rep) => {
                const isOpen = expandedId === rep.id;
                return (
                  <div key={rep.id} className="p-4 sm:px-5">
                    <button
                      type="button"
                      onClick={() => setExpandedId(isOpen ? null : rep.id)}
                      className="flex w-full cursor-pointer flex-wrap items-center justify-between gap-2 text-left"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-bold tabular-nums text-slate-900">{rep.reportCode}</span>
                        {statusBadge(rep.status)}
                        <span className="text-xs text-slate-500 tabular-nums">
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
                              <span className="uppercase text-teal-800">{ev.eventType}</span> · {ev.actor}
                            </p>
                            <p className="text-slate-600">{ev.message}</p>
                            <p className="text-[11px] text-slate-400 tabular-nums">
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
          )}
        </Card>
      )}

      {/* TAB: Mock Email Inbox */}
      {tab === 'inbox' && (
        <Card className="overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-5 py-3.5">
            <div className="flex items-center gap-2">
              <Inbox className="h-4 w-4 text-teal-700" />
              <h2 className="text-sm font-bold text-slate-900">Local Mock Email Inbox (Testing Lab Only)</h2>
            </div>
            <Badge tone="slate">Real deliveries use SMTP</Badge>
          </div>
          {inbox.length === 0 ? (
            <div className="p-8">
              <EmptyState icon={Mail} title="Mock inbox is empty" description="Use the Testing Lab to simulate mock messages without sending external email." />
            </div>
          ) : (
            <ul className="divide-y divide-slate-100">
              {inbox.map((m) => (
                <li key={m.id} className="space-y-2 p-5">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="text-sm font-bold text-slate-900">{m.subject}</p>
                      <p className="text-xs text-slate-500">To: {m.recipient}</p>
                    </div>
                    <Badge tone="green">{m.status}</Badge>
                  </div>
                  <pre className="whitespace-pre-wrap rounded-lg bg-slate-50 p-3 font-sans text-xs text-slate-700">
                    {m.body}
                  </pre>
                  {m.attachmentName && (
                    <p className="text-xs font-medium text-teal-800 tabular-nums">
                      Attachment: {m.attachmentName} ({Math.max(1, Math.round(m.attachmentSizeBytes / 1024))} KB)
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      {/* TAB: Insights, Health & Testing Lab */}
      {tab === 'insights' && (
        <div className="space-y-5">
          {insights && (
            <section className="grid grid-cols-2 gap-4 lg:grid-cols-4">
              <Card className="p-4">
                <p className="text-xs font-semibold text-slate-500 uppercase">Total Reports</p>
                <p className="mt-1 text-2xl font-bold tabular-nums text-slate-900">{insights.totalReports}</p>
                <p className="text-xs text-slate-500">
                  {insights.pendingApproval} pending · {insights.approvedReports} approved · {insights.sentReports} sent
                </p>
              </Card>
              <Card className="p-4">
                <p className="text-xs font-semibold text-teal-700 uppercase">Sent Revenue</p>
                <p className="mt-1 text-2xl font-bold tabular-nums text-teal-800">₹{insights.approvedRevenue}</p>
              </Card>
              <Card className="p-4">
                <p className="text-xs font-semibold text-slate-500 uppercase">Late Check-out Total</p>
                <p className="mt-1 text-2xl font-bold tabular-nums text-slate-900">₹{insights.approvedLateCheckoutTotal}</p>
              </Card>
              <Card className="p-4">
                <p className="text-xs font-semibold text-amber-800 uppercase">Excluded NC (₹0)</p>
                <p className="mt-1 text-2xl font-bold tabular-nums text-amber-800">{insights.totalExcludedNonChargeable}</p>
                <p className="text-xs text-slate-500">{insights.totalValidationIssues} validation issue(s)</p>
              </Card>
            </section>
          )}

          {health && (
            <Card className="p-5">
              <div className="mb-3 flex items-center gap-2">
                <Activity className="h-4 w-4 text-teal-700" />
                <h2 className="text-sm font-bold text-slate-900">System Health</h2>
              </div>
              <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-2 lg:grid-cols-5">
                <div className="rounded-lg border border-slate-200 p-3">
                  <p className="text-slate-500">SQLite Integrity</p>
                  <p className="mt-1 inline-flex items-center gap-1 font-bold text-slate-900">
                    <CheckCircle2 className={`h-3.5 w-3.5 ${health.databaseOk ? 'text-emerald-600' : 'text-rose-600'}`} />
                    {health.databaseOk ? 'Healthy' : health.databaseMessage}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-200 p-3">
                  <p className="text-slate-500">APScheduler</p>
                  <p className="mt-1 inline-flex items-center gap-1 font-bold text-slate-900">
                    <Clock className="h-3.5 w-3.5 text-teal-700" />
                    {health.schedulerRunning ? 'Running' : 'Stopped (test mode)'}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-200 p-3">
                  <p className="text-slate-500">SMTP Email</p>
                  <p className="mt-1 inline-flex items-center gap-1 font-bold text-slate-900">
                    <Mail className={`h-3.5 w-3.5 ${health.smtp?.configured ? 'text-emerald-600' : 'text-rose-600'}`} />
                    {health.smtp?.configured ? 'Configured' : 'Missing config'}
                  </p>
                </div>
                <div className="rounded-lg border border-slate-200 p-3">
                  <p className="text-slate-500">Backups</p>
                  <p className="mt-1 font-bold tabular-nums text-slate-900">
                    {health.backupCount} file(s)
                  </p>
                </div>
                <div className="rounded-lg border border-slate-200 p-3">
                  <p className="text-slate-500">Previous Month ({health.previousMonth})</p>
                  <p className="mt-1 font-bold text-slate-900">
                    {health.previousMonthCovered ? 'Covered' : 'Missing (ready to recover)'}
                  </p>
                </div>
              </div>
            </Card>
          )}

          <Card className="space-y-3 p-5">
            <div className="flex items-center gap-2">
              <FlaskConical className="h-4 w-4 text-teal-700" />
              <h2 className="text-sm font-bold text-slate-900">Testing Lab (Local Development)</h2>
            </div>
            <p className="text-xs text-slate-500">
              Safe read-only checks and local mock simulations. Does not modify invoices or email the auditor.
            </p>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="secondary" isLoading={labBusy === 'validation'} onClick={() => void runLabValidation()}>
                Run Validation Check
              </Button>
              <Button size="sm" variant="secondary" isLoading={labBusy === 'recovery'} onClick={() => void runLabRecovery()}>
                Simulate Missed Month Recovery
              </Button>
              <Button size="sm" variant="secondary" isLoading={labBusy === 'email'} onClick={() => void runLabMockEmail()}>
                Send Test Mock Email
              </Button>
            </div>
            {labResult && (
              <div className="rounded-lg border border-teal-200 bg-teal-50 p-3 text-xs font-medium text-teal-900">
                {labResult}
              </div>
            )}
            {labIssues.length > 0 && (
              <ul className="space-y-1 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                {labIssues.map((iss, idx) => (
                  <li key={`${iss.code}-${idx}`}>
                    <strong>[{iss.severity.toUpperCase()}]</strong> {iss.message}
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      )}

      {/* Reject Report Modal */}
      <Modal
        open={Boolean(rejectTarget)}
        onClose={() => setRejectTarget(null)}
        title={`Reject ${rejectTarget?.reportCode ?? ''}`}
        description="Provide a reason so it is logged on the report timeline."
        maxWidthClass="max-w-md"
      >
        <div className="space-y-3">
          <textarea
            rows={3}
            value={rejectReason}
            onChange={(e) => setRejectReason(e.target.value)}
            placeholder="Reason for rejecting this report..."
            className="w-full rounded-lg border border-slate-300 p-2.5 text-sm focus:border-teal-600 focus:outline-none"
          />
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setRejectTarget(null)}>Cancel</Button>
            <Button variant="danger" isLoading={busyKey === `rej:${rejectTarget?.id}`} onClick={() => void handleConfirmReject()}>
              Confirm Reject
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
