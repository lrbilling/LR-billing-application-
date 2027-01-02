import { useEffect, useState, type FormEvent } from 'react';
import { BedDouble, Loader2 } from 'lucide-react';
import { api } from '../../services/api';
import { useToast } from '../../context/ToastContext';
import type { Booking, BookingType, Gender, Room } from '../../types';
import { addDaysISO, calculateNights } from '../../utils/dates';
import { getPhoneValidationError, isValidHHMM, normalizePhone, type CountryCode } from '../../utils/validation';
import { Button } from '../ui/Button';
import { DateInput } from '../ui/DateInput';
import { ErrorBanner } from '../ui/ErrorBanner';
import { Input } from '../ui/Input';
import { Modal } from '../ui/Modal';
import { PhoneInput } from '../ui/PhoneInput';

interface EditWalkInModalProps {
  booking: Booking | null;
  onClose: () => void;
  onSaved: () => void;
}

export function EditWalkInModal({ booking, onClose, onSaved }: EditWalkInModalProps) {
  const { showToast } = useToast();

  const [guestName, setGuestName] = useState('');
  const [guestPhone, setGuestPhone] = useState('');
  const [phoneCountry, setPhoneCountry] = useState<CountryCode>('IN');
  const [phoneError, setPhoneError] = useState<string | null>(null);
  const [guestAddress, setGuestAddress] = useState('');
  const [guestGstin, setGuestGstin] = useState('');
  const [gender, setGender] = useState<Gender>('not_specified');
  const [numPersons, setNumPersons] = useState('1');
  const [checkInDate, setCheckInDate] = useState('');
  const [checkInTime, setCheckInTime] = useState('12:00');
  const [checkOutDate, setCheckOutDate] = useState('');
  const [checkOutTime, setCheckOutTime] = useState('11:00');
  const [selectedRoomIds, setSelectedRoomIds] = useState<string[]>([]);
  const [bookingType, setBookingType] = useState<BookingType>('billing');
  const [nonChargeableReason, setNonChargeableReason] = useState('');
  const [idChecked, setIdChecked] = useState(true);
  const [notes, setNotes] = useState('');

  const [availableRooms, setAvailableRooms] = useState<Room[]>([]);
  const [loadingRooms, setLoadingRooms] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!booking) return;
    setError(null);
    setPhoneError(null);
    setGuestName(booking.guestName);
    setGuestPhone(booking.guestPhone);
    setGuestAddress(booking.guestAddress || '');
    setGuestGstin(booking.guestGstin || '');
    setGender(booking.gender || 'not_specified');
    setNumPersons(String(booking.numPersons || 1));
    setCheckInDate(booking.checkInDate);
    setCheckInTime(booking.checkInTime || '12:00');
    setCheckOutDate(booking.checkOutDate);
    setCheckOutTime(booking.checkOutTime || '11:00');
    setSelectedRoomIds(
      booking.roomIds.length > 0 ? booking.roomIds : booking.roomId ? [booking.roomId] : [],
    );
    setBookingType(
      booking.bookingType === 'non_bill' || booking.bookingType === 'non_chargeable'
        ? 'non_bill'
        : 'billing',
    );
    setNonChargeableReason(booking.nonChargeableReason || '');
    setIdChecked(Boolean(booking.idChecked));
    setNotes(booking.notes || '');
  }, [booking]);

  useEffect(() => {
    if (!booking || !checkInDate || !checkOutDate || checkOutDate <= checkInDate) {
      setAvailableRooms([]);
      return;
    }
    let active = true;
    setLoadingRooms(true);
    api
      .getWalkInSelectableRooms(checkInDate, checkOutDate, booking.id)
      .then((res) => {
        if (active) setAvailableRooms(res.rooms);
      })
      .catch(() => {
        if (active) setAvailableRooms([]);
      })
      .finally(() => {
        if (active) setLoadingRooms(false);
      });
    return () => {
      active = false;
    };
  }, [booking, checkInDate, checkOutDate]);

  if (!booking) return null;

  const nights =
    checkInDate && checkOutDate && checkOutDate > checkInDate
      ? Math.max(1, calculateNights(checkInDate, checkOutDate))
      : 0;
  const isNb = bookingType === 'non_bill';

  const toggleRoom = (roomId: string) => {
    setSelectedRoomIds((prev) =>
      prev.includes(roomId) ? prev.filter((id) => id !== roomId) : [...prev, roomId],
    );
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);

    if (!guestName.trim()) {
      setError('Guest name is required.');
      return;
    }
    const pErr = getPhoneValidationError(guestPhone, phoneCountry);
    setPhoneError(pErr);
    if (pErr) {
      setError(pErr);
      return;
    }
    if (!checkInDate || !checkOutDate || checkOutDate <= checkInDate) {
      setError('Check-out date must be after check-in date.');
      return;
    }
    if (!isValidHHMM(checkInTime) || !isValidHHMM(checkOutTime)) {
      setError('Enter valid HH:MM times.');
      return;
    }
    if (selectedRoomIds.length === 0) {
      setError('Select at least one room.');
      return;
    }

    setSaving(true);
    try {
      const updated = await api.updateBookingDates(booking.id, {
        guestName: guestName.trim(),
        guestPhone: normalizePhone(guestPhone),
        guestAddress: guestAddress.trim(),
        guestGstin: guestGstin.trim().toUpperCase(),
        gender,
        numPersons: Math.max(1, Math.floor(Number(numPersons) || 1)),
        checkInDate,
        checkInTime,
        checkOutDate,
        checkOutTime,
        roomIds: selectedRoomIds,
        bookingType,
        nonChargeableReason: isNb ? nonChargeableReason.trim() : undefined,
        idChecked,
        notes: notes.trim(),
      });
      showToast(`Updated ${updated.booking.bookingCode} (${updated.booking.guestName}).`, 'success');
      onSaved();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to update booking.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={Boolean(booking)}
      onClose={() => !saving && onClose()}
      title={`Edit Walk-in · ${booking.bookingCode}`}
      description={`Room ${booking.roomNumber} · Update guest details, dates, rooms, or notes.`}
      maxWidthClass="max-w-xl"
    >
      <form onSubmit={handleSubmit} className="space-y-4" noValidate>
        {error && <ErrorBanner message={error} />}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <PhoneInput
            id="edit-walkin-phone"
            label="Mobile Number"
            value={guestPhone}
            onChange={(val, c) => {
              setGuestPhone(val);
              setPhoneCountry(c);
              if (phoneError) setPhoneError(null);
            }}
            onCountryChange={setPhoneCountry}
            error={phoneError}
            required
          />
          <Input
            label="Guest Name"
            value={guestName}
            onChange={(e) => setGuestName(e.target.value)}
            required
          />
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="sm:col-span-2">
            <Input
              label="Address (optional)"
              value={guestAddress}
              onChange={(e) => setGuestAddress(e.target.value)}
            />
          </div>
          <div className="space-y-1.5">
            <label htmlFor="edit-walkin-gender" className="block text-sm font-medium text-slate-700">
              Gender
            </label>
            <select
              id="edit-walkin-gender"
              value={gender}
              onChange={(e) => setGender(e.target.value as Gender)}
              className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm focus:border-teal-600 focus:outline-none"
            >
              <option value="not_specified">Not specified</option>
              <option value="male">Male</option>
              <option value="female">Female</option>
              <option value="other">Other</option>
            </select>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="sm:col-span-2">
            <Input
              label="Customer GST ID (optional)"
              value={guestGstin}
              maxLength={32}
              onChange={(e) => setGuestGstin(e.target.value.toUpperCase())}
              className="uppercase tabular-nums"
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
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="grid grid-cols-3 gap-2">
            <div className="col-span-2">
              <DateInput
                label="Check-in Date"
                value={checkInDate}
                onChange={(next) => {
                  setCheckInDate(next);
                  if (next && checkOutDate && next >= checkOutDate) {
                    setCheckOutDate(addDaysISO(next, 1));
                  }
                }}
                required
              />
            </div>
            <Input
              label="Time"
              type="time"
              value={checkInTime}
              onChange={(e) => setCheckInTime(e.target.value)}
              required
            />
          </div>
          <div className="grid grid-cols-3 gap-2">
            <div className="col-span-2">
              <DateInput
                label={`Check-out (${nights}n)`}
                value={checkOutDate}
                min={checkInDate ? addDaysISO(checkInDate, 1) : undefined}
                onChange={setCheckOutDate}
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

        {/* Rooms picker */}
        <div className="space-y-2 rounded-xl border border-slate-200 bg-slate-50/70 p-3">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-700">
            <span className="flex items-center gap-1.5">
              <BedDouble className="h-3.5 w-3.5" /> Assigned Rooms ({selectedRoomIds.length})
            </span>
            {loadingRooms && <Loader2 className="h-3.5 w-3.5 animate-spin text-teal-700" />}
          </div>
          {availableRooms.length === 0 && !loadingRooms ? (
            <p className="text-xs text-slate-500">No rooms available for the selected dates.</p>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {availableRooms.map((r) => {
                const selected = selectedRoomIds.includes(r.id);
                return (
                  <button
                    key={r.id}
                    type="button"
                    onClick={() => toggleRoom(r.id)}
                    className={`cursor-pointer rounded-md border px-2.5 py-1 text-xs font-medium tabular-nums transition ${
                      selected
                        ? 'border-teal-700 bg-teal-700 text-white'
                        : 'border-slate-300 bg-white text-slate-800 hover:border-teal-500'
                    }`}
                  >
                    {r.number} ({r.type})
                  </button>
                );
              })}
            </div>
          )}
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="edit-walkin-type" className="block text-sm font-medium text-slate-700">
              Booking Type
            </label>
            <select
              id="edit-walkin-type"
              value={bookingType}
              onChange={(e) => setBookingType(e.target.value as BookingType)}
              className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm focus:border-teal-600 focus:outline-none"
            >
              <option value="billing">Billing (GST applicable)</option>
              <option value="non_bill">Non-Bill (Free · GST 0%)</option>
            </select>
          </div>
          <label className="flex cursor-pointer items-center gap-2 self-end rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5 text-xs font-medium text-slate-800">
            <input
              type="checkbox"
              checked={idChecked}
              onChange={(e) => setIdChecked(e.target.checked)}
              className="h-4 w-4 rounded accent-teal-700"
            />
            ID checked at front desk
          </label>
        </div>

        {isNb && (
          <Input
            label="Non-Bill Reason (optional)"
            value={nonChargeableReason}
            onChange={(e) => setNonChargeableReason(e.target.value)}
          />
        )}

        <Input
          label="Notes (optional)"
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
        />

        <div className="flex justify-end gap-2 border-t border-slate-200 pt-3">
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button type="submit" isLoading={saving}>
            Save Changes
          </Button>
        </div>
      </form>
    </Modal>
  );
}
