import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  ArrowLeft,
  CheckCircle2,
  Eye,
  EyeOff,
  Loader2,
  Plus,
  Printer,
  Save,
  Trash2,
} from 'lucide-react';
import { api } from '../services/api';
import { computeBillAmounts } from '../utils/billing';
import { useToast } from '../context/ToastContext';
import type { AppSettings, Bill, ExtraCharge } from '../types';
import { formatINR, roundMoney } from '../utils/currency';
import { TaxInvoice } from '../components/invoice/TaxInvoice';
import { Card } from '../components/ui/Card';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { ErrorBanner } from '../components/ui/ErrorBanner';
import { PhoneInput } from '../components/ui/PhoneInput';
import { getPhoneValidationError, type CountryCode } from '../utils/validation';

const TAX_PRESETS = [0, 5, 12, 18];

export function BillPage() {
  const { bookingId = '' } = useParams();
  const navigate = useNavigate();
  const { showToast } = useToast();

  const [bill, setBill] = useState<Bill | null>(null);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Editable form state
  const [guestName, setGuestName] = useState('');
  const [guestPhone, setGuestPhone] = useState('');
  const [phoneCountry, setPhoneCountry] = useState<CountryCode>('IN');
  const [guestAddress, setGuestAddress] = useState('');
  const [guestGstin, setGuestGstin] = useState('');
  const [roomPriceInput, setRoomPriceInput] = useState('0');
  const [nightsInput, setNightsInput] = useState('1');
  const [extraCharges, setExtraCharges] = useState<ExtraCharge[]>([]);
  const [discountInput, setDiscountInput] = useState('0');
  const [taxRateInput, setTaxRateInput] = useState('5');
  const [placeOfSupply, setPlaceOfSupply] = useState('Tamil Nadu');
  const [formError, setFormError] = useState<string | null>(null);

  // New extra charge draft row
  const [newDesc, setNewDesc] = useState('');
  const [newAmount, setNewAmount] = useState('');
  const [chargeError, setChargeError] = useState<string | null>(null);

  const [saving, setSaving] = useState(false);
  const [isDirty, setIsDirty] = useState(false);
  const [previewMode, setPreviewMode] = useState(false);

  const loadBill = useCallback(async () => {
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
      setGuestName(billData.guestName);
      setGuestPhone(billData.guestPhone);
      setGuestAddress(billData.guestAddress ?? '');
      setGuestGstin(billData.guestGstin ?? '');
      setRoomPriceInput(String(billData.roomPricePerNight));
      setNightsInput(String(billData.nights));
      setExtraCharges(billData.extraCharges);
      setDiscountInput(String(billData.discount));
      setTaxRateInput(String(billData.taxRate));
      setPlaceOfSupply(billData.placeOfSupply || settingsData.placeOfSupply);
      setFormError(null);
      setIsDirty(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load bill.');
    } finally {
      setLoading(false);
    }
  }, [bookingId]);

  useEffect(() => {
    void loadBill();
  }, [loadBill]);

  const isNc = bill?.bookingType === 'non_bill' || bill?.bookingType === 'non_chargeable';
  const parsedNights = Math.max(1, Math.min(365, Math.floor(Number(nightsInput) || 1)));
  const parsedRoomPrice = isNc ? 0 : Math.max(0, Number(roomPriceInput) || 0);
  const parsedDiscount = Math.max(0, Number(discountInput) || 0);
  const parsedTaxRate = isNc ? 0 : Math.max(0, Math.min(100, Number(taxRateInput) || 0));

  const liveTotals = useMemo(() => {
    if (!bill) return null;
    return computeBillAmounts({
      nights: parsedNights,
      roomPricePerNight: parsedRoomPrice,
      extraCharges,
      discount: parsedDiscount,
      taxRate: parsedTaxRate,
    });
  }, [bill, parsedNights, parsedRoomPrice, extraCharges, parsedDiscount, parsedTaxRate]);

  // Live Bill object fed directly into the exact L. R RESIDENCY TaxInvoice template
  // Full payment is required at check-out — no balance carried on bills.
  const liveInvoiceBill: Bill | null = useMemo(() => {
    if (!bill || !liveTotals) return null;
    return {
      ...bill,
      ...liveTotals,
      guestName: guestName.trim() || bill.guestName,
      guestPhone: guestPhone.trim() || bill.guestPhone,
      guestAddress: guestAddress.trim() || undefined,
      guestGstin: guestGstin.trim().toUpperCase() || undefined,
      nights: parsedNights,
      roomPricePerNight: parsedRoomPrice,
      extraCharges,
      placeOfSupply: placeOfSupply.trim() || settings?.placeOfSupply || 'Tamil Nadu',
      amountReceived: liveTotals.totalAmount,
      balance: 0,
      previousBalance: 0,
      currentBalance: 0,
      paymentStatus: 'paid',
    };
  }, [
    bill,
    liveTotals,
    guestName,
    guestPhone,
    guestAddress,
    guestGstin,
    parsedNights,
    parsedRoomPrice,
    extraCharges,
    placeOfSupply,
    settings,
  ]);

  const handleAddCharge = () => {
    setChargeError(null);
    const desc = newDesc.trim();
    const amount = Number(newAmount);

    if (!desc) {
      setChargeError('Enter a description (e.g. Room service, Laundry).');
      return;
    }
    if (!Number.isFinite(amount) || amount <= 0) {
      setChargeError('Enter a valid amount greater than ₹0.');
      return;
    }

    setExtraCharges((prev) => [
      ...prev,
      { id: `ex-${Date.now()}`, description: desc, amount: roundMoney(amount) },
    ]);
    setNewDesc('');
    setNewAmount('');
    setIsDirty(true);
  };

  const handleRemoveCharge = (id: string) => {
    setExtraCharges((prev) => prev.filter((item) => item.id !== id));
    setIsDirty(true);
  };

  const handleSave = async () => {
    if (!bill || !liveTotals) return;
    setFormError(null);
    const trimmedName = guestName.trim();
    if (!trimmedName) {
      setFormError('Guest name is required.');
      return;
    }
    const phoneErr = getPhoneValidationError(guestPhone, phoneCountry);
    if (phoneErr) {
      setFormError(phoneErr);
      return;
    }
    const rawNights = Number(nightsInput);
    if (!Number.isFinite(rawNights) || rawNights < 1 || rawNights > 365) {
      setFormError('Number of nights must be between 1 and 365.');
      return;
    }
    const rawPrice = Number(roomPriceInput);
    if (!isNc && (!Number.isFinite(rawPrice) || rawPrice < 0)) {
      setFormError('Room price per night cannot be negative.');
      return;
    }

    setSaving(true);
    try {
      const updated = await api.updateBill(bill.bookingId, {
        extraCharges,
        discount: parsedDiscount,
        taxRate: parsedTaxRate,
        paymentStatus: 'paid',
        amountReceived: liveTotals.totalAmount,
        placeOfSupply,
        roomPricePerNight: isNc ? 0 : roundMoney(rawPrice),
        nights: Math.floor(rawNights),
        guestName: trimmedName,
        guestPhone: guestPhone.trim(),
        guestAddress: guestAddress.trim(),
        guestGstin: guestGstin.trim().toUpperCase(),
      });
      setBill(updated);
      setGuestName(updated.guestName);
      setGuestPhone(updated.guestPhone);
      setGuestAddress(updated.guestAddress ?? '');
      setGuestGstin(updated.guestGstin ?? '');
      setRoomPriceInput(String(updated.roomPricePerNight));
      setNightsInput(String(updated.nights));
      setExtraCharges(updated.extraCharges);
      setDiscountInput(String(updated.discount));
      setTaxRateInput(String(updated.taxRate));
      setPlaceOfSupply(updated.placeOfSupply);
      setIsDirty(false);
      showToast(
        `Invoice ${updated.invoiceNumber} saved (${formatINR(updated.totalAmount, true)}).`,
        'success',
      );
      navigate('/bookings');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Unable to save bill.', 'error');
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <Card className="flex min-h-60 items-center justify-center p-10">
        <div className="flex items-center gap-2.5 text-sm font-medium text-slate-600">
          <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
          Loading bill...
        </div>
      </Card>
    );
  }

  if (error || !bill || !settings || !liveInvoiceBill || !liveTotals) {
    return (
      <div className="space-y-4">
        <Link
          to="/bookings"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to Bookings
        </Link>
        <ErrorBanner message={error ?? 'Bill not found.'} onRetry={() => void loadBill()} />
      </div>
    );
  }

  // Full-screen clean A4 Preview overlay
  if (previewMode) {
    return (
      <div className="fixed inset-0 z-50 overflow-y-auto bg-slate-800/95 p-4 print:static print:bg-white print:p-0 sm:p-8">
        <div className="no-print mx-auto mb-5 flex max-w-[210mm] flex-wrap items-center justify-between gap-3 rounded-xl bg-slate-900/90 px-4 py-3 text-white shadow-lg ring-1 ring-white/10">
          <div>
            <h1 className="text-base font-bold tabular-nums">
              {settings.hotelName} — {liveInvoiceBill.invoiceNumber}
            </h1>
            <p className="text-xs text-slate-300">
              {liveInvoiceBill.guestName} · Room {liveInvoiceBill.roomNumber} · Exact A4 Print Preview
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button variant="secondary" size="sm" onClick={() => setPreviewMode(false)}>
              <EyeOff className="h-4 w-4" />
              Exit Preview
            </Button>
            <Button size="sm" onClick={() => window.print()}>
              <Printer className="h-4 w-4" />
              Print / Save as PDF
            </Button>
          </div>
        </div>

        <div className="overflow-x-auto pb-6 print:overflow-visible print:pb-0">
          <TaxInvoice bill={liveInvoiceBill} settings={settings} />
        </div>
      </div>
    );
  }

  return (
    <div className="print-page-wrapper space-y-5">
      {/* Screen action bar (hidden when printing) */}
      <div className="no-print flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1">
          <Link
            to="/bookings"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 transition hover:text-slate-900"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to Bookings
          </Link>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-2xl font-bold tracking-tight tabular-nums text-slate-900">
              {bill.invoiceNumber}
            </h1>
            <Badge tone="green">Paid in full</Badge>
            {isDirty && <Badge tone="blue">Unsaved changes</Badge>}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <Button variant="secondary" onClick={() => setPreviewMode(true)}>
            <Eye className="h-4 w-4" />
            Preview
          </Button>
          <Button variant="secondary" onClick={() => window.print()}>
            <Printer className="h-4 w-4" />
            Print / Save as PDF
          </Button>
          <Button onClick={() => void handleSave()} isLoading={saving}>
            <Save className="h-4 w-4" />
            Save Bill
          </Button>
        </div>
      </div>

      {/* Controls left + EXACT live L. R RESIDENCY invoice right */}
      <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-12">
        {/* Editable bill controls (hidden when printing) */}
        <div className="no-print space-y-4 xl:col-span-4">
          {isNc && (
            <div className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-xs text-amber-900">
              <p className="font-semibold">
                Non-Bill Booking — GST set to 0%
              </p>
              <p className="mt-1 text-amber-800">
                Room rate, extra charges, discount, total, and payments work normally. Only GST (CGST/SGST) is set to ₹0.00, and this record is stored separately for Admin.
              </p>
              {bill.nonChargeableReason && (
                <p className="mt-1 font-medium">Note: {bill.nonChargeableReason}</p>
              )}
            </div>
          )}
          <Card className="space-y-4 p-5">
            <div className="flex items-start gap-2.5 rounded-xl border border-emerald-200 bg-emerald-50/70 p-3.5 text-xs text-emerald-900">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" />
              <div>
                <p className="font-semibold">Paid in full at check-out</p>
                <p className="mt-0.5 tabular-nums text-emerald-800">
                  Full amount settled: <strong>{formatINR(liveTotals.totalAmount, true)}</strong>
                </p>
              </div>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="bill-pos" className="block text-xs font-medium text-slate-700">
                Place of Supply
              </label>
              <input
                id="bill-pos"
                type="text"
                value={placeOfSupply}
                onChange={(e) => {
                  setPlaceOfSupply(e.target.value);
                  setIsDirty(true);
                }}
                className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-teal-600 focus:ring-2 focus:ring-teal-600/20 focus:outline-none"
              />
            </div>
          </Card>

          <Card className="space-y-3.5 p-5">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Edit Guest &amp; Room Rate</h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Update invoice details anytime — even after check-out.
              </p>
            </div>

            {formError && <ErrorBanner message={formError} />}

            <div className="space-y-1.5">
              <label htmlFor="bill-guest-name" className="block text-xs font-medium text-slate-700">
                Guest Name
              </label>
              <input
                id="bill-guest-name"
                type="text"
                value={guestName}
                onChange={(e) => {
                  setGuestName(e.target.value);
                  setFormError(null);
                  setIsDirty(true);
                }}
                className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-teal-600 focus:ring-2 focus:ring-teal-600/20 focus:outline-none"
              />
            </div>

            <PhoneInput
              id="bill-guest-phone"
              label="Guest Phone"
              value={guestPhone}
              onChange={(val, country) => {
                setGuestPhone(val);
                setPhoneCountry(country);
                setFormError(null);
                setIsDirty(true);
              }}
              onCountryChange={setPhoneCountry}
              required
            />

            <div className="space-y-1.5">
              <label htmlFor="bill-guest-address" className="block text-xs font-medium text-slate-700">
                Guest Address
              </label>
              <textarea
                id="bill-guest-address"
                rows={2}
                value={guestAddress}
                onChange={(e) => {
                  setGuestAddress(e.target.value);
                  setIsDirty(true);
                }}
                placeholder="Optional address"
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:ring-2 focus:ring-teal-600/20 focus:outline-none"
              />
            </div>

            <div className="space-y-1.5">
              <label htmlFor="bill-guest-gstin" className="block text-xs font-medium text-slate-700">
                Guest GSTIN
              </label>
              <input
                id="bill-guest-gstin"
                type="text"
                value={guestGstin}
                onChange={(e) => {
                  setGuestGstin(e.target.value.toUpperCase());
                  setIsDirty(true);
                }}
                placeholder="Optional GSTIN"
                className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm uppercase tracking-wide text-slate-900 placeholder:normal-case placeholder:tracking-normal placeholder:text-slate-400 focus:border-teal-600 focus:ring-2 focus:ring-teal-600/20 focus:outline-none"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <label htmlFor="bill-room-price" className="block text-xs font-medium text-slate-700">
                  Rate / Night (₹)
                </label>
                <input
                  id="bill-room-price"
                  type="number"
                  min="0"
                  step="1"
                  disabled={isNc}
                  value={isNc ? '0' : roomPriceInput}
                  onChange={(e) => {
                    setRoomPriceInput(e.target.value);
                    setFormError(null);
                    setIsDirty(true);
                  }}
                  className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm tabular-nums text-slate-900 disabled:bg-slate-100 disabled:text-slate-500 focus:border-teal-600 focus:ring-2 focus:ring-teal-600/20 focus:outline-none"
                />
              </div>

              <div className="space-y-1.5">
                <label htmlFor="bill-nights" className="block text-xs font-medium text-slate-700">
                  Nights
                </label>
                <input
                  id="bill-nights"
                  type="number"
                  min="1"
                  max="365"
                  step="1"
                  value={nightsInput}
                  onChange={(e) => {
                    setNightsInput(e.target.value);
                    setFormError(null);
                    setIsDirty(true);
                  }}
                  className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm tabular-nums text-slate-900 focus:border-teal-600 focus:ring-2 focus:ring-teal-600/20 focus:outline-none"
                />
              </div>
            </div>
          </Card>

          <Card className="p-5">
            <h2 className="text-sm font-semibold text-slate-900">Extra Charges (incl. GST)</h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Updates the live invoice immediately.
            </p>

            {extraCharges.length > 0 && (
              <ul className="mt-3 divide-y divide-slate-100 rounded-xl border border-slate-200 bg-slate-50/60">
                {extraCharges.map((item) => (
                  <li
                    key={item.id}
                    className="flex items-center justify-between gap-2 px-3 py-2 text-xs"
                  >
                    <span className="min-w-0 flex-1 truncate text-slate-800">
                      {item.description}
                    </span>
                    <span className="shrink-0 font-semibold tabular-nums text-slate-900">
                      {formatINR(item.amount, true)}
                    </span>
                    <button
                      type="button"
                      onClick={() => handleRemoveCharge(item.id)}
                      className="inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded-md text-rose-600 hover:bg-rose-50"
                      aria-label={`Remove ${item.description}`}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </li>
                ))}
              </ul>
            )}

            <div className="mt-3 space-y-2">
              <input
                type="text"
                placeholder="Description (e.g. Laundry)"
                value={newDesc}
                onChange={(e) => setNewDesc(e.target.value)}
                className="block min-h-9 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs placeholder:text-slate-400 focus:border-teal-600 focus:ring-2 focus:ring-teal-600/20 focus:outline-none"
              />
              <div className="flex gap-2">
                <input
                  type="number"
                  min="1"
                  step="1"
                  placeholder="₹ Amount"
                  value={newAmount}
                  onChange={(e) => setNewAmount(e.target.value)}
                  className="min-h-9 flex-1 rounded-lg border border-slate-300 bg-white px-3 text-xs tabular-nums placeholder:text-slate-400 focus:border-teal-600 focus:ring-2 focus:ring-teal-600/20 focus:outline-none"
                />
                <Button variant="secondary" size="sm" onClick={handleAddCharge}>
                  <Plus className="h-3.5 w-3.5" />
                  Add
                </Button>
              </div>
              {chargeError && <p className="text-xs font-medium text-rose-600">{chargeError}</p>}
            </div>
          </Card>

          <Card className="space-y-4 p-5">
            <div className="space-y-1.5">
              <label htmlFor="bill-discount" className="block text-xs font-medium text-slate-700">
                Discount (₹)
              </label>
              <input
                id="bill-discount"
                type="number"
                min="0"
                step="10"
                value={discountInput}
                onChange={(e) => {
                  setDiscountInput(e.target.value);
                  setIsDirty(true);
                }}
                className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm tabular-nums text-slate-900 focus:border-teal-600 focus:ring-2 focus:ring-teal-600/20 focus:outline-none"
              />
            </div>

            <div className="space-y-2">
              <label htmlFor="bill-tax-rate" className="block text-xs font-medium text-slate-700">
                GST Rate (%) —{' '}
                <span className="font-normal text-slate-500">
                  {isNc ? 'locked at 0% for Non-Bill' : 'included in price'}
                </span>
              </label>
              <div className={`flex flex-wrap gap-1.5 ${isNc ? 'pointer-events-none opacity-50' : ''}`}>
                {TAX_PRESETS.map((rate) => {
                  const active = (isNc ? 0 : Number(taxRateInput)) === rate;
                  return (
                    <button
                      key={rate}
                      type="button"
                      disabled={isNc}
                      onClick={() => {
                        setTaxRateInput(String(rate));
                        setIsDirty(true);
                      }}
                      className={`min-h-8 cursor-pointer rounded-full px-3 text-xs font-semibold transition ${
                        active
                          ? 'bg-teal-700 text-white'
                          : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                      }`}
                    >
                      {rate}%
                    </button>
                  );
                })}
              </div>
              <input
                id="bill-tax-rate"
                type="number"
                min="0"
                max="100"
                step="0.5"
                disabled={isNc}
                value={isNc ? '0' : taxRateInput}
                onChange={(e) => {
                  setTaxRateInput(e.target.value);
                  setIsDirty(true);
                }}
                className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm tabular-nums text-slate-900 disabled:bg-slate-100 disabled:text-slate-500 focus:border-teal-600 focus:ring-2 focus:ring-teal-600/20 focus:outline-none"
              />
            </div>
          </Card>
        </div>

        {/* Exact L. R RESIDENCY live Tax Invoice */}
        <div className="overflow-x-auto pb-4 xl:col-span-8 print:overflow-visible print:pb-0">
          <TaxInvoice bill={liveInvoiceBill} settings={settings} />
        </div>
      </div>
    </div>
  );
}
