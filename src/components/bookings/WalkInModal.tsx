import { useCallback, useEffect, useMemo, useRef, useState, type ChangeEvent, type FormEvent } from 'react';
import {
  AlertTriangle,
  BedDouble,
  Camera,
  Check,
  Loader2,
  ScanLine,
  ShieldCheck,
  UserRoundCheck,
  X,
} from 'lucide-react';
import { api } from '../../services/api';
import { useToast } from '../../context/ToastContext';
import {
  DEFAULT_BOOKING_SOURCES,
  FLOOR_ORDER,
  PAYMENT_MODE_LABELS,
  type Booking,
  type BookingType,
  type Gender,
  type Guest,
  type IdAutofillFieldSource,
  type IdAutofillSource,
  type PaymentMode,
  type Room,
  type WalkInRoomTypeMeta,
  type WalkInRoomTypeTotals,
} from '../../types';
import { env } from '../../config/env';
import { computeBillAmounts } from '../../utils/billing';
import { formatINR } from '../../utils/currency';
import { addDaysISO, calculateNights, formatDateDDMMYYYY, getNowTimeIST, getTodayIST } from '../../utils/dates';
import { getPhoneValidationError, isValidHHMM, isValidPhone, normalizePhone, type CountryCode } from '../../utils/validation';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { DateInput } from '../ui/DateInput';
import { ErrorBanner } from '../ui/ErrorBanner';
import { Input } from '../ui/Input';
import { Modal } from '../ui/Modal';
import { PhoneInput } from '../ui/PhoneInput';

interface QueuedPhoto {
  id: string;
  file: File;
  previewUrl: string;
}

interface WalkInModalProps {
  open: boolean;
  onClose: () => void;
  onSaved: (bookingId?: string) => void;
  bookingSources: string[];
  defaultTaxRate?: number;
  /** When set, opens prefilled to convert a phone Reservation into a checked-in Walk-in. */
  checkInReservation?: Booking | null;
  initialCheckIn?: string;
  initialCheckOut?: string;
  /** Optional room IDs to preselect when opening from a Free key tag. */
  initialRoomIds?: string[];
}

export function WalkInModal({
  open,
  onClose,
  onSaved,
  bookingSources,
  defaultTaxRate = env.defaultTaxRate,
  checkInReservation,
  initialCheckIn,
  initialCheckOut,
  initialRoomIds,
}: WalkInModalProps) {
  const { showToast } = useToast();
  const today = getTodayIST();

  const isCheckIn = Boolean(checkInReservation);
  const sources = useMemo(() => {
    const base = bookingSources.length > 0 ? bookingSources : DEFAULT_BOOKING_SOURCES;
    const required = isCheckIn
      ? ['Phone call', 'MakeMyTrip', 'Goibibo', 'Agoda', 'Booking.com']
      : ['Walk-in', 'MakeMyTrip', 'Goibibo', 'Agoda', 'Booking.com'];
    const excluded = isCheckIn ? 'walk-in' : 'phone call';
    const merged: string[] = [];
    for (const item of [...required, ...base, 'Other']) {
      const clean = item.trim();
      if (!clean) continue;
      if (clean.toLowerCase() === excluded) continue;
      if (!merged.some((x) => x.toLowerCase() === clean.toLowerCase())) {
        merged.push(clean);
      }
    }
    return merged;
  }, [bookingSources, isCheckIn]);
  const initialRoomIdsKey = initialRoomIds ? initialRoomIds.join(',') : '';

  const [bookingDate, setBookingDate] = useState(today);
  const [guestPhone, setGuestPhone] = useState('');
  const [phoneCountry, setPhoneCountry] = useState<CountryCode>('IN');
  const [phoneError, setPhoneError] = useState<string | null>(null);
  const [guestName, setGuestName] = useState('');
  const [guestAddress, setGuestAddress] = useState('');
  const [guestGstin, setGuestGstin] = useState('');
  const [gender, setGender] = useState<Gender>('not_specified');
  const [numPersons, setNumPersons] = useState('1');
  const [bookingType, setBookingType] = useState<BookingType>('billing');
  const [nonChargeableReason, setNonChargeableReason] = useState('');
  const [idChecked, setIdChecked] = useState(false);
  const [advanceAmount, setAdvanceAmount] = useState('');
  const [advanceDate, setAdvanceDate] = useState(today);
  const [advanceMode, setAdvanceMode] = useState<PaymentMode>('cash');
  const [notes, setNotes] = useState('');

  const [checkInDate, setCheckInDate] = useState(today);
  const [checkInTime, setCheckInTime] = useState(() => getNowTimeIST());
  const [daysInput, setDaysInput] = useState('1');
  const [checkOutDate, setCheckOutDate] = useState(addDaysISO(today, 1));
  const [checkOutTime, setCheckOutTime] = useState('11:00');
  const [selectedRoomIds, setSelectedRoomIds] = useState<string[]>([]);
  // Dynamic per-room-type custom nightly rate (one box per selected room type: 2 Bedroom / 3 Bedroom)
  const [rateByType, setRateByType] = useState<Record<string, string>>({});

  const [bookedThrough, setBookedThrough] = useState('Walk-in');
  const [bookedThroughOther, setBookedThroughOther] = useState('');

  // Unified multi-photo offline Aadhaar QR + RapidOCR queue
  const photoInputRef = useRef<HTMLInputElement>(null);
  const [photoQueue, setPhotoQueue] = useState<QueuedPhoto[]>([]);
  const photoQueueRef = useRef<QueuedPhoto[]>([]);
  photoQueueRef.current = photoQueue;

  const [scanConsent, setScanConsent] = useState(false);
  const [scanningId, setScanningId] = useState(false);
  const [scanError, setScanError] = useState<string | null>(null);
  const [scanSource, setScanSource] = useState<IdAutofillSource | null>(null);
  const [scanMessage, setScanMessage] = useState<string | null>(null);
  const [scanConflictReason, setScanConflictReason] = useState<string | null>(null);
  const [nameFieldSource, setNameFieldSource] = useState<IdAutofillFieldSource>(null);
  const [addressFieldSource, setAddressFieldSource] = useState<IdAutofillFieldSource>(null);
  const [genderFieldSource, setGenderFieldSource] = useState<IdAutofillFieldSource>(null);

  const [availableRooms, setAvailableRooms] = useState<Room[]>([]);
  const [roomTypeMeta, setRoomTypeMeta] = useState<WalkInRoomTypeMeta[]>([]);
  const [roomTotals, setRoomTotals] = useState<WalkInRoomTypeTotals | null>(null);
  const [roomLimitError, setRoomLimitError] = useState<string | null>(null);
  const [loadingRooms, setLoadingRooms] = useState(false);

  const [lookingUpGuest, setLookingUpGuest] = useState(false);
  const [lookingUpGstin, setLookingUpGstin] = useState(false);
  const [returningGuest, setReturningGuest] = useState<Guest | null>(null);
  const lastLookedUpRef = useRef('');
  const lastLookedUpGstinRef = useRef('');

  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const clearPhotos = useCallback(() => {
    for (const item of photoQueueRef.current) {
      URL.revokeObjectURL(item.previewUrl);
    }
    setPhotoQueue([]);
    setScanSource(null);
    setScanMessage(null);
    setScanError(null);
    setScanConflictReason(null);
  }, []);

  useEffect(() => {
    return () => {
      for (const item of photoQueueRef.current) {
        URL.revokeObjectURL(item.previewUrl);
      }
    };
  }, []);

  useEffect(() => {
    if (!open) return;
    clearPhotos();
    setError(null);
    setRoomLimitError(null);
    setScanConsent(false);
    setNameFieldSource(null);
    setAddressFieldSource(null);
    setGenderFieldSource(null);
    setReturningGuest(null);
    lastLookedUpRef.current = '';
    lastLookedUpGstinRef.current = '';

    if (checkInReservation) {
      setBookingDate(checkInReservation.bookingDate || today);
      setGuestPhone(checkInReservation.guestPhone);
      setGuestName(checkInReservation.guestName);
      setGuestAddress(checkInReservation.guestAddress || '');
      setGuestGstin(checkInReservation.guestGstin || '');
      setGender(checkInReservation.gender || 'not_specified');
      setNumPersons(String(checkInReservation.numPersons || checkInReservation.numRooms || 1));
      setBookingType('billing');
      setNonChargeableReason('');
      setIdChecked(Boolean(checkInReservation.idChecked));
      setAdvanceAmount('');
      setAdvanceDate(today);
      setAdvanceMode('cash');
      setNotes(checkInReservation.notes || '');
      const ci = checkInReservation.checkInDate;
      const co = checkInReservation.checkOutDate;
      setCheckInDate(ci);
      setCheckInTime(checkInReservation.checkInTime || getNowTimeIST());
      setCheckOutDate(co);
      setCheckOutTime(checkInReservation.checkOutTime || '11:00');
      setDaysInput(String(Math.max(1, calculateNights(ci, co))));
      setSelectedRoomIds(checkInReservation.roomIds ?? []);
      setRateByType({});
      const incomingSource = (checkInReservation.bookedThrough || '').trim();
      setBookedThrough(!incomingSource || incomingSource === 'Phone' ? 'Phone call' : incomingSource);
      setBookedThroughOther(checkInReservation.bookedThroughOther || '');
    } else {
      const ci = initialCheckIn || today;
      const co = initialCheckOut && initialCheckOut > ci ? initialCheckOut : addDaysISO(ci, 1);
      const initialDays = Math.max(1, calculateNights(ci, co));
      setBookingDate(today);
      setGuestPhone('');
      setGuestName('');
      setGuestAddress('');
      setGuestGstin('');
      setGender('not_specified');
      setNumPersons('1');
      setBookingType('billing');
      setNonChargeableReason('');
      setIdChecked(false);
      setAdvanceAmount('');
      setAdvanceDate(today);
      setAdvanceMode('cash');
      setNotes('');
      setCheckInDate(ci);
      setCheckInTime(getNowTimeIST());
      setDaysInput(String(initialDays));
      setCheckOutDate(addDaysISO(ci, initialDays));
      setCheckOutTime('11:00');
      setSelectedRoomIds(initialRoomIds && initialRoomIds.length > 0 ? initialRoomIds : []);
      setRateByType({});
      setBookedThrough(sources.includes('Walk-in') ? 'Walk-in' : sources[0]);
      setBookedThroughOther('');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, checkInReservation?.id, initialCheckIn, initialCheckOut, initialRoomIdsKey, today, clearPhotos]);

  const validDateRange = Boolean(checkInDate && checkOutDate && checkOutDate > checkInDate);
  const numDays = validDateRange ? Math.max(1, calculateNights(checkInDate, checkOutDate)) : 0;

  useEffect(() => {
    if (!open || !validDateRange) {
      setAvailableRooms([]);
      return;
    }
    let active = true;
    setLoadingRooms(true);
    api
      .getWalkInSelectableRooms(checkInDate, checkOutDate, checkInReservation?.id)
      .then((res) => {
        if (!active) return;
        setAvailableRooms(res.rooms);
        setRoomTypeMeta(res.byType);
        setRoomTotals(
          res.totals ?? {
            totalFree: res.byType.reduce((s, m) => s + m.totalFree, 0),
            heldForReservations: res.byType.reduce((s, m) => s + m.heldForReservations, 0),
            selectableCount: res.byType.reduce((s, m) => s + m.selectableCount, 0),
          },
        );
        setRoomLimitError(null);
        setSelectedRoomIds((prev) => prev.filter((id) => res.rooms.some((r) => r.id === id)));
      })
      .catch(() => {
        if (active) {
          setAvailableRooms([]);
          setRoomTypeMeta([]);
          setRoomTotals(null);
        }
      })
      .finally(() => {
        if (active) setLoadingRooms(false);
      });
    return () => {
      active = false;
    };
  }, [open, checkInDate, checkOutDate, validDateRange, checkInReservation?.id]);

  // Returning guest lookup
  const triggerLookup = useCallback(
    async (raw: string) => {
      const normalized = normalizePhone(raw);
      if (!isValidPhone(normalized, phoneCountry) || normalized === lastLookedUpRef.current) return;
      lastLookedUpRef.current = normalized;
      setLookingUpGuest(true);
      try {
        const found = await api.lookupGuestByPhone(normalized);
        if (found) {
          setReturningGuest(found);
          setGuestName((prev) => prev || found.name);
          setGuestAddress((prev) => prev || (found.address ?? ''));
          setGuestGstin((prev) => prev || (found.gstin ?? ''));
          if (found.gender && found.gender !== 'not_specified') {
            setGender((prev) => (prev === 'not_specified' ? found.gender! : prev));
          }
        } else {
          setReturningGuest(null);
        }
      } catch {
        // non-blocking
      } finally {
        setLookingUpGuest(false);
      }
    },
    [phoneCountry],
  );

  useEffect(() => {
    if (!open) return;
    const t = window.setTimeout(() => void triggerLookup(guestPhone), 250);
    return () => window.clearTimeout(t);
  }, [open, guestPhone, triggerLookup]);

  // Returning guest lookup by GSTIN
  const triggerGstinLookup = useCallback(async (raw: string) => {
    const norm = raw.replace(/\s+/g, '').toUpperCase();
    if (norm.length < 10 || norm === lastLookedUpGstinRef.current) return;
    lastLookedUpGstinRef.current = norm;
    setLookingUpGstin(true);
    try {
      const found = await api.lookupGuestByGstin(norm);
      if (found) {
        setReturningGuest(found);
        lastLookedUpRef.current = normalizePhone(found.phone);
        setGuestPhone(found.phone);
        setGuestName(found.name);
        setGuestAddress(found.address ?? '');
        if (found.gender && found.gender !== 'not_specified') {
          setGender(found.gender);
        }
      }
    } catch {
      // non-blocking
    } finally {
      setLookingUpGstin(false);
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    const t = window.setTimeout(() => void triggerGstinLookup(guestGstin), 300);
    return () => window.clearTimeout(t);
  }, [open, guestGstin, triggerGstinLookup]);

  const toggleRoom = (roomId: string) => {
    setRoomLimitError(null);
    setSelectedRoomIds((prev) => {
      if (prev.includes(roomId)) {
        return prev.filter((id) => id !== roomId);
      }
      const target = availableRooms.find((r) => r.id === roomId);
      if (!target) return prev;
      const meta = roomTypeMeta.find((m) => m.roomType === target.type);
      if (meta) {
        const selectedOfType = prev.filter((id) => {
          const r = availableRooms.find((x) => x.id === id);
          return r?.type === target.type;
        }).length;
        if (selectedOfType >= meta.selectableCount) {
          const held = meta.heldForReservations;
          const msg =
            held > 0
              ? `${held} ${target.type} ${held === 1 ? 'room is' : 'rooms are'} reserved for these dates. You can select only ${meta.selectableCount}.`
              : `Only ${meta.selectableCount} ${target.type} ${meta.selectableCount === 1 ? 'room is' : 'rooms are'} free for these dates.`;
          setRoomLimitError(msg);
          return prev;
        }
      }
      return [...prev, roomId];
    });
  };

  const runScan = async (items: QueuedPhoto[]) => {
    setScanError(null);
    setScanMessage(null);
    setScanSource(null);
    setScanConflictReason(null);
    if (!scanConsent) {
      setScanError('Please tick the guest consent box before scanning ID photos.');
      return;
    }
    if (items.length === 0) return;

    setScanningId(true);
    try {
      const extracted = await api.extractIdAutofill({
        files: items.map((i) => i.file),
        consent: true,
      });
      if (extracted.conflict) {
        setScanSource('none');
        setScanConflictReason(
          extracted.conflictReason || 'Photos may belong to different cards. Not merged.',
        );
        return;
      }
      setScanSource(extracted.source);
      if (extracted.name) {
        setGuestName(extracted.name);
        setNameFieldSource(extracted.fieldSources?.name ?? null);
      }
      if (extracted.address) {
        setGuestAddress(extracted.address);
        setAddressFieldSource(extracted.fieldSources?.address ?? null);
      }
      if (extracted.gender) {
        setGender(extracted.gender);
        setGenderFieldSource(extracted.fieldSources?.gender ?? null);
      }
      if (extracted.source === 'none' || (!extracted.name && !extracted.address && !extracted.gender)) {
        setScanMessage('Could not read details confidently. Enter details manually below.');
      } else {
        const hasOcr =
          extracted.fieldSources?.name === 'ocr' ||
          extracted.fieldSources?.address === 'ocr' ||
          extracted.fieldSources?.gender === 'ocr';
        setScanMessage(
          hasOcr
            ? 'Draft filled — please check OCR-filled fields before saving.'
            : 'Draft filled from QR code. Review before saving (signature not checked).',
        );
      }
    } catch (err) {
      setScanError(
        err instanceof Error ? err.message : 'Could not read details. Enter manually.',
      );
    } finally {
      setScanningId(false);
    }
  };

  const addPhotos = (e: ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(e.target.files ?? []);
    e.target.value = '';
    const valid = picked.filter(
      (f) => /\.(jpe?g|png)$/i.test(f.name) || f.type === 'image/jpeg' || f.type === 'image/png',
    );
    if (valid.length === 0) {
      setScanError('Only JPG and PNG photos are allowed.');
      return;
    }
    const additions: QueuedPhoto[] = valid.map((file, idx) => ({
      id: `${Date.now()}-${idx}`,
      file,
      previewUrl: URL.createObjectURL(file),
    }));
    const nextQueue = [...photoQueueRef.current, ...additions].slice(0, 10);
    setPhotoQueue(nextQueue);
    if (scanConsent) void runScan(nextQueue);
  };

  const removePhoto = (id: string) => {
    const target = photoQueue.find((p) => p.id === id);
    if (target) URL.revokeObjectURL(target.previewUrl);
    setPhotoQueue((prev) => prev.filter((p) => p.id !== id));
  };

  const selectedRooms = useMemo(
    () => availableRooms.filter((r) => selectedRoomIds.includes(r.id)),
    [availableRooms, selectedRoomIds],
  );
  // Group selected rooms by type so custom rate boxes appear dynamically per selected room type
  const selectedTypeGroups = useMemo(() => {
    const map = new Map<string, Room[]>();
    for (const r of selectedRooms) {
      const list = map.get(r.type) ?? [];
      list.push(r);
      map.set(r.type, list);
    }
    return Array.from(map.entries()).sort(([a], [b]) => a.localeCompare(b));
  }, [selectedRooms]);

  const pricePerNightByType = useMemo(() => {
    const out: Record<string, number> = {};
    for (const [rtype] of selectedTypeGroups) {
      const raw = (rateByType[rtype] ?? '').trim();
      const num = Number(raw);
      if (raw !== '' && Number.isFinite(num) && num > 0) {
        out[rtype] = num;
      }
    }
    return out;
  }, [selectedTypeGroups, rateByType]);

  const effectiveNightly = selectedRooms.reduce(
    (sum, r) => sum + (pricePerNightByType[r.type] ?? r.pricePerNight),
    0,
  );
  const parsedOverride =
    Object.keys(pricePerNightByType).length > 0 ? effectiveNightly : undefined;
  const isNc = bookingType === 'non_bill' || bookingType === 'non_chargeable';
  const preview = computeBillAmounts({
    nights: Math.max(1, numDays),
    roomPricePerNight: effectiveNightly,
    extraCharges: [],
    discount: 0,
    taxRate: isNc ? 0 : defaultTaxRate,
  });
  const parsedWalkInAdvance = !isCheckIn && !isNc
    ? Math.max(0, Number(advanceAmount === '' ? '0' : advanceAmount) || 0)
    : 0;
  const advanceCredit = isCheckIn ? (checkInReservation?.netAdvance ?? 0) : parsedWalkInAdvance;
  const balanceAfterAdvance = Math.max(0, preview.totalAmount - advanceCredit);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setRoomLimitError(null);
    const cleanedPhone = normalizePhone(guestPhone);
    const persons = Math.max(1, Math.floor(Number(numPersons) || 1));

    const phoneErr = getPhoneValidationError(guestPhone, phoneCountry);
    setPhoneError(phoneErr);
    if (phoneErr) {
      setError(phoneErr);
      return;
    }
    if (!guestName.trim()) {
      setError('Guest name is required.');
      return;
    }
    if (!validDateRange) {
      setError('Check-out date must be after check-in date.');
      return;
    }
    if (!isValidHHMM(checkInTime) || !isValidHHMM(checkOutTime)) {
      setError('Enter valid HH:MM times.');
      return;
    }
    if (isCheckIn && bookedThrough === 'Other' && !bookedThroughOther.trim()) {
      setError("Specify the booking website when choosing 'Other'.");
      return;
    }
    if (selectedRoomIds.length === 0) {
      setError('Select at least one free room.');
      return;
    }
    if (!idChecked) {
      setError('Please check the guest ID and tick "ID checked at front desk" before confirming.');
      return;
    }
    if (!isCheckIn && !isNc && advanceAmount.trim() !== '') {
      const advVal = Number(advanceAmount);
      if (!Number.isFinite(advVal) || advVal < 0) {
        setError('Advance amount cannot be negative.');
        return;
      }
      if (advVal > preview.totalAmount) {
        setError('Advance amount cannot exceed the total bill amount.');
        return;
      }
    }

    setSaving(true);
    try {
      if (checkInReservation) {
        const checkedIn = await api.checkInBooking(checkInReservation.id, {
          bookingDate,
          guestName: guestName.trim(),
          guestPhone: cleanedPhone,
          guestAddress: guestAddress.trim() || undefined,
          guestGstin: guestGstin.trim() ? guestGstin.trim().toUpperCase() : undefined,
          gender,
          numPersons: persons,
          idChecked,
          roomIds: selectedRoomIds,
          checkInDate,
          checkInTime,
          checkOutDate,
          checkOutTime,
          bookedThrough,
          bookedThroughOther: bookedThrough === 'Other' ? bookedThroughOther.trim() : undefined,
          bookingType,
          nonChargeableReason: isNc ? nonChargeableReason.trim() : undefined,
          pricePerNightOverride: parsedOverride,
          pricePerNightByType:
            Object.keys(pricePerNightByType).length > 0 ? pricePerNightByType : undefined,
          notes: notes.trim() || undefined,
        });
        showToast(
          `Checked in ${checkedIn.guestName} (${checkedIn.roomNumber})${
            advanceCredit > 0 ? ` — ${formatINR(advanceCredit)} advance deducted on bill.` : '.'
          }`,
          'success',
        );
        clearPhotos();
        onSaved(checkedIn.id);
        onClose();
      } else {
        const res = await api.createBooking({
          bookingDate,
          guestName: guestName.trim(),
          guestPhone: cleanedPhone,
          guestAddress: guestAddress.trim() || undefined,
          guestGstin: guestGstin.trim() ? guestGstin.trim().toUpperCase() : undefined,
          gender,
          numPersons: persons,
          idChecked,
          roomIds: selectedRoomIds,
          checkInDate,
          checkInTime,
          checkOutDate,
          checkOutTime,
          bookedThrough: 'Walk-in',
          bookedThroughOther: undefined,
          bookingType,
          nonChargeableReason: isNc ? nonChargeableReason.trim() : undefined,
          pricePerNightOverride: parsedOverride,
          pricePerNightByType:
            Object.keys(pricePerNightByType).length > 0 ? pricePerNightByType : undefined,
          advanceAmount:
            !isNc && parsedWalkInAdvance > 0 ? parsedWalkInAdvance : undefined,
          advanceDate: !isNc && parsedWalkInAdvance > 0 ? advanceDate : undefined,
          advanceMode: !isNc && parsedWalkInAdvance > 0 ? advanceMode : undefined,
          notes: notes.trim() || undefined,
        });
        showToast(
          `Walk-in ${res.booking.bookingCode} saved (Bill ${res.bill.invoiceNumber})${
            !isNc && parsedWalkInAdvance > 0
              ? ` — ${formatINR(parsedWalkInAdvance)} advance recorded.`
              : '.'
          }`,
          'success',
        );
        clearPhotos();
        onSaved(res.booking.id);
        onClose();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to save booking.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={() => !saving && onClose()}
      title={
        isCheckIn
          ? `Check In Reservation — ${checkInReservation?.bookingCode}`
          : 'New Walk-in Booking'
      }
      description={
        isCheckIn
          ? `Assign ${checkInReservation?.numRooms}× ${checkInReservation?.roomType} room(s) and complete guest details. Advance held: ${formatINR(advanceCredit)}.`
          : 'Assign one or more free room numbers immediately. Optional offline ID autofill supported.'
      }
      maxWidthClass="max-w-3xl"
    >
      <form onSubmit={handleSubmit} className="space-y-4" noValidate>
        {error && <ErrorBanner message={error} />}

        {/* Offline ID Autofill */}
        <div className="rounded-xl border border-teal-200/80 bg-teal-50/40 p-3.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-teal-900">
              <ShieldCheck className="h-4 w-4 text-teal-700" />
              ID Photo Autofill (Optional · Offline QR + RapidOCR)
            </span>
            {scanningId && (
              <span className="inline-flex items-center gap-1 text-xs text-teal-800">
                <Loader2 className="h-3.5 w-3.5 animate-spin" /> Scanning...
              </span>
            )}
            {!scanningId && scanSource === 'qr' && <Badge tone="teal">Source: QR</Badge>}
            {!scanningId && scanSource === 'ocr' && <Badge tone="blue">Source: OCR</Badge>}
          </div>

          <label className="mt-2 flex cursor-pointer items-start gap-2 text-[11px] text-slate-700">
            <input
              type="checkbox"
              checked={scanConsent}
              onChange={(e) => setScanConsent(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded accent-teal-700"
            />
            <span>
              Guest consents to a one-time offline scan for name, address &amp; gender only. Photos,
              raw QR, OCR text &amp; Aadhaar numbers are never saved or logged.
            </span>
          </label>

          <input
            ref={photoInputRef}
            id="walkin-id-photos"
            type="file"
            accept=".jpg,.jpeg,.png,image/jpeg,image/png"
            multiple
            disabled={!scanConsent || scanningId}
            onChange={addPhotos}
            className="sr-only"
          />

          <div className="mt-2.5 flex flex-wrap items-center gap-2">
            <label
              htmlFor="walkin-id-photos"
              className={`inline-flex min-h-8 items-center gap-1.5 rounded-lg px-3 text-xs font-semibold ${
                !scanConsent || scanningId
                  ? 'cursor-not-allowed bg-slate-200 text-slate-500'
                  : 'cursor-pointer bg-teal-700 text-white hover:bg-teal-800'
              }`}
            >
              <Camera className="h-3.5 w-3.5" />
              {photoQueue.length > 0 ? 'Add More Photos' : 'Upload / Capture (JPG/PNG)'}
            </label>
            {photoQueue.length > 0 && (
              <Button
                size="sm"
                variant="secondary"
                isLoading={scanningId}
                disabled={!scanConsent}
                onClick={() => void runScan(photoQueue)}
              >
                <ScanLine className="h-3.5 w-3.5" /> Scan ({photoQueue.length})
              </Button>
            )}
          </div>

          {photoQueue.length > 0 && (
            <div className="mt-2.5 flex flex-wrap gap-2">
              {photoQueue.map((p) => (
                <div key={p.id} className="relative h-14 w-16 overflow-hidden rounded border border-slate-200">
                  <img src={p.previewUrl} alt="ID preview" className="h-full w-full object-cover" />
                  <button
                    type="button"
                    onClick={() => removePhoto(p.id)}
                    className="absolute top-0.5 right-0.5 rounded-full bg-slate-900/75 p-0.5 text-white"
                    aria-label="Remove photo"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </div>
              ))}
            </div>
          )}

          {scanConflictReason && (
            <div className="mt-2 flex items-start gap-1.5 rounded-lg bg-amber-50 p-2 text-xs text-amber-900 ring-1 ring-amber-300">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
              <span>{scanConflictReason}</span>
            </div>
          )}
          {scanMessage && <p className="mt-2 text-xs font-medium text-teal-900">{scanMessage}</p>}
          {scanError && <p className="mt-2 text-xs font-medium text-rose-600">{scanError}</p>}
        </div>

        {/* Guest info */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="space-y-1">
            <PhoneInput
              id="walkin-phone"
              label="Mobile Number"
              value={guestPhone}
              onChange={(val, c) => {
                setGuestPhone(val);
                setPhoneCountry(c);
                if (phoneError) setPhoneError(null);
              }}
              onCountryChange={setPhoneCountry}
              error={phoneError}
              loading={lookingUpGuest}
              enableGuestAutocomplete
              onSelectGuest={(found) => {
                lastLookedUpRef.current = normalizePhone(found.phone);
                setReturningGuest(found);
                setGuestName(found.name);
                setGuestAddress(found.address ?? '');
                setGuestGstin(found.gstin ?? '');
                setGender(found.gender || 'not_specified');
              }}
              required
            />
            {!lookingUpGuest && returningGuest && (
              <p className="inline-flex items-center gap-1 text-[11px] font-medium text-teal-700">
                <UserRoundCheck className="h-3 w-3" /> Returning guest
              </p>
            )}
          </div>

          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <label htmlFor="walkin-name" className="text-sm font-medium text-slate-700">
                Guest Name<span className="ml-0.5 text-rose-600">*</span>
              </label>
              {nameFieldSource === 'ocr' && <Badge tone="amber">please check</Badge>}
            </div>
            <input
              id="walkin-name"
              type="text"
              value={guestName}
              onChange={(e) => setGuestName(e.target.value)}
              className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm focus:border-teal-600 focus:outline-none"
              required
            />
          </div>

          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <label htmlFor="walkin-gender" className="text-sm font-medium text-slate-700">
                Gender
              </label>
              {genderFieldSource === 'ocr' && <Badge tone="amber">please check</Badge>}
            </div>
            <select
              id="walkin-gender"
              value={gender}
              onChange={(e) => setGender(e.target.value as Gender)}
              className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm"
            >
              <option value="not_specified">Not specified</option>
              <option value="male">Male</option>
              <option value="female">Female</option>
              <option value="other">Other</option>
            </select>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
          <div className="space-y-1.5 sm:col-span-2">
            <div className="flex items-center justify-between">
              <label htmlFor="walkin-addr" className="text-sm font-medium text-slate-700">
                Address (optional)
              </label>
              {addressFieldSource === 'ocr' && <Badge tone="amber">please check</Badge>}
            </div>
            <input
              id="walkin-addr"
              type="text"
              value={guestAddress}
              onChange={(e) => setGuestAddress(e.target.value)}
              className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm focus:border-teal-600 focus:outline-none"
            />
          </div>

          <div className="space-y-1.5 sm:col-span-2">
            <div className="flex items-center justify-between">
              <label htmlFor="walkin-gstin" className="text-sm font-medium text-slate-700">
                Customer GST ID (optional)
              </label>
              {lookingUpGstin && (
                <span className="inline-flex items-center gap-1 text-[11px] text-teal-700">
                  <Loader2 className="h-3 w-3 animate-spin" /> Searching...
                </span>
              )}
            </div>
            <input
              id="walkin-gstin"
              type="text"
              maxLength={32}
              placeholder="e.g. 33ABCDE1234F1Z5"
              value={guestGstin}
              onChange={(e) => {
                const next = e.target.value.toUpperCase();
                if (next !== guestGstin) lastLookedUpGstinRef.current = '';
                setGuestGstin(next);
              }}
              className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm uppercase tabular-nums focus:border-teal-600 focus:outline-none"
            />
          </div>
          <Input
            label="Persons"
            type="number"
            min="1"
            max="50"
            value={numPersons}
            onChange={(e) => setNumPersons(e.target.value)}
            className="tabular-nums"
            required
          />
          <DateInput label="Booking Date" value={bookingDate} onChange={setBookingDate} required />
        </div>

        {/* Dates & Times */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-12">
          <div className="grid grid-cols-3 gap-2 sm:col-span-5">
            <div className="col-span-2">
              {isCheckIn ? (
                <DateInput
                  label="Check-in Date"
                  value={checkInDate}
                  onChange={(next) => {
                    setCheckInDate(next);
                    if (next) {
                      const d = Math.max(1, Math.floor(Number(daysInput) || 1));
                      setCheckOutDate(addDaysISO(next, d));
                      setCheckOutTime('11:00');
                    }
                  }}
                  required
                />
              ) : (
                <div className="space-y-1.5">
                  <label className="block text-sm font-medium text-slate-700">
                    Check-in Date (IST)
                  </label>
                  <input
                    type="text"
                    readOnly
                    value={`${formatDateDDMMYYYY(today)} (Today)`}
                    className="block min-h-10 w-full cursor-not-allowed rounded-lg border border-slate-200 bg-slate-100 px-3 text-sm font-medium tabular-nums text-slate-700"
                  />
                </div>
              )}
            </div>
            <Input
              label="Time"
              type="time"
              value={checkInTime}
              onChange={(e) => setCheckInTime(e.target.value)}
              required
            />
          </div>
          <div className="sm:col-span-2">
            <Input
              label="Days"
              type="number"
              min="1"
              max="365"
              value={daysInput}
              onChange={(e) => {
                const raw = e.target.value;
                setDaysInput(raw);
                const parsed = Math.floor(Number(raw));
                if (Number.isFinite(parsed) && parsed >= 1 && checkInDate) {
                  setCheckOutDate(addDaysISO(checkInDate, parsed));
                  setCheckOutTime('11:00');
                }
              }}
              className="tabular-nums"
              required
            />
          </div>
          <div className="grid grid-cols-3 gap-2 sm:col-span-5">
            <div className="col-span-2">
              <DateInput
                label="Check-out Date"
                value={checkOutDate}
                min={checkInDate ? addDaysISO(checkInDate, 1) : undefined}
                onChange={(next) => {
                  setCheckOutDate(next);
                  if (next && checkInDate && next > checkInDate) {
                    setDaysInput(String(Math.max(1, calculateNights(checkInDate, next))));
                  }
                }}
                required
              />
            </div>
            <Input
              label="Time"
              type="time"
              value={checkOutTime}
              onChange={(e) => setCheckOutTime(e.target.value)}
              required
            />
          </div>
        </div>

        {/* Source & Booking Type */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {isCheckIn ? (
            <div className="space-y-2">
              <div className="space-y-1.5">
                <label htmlFor="walkin-src" className="block text-sm font-medium text-slate-700">
                  Booked Through
                </label>
                <select
                  id="walkin-src"
                  value={bookedThrough}
                  onChange={(e) => setBookedThrough(e.target.value)}
                  className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm"
                >
                  {sources.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </div>
              {bookedThrough === 'Other' && (
                <Input
                  label="Specify Source"
                  value={bookedThroughOther}
                  onChange={(e) => setBookedThroughOther(e.target.value)}
                  required
                />
              )}
            </div>
          ) : (
            <div className="flex flex-col justify-center rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5">
              <span className="text-[11px] font-medium text-slate-500 uppercase">Booking Source</span>
              <span className="mt-0.5 text-sm font-semibold text-slate-900">Walk-in</span>
            </div>
          )}

          <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-slate-700">Booking Type</span>
              <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5">
                <button
                  type="button"
                  onClick={() => {
                    setBookingType('billing');
                    setGuestName((prev) => (prev.trim().toUpperCase() === 'KVB' ? '' : prev));
                  }}
                  className={`min-h-7 cursor-pointer rounded-md px-3 text-xs font-semibold ${
                    bookingType === 'billing' ? 'bg-teal-700 text-white' : 'text-slate-600'
                  }`}
                >
                  Billing
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setBookingType('non_bill');
                    setGuestName('KVB');
                  }}
                  className={`min-h-7 cursor-pointer rounded-md px-3 text-xs font-semibold ${
                    isNc ? 'bg-amber-600 text-white' : 'text-slate-600'
                  }`}
                >
                  KVB
                </button>
              </div>
            </div>
            {isNc && (
              <>
                <Input
                  label="Note / Reason (optional)"
                  value={nonChargeableReason}
                  onChange={(e) => setNonChargeableReason(e.target.value)}
                  placeholder="Optional internal note for Admin"
                />
                <p className="text-[11px] text-amber-800">
                  KVB — same room rate, extras &amp; total, <strong>GST is set to 0%</strong>, guest name set to <strong>KVB</strong>, and stored separately (Admin only). Never sent to audit or email.
                </p>
              </>
            )}
          </div>
        </div>

        {/* Multi-room picker: shows ALL free rooms grouped by floor with per-type reservation limits */}
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm font-medium text-slate-700">
              Assign Room Number(s) — select one or more<span className="ml-0.5 text-rose-600">*</span>
            </span>
            <Badge tone={selectedRoomIds.length > 0 ? 'teal' : 'slate'}>
              {selectedRoomIds.length} selected
            </Badge>
          </div>

          {!loadingRooms && roomTypeMeta.length > 0 && roomTotals && (
            <div className="space-y-1.5 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs tabular-nums">
              <div className="flex flex-wrap items-center justify-between gap-2 font-semibold text-slate-900">
                <span>
                  Total — Free: {roomTotals.totalFree}
                  {(roomTotals.maintenanceCount ?? 0) > 0 ? `, Maintenance: ${roomTotals.maintenanceCount}` : ''}
                  , Reserved: {roomTotals.heldForReservations}, You can book:{' '}
                  <span className={roomTotals.selectableCount === 0 ? 'text-rose-700' : 'text-emerald-700'}>
                    {roomTotals.selectableCount}
                  </span>
                </span>
              </div>
              <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-600">
                {roomTypeMeta.map((m) => (
                  <span key={m.roomType}>
                    <strong className="text-slate-800">{m.roomType}:</strong> Free: {m.totalFree}
                    {(m.maintenanceCount ?? 0) > 0 ? `, Maint: ${m.maintenanceCount}` : ''}, Reserved:{' '}
                    <span className={m.heldForReservations > 0 ? 'font-semibold text-amber-800' : ''}>
                      {m.heldForReservations}
                    </span>
                    , You can book:{' '}
                    <span className={m.selectableCount === 0 ? 'font-semibold text-rose-700' : 'font-semibold text-emerald-700'}>
                      {m.selectableCount}
                    </span>
                  </span>
                ))}
              </div>
            </div>
          )}

          {roomLimitError && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-900"
            >
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-700" />
              <span>{roomLimitError}</span>
            </div>
          )}

          {loadingRooms ? (
            <div className="flex items-center gap-2 rounded-lg bg-slate-50 p-4 text-xs text-slate-600">
              <Loader2 className="h-4 w-4 animate-spin text-teal-700" /> Loading free rooms...
            </div>
          ) : availableRooms.length === 0 ? (
            <div className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-center text-xs font-semibold text-rose-800">
              No free rooms remain for these dates.
            </div>
          ) : (
            <div className="max-h-60 space-y-3 overflow-y-auto rounded-xl border border-slate-200 p-3">
              {Array.from(
                availableRooms.reduce((map, room) => {
                  const key = room.floor || 'Unassigned floor';
                  const list = map.get(key) ?? [];
                  list.push(room);
                  map.set(key, list);
                  return map;
                }, new Map<string, Room[]>()),
              )
                .sort((a, b) => {
                  const ia = FLOOR_ORDER.indexOf(a[0] as (typeof FLOOR_ORDER)[number]);
                  const ib = FLOOR_ORDER.indexOf(b[0] as (typeof FLOOR_ORDER)[number]);
                  return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
                })
                .map(([floorName, floorRooms]) => (
                  <div key={floorName} className="space-y-1.5">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="font-bold tracking-wide text-slate-700 uppercase">
                        {floorName} ({floorRooms.length})
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                      {floorRooms.map((room) => {
                        const checked = selectedRoomIds.includes(room.id);
                        return (
                          <button
                            key={room.id}
                            type="button"
                            onClick={() => toggleRoom(room.id)}
                            className={`flex cursor-pointer flex-col items-start rounded-lg border p-2.5 text-left transition ${
                              checked
                                ? 'border-teal-600 bg-teal-50 ring-1 ring-teal-600'
                                : 'border-slate-200 bg-white hover:border-teal-300'
                            }`}
                          >
                            <div className="flex w-full items-center justify-between">
                              <span className="inline-flex items-center gap-1 text-sm font-bold text-slate-900">
                                <BedDouble className="h-3.5 w-3.5 text-teal-700" />
                                {room.number}
                              </span>
                              {checked && (
                                <span className="inline-flex h-4 w-4 items-center justify-center rounded-full bg-teal-700 text-white">
                                  <Check className="h-3 w-3" />
                                </span>
                              )}
                            </div>
                            <span className="text-[11px] text-slate-500">
                              {room.type} · {formatINR(room.pricePerNight)}/night
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))}
            </div>
          )}
        </div>

        {/* Dynamic custom nightly rate box per selected room type (2 Bedroom / 3 Bedroom) */}
        {selectedTypeGroups.length > 0 && (
          <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-3.5">
            <div>
              <p className="text-xs font-semibold text-slate-800">
                Custom Rate / Night by Selected Room Type (optional)
              </p>
              <p className="text-[11px] text-slate-500">
                Shown dynamically for each selected room type. Leave blank to use the standard room rate.
              </p>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {selectedTypeGroups.map(([rtype, groupRooms]) => {
                const defaultRate = groupRooms[0]?.pricePerNight ?? 0;
                const appliedRate = pricePerNightByType[rtype] ?? defaultRate;
                const groupNightly = groupRooms.reduce(
                  (s, rm) => s + (pricePerNightByType[rtype] ?? rm.pricePerNight),
                  0,
                );
                return (
                  <div key={rtype} className="space-y-1.5 rounded-lg border border-slate-200 bg-slate-50/70 p-3">
                    <Input
                      label={`${rtype} — Rate / Room / Night (₹)`}
                      type="number"
                      min="1"
                      step="1"
                      placeholder={String(defaultRate)}
                      value={rateByType[rtype] ?? ''}
                      onChange={(e) =>
                        setRateByType((prev) => ({ ...prev, [rtype]: e.target.value }))
                      }
                      className="tabular-nums"
                    />
                    <p className="text-[11px] text-slate-600 tabular-nums">
                      {groupRooms.length} room(s) ({groupRooms.map((rm) => rm.number).join(', ')}) ×{' '}
                      {formatINR(appliedRate)} = <strong>{formatINR(groupNightly)}/night</strong>
                      {' · '}
                      {numDays}d: <strong>{formatINR(groupNightly * Math.max(1, numDays))}</strong>
                    </p>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* Optional Advance Received (Walk-in billing stays only) */}
        {!isCheckIn && !isNc && (
          <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
            <p className="text-xs font-semibold text-slate-700">
              Optional Advance Received (at Check-in)
            </p>
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
              <Input
                label="Amount (₹)"
                type="number"
                min="0"
                step="1"
                placeholder="0"
                value={advanceAmount}
                onChange={(e) => setAdvanceAmount(e.target.value)}
                className="bg-white tabular-nums"
              />
              <DateInput label="Date" value={advanceDate} onChange={setAdvanceDate} />
              <div className="space-y-1.5">
                <label htmlFor="walkin-adv-mode" className="block text-sm font-medium text-slate-700">
                  Mode
                </label>
                <select
                  id="walkin-adv-mode"
                  value={advanceMode}
                  onChange={(e) => setAdvanceMode(e.target.value as PaymentMode)}
                  className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-2.5 text-sm focus:border-teal-600 focus:outline-none"
                >
                  {(['cash', 'upi', 'card', 'bank_transfer', 'other'] as PaymentMode[]).map((m) => (
                    <option key={m} value={m}>
                      {PAYMENT_MODE_LABELS[m]}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>
        )}

        <div
          className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border p-3 transition ${
            idChecked
              ? 'border-emerald-300 bg-emerald-50/50'
              : 'border-amber-300 bg-amber-50/50'
          }`}
        >
          <label className="flex cursor-pointer items-center gap-2 text-xs font-medium text-slate-800">
            <input
              type="checkbox"
              checked={idChecked}
              onChange={(e) => setIdChecked(e.target.checked)}
              required
              className="h-4 w-4 rounded accent-teal-700"
            />
            <span>
              ID checked at front desk (visual only)
              <span className="ml-0.5 text-rose-600">*</span>
            </span>
          </label>
          <div className="text-right text-xs tabular-nums">
            <span className="text-slate-500">
              {numDays} night(s) × {formatINR(effectiveNightly)} ={' '}
            </span>
            <strong className="text-sm text-teal-800">{formatINR(preview.totalAmount, true)}</strong>
            {advanceCredit > 0 && (
              <div className="text-[11px] text-emerald-700">
                − {formatINR(advanceCredit)} advance → Due at check-out {formatINR(balanceAfterAdvance, true)}
              </div>
            )}
          </div>
        </div>

        <Input
          label="Notes (optional)"
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
        />

        <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button type="submit" isLoading={saving} disabled={selectedRoomIds.length === 0}>
            {isCheckIn ? 'Complete Check-In & Generate Bill' : 'Confirm Walk-in Booking'}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
