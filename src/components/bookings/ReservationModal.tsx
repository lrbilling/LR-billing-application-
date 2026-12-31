import { useEffect, useState, type FormEvent } from 'react';
import { api } from '../../services/api';
import { useToast } from '../../context/ToastContext';
import {
  PAYMENT_MODE_LABELS,
  RESERVATION_BOOKING_SOURCES,
  ROOM_TYPES,
  type Booking,
  type PaymentMode,
  type RangeAvailability,
  type RoomType,
  type RoomTypeCount,
} from '../../types';
import { AlertTriangle } from 'lucide-react';
import { formatINR } from '../../utils/currency';
import { addDaysISO, calculateNights, formatDateDDMMYYYY, getTodayIST } from '../../utils/dates';
import { getPhoneValidationError, normalizePhone, type CountryCode } from '../../utils/validation';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { DateInput } from '../ui/DateInput';
import { ErrorBanner } from '../ui/ErrorBanner';
import { Input } from '../ui/Input';
import { Modal } from '../ui/Modal';
import { PhoneInput } from '../ui/PhoneInput';

const PAYMENT_MODES: PaymentMode[] = ['cash', 'upi', 'card', 'bank_transfer', 'other'];

interface ReservationModalProps {
  open: boolean;
  onClose: () => void;
  onSaved: () => void;
  editing?: Booking | null;
  initialCheckIn?: string;
  initialCheckOut?: string;
  initialRoomType?: RoomType;
}

export function ReservationModal({
  open,
  onClose,
  onSaved,
  editing,
  initialCheckIn,
  initialCheckOut,
  initialRoomType,
}: ReservationModalProps) {
  const { showToast } = useToast();
  const today = getTodayIST();

  const [guestName, setGuestName] = useState('');
  const [guestPhone, setGuestPhone] = useState('');
  const [phoneCountry, setPhoneCountry] = useState<CountryCode>('IN');
  const [phoneError, setPhoneError] = useState<string | null>(null);
  const [checkInDate, setCheckInDate] = useState(today);
  const [checkOutDate, setCheckOutDate] = useState(addDaysISO(today, 1));
  const [countsByType, setCountsByType] = useState<Record<RoomType, number>>({
    '2 Bedroom': 1,
    '3 Bedroom': 0,
  });
  const [customRateByType, setCustomRateByType] = useState<Record<RoomType, string>>({
    '2 Bedroom': '',
    '3 Bedroom': '',
  });
  const [baseRatesByType, setBaseRatesByType] = useState<Record<RoomType, number>>({
    '2 Bedroom': 2000,
    '3 Bedroom': 2700,
  });
  const [advanceAmount, setAdvanceAmount] = useState('');
  const [advanceDate, setAdvanceDate] = useState(today);
  const [advanceMode, setAdvanceMode] = useState<PaymentMode>('cash');
  const [bookedThrough, setBookedThrough] = useState('Phone call');
  const [bookedThroughOther, setBookedThroughOther] = useState('');
  const [notes, setNotes] = useState('');

  const [rangeInfo, setRangeInfo] = useState<RangeAvailability | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setError(null);
    if (editing) {
      setGuestName(editing.guestName);
      setGuestPhone(editing.guestPhone);
      setCheckInDate(editing.checkInDate);
      setCheckOutDate(editing.checkOutDate);
      const nextCounts: Record<RoomType, number> = { '2 Bedroom': 0, '3 Bedroom': 0 };
      if (editing.roomCounts && editing.roomCounts.length > 0) {
        for (const entry of editing.roomCounts) {
          if (entry.roomType === '2 Bedroom' || entry.roomType === '3 Bedroom') {
            nextCounts[entry.roomType] = entry.count;
          }
        }
      } else {
        const rt: RoomType = editing.roomType === '3 Bedroom' ? '3 Bedroom' : '2 Bedroom';
        nextCounts[rt] = Math.max(1, editing.numRooms || 1);
      }
      setCountsByType(nextCounts);
      setCustomRateByType({ '2 Bedroom': '', '3 Bedroom': '' });
      setAdvanceAmount('');
      setAdvanceDate(today);
      setAdvanceMode('cash');
      const existingSource = editing.bookedThrough?.trim() || 'Phone call';
      setBookedThrough(existingSource === 'Phone' ? 'Phone call' : existingSource);
      setBookedThroughOther(editing.bookedThroughOther || '');
      setNotes(editing.notes || '');
    } else {
      const ci = initialCheckIn || today;
      const co = initialCheckOut && initialCheckOut > ci ? initialCheckOut : addDaysISO(ci, 1);
      const defaultType: RoomType = initialRoomType || '2 Bedroom';
      setGuestName('');
      setGuestPhone('');
      setCheckInDate(ci);
      setCheckOutDate(co);
      setCountsByType({
        '2 Bedroom': defaultType === '2 Bedroom' ? 1 : 0,
        '3 Bedroom': defaultType === '3 Bedroom' ? 1 : 0,
      });
      setCustomRateByType({ '2 Bedroom': '', '3 Bedroom': '' });
      setAdvanceAmount('');
      setAdvanceDate(today);
      setAdvanceMode('cash');
      setBookedThrough('Phone call');
      setBookedThroughOther('');
      setNotes('');
    }
  }, [open, editing, initialCheckIn, initialCheckOut, initialRoomType, today]);

  useEffect(() => {
    if (!open) return;
    let active = true;
    api
      .getRooms()
      .then((list) => {
        if (!active || list.length === 0) return;
        const next: Record<RoomType, number> = { '2 Bedroom': 2000, '3 Bedroom': 2700 };
        for (const rt of ROOM_TYPES) {
          const match = list.find((r) => r.type === rt);
          if (match && match.pricePerNight > 0) {
            next[rt] = match.pricePerNight;
          }
        }
        setBaseRatesByType(next);
      })
      .catch(() => {
        // fallback defaults already initialized
      });
    return () => {
      active = false;
    };
  }, [open]);

  useEffect(() => {
    if (!open || !checkInDate || !checkOutDate || checkOutDate <= checkInDate) {
      setRangeInfo(null);
      return;
    }
    let active = true;
    api
      .getRangeAvailability(checkInDate, checkOutDate, editing?.id)
      .then((res) => {
        if (active) setRangeInfo(res);
      })
      .catch(() => {
        if (active) setRangeInfo(null);
      });
    return () => {
      active = false;
    };
  }, [open, checkInDate, checkOutDate, editing?.id]);

  const nights =
    checkInDate && checkOutDate && checkOutDate > checkInDate
      ? Math.max(1, calculateNights(checkInDate, checkOutDate))
      : 0;

  const selectedRoomCounts: RoomTypeCount[] = ROOM_TYPES.filter(
    (t) => (countsByType[t] ?? 0) > 0,
  ).map((t) => ({ roomType: t, count: countsByType[t] }));
  const totalSelectedRooms = selectedRoomCounts.reduce((s, x) => s + x.count, 0);

  const overbookedType = selectedRoomCounts.find((entry) => {
    const avail = rangeInfo?.byType.find((x) => x.roomType === entry.roomType);
    return avail !== undefined && entry.count > avail.minAvailable;
  });
  const overbooked = Boolean(overbookedType);

  const baseNightlyTotal = selectedRoomCounts.reduce(
    (sum, entry) => sum + entry.count * (baseRatesByType[entry.roomType] ?? 0),
    0,
  );
  const baseTotal = baseNightlyTotal * Math.max(0, nights);

  const hasInvalidCustom = selectedRoomCounts.some((entry) => {
    const raw = (customRateByType[entry.roomType] ?? '').trim();
    if (raw === '') return false;
    const n = Number(raw);
    return !Number.isFinite(n) || n < 0;
  });

  const effectiveNightlyTotal = selectedRoomCounts.reduce((sum, entry) => {
    const raw = (customRateByType[entry.roomType] ?? '').trim();
    const num = raw !== '' ? Number(raw) : NaN;
    const rate =
      raw !== '' && Number.isFinite(num) && num >= 0
        ? num
        : (baseRatesByType[entry.roomType] ?? 0);
    return sum + entry.count * rate;
  }, 0);
  const effectiveTotal = effectiveNightlyTotal * Math.max(0, nights);

  const totalNum = Math.max(0, effectiveTotal);
  const advNum = editing ? editing.netAdvance : Math.max(0, Number(advanceAmount) || 0);
  const balance = Math.max(0, totalNum - advNum);

  const baseBreakdown = selectedRoomCounts
    .map((x) => `${x.count}× ${x.roomType} @ ${formatINR(baseRatesByType[x.roomType] ?? 0)}`)
    .join(' + ');

  const summaryLabel = selectedRoomCounts
    .map((x) => `${x.count}× ${x.roomType}`)
    .join(', ');

  const handleCountChange = (roomType: RoomType, raw: string) => {
    const parsed = Math.max(0, Math.min(50, Math.floor(Number(raw) || 0)));
    setCountsByType((prev) => ({ ...prev, [roomType]: parsed }));
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    const cleanedPhone = normalizePhone(guestPhone);
    if (!guestName.trim()) {
      setError('Guest name is required.');
      return;
    }
    const phoneErr = getPhoneValidationError(guestPhone, phoneCountry);
    setPhoneError(phoneErr);
    if (phoneErr) {
      setError(phoneErr);
      return;
    }
    if (!editing && checkInDate < today) {
      setError('Past dates are not allowed for new reservations (IST).');
      return;
    }
    if (!checkInDate || !checkOutDate || checkOutDate <= checkInDate) {
      setError('Check-out date must be after check-in date.');
      return;
    }
    if (totalSelectedRooms < 1) {
      setError('Select at least 1 room (2 Bedroom or 3 Bedroom).');
      return;
    }
    if (overbookedType) {
      const avail = rangeInfo?.byType.find((x) => x.roomType === overbookedType.roomType);
      setError(
        `Only ${avail?.minAvailable ?? 0} ${overbookedType.roomType} room(s) available for these dates.`,
      );
      return;
    }
    if (hasInvalidCustom) {
      setError('Custom rate per night cannot be negative.');
      return;
    }
    if (!editing && advNum > totalNum) {
      setError('Advance cannot exceed total amount.');
      return;
    }

    if (bookedThrough === 'Other' && !bookedThroughOther.trim()) {
      setError('Please specify the booking source.');
      return;
    }

    const primaryType = selectedRoomCounts[0].roomType;
    setSaving(true);
    try {
      if (editing) {
        const updated = await api.updateReservation(editing.id, {
          guestName: guestName.trim(),
          guestPhone: cleanedPhone,
          checkInDate,
          checkOutDate,
          roomCounts: selectedRoomCounts,
          roomType: primaryType,
          numRooms: totalSelectedRooms,
          agreedTotal: totalNum,
          bookedThrough,
          bookedThroughOther: bookedThrough === 'Other' ? bookedThroughOther.trim() : undefined,
          notes: notes.trim() || undefined,
        });
        showToast(`Reservation ${updated.bookingCode} updated (${summaryLabel}).`, 'success');
      } else {
        const created = await api.createReservation({
          guestName: guestName.trim(),
          guestPhone: cleanedPhone,
          checkInDate,
          checkOutDate,
          roomCounts: selectedRoomCounts,
          roomType: primaryType,
          numRooms: totalSelectedRooms,
          agreedTotal: totalNum,
          bookedThrough,
          bookedThroughOther: bookedThrough === 'Other' ? bookedThroughOther.trim() : undefined,
          advanceAmount: advNum > 0 ? advNum : undefined,
          advanceDate: advNum > 0 ? advanceDate : undefined,
          advanceMode: advNum > 0 ? advanceMode : undefined,
          notes: notes.trim() || undefined,
        });
        showToast(
          `Reservation ${created.bookingCode} saved (${summaryLabel}). No room numbers assigned yet.`,
          'success',
        );
      }
      onSaved();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to save reservation.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={() => !saving && onClose()}
      title={editing ? `Edit Reservation — ${editing.bookingCode}` : 'New Reservation (Phone Call)'}
      description="Stores counts per room type only — specific room numbers are assigned at Check in."
      maxWidthClass="max-w-lg"
    >
      <form onSubmit={handleSubmit} className="space-y-4" noValidate>
        {error && <ErrorBanner message={error} />}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Input
            label="Guest Name"
            placeholder="Full name"
            value={guestName}
            onChange={(e) => setGuestName(e.target.value)}
            required
          />
          <PhoneInput
            id="res-phone"
            label="Phone Number"
            value={guestPhone}
            onChange={(val, c) => {
              setGuestPhone(val);
              setPhoneCountry(c);
              if (phoneError) setPhoneError(null);
            }}
            onCountryChange={setPhoneCountry}
            error={phoneError}
            enableGuestAutocomplete
            onSelectGuest={(found) => {
              setGuestName(found.name);
            }}
            required
          />
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <DateInput
            label="Check-in Date"
            value={checkInDate}
            min={editing ? undefined : today}
            onChange={(next) => {
              setCheckInDate(next);
              if (next && checkOutDate && next >= checkOutDate) {
                setCheckOutDate(addDaysISO(next, 1));
              }
            }}
            required
          />
          <DateInput
            label="Check-out Date"
            value={checkOutDate}
            min={checkInDate ? addDaysISO(checkInDate, 1) : undefined}
            onChange={setCheckOutDate}
            required
          />
        </div>

        {/* Multi-type room counts */}
        <div className="space-y-2.5 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-700">
              Rooms by Type (count only)<span className="ml-0.5 text-rose-600">*</span>
            </span>
            <Badge tone={totalSelectedRooms > 0 ? 'teal' : 'rose'}>
              {totalSelectedRooms} {totalSelectedRooms === 1 ? 'room' : 'rooms'} total
            </Badge>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {ROOM_TYPES.map((rt) => {
              const avail = rangeInfo?.byType.find((x) => x.roomType === rt);
              const val = countsByType[rt] ?? 0;
              const isOver = avail !== undefined && val > avail.minAvailable;
              return (
                <div
                  key={rt}
                  className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2"
                >
                  <div>
                    <p className="text-sm font-semibold text-slate-900">{rt}</p>
                    {avail && nights > 0 && (() => {
                      const reasons: string[] = [];
                      if (avail.maxOccupied > 0) reasons.push(`${avail.maxOccupied} occ`);
                      if (avail.maxReserved > 0) reasons.push(`${avail.maxReserved} res`);
                      if ((avail.maxMaintenance ?? 0) > 0) {
                        reasons.push(`${avail.maxMaintenance} maint.`);
                      }
                      const depCount = avail.checkingOutOnCheckIn ?? 0;
                      const allDayCount = avail.availableAllDay ?? Math.max(0, avail.minAvailable - depCount);
                      const coTime = avail.latestCheckOutTime || '11:00';
                      return (
                        <div className="space-y-0.5">
                          <p className={`text-[11px] tabular-nums ${isOver ? 'font-semibold text-rose-700' : 'text-slate-500'}`}>
                            {avail.minAvailable} / {avail.total} free
                            {reasons.length > 0 ? ` (${reasons.join(' · ')})` : ''}
                          </p>
                          {depCount > 0 && (
                            <p className="text-[10px] font-medium tabular-nums text-amber-800">
                              {allDayCount} all day · {depCount} after {coTime}
                            </p>
                          )}
                        </div>
                      );
                    })()}
                  </div>
                  <input
                    type="number"
                    min="0"
                    max="50"
                    aria-label={`${rt} count`}
                    value={val}
                    onChange={(e) => handleCountChange(rt, e.target.value)}
                    className="h-9 w-16 rounded-lg border border-slate-300 bg-white px-2 text-center text-sm font-semibold tabular-nums text-slate-900 focus:border-teal-600 focus:outline-none"
                  />
                </div>
              );
            })}
          </div>
          {rangeInfo && nights > 0 && (() => {
            const departingTypes = rangeInfo.byType.filter(
              (x) => (x.checkingOutOnCheckIn ?? 0) > 0,
            );
            if (departingTypes.length === 0) return null;
            return (
              <div className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-[11px] text-amber-950">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-700" />
                <div className="space-y-0.5">
                  <p className="font-semibold">
                    Check-out notice for {formatDateDDMMYYYY(checkInDate)}
                  </p>
                  {departingTypes.map((dt) => {
                    const dep = dt.checkingOutOnCheckIn ?? 0;
                    const allDay = dt.availableAllDay ?? Math.max(0, dt.minAvailable - dep);
                    const coTime = dt.latestCheckOutTime || '11:00';
                    const rmLabel =
                      dt.departingRoomNumbers && dt.departingRoomNumbers.length > 0
                        ? ` (Room ${dt.departingRoomNumbers.join(', ')})`
                        : '';
                    return (
                      <p key={dt.roomType} className="leading-snug text-amber-900">
                        <strong>{dt.roomType}:</strong> {dep}{' '}
                        {dep === 1 ? 'room is' : 'rooms are'} booked until{' '}
                        <strong>{coTime}</strong>
                        {rmLabel}. Only <strong>{allDay}</strong>{' '}
                        {allDay === 1 ? 'is' : 'are'} free for the full day — you can reserve the{' '}
                        {dep === 1 ? 'remaining room' : `other ${dep} rooms`} for arrival{' '}
                        <strong>after {coTime} only</strong>.
                      </p>
                    );
                  })}
                </div>
              </div>
            );
          })()}
        </div>

        <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div>
              <p className="text-xs font-semibold text-slate-700">Base Amount</p>
              <p className="text-[11px] tabular-nums text-slate-500">
                {totalSelectedRooms > 0 && nights > 0
                  ? `${baseBreakdown} × ${nights} ${nights === 1 ? 'night' : 'nights'}`
                  : 'Select dates and room count'}
              </p>
            </div>
            <p className="text-lg font-bold tabular-nums text-slate-900">
              {formatINR(baseTotal, true)}
            </p>
          </div>

          {selectedRoomCounts.length > 0 && (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {selectedRoomCounts.map((entry) => {
                const defaultRate = baseRatesByType[entry.roomType] ?? 0;
                const raw = (customRateByType[entry.roomType] ?? '').trim();
                const parsed = raw !== '' ? Number(raw) : NaN;
                const appliedRate =
                  raw !== '' && Number.isFinite(parsed) && parsed >= 0 ? parsed : defaultRate;
                const typeSubtotal = entry.count * appliedRate * Math.max(0, nights);

                return (
                  <div
                    key={entry.roomType}
                    className="space-y-1.5 rounded-lg border border-slate-200 bg-white p-2.5"
                  >
                    <Input
                      label={`${entry.roomType} Custom / Night (₹)`}
                      type="number"
                      min="0"
                      step="1"
                      placeholder={String(defaultRate)}
                      value={customRateByType[entry.roomType] ?? ''}
                      onChange={(e) =>
                        setCustomRateByType((prev) => ({
                          ...prev,
                          [entry.roomType]: e.target.value,
                        }))
                      }
                      className="tabular-nums"
                    />
                    <p className="text-[11px] tabular-nums text-slate-500">
                      {entry.count} × {formatINR(appliedRate)} × {nights}d ={' '}
                      <strong className="text-slate-800">{formatINR(typeSubtotal)}</strong>
                    </p>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {!editing && (
          <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
            <p className="text-xs font-semibold text-slate-700">Optional Advance Received</p>
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
              <Input
                label="Amount (₹)"
                type="number"
                min="0"
                step="1"
                placeholder="0"
                value={advanceAmount}
                onChange={(e) => setAdvanceAmount(e.target.value)}
                className="tabular-nums"
              />
              <DateInput label="Date" value={advanceDate} onChange={setAdvanceDate} />
              <div className="space-y-1.5">
                <label htmlFor="res-adv-mode" className="block text-sm font-medium text-slate-700">
                  Mode
                </label>
                <select
                  id="res-adv-mode"
                  value={advanceMode}
                  onChange={(e) => setAdvanceMode(e.target.value as PaymentMode)}
                  className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-2.5 text-sm focus:border-teal-600 focus:outline-none"
                >
                  {PAYMENT_MODES.map((m) => (
                    <option key={m} value={m}>
                      {PAYMENT_MODE_LABELS[m]}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>
        )}

        <div className="flex items-center justify-between rounded-xl border border-teal-200 bg-teal-50/60 px-4 py-3 text-sm">
          <span className="text-teal-900">
            Balance ({formatINR(totalNum)} − {formatINR(advNum)} advance)
          </span>
          <span className="text-base font-bold tabular-nums text-teal-900">
            {formatINR(balance, true)}
          </span>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="res-src" className="block text-sm font-medium text-slate-700">
              Booked Through
            </label>
            <select
              id="res-src"
              value={bookedThrough}
              onChange={(e) => setBookedThrough(e.target.value)}
              className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm focus:border-teal-600 focus:outline-none"
            >
              {RESERVATION_BOOKING_SOURCES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </div>
          {bookedThrough === 'Other' && (
            <Input
              label="Specify Source"
              placeholder="e.g. Travel agent"
              value={bookedThroughOther}
              onChange={(e) => setBookedThroughOther(e.target.value)}
              required
            />
          )}
        </div>

        <Input
          label="Notes (optional)"
          placeholder="Special request, arrival time..."
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
        />

        <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button type="submit" isLoading={saving} disabled={overbooked || totalSelectedRooms < 1}>
            Save Reservation
          </Button>
        </div>
      </form>
    </Modal>
  );
}
