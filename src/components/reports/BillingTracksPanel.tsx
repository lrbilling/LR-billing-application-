import { useCallback, useEffect, useState } from 'react';
import { FileSpreadsheet, Loader2, Mail, ShieldCheck } from 'lucide-react';
import { env } from '../../config/env';
import { useToast } from '../../context/ToastContext';
import {
  billingTracksApi,
  type BillingTrackResponse,
  type TrackKind,
} from '../../services/billingTracksApi';
import { formatDateDDMMYYYY, getMonthStartISO, getTodayIST } from '../../utils/dates';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { Card } from '../ui/Card';
import { DateInput } from '../ui/DateInput';
import { EmptyState } from '../ui/EmptyState';
import { ErrorBanner } from '../ui/ErrorBanner';

export function BillingTracksPanel({ track }: { track: TrackKind }) {
  const { showToast } = useToast();
  const today = getTodayIST();
  const isNonBill = track === 'non_bill';

  const [startDate, setStartDate] = useState(getMonthStartISO(today));
  const [endDate, setEndDate] = useState(today);
  const [data, setData] = useState<BillingTrackResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [feedback, setFeedback] = useState<{ tone: 'ok' | 'err'; text: string } | null>(null);

  const load = useCallback(async () => {
    if (env.useMockApi) {
      setLoading(false);
      return;
    }
    if (startDate && endDate && endDate < startDate) {
      setError('End date cannot be before start date.');
      setData(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await billingTracksApi.getRecords(track, startDate, endDate);
      setData(res);
    } catch (err) {
      setData(null);
      setError(err instanceof Error ? err.message : 'Unable to load records.');
    } finally {
      setLoading(false);
    }
  }, [track, startDate, endDate]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleDownload = async () => {
    setDownloading(true);
    setFeedback(null);
    try {
      const blob = await billingTracksApi.downloadExcel(track, startDate, endDate);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${isNonBill ? 'kvb' : 'billing'}-${startDate}_to_${endDate}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
      showToast(
        `Downloaded ${isNonBill ? 'KVB (GST 0%)' : 'Billing'} Excel.`,
        'success',
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Download failed.';
      setFeedback({ tone: 'err', text: msg });
      showToast(msg, 'error');
    } finally {
      setDownloading(false);
    }
  };

  const handleSendEmail = async () => {
    if (sending) return;
    if (!startDate || !endDate) {
      showToast('Select both a From date and a To date.', 'warning');
      return;
    }
    if (endDate < startDate) {
      showToast('End date cannot be before start date.', 'warning');
      return;
    }
    if (!data || data.count === 0) {
      showToast(
        `No ${isNonBill ? 'Non-Billing' : 'Billing'} records found for this date range.`,
        'warning',
      );
      return;
    }
    setSending(true);
    setFeedback(null);
    try {
      const res = await billingTracksApi.sendEmail(track, startDate, endDate);
      const msg = `Sent ${res.count} ${isNonBill ? 'Non-Billing' : 'Billing'} record(s) to ${res.recipient}.`;
      setFeedback({ tone: 'ok', text: msg });
      showToast(msg, 'success');
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to send email.';
      setFeedback({ tone: 'err', text: msg });
      showToast(msg, 'error');
    } finally {
      setSending(false);
    }
  };

  if (env.useMockApi) {
    return (
      <Card className="p-6 text-sm text-slate-600">
        Separate Billing and Non-Bill storage runs on the local FastAPI backend. Start with{' '}
        <code className="rounded bg-slate-100 px-1.5 py-0.5">VITE_USE_MOCK_API=false</code>.
      </Card>
    );
  }

  return (
    <div className="space-y-4">
      <Card className="space-y-4 p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <ShieldCheck className={`h-4 w-4 ${isNonBill ? 'text-amber-700' : 'text-teal-700'}`} />
              <h2 className="text-base font-bold text-slate-900">
                {isNonBill ? 'KVB Records (GST 0%)' : 'Billing Records (With GST)'}
              </h2>
              <Badge tone={isNonBill ? 'amber' : 'teal'}>Admin Only</Badge>
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              {isNonBill
                ? 'Stored separately in non_billing_records. Same room charges, extras, discounts & payments — GST is always ₹0.00.'
                : 'Stored separately in billing_records. Standard GST-inclusive stays.'}
            </p>
          </div>
          <div className="flex flex-wrap items-end gap-2.5">
            <div className="w-36">
              <DateInput label="From Date" value={startDate} onChange={setStartDate} />
            </div>
            <div className="w-36">
              <DateInput label="To Date" value={endDate} min={startDate} onChange={setEndDate} />
            </div>
            <Button
              size="sm"
              variant="secondary"
              disabled={downloading || !data || data.count === 0}
              isLoading={downloading}
              onClick={() => void handleDownload()}
              className="min-h-10"
            >
              <FileSpreadsheet className="h-3.5 w-3.5" />
              Excel
            </Button>
            {!isNonBill && (
              <Button
                size="sm"
                disabled={sending || !startDate || !endDate || endDate < startDate || !data || data.count === 0}
                isLoading={sending}
                onClick={() => void handleSendEmail()}
                className="min-h-10"
              >
                {!sending && <Mail className="h-3.5 w-3.5" />}
                {sending ? 'Sending...' : 'Send Email'}
              </Button>
            )}
          </div>
        </div>

        {feedback && (
          <div
            className={`rounded-lg border px-3 py-2 text-xs font-medium ${
              feedback.tone === 'ok'
                ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                : 'border-rose-200 bg-rose-50 text-rose-900'
            }`}
          >
            {feedback.text}
          </div>
        )}
      </Card>

      {error && <ErrorBanner message={error} onRetry={() => void load()} />}

      {loading ? (
        <Card className="flex min-h-40 items-center justify-center p-8">
          <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
        </Card>
      ) : !data || data.records.length === 0 ? (
        <Card className="p-8">
          <EmptyState
            icon={ShieldCheck}
            title={`No ${isNonBill ? 'KVB' : 'Billing'} records in this date range`}
            description="Try expanding the date range or create a booking in this category."
          />
        </Card>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Card className="p-4">
              <p className="text-xs font-semibold text-slate-500 uppercase">Records</p>
              <p className="mt-1 text-2xl font-bold tabular-nums text-slate-900">{data.count}</p>
            </Card>
            <Card className="p-4">
              <p className="text-xs font-semibold text-slate-500 uppercase">Total Amount</p>
              <p className="mt-1 text-2xl font-bold tabular-nums text-slate-900">₹{data.totals.totalAmount}</p>
            </Card>
            <Card className="p-4">
              <p className={`text-xs font-semibold uppercase ${isNonBill ? 'text-amber-700' : 'text-teal-700'}`}>
                GST Included
              </p>
              <p className={`mt-1 text-2xl font-bold tabular-nums ${isNonBill ? 'text-amber-800' : 'text-teal-800'}`}>
                ₹{data.totals.taxAmount}
              </p>
            </Card>
            <Card className="p-4">
              <p className="text-xs font-semibold text-slate-500 uppercase">Received / Balance</p>
              <p className="mt-1 text-sm font-bold tabular-nums text-emerald-700">₹{data.totals.amountReceived}</p>
              <p className="text-xs tabular-nums text-amber-800">Bal: ₹{data.totals.balance}</p>
            </Card>
          </div>

          <Card className="overflow-hidden">
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-xs">
                <thead className="bg-slate-50 text-left font-semibold tracking-wide text-slate-500 uppercase">
                  <tr>
                    <th className="px-3.5 py-3">Invoice / Code</th>
                    <th className="px-3.5 py-3">Guest &amp; Room</th>
                    <th className="px-3.5 py-3">Dates</th>
                    <th className="px-3 py-3 text-right">Taxable</th>
                    <th className="px-3 py-3 text-right">GST</th>
                    <th className="px-3 py-3 text-right">Total</th>
                    <th className="px-3 py-3 text-right">Balance</th>
                    <th className="px-3.5 py-3">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {data.records.map((rec) => (
                    <tr key={rec.id} className="hover:bg-slate-50/70">
                      <td className="px-3.5 py-3 tabular-nums">
                        <div className="font-semibold text-slate-900">{rec.invoiceNumber || '—'}</div>
                        <div className="text-[11px] text-slate-500">{rec.bookingCode}</div>
                      </td>
                      <td className="px-3.5 py-3">
                        <div className="font-medium text-slate-900">{rec.guestName}</div>
                        <div className="text-[11px] text-slate-500">
                          Room {rec.roomNumber} · {rec.bookedThrough}
                        </div>
                        {isNonBill && rec.reason && (
                          <div className="text-[11px] text-amber-800">Note: {rec.reason}</div>
                        )}
                      </td>
                      <td className="px-3.5 py-3 whitespace-nowrap tabular-nums text-slate-600">
                        {formatDateDDMMYYYY(rec.checkInDate)} → {formatDateDDMMYYYY(rec.checkOutDate)}
                        <div className="text-[11px] text-slate-400">{rec.nights}d</div>
                      </td>
                      <td className="px-3 py-3 text-right tabular-nums text-slate-700">₹{rec.taxableAmount}</td>
                      <td className={`px-3 py-3 text-right font-semibold tabular-nums ${isNonBill ? 'text-amber-700' : 'text-slate-700'}`}>
                        ₹{rec.taxAmount} ({rec.taxRate}%)
                      </td>
                      <td className="px-3 py-3 text-right font-semibold tabular-nums text-slate-900">₹{rec.totalAmount}</td>
                      <td className="px-3 py-3 text-right tabular-nums text-amber-800">₹{rec.balance}</td>
                      <td className="px-3.5 py-3">
                        <Badge tone={rec.paymentStatus === 'paid' ? 'green' : 'amber'}>
                          {rec.paymentStatus === 'paid' ? 'Paid' : 'Unpaid'}
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
