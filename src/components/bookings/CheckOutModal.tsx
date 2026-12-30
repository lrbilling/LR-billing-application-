import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { Clock, Loader2, ReceiptText } from 'lucide-react';
import { api } from '../../services/api';
import { useToast } from '../../context/ToastContext';
import type { Bill, Booking, ExtraCharge } from '../../types';
import { computeBillAmounts } from '../../utils/billing';
import { formatINR, roundMoney } from '../../utils/currency';
import {
  formatDateDDMMYYYY,
  formatExtraMinutes,
  getDateTimeDiffMinutes,
  getNowTimeIST,
  getTodayIST,
} from '../../utils/dates';
import { isValidHHMM } from '../../utils/validation';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { DateInput } from '../ui/DateInput';
import { ErrorBanner } from '../ui/ErrorBanner';
import { Input } from '../ui/Input';
import { Modal } from '../ui/Modal';

interface CheckOutModalProps {
  booking: Booking | null;
  onClose: () => void;
  onCheckedOut: () => void;
}

export function CheckOutModal({ booking, onClose, onCheckedOut }: CheckOutModalProps) {
  const navigate = useNavigate();
  const { showToast } = useToast();
  const [actualDate, setActualDate] = useState(getTodayIST());
  const [actualTime, setActualTime] = useState(getNowTimeIST());
  const [extraAmount, setExtraAmount] = useState('0');
  const [bill, setBill] = useState<Bill | null>(null);
  const [loadingBill, setLoadingBill] = useState(false);
  const [billLoadError, setBillLoadError] = useState<string | null>(null);
  const [discountInput, setDiscountInput] = useState('0');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!booking) return;
    let active = true;
    setActualDate(getTodayIST());
    setActualTime(getNowTimeIST());
    setExtraAmount('0');
    setBill(null);
    setBillLoadError(null);
    setDiscountInput('0');
    setError(null);
    setLoadingBill(true);

    api
      .getBillByBookingId(booking.id)
      .then((data) => {
        if (!active) return;
        setBill(data);
        setDiscountInput(String(data.discount ?? 0));
      })
      .catch((err) => {
        if (!active) return;
        setBillLoadError(err instanceof Error ? err.message : 'Unable to load bill preview.');
      })
      .finally(() => {
        if (active) setLoadingBill(false);
      });

    return () => {
      active = false;
    };
  }, [booking]);

  const extraMinutes = booking
    ? getDateTimeDiffMinutes(
        booking.checkOutDate,
        booking.checkOutTime || '11:00',
        actualDate,
        actualTime,
      )
    : 0;
  const isLate = extraMinutes > 0;
  const parsedExtra = isLate ? Math.max(0, Number(extraAmount === '' ? '0' : extraAmount) || 0) : 0;
  const parsedDiscount = Math.max(0, Number(discountInput === '' ? '0' : discountInput) || 0);
  const isNonBill =
    booking?.bookingType === 'non_bill' ||
    booking?.bookingType === 'non_chargeable' ||
    bill?.bookingType === 'non_bill' ||
    bill?.bookingType === 'non_chargeable';

  const liveBill = useMemo(() => {
    if (!bill) return null;
    const previewExtras: ExtraCharge[] =
      isLate && parsedExtra > 0
        ? [
            ...bill.extraCharges,
            {
              id: 'preview-late-checkout',
              description: 'Late check-out charge',
              amount: roundMoney(parsedExtra),
              sac: '996311',
            },
          ]
        : bill.extraCharges;
    return computeBillAmounts({
      nights: bill.nights,
      roomPricePerNight: bill.roomPricePerNight,
      extraCharges: previewExtras,
      discount: parsedDiscount,
      taxRate: isNonBill ? 0 : bill.taxRate,
    });
  }, [bill, isLate, parsedExtra, parsedDiscount, isNonBill]);

  const advanceAlreadyPaid = Math.max(booking?.netAdvance ?? 0, bill?.amountReceived ?? 0);
  const payableNow = liveBill
    ? roundMoney(Math.max(0, liveBill.totalAmount - advanceAlreadyPaid))
    : 0;

  if (!booking) return null;

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);

    if (!actualDate) {
      setError('Actual check-out date is required.');
      return;
    }
    if (!isValidHHMM(actualTime)) {
      setError('Enter a valid check-out time (HH:MM).');
      return;
    }

    const rawExtra = isLate ? Number(extraAmount === '' ? '0' : extraAmount) : 0;
    if (!Number.isFinite(rawExtra) || rawExtra < 0) {
      setError('Extra amount cannot be negative.');
      return;
    }

    const rawDiscount = Number(discountInput === '' ? '0' : discountInput);
    if (!Number.isFinite(rawDiscount) || rawDiscount < 0) {
      setError('Discount cannot be negative.');
      return;
    }

    setSaving(true);
    try {
      await api.checkOutBooking(booking.id, {
        actualCheckOutDate: actualDate,
        actualCheckOutTime: actualTime,
        extraAmount: isLate ? rawExtra : 0,
      });

      try {
        const freshBill = await api.getBillByBookingId(booking.id);
        const targetDiscount = roundMoney(rawDiscount);
        const gross = roundMoney(freshBill.roomSubtotal + freshBill.extraChargesTotal);
        const clampedDiscount = Math.min(targetDiscount, gross);
        const targetTotal = roundMoney(Math.max(0, gross - clampedDiscount));
        const effectiveTaxRate = isNonBill ? 0 : freshBill.taxRate;

        const discountChanged = Math.abs(clampedDiscount - freshBill.discount) > 0.001;
        const needsFullPaymentSync =
          freshBill.paymentStatus !== 'paid' ||
          Math.abs(freshBill.amountReceived - targetTotal) > 0.001;

        if (discountChanged || needsFullPaymentSync) {
          await api.updateBill(booking.id, {
            extraCharges: freshBill.extraCharges,
            discount: clampedDiscount,
            taxRate: effectiveTaxRate,
            paymentStatus: 'paid',
            amountReceived: targetTotal,
            placeOfSupply: freshBill.placeOfSupply,
          });
        }
      } catch (billErr) {
        showToast(
          billErr instanceof Error
            ? `Checked out, please verify bill total: ${billErr.message}`
            : 'Checked out. Please verify the bill details.',
          'info',
        );
      }

      showToast(
        isLate && rawExtra > 0
          ? `Checked out ${booking.guestName} (paid in full with Late check-out charge).`
          : `Checked out ${booking.guestName} (paid in full).`,
        'success',
      );
      const targetBookingId = booking.id;
      onCheckedOut();
      onClose();
      navigate(`/bookings/${targetBookingId}/bill`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Check-out failed.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={Boolean(booking)}
      onClose={() => !saving && onClose()}
      title={`Check out · ${booking.guestName}`}
      description={`Room ${booking.roomNumber} · Scheduled check-out: ${formatDateDDMMYYYY(booking.checkOutDate)} at ${booking.checkOutTime || '11:00'}`}
      maxWidthClass="max-w-lg"
    >
      <form onSubmit={handleSubmit} className="space-y-4" noValidate>
        {error && <ErrorBanner message={error} />}

        <div className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-700 tabular-nums">
          Scheduled check-out:{' '}
          <strong className="text-slate-900">
            {formatDateDDMMYYYY(booking.checkOutDate)} · {booking.checkOutTime || '11:00'}
          </strong>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <DateInput
            label="Actual Check-out Date"
            value={actualDate}
            onChange={setActualDate}
            required
          />
          <Input
            label="Actual Check-out Time"
            type="time"
            value={actualTime}
            onChange={(e) => setActualTime(e.target.value)}
            required
          />
        </div>

        {isLate && (
          <div className="space-y-3 rounded-xl border border-amber-200 bg-amber-50/70 p-3.5">
            <div className="flex items-center gap-2 text-sm font-semibold text-amber-900">
              <Clock className="h-4 w-4 text-amber-700" />
              <span>Extra time: {formatExtraMinutes(extraMinutes)} late</span>
            </div>

            <Input
              label="Extra amount (₹)"
              type="number"
              min="0"
              step="1"
              value={extraAmount}
              onChange={(e) => setExtraAmount(e.target.value)}
              className="bg-white tabular-nums"
            />

            <p className="text-[11px] text-amber-900/80">
              Enter 0 for no charge. Any amount above ₹0 is added to the bill as{' '}
              <strong>&quot;Late check-out charge&quot;</strong> (GST-inclusive, same as room price).
            </p>
          </div>
        )}

        {/* Bill Summary & Payment Section shown during check-out */}
        <div className="space-y-3 rounded-xl border border-teal-200 bg-teal-50/40 p-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <ReceiptText className="h-4 w-4 text-teal-700" />
              <span>Bill Summary &amp; Payment</span>
            </div>
            {isNonBill && <Badge tone="amber">Non-Bill · GST 0%</Badge>}
          </div>

          {loadingBill ? (
            <div className="flex items-center gap-2 py-3 text-xs text-slate-600">
              <Loader2 className="h-4 w-4 animate-spin text-teal-700" />
              Loading bill details...
            </div>
          ) : billLoadError ? (
            <p className="text-xs text-rose-700">{billLoadError}</p>
          ) : bill && liveBill ? (
            <>
              <div className="space-y-1.5 rounded-lg border border-slate-200 bg-white p-3 text-xs tabular-nums">
                <div className="flex justify-between text-slate-700">
                  <span>
                    Room charges ({liveBill.nights} {liveBill.nights === 1 ? 'night' : 'nights'} ×{' '}
                    {formatINR(bill.roomPricePerNight, true)})
                  </span>
                  <span className="font-medium text-slate-900">
                    {formatINR(liveBill.roomSubtotal, true)}
                  </span>
                </div>
                {bill.extraChargesTotal > 0 && (
                  <div className="flex justify-between text-slate-700">
                    <span>Existing extra charges</span>
                    <span className="font-medium text-slate-900">
                      {formatINR(bill.extraChargesTotal, true)}
                    </span>
                  </div>
                )}
                {isLate && parsedExtra > 0 && (
                  <div className="flex justify-between text-amber-800">
                    <span>Late check-out charge</span>
                    <span className="font-semibold">{formatINR(parsedExtra, true)}</span>
                  </div>
                )}
                {liveBill.discount > 0 && (
                  <div className="flex justify-between text-emerald-700">
                    <span>Discount</span>
                    <span>− {formatINR(liveBill.discount, true)}</span>
                  </div>
                )}
                <div className="border-t border-slate-100 pt-1.5 text-slate-500">
                  <div className="flex justify-between">
                    <span>Taxable amount</span>
                    <span>{formatINR(liveBill.taxableAmount, true)}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>
                      CGST ({isNonBill ? 0 : liveBill.taxRate / 2}%) + SGST (
                      {isNonBill ? 0 : liveBill.taxRate / 2}%)
                    </span>
                    <span>{formatINR(liveBill.taxAmount, true)}</span>
                  </div>
                </div>
                <div className="flex justify-between border-t border-slate-200 pt-2 text-sm font-bold text-slate-900">
                  <span>Grand Total</span>
                  <span>{formatINR(liveBill.totalAmount, true)}</span>
                </div>
                {advanceAlreadyPaid > 0 && (
                  <div className="flex justify-between text-[11px] text-emerald-700">
                    <span>Reservation advance already paid</span>
                    <span className="font-semibold">− {formatINR(advanceAlreadyPaid, true)}</span>
                  </div>
                )}
              </div>

              <Input
                label="Discount (₹)"
                type="number"
                min="0"
                step="1"
                value={discountInput}
                onChange={(e) => setDiscountInput(e.target.value)}
                className="bg-white tabular-nums"
              />

              <div className="flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50/80 px-3.5 py-2.5 text-xs tabular-nums">
                <div>
                  <p className="font-semibold text-emerald-900">
                    {advanceAlreadyPaid > 0
                      ? 'Remaining to collect in full'
                      : 'Full amount to collect at check-out'}
                  </p>
                  <p className="text-[11px] text-emerald-800/80">
                    Entire amount must be paid — no balance kept after check-out.
                  </p>
                </div>
                <span className="text-base font-bold text-emerald-800">
                  {formatINR(payableNow, true)}
                </span>
              </div>
            </>
          ) : null}
        </div>

        <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button type="submit" isLoading={saving}>
            Confirm check-out (Paid in full)
          </Button>
        </div>
      </form>
    </Modal>
  );
}
