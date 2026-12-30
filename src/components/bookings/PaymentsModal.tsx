import { useState, type FormEvent } from 'react';
import { api } from '../../services/api';
import { useToast } from '../../context/ToastContext';
import {
  PAYMENT_MODE_LABELS,
  type Booking,
  type PaymentEntryType,
  type PaymentMode,
} from '../../types';
import { formatINR } from '../../utils/currency';
import { formatDateDDMMYYYY, getTodayISO } from '../../utils/dates';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { DateInput } from '../ui/DateInput';
import { ErrorBanner } from '../ui/ErrorBanner';
import { Input } from '../ui/Input';
import { Modal } from '../ui/Modal';

const MODES: PaymentMode[] = ['cash', 'upi', 'card', 'bank_transfer', 'other'];

interface PaymentsModalProps {
  booking: Booking | null;
  onClose: () => void;
  onUpdated: () => void;
}

export function PaymentsModal({ booking, onClose, onUpdated }: PaymentsModalProps) {
  const { showToast } = useToast();
  const [entryType, setEntryType] = useState<PaymentEntryType>('advance');
  const [amount, setAmount] = useState('');
  const [paymentDate, setPaymentDate] = useState(getTodayISO());
  const [paymentMode, setPaymentMode] = useState<PaymentMode>('cash');
  const [notes, setNotes] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!booking) return null;

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    const num = Number(amount);
    if (!Number.isFinite(num) || num <= 0) {
      setError('Enter an amount greater than ₹0.');
      return;
    }

    setSaving(true);
    try {
      await api.recordBookingPayment(booking.id, {
        entryType,
        amount: num,
        paymentDate,
        paymentMode,
        notes: notes.trim() || undefined,
      });
      showToast(
        `${entryType === 'refund' ? 'Refund' : 'Advance'} of ${formatINR(num)} recorded.`,
        'success',
      );
      setAmount('');
      setNotes('');
      onUpdated();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to record payment.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={Boolean(booking)}
      onClose={() => !saving && onClose()}
      title={`Advances & Refunds — ${booking.bookingCode}`}
      description={`${booking.guestName} · Agreed Total: ${booking.agreedTotal != null ? formatINR(booking.agreedTotal) : '—'}`}
      maxWidthClass="max-w-lg"
    >
      <div className="space-y-4">
        <div className="grid grid-cols-3 gap-2 rounded-xl bg-slate-50 p-3 text-center text-xs ring-1 ring-slate-200/80">
          <div>
            <p className="text-slate-500">Total Advance</p>
            <p className="mt-0.5 text-sm font-bold tabular-nums text-emerald-700">
              {formatINR(booking.advanceTotal)}
            </p>
          </div>
          <div>
            <p className="text-slate-500">Refunded</p>
            <p className="mt-0.5 text-sm font-bold tabular-nums text-rose-700">
              {formatINR(booking.refundTotal)}
            </p>
          </div>
          <div>
            <p className="text-slate-500">Net Held</p>
            <p className="mt-0.5 text-sm font-bold tabular-nums text-slate-900">
              {formatINR(booking.netAdvance)}
            </p>
          </div>
        </div>

        {booking.payments.length > 0 && (
          <div className="max-h-40 overflow-y-auto rounded-lg border border-slate-200">
            <table className="min-w-full divide-y divide-slate-100 text-xs">
              <thead className="bg-slate-50 text-left font-semibold text-slate-500">
                <tr>
                  <th className="px-3 py-2">Date</th>
                  <th className="px-3 py-2">Type</th>
                  <th className="px-3 py-2">Mode</th>
                  <th className="px-3 py-2 text-right">Amount</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {booking.payments.map((p) => (
                  <tr key={p.id}>
                    <td className="px-3 py-2 tabular-nums text-slate-600">
                      {formatDateDDMMYYYY(p.paymentDate)}
                    </td>
                    <td className="px-3 py-2">
                      <Badge tone={p.entryType === 'refund' ? 'rose' : 'green'}>
                        {p.entryType === 'refund' ? 'Refund' : 'Advance'}
                      </Badge>
                    </td>
                    <td className="px-3 py-2 text-slate-600">
                      {PAYMENT_MODE_LABELS[p.paymentMode] || p.paymentMode}
                    </td>
                    <td className="px-3 py-2 text-right font-semibold tabular-nums">
                      {p.entryType === 'refund' ? '− ' : ''}
                      {formatINR(p.amount)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-3 border-t border-slate-200 pt-4">
          {error && <ErrorBanner message={error} />}

          <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5">
            <button
              type="button"
              onClick={() => setEntryType('advance')}
              className={`min-h-8 cursor-pointer rounded-md px-3.5 text-xs font-semibold ${
                entryType === 'advance' ? 'bg-teal-700 text-white' : 'text-slate-600'
              }`}
            >
              Record Advance
            </button>
            <button
              type="button"
              onClick={() => setEntryType('refund')}
              disabled={booking.netAdvance <= 0}
              className={`min-h-8 cursor-pointer rounded-md px-3.5 text-xs font-semibold disabled:cursor-not-allowed disabled:opacity-40 ${
                entryType === 'refund' ? 'bg-rose-600 text-white' : 'text-slate-600'
              }`}
            >
              Record Refund
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <Input
              label="Amount (₹)"
              type="number"
              min="1"
              step="1"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              className="tabular-nums"
              required
            />
            <DateInput label="Date" value={paymentDate} onChange={setPaymentDate} />
            <div className="space-y-1.5">
              <label htmlFor="pay-mode" className="block text-sm font-medium text-slate-700">
                Mode
              </label>
              <select
                id="pay-mode"
                value={paymentMode}
                onChange={(e) => setPaymentMode(e.target.value as PaymentMode)}
                className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-2.5 text-sm focus:border-teal-600 focus:outline-none"
              >
                {MODES.map((m) => (
                  <option key={m} value={m}>
                    {PAYMENT_MODE_LABELS[m]}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <Input
            label="Notes (optional)"
            placeholder="UPI ref, reason for refund..."
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="secondary" onClick={onClose} disabled={saving}>
              Close
            </Button>
            <Button type="submit" variant={entryType === 'refund' ? 'danger' : 'primary'} isLoading={saving}>
              Save {entryType === 'refund' ? 'Refund' : 'Advance'}
            </Button>
          </div>
        </form>
      </div>
    </Modal>
  );
}
