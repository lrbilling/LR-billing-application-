import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  FileBarChart2,
  FileSpreadsheet,
  IndianRupee,
  Loader2,
  Mail,
  ReceiptText,
} from 'lucide-react';
import { api } from '../services/api';
import { billingTracksApi } from '../services/billingTracksApi';
import { env } from '../config/env';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import type { ReportResult } from '../types';
import { formatINR } from '../utils/currency';
import { addDaysISO, formatDateDDMMYYYY, getMonthStartISO, getTodayISO } from '../utils/dates';
import { exportReportToExcel } from '../utils/exportExcel';
import { Card } from '../components/ui/Card';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { DateInput } from '../components/ui/DateInput';
import { ErrorBanner } from '../components/ui/ErrorBanner';
import { EmptyState } from '../components/ui/EmptyState';
import { AuditReportPanel } from '../components/reports/AuditReportPanel';
import { DataRetentionPanel } from '../components/reports/DataRetentionPanel';
import { ReportsHistoryPanel } from '../components/reports/ReportsHistoryPanel';

type ReportsTabKey = 'admin_report' | 'audit_report' | 'history' | 'retention';

export function ReportsPage() {
  const { isAdmin } = useAuth();
  const { showToast } = useToast();
  const today = getTodayISO();
  const [activeTab, setActiveTab] = useState<ReportsTabKey>('admin_report');

  const [startDate, setStartDate] = useState(getMonthStartISO(today));
  const [endDate, setEndDate] = useState(addDaysISO(today, 7));
  const [report, setReport] = useState<ReportResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sendingEmail, setSendingEmail] = useState(false);

  const handleSendCombinedEmail = async () => {
    if (sendingEmail) return;
    if (!startDate || !endDate) {
      showToast('Select both a From date and a To date.', 'warning');
      return;
    }
    if (endDate < startDate) {
      showToast('End date cannot be before start date.', 'warning');
      return;
    }
    if (env.useMockApi) {
      showToast('Email sending requires the FastAPI backend.', 'warning');
      return;
    }
    setSendingEmail(true);
    try {
      const res = await billingTracksApi.sendCombinedEmail(startDate, endDate);
      showToast(res.note ? `${res.message} ${res.note}` : res.message, 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Failed to send report email.', 'error');
    } finally {
      setSendingEmail(false);
    }
  };

  const loadReport = useCallback(async (start: string, end: string) => {
    if (!start || !end) {
      setError('Select both a start date and an end date.');
      setReport(null);
      setLoading(false);
      return;
    }
    if (end < start) {
      setError('End date cannot be before start date.');
      setReport(null);
      setLoading(false);
      return;
    }

    setLoading(true);
    setError(null);
    try {
      const data = await api.getReport({ startDate: start, endDate: end });
      setReport(data);
    } catch (err) {
      setReport(null);
      setError(err instanceof Error ? err.message : 'Unable to generate report.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadReport(startDate, endDate);
  }, [startDate, endDate, loadReport]);

  const applyPreset = (preset: 'today' | '7d' | '30d' | 'month') => {
    if (preset === 'today') {
      setStartDate(today);
      setEndDate(today);
    } else if (preset === '7d') {
      setStartDate(addDaysISO(today, -6));
      setEndDate(today);
    } else if (preset === '30d') {
      setStartDate(addDaysISO(today, -29));
      setEndDate(today);
    } else {
      setStartDate(getMonthStartISO(today));
      setEndDate(addDaysISO(today, 7));
    }
  };

  const handleExport = () => {
    if (!report || report.bills.length === 0) return;
    try {
      exportReportToExcel(report);
      showToast('Excel report exported (.xlsx).', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not export Excel file.', 'error');
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Reports</h1>
          <p className="mt-1 text-sm text-slate-500">
            Filter bills by date range, review totals in INR, and export to Excel.
          </p>
        </div>

        {activeTab === 'admin_report' && (
          <Button
            onClick={handleExport}
            disabled={!report || report.bills.length === 0 || loading}
          >
            <FileSpreadsheet className="h-4 w-4" />
            Export to Excel
          </Button>
        )}
      </div>

      {/* Tabs (Admin-only simplified views + history + retention) */}
      {isAdmin && (
        <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
          {(
            [
              { key: 'admin_report', label: 'Admin Report' },
              { key: 'audit_report', label: 'Audit Report' },
              { key: 'history', label: 'History & Timeline' },
              { key: 'retention', label: 'Data Retention' },
            ] as const
          ).map((tab) => (
            <button
              key={tab.key}
              type="button"
              onClick={() => setActiveTab(tab.key)}
              className={`min-h-9 cursor-pointer rounded-lg px-3.5 text-sm font-medium transition ${
                activeTab === tab.key
                  ? 'bg-teal-700 text-white shadow-xs'
                  : 'bg-white text-slate-600 ring-1 ring-inset ring-slate-200 hover:bg-slate-50 hover:text-slate-900'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      )}

      {isAdmin && activeTab === 'audit_report' ? (
        <AuditReportPanel />
      ) : isAdmin && activeTab === 'history' ? (
        <ReportsHistoryPanel />
      ) : isAdmin && activeTab === 'retention' ? (
        <DataRetentionPanel />
      ) : (
        <>
      {/* Date Range Filter + Send Email beside From/To */}
      <Card className="p-4 sm:p-5">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 sm:w-[360px]">
              <DateInput
                label="From Date"
                value={startDate}
                onChange={setStartDate}
              />
              <DateInput
                label="To Date"
                value={endDate}
                min={startDate || undefined}
                onChange={setEndDate}
              />
            </div>
            <Button
              size="md"
              disabled={sendingEmail || !startDate || !endDate || endDate < startDate}
              isLoading={sendingEmail}
              onClick={() => void handleSendCombinedEmail()}
              className="min-h-10 shrink-0"
            >
              {!sendingEmail && <Mail className="h-4 w-4" />}
              {sendingEmail ? 'Sending...' : 'Send Email'}
            </Button>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-medium text-slate-500">Quick range:</span>
            {(
              [
                { key: 'today', label: 'Today' },
                { key: '7d', label: 'Last 7 days' },
                { key: '30d', label: 'Last 30 days' },
                { key: 'month', label: 'This month' },
              ] as const
            ).map((preset) => (
              <button
                key={preset.key}
                type="button"
                onClick={() => applyPreset(preset.key)}
                className="min-h-8 cursor-pointer rounded-full bg-slate-100 px-3 text-xs font-semibold text-slate-700 transition hover:bg-slate-200"
              >
                {preset.label}
              </button>
            ))}
          </div>
        </div>
      </Card>

      {error && (
        <ErrorBanner message={error} onRetry={() => void loadReport(startDate, endDate)} />
      )}

      {loading ? (
        <Card className="flex min-h-60 items-center justify-center p-10">
          <div className="flex items-center gap-2.5 text-sm font-medium text-slate-600">
            <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
            Generating report...
          </div>
        </Card>
      ) : report ? (
        <>
          {/* Summary KPI cards */}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Card className="p-5">
              <p className="text-xs font-semibold tracking-wide text-slate-500 uppercase">
                Grand Total ({report.totalBills} {report.totalBills === 1 ? 'bill' : 'bills'})
              </p>
              <p className="mt-2 text-2xl font-bold tabular-nums text-slate-900">
                {formatINR(report.grandTotal, true)}
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Incl. {formatINR(report.totalTax, true)} GST
              </p>
            </Card>

            <Card className="p-5">
              <p className="text-xs font-semibold tracking-wide text-emerald-700 uppercase">
                Collected (Paid)
              </p>
              <p className="mt-2 text-2xl font-bold tabular-nums text-emerald-700">
                {formatINR(report.paidTotal, true)}
              </p>
              <p className="mt-1 text-xs text-slate-500">Settled invoices</p>
            </Card>

            <Card className="p-5">
              <p className="text-xs font-semibold tracking-wide text-amber-700 uppercase">
                Pending (Unpaid)
              </p>
              <p className="mt-2 text-2xl font-bold tabular-nums text-amber-700">
                {formatINR(report.unpaidTotal, true)}
              </p>
              <p className="mt-1 text-xs text-slate-500">Outstanding balance</p>
            </Card>

            <Card className="p-5">
              <p className="text-xs font-semibold tracking-wide text-slate-500 uppercase">
                Revenue Breakdown
              </p>
              <dl className="mt-2 space-y-1 text-xs">
                <div className="flex justify-between">
                  <dt className="text-slate-500">Rooms</dt>
                  <dd className="font-semibold tabular-nums text-slate-900">
                    {formatINR(report.totalRoomRevenue)}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-500">Extras</dt>
                  <dd className="font-semibold tabular-nums text-slate-900">
                    {formatINR(report.totalExtraCharges)}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-500">Discounts</dt>
                  <dd className="font-semibold tabular-nums text-emerald-700">
                    − {formatINR(report.totalDiscounts)}
                  </dd>
                </div>
              </dl>
            </Card>
          </div>

          {/* Bills Table */}
          {report.bills.length === 0 ? (
            <Card className="p-6">
              <EmptyState
                icon={FileBarChart2}
                title="No bills in this date range"
                description={`No active stays overlap ${formatDateDDMMYYYY(report.startDate)} – ${formatDateDDMMYYYY(report.endDate)}. Try expanding the dates.`}
                action={
                  <Button variant="secondary" onClick={() => applyPreset('30d')}>
                    Show Last 30 Days
                  </Button>
                }
              />
            </Card>
          ) : (
            <>
              {/* Desktop Table */}
              <Card className="hidden overflow-hidden lg:block">
                <div className="overflow-x-auto">
                  <table className="min-w-full divide-y divide-slate-200 text-sm">
                    <thead className="bg-slate-50 text-left text-xs font-semibold tracking-wide text-slate-500 uppercase">
                      <tr>
                        <th className="px-4 py-3.5">Invoice</th>
                        <th className="px-4 py-3.5">Guest &amp; Room</th>
                        <th className="px-4 py-3.5">Stay Dates</th>
                        <th className="px-3 py-3.5 text-right">Room</th>
                        <th className="px-3 py-3.5 text-right">Extras</th>
                        <th className="px-3 py-3.5 text-right">GST %</th>
                        <th className="px-3 py-3.5 text-right">Incl. GST Amt</th>
                        <th className="px-4 py-3.5 text-right">Total</th>
                        <th className="px-4 py-3.5">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 bg-white">
                      {report.bills.map((bill) => (
                        <tr key={bill.id} className="transition hover:bg-slate-50/70">
                          <td className="px-4 py-3.5">
                            <Link
                              to={`/bookings/${bill.bookingId}/bill`}
                              className="inline-flex items-center gap-1 font-semibold tabular-nums text-teal-700 hover:underline"
                            >
                              <ReceiptText className="h-3.5 w-3.5" />
                              {bill.invoiceNumber}
                            </Link>
                          </td>
                          <td className="px-4 py-3.5">
                            <div className="font-medium text-slate-900">{bill.guestName}</div>
                            <div className="text-xs text-slate-500">
                              Room {bill.roomNumber} · {bill.numPersons || 1}p ·{' '}
                              {bill.bookedThrough === 'Other' && bill.bookedThroughOther
                                ? bill.bookedThroughOther
                                : bill.bookedThrough || 'Walk-in'}
                            </div>
                          </td>
                          <td className="px-4 py-3.5 text-xs tabular-nums text-slate-600">
                            <div>
                              {formatDateDDMMYYYY(bill.checkInDate)} {bill.checkInTime || '12:00'} →{' '}
                              {formatDateDDMMYYYY(bill.checkOutDate)} {bill.checkOutTime || '11:00'}
                            </div>
                            <div className="text-slate-400">
                              {bill.nights} {bill.nights === 1 ? 'day' : 'days'}
                            </div>
                          </td>
                          <td className="px-3 py-3.5 text-right tabular-nums text-slate-700">
                            {formatINR(bill.roomSubtotal)}
                          </td>
                          <td className="px-3 py-3.5 text-right tabular-nums text-slate-700">
                            {formatINR(bill.extraChargesTotal)}
                          </td>
                          <td className="px-3 py-3.5 text-right tabular-nums text-slate-700">
                            {bill.taxRate}%
                          </td>
                          <td className="px-3 py-3.5 text-right tabular-nums text-slate-700">
                            {formatINR(bill.taxAmount)}
                          </td>
                          <td className="px-4 py-3.5 text-right font-semibold tabular-nums text-slate-900">
                            {formatINR(bill.totalAmount, true)}
                          </td>
                          <td className="px-4 py-3.5">
                            <Badge tone={bill.paymentStatus === 'paid' ? 'green' : 'amber'}>
                              {bill.paymentStatus === 'paid' ? 'Paid' : 'Unpaid'}
                            </Badge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                    <tfoot className="bg-slate-50 font-semibold text-slate-900">
                      <tr>
                        <td colSpan={3} className="px-4 py-3.5 text-xs uppercase tracking-wide text-slate-600">
                          Totals ({report.totalBills} bills)
                        </td>
                        <td className="px-3 py-3.5 text-right tabular-nums">
                          {formatINR(report.totalRoomRevenue)}
                        </td>
                        <td className="px-3 py-3.5 text-right tabular-nums">
                          {formatINR(report.totalExtraCharges)}
                        </td>
                        <td className="px-3 py-3.5 text-right tabular-nums text-slate-400">—</td>
                        <td className="px-3 py-3.5 text-right tabular-nums">
                          {formatINR(report.totalTax)}
                        </td>
                        <td className="px-4 py-3.5 text-right tabular-nums text-teal-800">
                          {formatINR(report.grandTotal, true)}
                        </td>
                        <td className="px-4 py-3.5" />
                      </tr>
                    </tfoot>
                  </table>
                </div>
              </Card>

              {/* Tablet / Mobile Cards */}
              <div className="space-y-3 lg:hidden">
                {report.bills.map((bill) => (
                  <Card key={bill.id} className="space-y-2.5 p-4">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <Link
                          to={`/bookings/${bill.bookingId}/bill`}
                          className="font-semibold tabular-nums text-teal-700 hover:underline"
                        >
                          {bill.invoiceNumber}
                        </Link>
                        <p className="text-sm font-medium text-slate-900">{bill.guestName}</p>
                        <p className="text-xs text-slate-500 tabular-nums">
                          Room {bill.roomNumber} · {formatDateDDMMYYYY(bill.checkInDate)} →{' '}
                          {formatDateDDMMYYYY(bill.checkOutDate)}
                        </p>
                      </div>
                      <div className="text-right">
                        <p className="inline-flex items-center font-bold tabular-nums text-slate-900">
                          <IndianRupee className="h-3.5 w-3.5" />
                          {bill.totalAmount.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                        </p>
                        <div className="mt-1">
                          <Badge tone={bill.paymentStatus === 'paid' ? 'green' : 'amber'}>
                            {bill.paymentStatus === 'paid' ? 'Paid' : 'Unpaid'}
                          </Badge>
                        </div>
                      </div>
                    </div>
                  </Card>
                ))}
              </div>
            </>
          )}
        </>
      ) : null}
        </>
      )}
    </div>
  );
}
