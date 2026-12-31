import { useCallback, useEffect, useState } from 'react';
import { ClipboardList, FileSpreadsheet, Loader2, Mail } from 'lucide-react';
import { useToast } from '../../context/ToastContext';
import { auditReportApi, type AuditReportPreview } from '../../services/auditReportApi';
import { formatINR } from '../../utils/currency';
import { addDaysISO, formatDateDDMMYYYY, getMonthStartISO, getTodayISO } from '../../utils/dates';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { Card } from '../ui/Card';
import { DateInput } from '../ui/DateInput';
import { EmptyState } from '../ui/EmptyState';
import { ErrorBanner } from '../ui/ErrorBanner';

export function AuditReportPanel() {
  const { showToast } = useToast();
  const today = getTodayISO();

  const [startDate, setStartDate] = useState(getMonthStartISO(today));
  const [endDate, setEndDate] = useState(today);
  const [data, setData] = useState<AuditReportPreview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [sending, setSending] = useState(false);

  const load = useCallback(async (start: string, end: string) => {
    if (!start || !end) {
      setData(null);
      setError('Select both From and To dates.');
      setLoading(false);
      return;
    }
    if (end < start) {
      setData(null);
      setError('End date cannot be before start date.');
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await auditReportApi.getPreview(start, end);
      setData(res);
    } catch (err) {
      setData(null);
      setError(err instanceof Error ? err.message : 'Unable to load GSTR-1 Audit Report.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(startDate, endDate);
  }, [startDate, endDate, load]);

  const applyPreset = (preset: 'today' | '30d' | 'month' | 'prev_month') => {
    if (preset === 'today') {
      setStartDate(today);
      setEndDate(today);
    } else if (preset === '30d') {
      setStartDate(addDaysISO(today, -29));
      setEndDate(today);
    } else if (preset === 'month') {
      setStartDate(getMonthStartISO(today));
      setEndDate(today);
    } else {
      const ms = getMonthStartISO(today);
      const prevEnd = addDaysISO(ms, -1);
      setStartDate(getMonthStartISO(prevEnd));
      setEndDate(prevEnd);
    }
  };

  const handleDownload = async () => {
    if (downloading || !data) return;
    setDownloading(true);
    try {
      await auditReportApi.downloadExcel(startDate, endDate);
      showToast('GSTR-1 Audit Report Excel downloaded (10 sheets).', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not download Excel.', 'error');
    } finally {
      setDownloading(false);
    }
  };

  const handleEmail = async () => {
    if (sending || !data) return;
    setSending(true);
    try {
      const res = await auditReportApi.sendEmail(startDate, endDate);
      showToast(res.message, 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Failed to send GSTR-1 email.', 'error');
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="space-y-4">
      <Card className="p-4 sm:p-5">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <div className="grid grid-cols-1 gap-3 sm:w-[340px] sm:grid-cols-2">
              <DateInput label="From Date" value={startDate} onChange={setStartDate} />
              <DateInput
                label="To Date"
                value={endDate}
                min={startDate || undefined}
                onChange={setEndDate}
              />
            </div>
            <div className="flex flex-wrap gap-2">
              <Button
                variant="secondary"
                isLoading={downloading}
                disabled={!data || loading || downloading}
                onClick={() => void handleDownload()}
              >
                <FileSpreadsheet className="h-4 w-4" />
                Download GSTR-1
              </Button>
              <Button
                isLoading={sending}
                disabled={!data || data.docs.totalNumber === 0 || loading || sending}
                onClick={() => void handleEmail()}
              >
                {!sending && <Mail className="h-4 w-4" />}
                {sending ? 'Sending...' : 'Send Email'}
              </Button>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-medium text-slate-500">Quick range:</span>
            {(
              [
                { key: 'today', label: 'Today' },
                { key: '30d', label: 'Last 30 days' },
                { key: 'month', label: 'This month' },
                { key: 'prev_month', label: 'Last month' },
              ] as const
            ).map((p) => (
              <button
                key={p.key}
                type="button"
                onClick={() => applyPreset(p.key)}
                className="min-h-8 cursor-pointer rounded-full bg-slate-100 px-3 text-xs font-semibold text-slate-700 hover:bg-slate-200"
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>
      </Card>

      {error && <ErrorBanner message={error} onRetry={() => void load(startDate, endDate)} />}

      {loading ? (
        <Card className="flex min-h-48 items-center justify-center p-8">
          <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
        </Card>
      ) : data ? (
        <>
          {/* Included 10 sheets indicator */}
          <Card className="flex flex-wrap items-center gap-2 p-3.5 text-xs">
            <span className="font-semibold text-slate-700">10 Sheets Included:</span>
            {data.sheets.map((s) => (
              <Badge key={s} tone="slate">
                {s}
              </Badge>
            ))}
            <span className="ml-auto text-[11px] text-slate-500">
              SAC 996311 · Billing stays only (Non-Bill excluded)
            </span>
          </Card>

          {/* Summary KPI cards */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            <Card className="p-3.5">
              <p className="text-[11px] font-semibold text-slate-500 uppercase">Invoices</p>
              <p className="mt-1 text-xl font-bold tabular-nums text-slate-900">
                {data.counts.invoices}
              </p>
              <p className="text-[11px] text-slate-500">
                B2B: {data.counts.b2b} · B2C: {data.counts.invoices - data.counts.b2b}
              </p>
            </Card>
            <Card className="p-3.5">
              <p className="text-[11px] font-semibold text-slate-500 uppercase">Invoice Value</p>
              <p className="mt-1 text-lg font-bold tabular-nums text-slate-900">
                {formatINR(Number(data.totals.invoiceValue), true)}
              </p>
            </Card>
            <Card className="p-3.5">
              <p className="text-[11px] font-semibold text-slate-500 uppercase">Taxable Value</p>
              <p className="mt-1 text-lg font-bold tabular-nums text-slate-900">
                {formatINR(Number(data.totals.taxableValue), true)}
              </p>
            </Card>
            <Card className="p-3.5">
              <p className="text-[11px] font-semibold text-slate-500 uppercase">CGST + SGST</p>
              <p className="mt-1 text-base font-bold tabular-nums text-teal-800">
                {formatINR(Number(data.totals.cgst) + Number(data.totals.sgst), true)}
              </p>
              <p className="text-[11px] text-slate-500">
                {formatINR(Number(data.totals.cgst))} each
              </p>
            </Card>
            <Card className="p-3.5">
              <p className="text-[11px] font-semibold text-slate-500 uppercase">IGST</p>
              <p className="mt-1 text-base font-bold tabular-nums text-blue-700">
                {formatINR(Number(data.totals.igst), true)}
              </p>
            </Card>
            <Card className="p-3.5">
              <p className="text-[11px] font-semibold text-slate-500 uppercase">Docs Serial</p>
              <p className="mt-1 truncate text-xs font-bold tabular-nums text-slate-900">
                {data.docs.srFrom || '—'}
              </p>
              <p className="truncate text-[11px] tabular-nums text-slate-500">
                to {data.docs.srTo || '—'} ({data.docs.cancelled} canc.)
              </p>
            </Card>
          </div>

          {/* GSTR-1 Sales preview table */}
          {data.salesRows.length === 0 ? (
            <Card className="p-6">
              <EmptyState
                icon={ClipboardList}
                title="No GST billing invoices in this range"
                description={`No billing invoices found between ${formatDateDDMMYYYY(startDate)} and ${formatDateDDMMYYYY(endDate)}.`}
              />
            </Card>
          ) : (
            <Card className="overflow-hidden">
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-slate-200 text-xs">
                  <thead className="bg-slate-50 text-left text-[11px] font-semibold text-slate-500 uppercase">
                    <tr>
                      <th className="px-3 py-2.5">GSTIN</th>
                      <th className="px-3 py-2.5">Customer</th>
                      <th className="px-3 py-2.5">POS</th>
                      <th className="px-3 py-2.5">Invoice No.</th>
                      <th className="px-3 py-2.5">Date</th>
                      <th className="px-3 py-2.5 text-right">Value</th>
                      <th className="px-2 py-2.5 text-right">Tax %</th>
                      <th className="px-3 py-2.5 text-right">Taxable</th>
                      <th className="px-2.5 py-2.5 text-right">CGST</th>
                      <th className="px-2.5 py-2.5 text-right">SGST</th>
                      <th className="px-2.5 py-2.5 text-right">IGST</th>
                      <th className="px-3 py-2.5 text-right">Total Tax</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {data.salesRows.map((row) => (
                      <tr key={row.invoiceNumber} className="hover:bg-slate-50/70">
                        <td className="px-3 py-2 font-mono text-[11px] text-slate-600">
                          {row.gstin || '—'}
                        </td>
                        <td className="px-3 py-2 font-medium text-slate-900">{row.customerName}</td>
                        <td className="px-3 py-2 text-slate-600">{row.posLabel}</td>
                        <td className="px-3 py-2 font-semibold tabular-nums text-teal-700">
                          {row.invoiceNumber}
                        </td>
                        <td className="px-3 py-2 tabular-nums text-slate-600">{row.invoiceDate}</td>
                        <td className="px-3 py-2 text-right font-semibold tabular-nums">
                          {formatINR(Number(row.invoiceValue), true)}
                        </td>
                        <td className="px-2 py-2 text-right tabular-nums">{row.taxRate}%</td>
                        <td className="px-3 py-2 text-right tabular-nums">
                          {formatINR(Number(row.taxableValue), true)}
                        </td>
                        <td className="px-2.5 py-2 text-right tabular-nums">
                          {formatINR(Number(row.cgst), true)}
                        </td>
                        <td className="px-2.5 py-2 text-right tabular-nums">
                          {formatINR(Number(row.sgst), true)}
                        </td>
                        <td className="px-2.5 py-2 text-right tabular-nums">
                          {formatINR(Number(row.igst), true)}
                        </td>
                        <td className="px-3 py-2 text-right font-semibold tabular-nums text-teal-800">
                          {formatINR(Number(row.totalTax), true)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot className="bg-slate-50 font-semibold text-slate-900">
                    <tr>
                      <td colSpan={5} className="px-3 py-2.5 uppercase">
                        Total ({data.counts.invoices} invoices)
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums">
                        {formatINR(Number(data.totals.invoiceValue), true)}
                      </td>
                      <td />
                      <td className="px-3 py-2.5 text-right tabular-nums">
                        {formatINR(Number(data.totals.taxableValue), true)}
                      </td>
                      <td className="px-2.5 py-2.5 text-right tabular-nums">
                        {formatINR(Number(data.totals.cgst), true)}
                      </td>
                      <td className="px-2.5 py-2.5 text-right tabular-nums">
                        {formatINR(Number(data.totals.sgst), true)}
                      </td>
                      <td className="px-2.5 py-2.5 text-right tabular-nums">
                        {formatINR(Number(data.totals.igst), true)}
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums text-teal-800">
                        {formatINR(Number(data.totals.totalTax), true)}
                      </td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            </Card>
          )}
        </>
      ) : null}
    </div>
  );
}
