import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertTriangle, BedDouble, CalendarPlus, CheckCircle2, Clock, History, Loader2, ReceiptText } from 'lucide-react';
import { api } from '../../services/api';
import { useToast } from '../../context/ToastContext';
import type { Bill, Booking, ExtendAvailabilityResponse, ExtraCharge, StayExtension } from '../../types';
import { computeBillAmounts } from '../../utils/billing';
import { formatINR, roundMoney } from '../../utils/currency';
import {
  addDaysISO,
  calculateNights,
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
  const [mode, setMode] = useState<'checkout' | 'extend'>('checkout');
  const [actualDate, setActualDate] = useState(getTodayIST());
  const [actualTime, setActualTime] = useState(getNowTimeIST());
  const [extraAmount, setExtraAmount] = useState('0');
  const [extendDate, setExtendDate] = useState(getTodayIST());
  const [extendTime, setExtendTime] = useState('11:00');
  const [extendCustomRate, setExtendCustomRate] = useState('');
  const [extendReason, setExtendReason] = useState('');
  const [extensions, setExtensions] = useState<StayExtension[]>([]);
  const [extendAvail, setExtendAvail] = useState<ExtendAvailabilityResponse | null>(null);
  const [selectedExtendRoomIds, setSelectedExtendRoomIds] = useState<string[]>([]);
  const [extendRoomLimitError, setExtendRoomLimitError] = useState<string | null>(null);
  const [loadingExtendAvail, setLoadingExtendAvail] = useState(false);
  const [extendAvailError, setExtendAvailError] = useState<string | null>(null);
  const [bill, setBill] = useState<Bill | null>(null);
  const [loadingBill, setLoadingBill] = useState(false);
  const [billLoadError, setBillLoadError] = useState<string | null>(null);
  const [discountInput, setDiscountInput] = useState('0');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!booking) return;
    let active = true;
    setMode('checkout');
    setActualDate(getTodayIST());
    setActualTime(getNowTimeIST());
    setExtraAmount('0');
    setExtendDate(addDaysISO(booking.checkOutDate, 1));
    setExtendTime(booking.checkOutTime || '11:00');
    setExtendCustomRate('');
    setExtendReason('');
    setExtensions([]);
    setExtendAvail(null);
    setSelectedExtendRoomIds([]);
    setExtendRoomLimitError(null);
    setExtendAvailError(null);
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

    api
      .getBookingExtensions(booking.id)
      .then((rows) => {
        if (active) setExtensions(rows);
      })
      .catch(() => {
        /* non-blocking history preview */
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

  const scheduledNights = booking
    ? Math.max(1, calculateNights(booking.checkInDate, booking.checkOutDate))
    : 1;
  const isEarlyCheckOut = Boolean(
    booking && actualDate && actualDate < booking.checkOutDate,
  );
  const afterCutoffOnEarly = Boolean(
    booking &&
      isEarlyCheckOut &&
      actualDate > booking.checkInDate &&
      (actualTime || '11:00').trim() > '11:00',
  );
  const billableNights = useMemo(() => {
    if (!booking || !bill) return bill?.nights ?? 1;
    if (!isEarlyCheckOut) return bill.nights;
    const baseNights = calculateNights(booking.checkInDate, actualDate);
    const raw = afterCutoffOnEarly ? baseNights + 1 : baseNights;
    return Math.max(1, Math.min(scheduledNights, raw));
  }, [booking, bill, isEarlyCheckOut, actualDate, afterCutoffOnEarly, scheduledNights]);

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
      nights: billableNights,
      roomPricePerNight: bill.roomPricePerNight,
      extraCharges: previewExtras,
      discount: parsedDiscount,
      taxRate: isNonBill ? 0 : bill.taxRate,
    });
  }, [bill, billableNights, isLate, parsedExtra, parsedDiscount, isNonBill]);

  const extendAddedNights = useMemo(() => {
    if (!booking || !extendDate) return 0;
    return calculateNights(booking.checkOutDate, extendDate);
  }, [booking, extendDate]);

  useEffect(() => {
    if (!booking || mode !== 'extend' || !extendDate) {
      return;
    }
    if (extendDate < booking.checkOutDate) {
      setExtendAvail({
        bookingId: booking.id,
        currentCheckOutDate: booking.checkOutDate,
        newCheckOutDate: extendDate,
        extraNights: -1,
        sameRoomsAvailable: false,
        sameRoomsConflictMessage:
          'New check-out date cannot be before the current scheduled check-out date.',
        assignedRooms: [],
        freeRooms: [],
        byType: [],
      });
      setExtendAvailError(null);
      setLoadingExtendAvail(false);
      return;
    }
    let active = true;
    const fetchAvail = () => {
      setLoadingExtendAvail(true);
      setExtendAvailError(null);
      setExtendRoomLimitError(null);
      api
        .getExtendAvailability(booking.id, extendDate)
        .then((res) => {
          if (!active) return;
          setExtendAvail(res);
          // Smart pre-selection: keep EVERY currently assigned room that IS available!
          const keepIds = res.assignedRooms
            .filter((r) => r.available !== false)
            .map((r) => r.id);
          setSelectedExtendRoomIds(res.sameRoomsAvailable ? booking.roomIds : keepIds);
        })
        .catch((err) => {
          if (!active) return;
          setExtendAvail(null);
          setExtendAvailError(
            err instanceof Error ? err.message : 'Unable to check room availability.',
          );
        })
        .finally(() => {
          if (active) setLoadingExtendAvail(false);
        });
    };
    fetchAvail();
    const onFocus = () => fetchAvail();
    window.addEventListener('focus', onFocus);
    return () => {
      active = false;
      window.removeEventListener('focus', onFocus);
    };
  }, [booking, mode, extendDate]);

  const requiredRoomCount = Math.max(1, booking?.roomIds.length || 1);
  const isSwitchingRooms = Boolean(
    booking &&
      selectedExtendRoomIds.length > 0 &&
      (selectedExtendRoomIds.length !== booking.roomIds.length ||
        selectedExtendRoomIds.some((id) => !booking.roomIds.includes(id))),
  );
  const selectedRoomObjects = useMemo(() => {
    if (!extendAvail) return [];
    return extendAvail.freeRooms.filter((r) => selectedExtendRoomIds.includes(r.id));
  }, [extendAvail, selectedExtendRoomIds]);
  const selectedRoomNumbersLabel = selectedRoomObjects.map((r) => r.number).join(', ');
  const canConfirmExtend = Boolean(
    extendAvail &&
      extendAvail.extraNights >= 0 &&
      (extendAvail.extraNights === 0
        ? extendAvail.sameRoomsAvailable
        : selectedExtendRoomIds.length === requiredRoomCount),
  );

  const toggleExtendRoom = (roomId: string) => {
    setError(null);
    setExtendRoomLimitError(null);
    setSelectedExtendRoomIds((prev) => {
      if (prev.includes(roomId)) {
        return prev.filter((id) => id !== roomId);
      }
      const target = extendAvail?.freeRooms.find((r) => r.id === roomId);
      const meta = target ? extendAvail?.byType.find((m) => m.roomType === target.type) : undefined;
      if (target && meta) {
        const selectedOfType = prev.filter((id) => {
          const r = extendAvail?.freeRooms.find((x) => x.id === id);
          return r?.type === target.type;
        }).length;
        if (selectedOfType >= meta.selectableCount) {
          const held = meta.heldForReservations;
          setExtendRoomLimitError(
            held > 0
              ? `${held} ${target.type} ${held === 1 ? 'room is' : 'rooms are'} reserved for these dates. You can select only ${meta.selectableCount}.`
              : `Only ${meta.selectableCount} ${target.type} ${meta.selectableCount === 1 ? 'room is' : 'rooms are'} free for these dates.`,
          );
          return prev;
        }
      }
      if (requiredRoomCount === 1) {
        return [roomId];
      }
      if (prev.length >= requiredRoomCount) {
        setExtendRoomLimitError(
          `Deselect one room first to switch to a different room (need ${requiredRoomCount} total).`,
        );
        return prev;
      }
      return [...prev, roomId];
    });
  };

  const parsedCustomRate = useMemo(() => {
    const trimmed = extendCustomRate.trim();
    if (!trimmed) return null;
    const val = Number(trimmed);
    return Number.isFinite(val) && val > 0 ? roundMoney(val) : null;
  }, [extendCustomRate]);

  const extendPreviewBill = useMemo(() => {
    if (!booking || !bill || !extendDate) return null;
    const totalNights = Math.max(1, calculateNights(booking.checkInDate, extendDate));
    let extras = bill.extraCharges;
    let discount = bill.discount;
    if (!isNonBill && extendAddedNights > 0) {
      const targetRate =
        parsedCustomRate !== null
          ? parsedCustomRate
          : isSwitchingRooms && selectedRoomObjects.length > 0
            ? selectedRoomObjects.reduce((s, r) => s + (r.pricePerNight ?? 0), 0)
            : bill.roomPricePerNight;
      const diff = targetRate - bill.roomPricePerNight;
      if (targetRate > 0 && diff > 0) {
        const label =
          parsedCustomRate !== null
            ? isSwitchingRooms
              ? `Custom extension rate (${booking.roomNumber} → ${selectedRoomNumbersLabel}, ${extendAddedNights}n)`
              : `Custom extension rate (${extendAddedNights}n)`
            : `Room change upgrade (${booking.roomNumber} → ${selectedRoomNumbersLabel}, ${extendAddedNights}n)`;
        extras = [
          ...bill.extraCharges,
          {
            id: 'preview-room-upgrade',
            description: label,
            amount: roundMoney(diff * extendAddedNights),
            sac: '996311',
          },
        ];
      } else if (targetRate > 0 && diff < 0) {
        discount = roundMoney(bill.discount + Math.abs(diff) * extendAddedNights);
      }
    }
    return computeBillAmounts({
      nights: totalNights,
      roomPricePerNight: bill.roomPricePerNight,
      extraCharges: extras,
      discount,
      taxRate: isNonBill ? 0 : bill.taxRate,
    });
  }, [
    booking,
    bill,
    extendDate,
    isNonBill,
    isSwitchingRooms,
    extendAddedNights,
    selectedRoomObjects,
    selectedRoomNumbersLabel,
    parsedCustomRate,
  ]);

  const advanceAlreadyPaid = Math.max(booking?.netAdvance ?? 0, bill?.amountReceived ?? 0);
  const payableNow = liveBill
    ? roundMoney(Math.max(0, liveBill.totalAmount - advanceAlreadyPaid))
    : 0;

  if (!booking) return null;

  const handleExtendSubmit = async () => {
    setError(null);
    if (!extendDate) {
      setError('New check-out date is required.');
      return;
    }
    if (!isValidHHMM(extendTime)) {
      setError('Enter a valid new check-out time (HH:MM).');
      return;
    }
    const oldTime = booking.checkOutTime || '11:00';
    if (
      extendDate < booking.checkOutDate ||
      (extendDate === booking.checkOutDate && extendTime <= oldTime)
    ) {
      setError('New check-out date and time must be later than the current scheduled check-out.');
      return;
    }

    if (
      extendAvail &&
      extendAvail.extraNights > 0 &&
      selectedExtendRoomIds.length !== requiredRoomCount
    ) {
      setError(
        `Please select ${requiredRoomCount} available room${requiredRoomCount === 1 ? '' : 's'} to extend.`,
      );
      return;
    }

    if (!isNonBill && extendAddedNights > 0 && extendCustomRate.trim() !== '') {
      const customVal = Number(extendCustomRate);
      if (!Number.isFinite(customVal) || customVal <= 0) {
        setError('Custom rate per night must be greater than ₹0.');
        return;
      }
    }

    setSaving(true);
    try {
      await api.extendBooking(booking.id, {
        newCheckOutDate: extendDate,
        newCheckOutTime: extendTime,
        newRoomIds:
          extendAvail && extendAvail.extraNights > 0 ? selectedExtendRoomIds : undefined,
        customRatePerNight:
          !isNonBill && extendAddedNights > 0 && parsedCustomRate !== null
            ? parsedCustomRate
            : undefined,
        reason: extendReason.trim() || undefined,
      });
      const movedNote =
        isSwitchingRooms && selectedRoomNumbersLabel
          ? ` (moved ${booking.roomNumber} → ${selectedRoomNumbersLabel})`
          : '';
      showToast(
        extendAddedNights > 0
          ? `Stay extended by ${extendAddedNights} ${extendAddedNights === 1 ? 'night' : 'nights'}${movedNote} to ${formatDateDDMMYYYY(extendDate)}.`
          : `Check-out time extended to ${extendTime} on ${formatDateDDMMYYYY(extendDate)}.`,
        'success',
      );
      onCheckedOut();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to extend stay.');
    } finally {
      setSaving(false);
    }
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (mode === 'extend') {
      await handleExtendSubmit();
      return;
    }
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
      title={
        mode === 'extend'
          ? `Extend Stay · ${booking.guestName}`
          : `Check out · ${booking.guestName}`
      }
      description={`Room ${booking.roomNumber} · Scheduled check-out: ${formatDateDDMMYYYY(booking.checkOutDate)} at ${booking.checkOutTime || '11:00'}`}
      maxWidthClass="max-w-lg"
    >
      <form onSubmit={handleSubmit} className="space-y-4" noValidate>
        {error && <ErrorBanner message={error} />}

        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-700 tabular-nums">
          <div>
            Scheduled check-out:{' '}
            <strong className="text-slate-900">
              {formatDateDDMMYYYY(booking.checkOutDate)} · {booking.checkOutTime || '11:00'}
            </strong>
          </div>
          <Button
            type="button"
            variant={mode === 'extend' ? 'secondary' : 'primary'}
            size="sm"
            onClick={() => {
              setError(null);
              setMode((prev) => (prev === 'extend' ? 'checkout' : 'extend'));
            }}
            disabled={saving}
          >
            <CalendarPlus className="h-3.5 w-3.5" />
            {mode === 'extend' ? 'Back to Check-out' : 'Extend Stay'}
          </Button>
        </div>

        {mode === 'extend' ? (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-semibold text-slate-600">Quick extend:</span>
              {[1, 2, 3].map((days) => {
                const candidate = addDaysISO(booking.checkOutDate, days);
                const selected = extendDate === candidate;
                return (
                  <button
                    key={days}
                    type="button"
                    onClick={() => {
                      setExtendDate(candidate);
                      setError(null);
                    }}
                    className={`rounded-lg border px-2.5 py-1 text-xs font-semibold transition ${
                      selected
                        ? 'border-teal-600 bg-teal-600 text-white'
                        : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                    }`}
                  >
                    +{days} {days === 1 ? 'Day' : 'Days'}
                  </button>
                );
              })}
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <DateInput
                label="New Check-out Date"
                value={extendDate}
                onChange={setExtendDate}
                required
              />
              <Input
                label="New Check-out Time"
                type="time"
                value={extendTime}
                onChange={(e) => setExtendTime(e.target.value)}
                required
              />
            </div>

            {/* Live Room Availability for Extended Dates */}
            {loadingExtendAvail ? (
              <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-3 text-xs text-slate-600">
                <Loader2 className="h-4 w-4 animate-spin text-teal-700" />
                Checking room availability for extended dates...
              </div>
            ) : extendAvailError ? (
              <ErrorBanner message={extendAvailError} />
            ) : extendAvail ? (
              <div
                className={`space-y-2.5 rounded-xl border p-3.5 text-xs ${
                  extendAvail.sameRoomsAvailable
                    ? 'border-emerald-200 bg-emerald-50/70 text-emerald-950'
                    : 'border-rose-200 bg-rose-50/80 text-rose-950'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-start gap-2">
                    {extendAvail.sameRoomsAvailable ? (
                      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                    ) : (
                      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                    )}
                    <div>
                      <p className="font-semibold">
                        {extendAvail.sameRoomsAvailable
                          ? extendAvail.extraNights === 0
                            ? 'Same-day time extension is available'
                            : `Room ${booking.roomNumber} is available for ${formatDateDDMMYYYY(booking.checkOutDate)} → ${formatDateDDMMYYYY(extendDate)}`
                          : `Cannot extend Room ${booking.roomNumber} for these dates`}
                      </p>
                      {!extendAvail.sameRoomsAvailable && extendAvail.sameRoomsConflictMessage && (
                        <p className="mt-0.5 text-[11px] text-rose-800">
                          {extendAvail.sameRoomsConflictMessage}
                        </p>
                      )}
                    </div>
                  </div>
                  {!extendAvail.sameRoomsAvailable && (
                    <button
                      type="button"
                      onClick={() => {
                        setError(null);
                        setMode('checkout');
                      }}
                      className="shrink-0 rounded-lg border border-rose-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-rose-800 hover:bg-rose-100"
                    >
                      Check out only
                    </button>
                  )}
                </div>

                {extendAvail.extraNights > 0 && extendAvail.byType.length > 0 && (() => {
                  const totals = extendAvail.totals ?? {
                    totalFree: extendAvail.byType.reduce((s, m) => s + m.totalFree, 0),
                    maintenanceCount: extendAvail.byType.reduce(
                      (s, m) => s + (m.maintenanceCount ?? 0),
                      0,
                    ),
                    heldForReservations: extendAvail.byType.reduce(
                      (s, m) => s + m.heldForReservations,
                      0,
                    ),
                    selectableCount: extendAvail.byType.reduce(
                      (s, m) => s + m.selectableCount,
                      0,
                    ),
                  };
                  const reservedTypes = extendAvail.byType.filter(
                    (m) => m.heldForReservations > 0,
                  );
                  const turnoverEntries = Object.entries(
                    extendAvail.checkOutDayReservations ?? {},
                  ).filter(([, cnt]) => cnt > 0);
                  return (
                    <div className="space-y-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-[11px] tabular-nums text-slate-800">
                      <div className="text-[10px] font-medium text-slate-500">
                        Checking extended nights:{' '}
                        <strong className="text-slate-700">
                          {formatDateDDMMYYYY(booking.checkOutDate)} → {formatDateDDMMYYYY(extendDate)}
                        </strong>{' '}
                        ({extendAvail.extraNights} {extendAvail.extraNights === 1 ? 'night' : 'nights'})
                      </div>
                      <div className="font-semibold text-slate-900">
                        Total — Free: {totals.totalFree}
                        {(totals.maintenanceCount ?? 0) > 0
                          ? `, Maintenance: ${totals.maintenanceCount}`
                          : ''}
                        , Reserved:{' '}
                        <span
                          className={
                            totals.heldForReservations > 0 ? 'text-amber-800' : 'text-slate-900'
                          }
                        >
                          {totals.heldForReservations}
                        </span>
                        , You can book:{' '}
                        <span
                          className={
                            totals.selectableCount === 0 ? 'text-rose-700' : 'text-emerald-700'
                          }
                        >
                          {totals.selectableCount}
                        </span>
                      </div>
                      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-600">
                        {extendAvail.byType.map((m) => (
                          <span key={m.roomType}>
                            <strong className="text-slate-800">{m.roomType}:</strong> Free:{' '}
                            {m.totalFree}
                            {(m.maintenanceCount ?? 0) > 0
                              ? `, Maint: ${m.maintenanceCount}`
                              : ''}
                            , Reserved:{' '}
                            <span
                              className={
                                m.heldForReservations > 0
                                  ? 'font-bold text-amber-800'
                                  : ''
                              }
                            >
                              {m.heldForReservations}
                            </span>
                            , You can book:{' '}
                            <span
                              className={
                                m.selectableCount === 0
                                  ? 'font-bold text-rose-700'
                                  : 'font-bold text-emerald-700'
                              }
                            >
                              {m.selectableCount}
                            </span>
                          </span>
                        ))}
                      </div>
                      {reservedTypes.length > 0 && (
                        <div className="flex items-start gap-1.5 rounded-md border border-amber-200 bg-amber-50 px-2 py-1.5 text-[11px] font-medium text-amber-900">
                          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-700" />
                          <span>
                            {reservedTypes
                              .map(
                                (m) =>
                                  `${m.heldForReservations} ${m.roomType} ${m.heldForReservations === 1 ? 'room is' : 'rooms are'} reserved for these extended dates (you can select max ${m.selectableCount}).`,
                              )
                              .join(' ')}
                          </span>
                        </div>
                      )}
                      {turnoverEntries.length > 0 && (
                        <div className="rounded-md border border-sky-200 bg-sky-50 px-2 py-1.5 text-[11px] text-sky-900">
                          <strong>Includes {formatDateDDMMYYYY(extendDate)} check-ins:</strong>{' '}
                          {turnoverEntries.map(([rt, cnt]) => `${cnt}× ${rt}`).join(', ')} reserved starting that day (counted above because guests may arrive anytime).
                        </div>
                      )}
                    </div>
                  );
                })()}

                {extendRoomLimitError && (
                  <div className="flex items-start gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-[11px] font-semibold text-amber-900">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-700" />
                    <span>{extendRoomLimitError}</span>
                  </div>
                )}

                {extendAvail.extraNights > 0 && extendAvail.assignedRooms.length > 0 && (
                  <div className="space-y-1.5 border-t border-black/10 pt-2">
                    <p className="text-[11px] font-semibold text-slate-700">
                      Current rooms status for extended dates:
                    </p>
                    <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                      {extendAvail.assignedRooms.map((ar) => {
                        const ok = ar.available !== false;
                        return (
                          <div
                            key={ar.id}
                            className={`flex items-start justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-[11px] ${
                              ok
                                ? 'border-emerald-300 bg-white text-emerald-900'
                                : 'border-rose-300 bg-white text-rose-900'
                            }`}
                          >
                            <div className="min-w-0">
                              <p className="font-semibold tabular-nums">
                                Room {ar.number}{' '}
                                <span className="font-normal text-slate-500">({ar.type})</span>
                              </p>
                              {!ok && ar.conflictMessage && (
                                <p className="text-[10px] leading-snug text-rose-700">
                                  {ar.conflictMessage}
                                </p>
                              )}
                            </div>
                            <span
                              className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-bold ${
                                ok
                                  ? 'bg-emerald-100 text-emerald-800'
                                  : 'bg-rose-100 text-rose-800'
                              }`}
                            >
                              {ok ? 'Available' : 'Unavailable'}
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {extendAvail.extraNights > 0 && (
                  <div className="space-y-2 border-t border-black/10 pt-2">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] font-semibold text-slate-700">
                      <span className="flex items-center gap-1.5">
                        <BedDouble className="h-3.5 w-3.5" />
                        <span>
                          Select rooms for extended stay ({selectedExtendRoomIds.length} / {requiredRoomCount} selected)
                        </span>
                      </span>
                      {isSwitchingRooms && selectedRoomNumbersLabel && (
                        <span className="rounded bg-teal-700 px-1.5 py-0.5 text-[10px] font-bold text-white">
                          {booking.roomNumber} → {selectedRoomNumbersLabel}
                        </span>
                      )}
                    </div>
                    {extendAvail.freeRooms.length === 0 ? (
                      <p className="text-[11px] text-slate-600">
                        No rooms are free for these extended dates. Please check out the guest instead.
                      </p>
                    ) : (
                      <div className="space-y-2">
                        {Array.from(
                          new Set([
                            ...extendAvail.byType.map((m) => m.roomType),
                            ...extendAvail.freeRooms.map((r) => r.type),
                          ]),
                        ).map((roomType) => {
                          const roomsOfType = extendAvail.freeRooms.filter(
                            (r) => r.type === roomType,
                          );
                          const meta = extendAvail.byType.find((m) => m.roomType === roomType);
                          const selectedOfType = extendAvail.freeRooms.filter(
                            (r) =>
                              r.type === roomType && selectedExtendRoomIds.includes(r.id),
                          ).length;
                          const selectableLimit = meta?.selectableCount ?? roomsOfType.length;
                          return (
                            <div
                              key={roomType}
                              className="space-y-1.5 rounded-lg border border-slate-200/80 bg-white/90 p-2.5"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-1 text-[11px] tabular-nums">
                                <span className="font-bold text-slate-900">{roomType}</span>
                                {meta && (
                                  <span className="text-[10px] text-slate-600">
                                    <strong className={meta.selectableCount > 0 ? 'text-emerald-700' : 'text-rose-700'}>
                                      {meta.selectableCount} bookable
                                    </strong>
                                    {' · '}
                                    {meta.totalFree} free
                                    {meta.heldForReservations > 0
                                      ? ` · ${meta.heldForReservations} reserved`
                                      : ''}
                                    {(meta.maintenanceCount ?? 0) > 0
                                      ? ` · ${meta.maintenanceCount} maint.`
                                      : ''}
                                  </span>
                                )}
                              </div>
                              {roomsOfType.length === 0 ? (
                                <p className="text-[10px] text-rose-700">
                                  No {roomType} rooms available for these dates.
                                </p>
                              ) : (
                                <div className="flex flex-wrap gap-1.5">
                                  {roomsOfType.map((r) => {
                                    const isCurrent = booking.roomIds.includes(r.id);
                                    const isSelected = selectedExtendRoomIds.includes(r.id);
                                    const atTypeLimit =
                                      !isSelected && selectedOfType >= selectableLimit;
                                    return (
                                      <button
                                        key={r.id}
                                        type="button"
                                        onClick={() => toggleExtendRoom(r.id)}
                                        aria-disabled={atTypeLimit}
                                        title={
                                          atTypeLimit
                                            ? `Only ${selectableLimit} ${roomType} room(s) can be selected (${meta?.heldForReservations ?? 0} reserved)`
                                            : `${r.type}${r.pricePerNight ? ` · ${formatINR(r.pricePerNight, false)}/night` : ''}`
                                        }
                                        className={`rounded-md border px-2 py-1 text-[11px] font-medium tabular-nums transition ${
                                          isSelected
                                            ? 'cursor-pointer border-teal-700 bg-teal-700 text-white shadow-xs'
                                            : atTypeLimit
                                              ? 'cursor-not-allowed border-slate-200 bg-slate-100 text-slate-400 line-through'
                                              : 'cursor-pointer border-slate-300 bg-white text-slate-800 hover:border-teal-500 hover:bg-teal-50'
                                        }`}
                                      >
                                        {r.number}
                                        {isCurrent ? ' (Keep)' : ''}
                                        {!isCurrent && r.pricePerNight
                                          ? ` · ${formatINR(r.pricePerNight, false)}`
                                          : ''}
                                      </button>
                                    );
                                  })}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                    {!extendAvail.sameRoomsAvailable && (
                      <p className="text-[11px] text-slate-600">
                        {selectedExtendRoomIds.length < requiredRoomCount
                          ? `Available current rooms stay selected. Pick ${requiredRoomCount - selectedExtendRoomIds.length} more room(s) from either type above to replace the unavailable one — or click Check out only.`
                          : 'All rooms selected! Click below to extend & switch only the unavailable room(s).'}
                      </p>
                    )}
                  </div>
                )}
              </div>
            ) : null}

            {!isNonBill && extendAddedNights > 0 && bill && (() => {
              const defaultExtRate =
                isSwitchingRooms && selectedRoomObjects.length > 0
                  ? selectedRoomObjects.reduce((s, r) => s + (r.pricePerNight ?? 0), 0)
                  : bill.roomPricePerNight;
              return (
                <div className="space-y-1">
                  <Input
                    label="Custom Rate / Night for extended nights (₹, optional)"
                    type="number"
                    min="1"
                    step="1"
                    placeholder={`Leave blank to use ${formatINR(defaultExtRate, false)}/night`}
                    value={extendCustomRate}
                    onChange={(e) => {
                      setExtendCustomRate(e.target.value);
                      setError(null);
                    }}
                    className="tabular-nums"
                  />
                  <p className="text-[11px] text-slate-500">
                    Applies only to the {extendAddedNights}{' '}
                    {extendAddedNights === 1 ? 'extended night' : 'extended nights'} (GST-inclusive).
                    {parsedCustomRate !== null && (
                      <>
                        {' '}
                        {parsedCustomRate > bill.roomPricePerNight
                          ? `Adds ${formatINR((parsedCustomRate - bill.roomPricePerNight) * extendAddedNights, true)} as an extension rate charge.`
                          : parsedCustomRate < bill.roomPricePerNight
                            ? `Applies ${formatINR((bill.roomPricePerNight - parsedCustomRate) * extendAddedNights, true)} as a discount.`
                            : 'Matches current nightly rate.'}
                      </>
                    )}
                  </p>
                </div>
              );
            })()}

            <Input
              label="Reason (optional)"
              type="text"
              placeholder="e.g. Guest requested extra night"
              value={extendReason}
              onChange={(e) => setExtendReason(e.target.value)}
            />

            {bill && extendPreviewBill && (
              <div className="space-y-1.5 rounded-xl border border-teal-200 bg-teal-50/40 p-3.5 text-xs tabular-nums">
                <div className="flex items-center justify-between font-bold text-slate-900">
                  <span>Updated Stay Preview</span>
                  {isNonBill && <Badge tone="amber">Non-Bill · GST 0%</Badge>}
                </div>
                <div className="flex justify-between text-slate-700">
                  <span>Extra nights added</span>
                  <span className="font-semibold text-teal-800">
                    +{extendAddedNights} {extendAddedNights === 1 ? 'night' : 'nights'}
                  </span>
                </div>
                <div className="flex justify-between text-slate-700">
                  <span>New total nights</span>
                  <span className="font-semibold text-slate-900">
                    {extendPreviewBill.nights} {extendPreviewBill.nights === 1 ? 'night' : 'nights'}
                  </span>
                </div>
                <div className="flex justify-between text-slate-600">
                  <span>Current grand total</span>
                  <span>{formatINR(bill.totalAmount, true)}</span>
                </div>
                <div className="flex justify-between border-t border-teal-200 pt-1.5 text-sm font-bold text-slate-900">
                  <span>New Grand Total</span>
                  <span>{formatINR(extendPreviewBill.totalAmount, true)}</span>
                </div>
                {extendPreviewBill.totalAmount > bill.totalAmount && (
                  <p className="text-[11px] text-teal-900/80">
                    Additional amount of{' '}
                    <strong>{formatINR(extendPreviewBill.totalAmount - bill.totalAmount, true)}</strong>{' '}
                    will be added to the guest bill (stays payable until final check-out).
                  </p>
                )}
              </div>
            )}

            {extensions.length > 0 && (
              <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
                  <History className="h-3.5 w-3.5" />
                  <span>Previous extensions</span>
                </div>
                <div className="space-y-1 text-[11px] text-slate-600 tabular-nums">
                  {extensions.map((ext) => (
                    <div key={ext.id} className="flex flex-wrap justify-between gap-2">
                      <span>
                        {formatDateDDMMYYYY(ext.previousCheckOutDate)} →{' '}
                        <strong className="text-slate-800">
                          {formatDateDDMMYYYY(ext.newCheckOutDate)}
                        </strong>{' '}
                        ({ext.extraNights > 0 ? `+${ext.extraNights}n` : ext.newCheckOutTime})
                        {ext.roomChanged && ext.previousRoomNumbers && ext.newRoomNumbers ? (
                          <span className="ml-1 font-semibold text-teal-700">
                            · Room {ext.previousRoomNumbers} → {ext.newRoomNumbers}
                          </span>
                        ) : null}
                      </span>
                      <span className="text-slate-500">by {ext.extendedByName}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">
              <Button variant="secondary" onClick={onClose} disabled={saving}>
                Cancel
              </Button>
              <Button
                type="submit"
                isLoading={saving}
                disabled={loadingExtendAvail || !canConfirmExtend}
              >
                <CalendarPlus className="h-4 w-4" />
                {isSwitchingRooms && selectedRoomNumbersLabel
                  ? `Extend & Move to ${selectedRoomNumbersLabel}`
                  : 'Confirm Extension'}
              </Button>
            </div>
          </div>
        ) : (
          <>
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

            {isEarlyCheckOut && bill && (
              <div className="flex items-start gap-2 rounded-xl border border-sky-200 bg-sky-50/80 px-3.5 py-2.5 text-xs text-sky-900">
                <Clock className="mt-0.5 h-4 w-4 shrink-0 text-sky-700" />
                <div>
                  <p className="font-semibold">
                    Early check-out: billed for {billableNights}{' '}
                    {billableNights === 1 ? 'day' : 'days'} (instead of {scheduledNights})
                  </p>
                  <p className="mt-0.5 text-[11px] text-sky-800">
                    {actualDate <= booking.checkInDate
                      ? 'Same-day check-out is billed as minimum 1 day.'
                      : afterCutoffOnEarly
                        ? 'Check-out is after 11:00 AM, so +1 day is added per hotel cutoff policy.'
                        : 'Check-out is at or before 11:00 AM, so only completed nights are billed.'}
                  </p>
                </div>
              </div>
            )}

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
                  {advanceAlreadyPaid > liveBill.totalAmount && (
                    <div className="flex items-center justify-between rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2 text-xs text-amber-900 tabular-nums">
                      <span>Advance exceeds early check-out total — refund due to guest</span>
                      <strong>
                        {formatINR(roundMoney(advanceAlreadyPaid - liveBill.totalAmount), true)}
                      </strong>
                    </div>
                  )}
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
          </>
        )}
      </form>
    </Modal>
  );
}
