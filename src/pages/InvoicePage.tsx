import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, Eye, EyeOff, Loader2, Printer, ReceiptText } from 'lucide-react';
import { api } from '../services/api';
import type { AppSettings, Bill } from '../types';
import { TaxInvoice } from '../components/invoice/TaxInvoice';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { ErrorBanner } from '../components/ui/ErrorBanner';

export function InvoicePage() {
  const { bookingId = '' } = useParams();

  const [bill, setBill] = useState<Bill | null>(null);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [previewMode, setPreviewMode] = useState(false);

  const loadInvoice = useCallback(async () => {
    if (!bookingId) {
      setError('Missing booking ID.');
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [billData, settingsData] = await Promise.all([
        api.getBillByBookingId(bookingId),
        api.getSettings(),
      ]);
      setBill(billData);
      setSettings(settingsData);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load invoice.');
    } finally {
      setLoading(false);
    }
  }, [bookingId]);

  useEffect(() => {
    void loadInvoice();
  }, [loadInvoice]);

  const handlePrint = () => {
    window.print();
  };

  if (loading) {
    return (
      <Card className="flex min-h-60 items-center justify-center p-10">
        <div className="flex items-center gap-2.5 text-sm font-medium text-slate-600">
          <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
          Preparing tax invoice...
        </div>
      </Card>
    );
  }

  if (error || !bill || !settings) {
    return (
      <div className="space-y-4">
        <Link
          to="/bookings"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to Bookings
        </Link>
        <ErrorBanner message={error ?? 'Invoice not found.'} onRetry={() => void loadInvoice()} />
      </div>
    );
  }

  return (
    <div
      className={
        previewMode
          ? 'fixed inset-0 z-50 overflow-y-auto bg-slate-800/95 p-4 print:static print:bg-white print:p-0 sm:p-8'
          : 'print-page-wrapper space-y-5'
      }
    >
      {/* Toolbar (hidden when printing) */}
      <div
        className={`no-print flex flex-wrap items-center justify-between gap-3 ${
          previewMode
            ? 'mx-auto mb-5 max-w-[210mm] rounded-xl bg-slate-900/90 px-4 py-3 text-white shadow-lg ring-1 ring-white/10'
            : ''
        }`}
      >
        <div className="flex flex-wrap items-center gap-3">
          {!previewMode && (
            <Link
              to={`/bookings/${bill.bookingId}/bill`}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Back to Bill
            </Link>
          )}
          <div>
            <h1 className={`text-lg font-bold ${previewMode ? 'text-white' : 'text-slate-900'}`}>
              Tax Invoice {bill.invoiceNumber}
            </h1>
            <p className={`text-xs ${previewMode ? 'text-slate-300' : 'text-slate-500'}`}>
              {bill.guestName} · Room {bill.roomNumber} · A4 Single-Page Layout
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {!previewMode && (
            <Link
              to={`/bookings/${bill.bookingId}/bill`}
              className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
            >
              <ReceiptText className="h-3.5 w-3.5" />
              Edit Charges / Tax
            </Link>
          )}

          <Button
            variant={previewMode ? 'secondary' : 'secondary'}
            size="sm"
            onClick={() => setPreviewMode((v) => !v)}
          >
            {previewMode ? (
              <>
                <EyeOff className="h-4 w-4" />
                Exit Preview
              </>
            ) : (
              <>
                <Eye className="h-4 w-4" />
                Preview
              </>
            )}
          </Button>

          <Button size="sm" onClick={handlePrint}>
            <Printer className="h-4 w-4" />
            Print / Save as PDF
          </Button>
        </div>
      </div>

      {/* Scrollable A4 container for tablet screens */}
      <div className="overflow-x-auto pb-6 print:overflow-visible print:pb-0">
        <TaxInvoice bill={bill} settings={settings} />
      </div>
    </div>
  );
}
