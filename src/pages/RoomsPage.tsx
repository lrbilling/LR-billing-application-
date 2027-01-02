import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { Loader2, Pencil, Plus, Settings2, Trash2, Wrench } from 'lucide-react';
import { api } from '../services/api';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import {
  DEFAULT_BOOKING_SOURCES,
  FLOOR_ORDER,
  ROOM_TYPES,
  type AppSettings,
  type Booking,
  type DayAvailability,
  type Room,
  type RoomInput,
  type RoomMaintenance,
  type RoomType,
} from '../types';
import { formatINR } from '../utils/currency';
import {
  addDaysISO,
  calculateNights,
  formatDateDDMMYYYY,
  getTodayIST,
  isValidISODate,
} from '../utils/dates';
import { CheckOutModal } from '../components/bookings/CheckOutModal';
import { ReservationModal } from '../components/bookings/ReservationModal';
import { WalkInModal } from '../components/bookings/WalkInModal';
import { MarkFixedModal } from '../components/rooms/MarkFixedModal';
import { StartMaintenanceModal } from '../components/rooms/StartMaintenanceModal';
import { Button } from '../components/ui/Button';
import { DateInput } from '../components/ui/DateInput';
import { ErrorBanner } from '../components/ui/ErrorBanner';
import { Input } from '../components/ui/Input';
import { Modal } from '../components/ui/Modal';

const SHORT_MONTHS = [
  'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
  'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
];

function formatDayShort(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number);
  const dt = new Date(y, (m || 1) - 1, d || 1);
  return `${dt.getDate()} ${SHORT_MONTHS[dt.getMonth()]}`;
}

function formatDayPadded(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number);
  const dt = new Date(y, (m || 1) - 1, d || 1);
  return `${String(dt.getDate()).padStart(2, '0')} ${SHORT_MONTHS[dt.getMonth()]}`;
}

type KeyState = 'free' | 'occupied' | 'maintenance';
type FilterMode = 'all' | KeyState;

interface KeySlot {
  room: Room;
  state: KeyState;
  stayBooking: Booking | null;
  maintenance: RoomMaintenance | null;
}

function isMaintenanceBlockingRange(
  m: RoomMaintenance,
  startISO: string,
  endISO: string,
  todayISO: string,
): boolean {
  if (m.status === 'cancelled') return false;
  let cur = startISO;
  while (cur < endISO) {
    if (m.status === 'fixed') {
      if (m.fixedDate && cur >= m.startDate && cur < m.fixedDate) return true;
    } else if (cur >= m.startDate) {
      if (!m.expectedReadyDate) return true;
      if (todayISO >= m.expectedReadyDate) return true;
      if (cur < m.expectedReadyDate) return true;
    }
    cur = addDaysISO(cur, 1);
  }
  return false;
}

const EMPTY_FORM = {
  number: '',
  type: '2 Bedroom' as RoomType,
  pricePerNight: '2000',
  floor: 'Ground floor',
  notes: '',
};

export function RoomsPage() {
  const navigate = useNavigate();
  const { isAdmin } = useAuth();
  const { showToast } = useToast();
  const [searchParams] = useSearchParams();

  const todayIST = getTodayIST();
  const paramDate = searchParams.get('date') ?? '';
  const paramFilter = searchParams.get('filter') ?? '';
  const initialFrom = isValidISODate(paramDate) ? paramDate : todayIST;
  const initialFilter: FilterMode =
    paramFilter === 'maintenance' || paramFilter === 'free' || paramFilter === 'occupied'
      ? paramFilter
      : 'all';

  // Date range (check-out date does NOT count as a night: [checkInDate, checkOutDate))
  const [checkInDate, setCheckInDate] = useState(initialFrom);
  const [checkOutDate, setCheckOutDate] = useState(addDaysISO(initialFrom, 4));
  // Optional single-night focus when staff click a night card in the strip
  const [focusedNight, setFocusedNight] = useState<string | null>(null);
  const [filterMode, setFilterMode] = useState<FilterMode>(initialFilter);
  const [selectedRoomId, setSelectedRoomId] = useState<string | null>(null);

  const [rooms, setRooms] = useState<Room[]>([]);
  const [bookings, setBookings] = useState<Booking[]>([]);
  const [maintenances, setMaintenances] = useState<RoomMaintenance[]>([]);
  const [rangeDays, setRangeDays] = useState<DayAvailability[]>([]);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [checkOutTarget, setCheckOutTarget] = useState<Booking | null>(null);

  // Maintenance modals
  const [maintRoom, setMaintRoom] = useState<Room | null>(null);
  const [fixTarget, setFixTarget] = useState<RoomMaintenance | null>(null);

  // Modals for booking actions
  const [walkInOpen, setWalkInOpen] = useState(false);
  const [preselectRoomId, setPreselectRoomId] = useState<string | null>(null);
  const [reservationOpen, setReservationOpen] = useState(false);

  // Extend stay modal
  const [extendTarget, setExtendTarget] = useState<Booking | null>(null);
  const [extendCheckOut, setExtendCheckOut] = useState('');
  const [extendError, setExtendError] = useState<string | null>(null);
  const [extending, setExtending] = useState(false);

  // Admin "Manage rooms" modal
  const [manageOpen, setManageOpen] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [editingRoom, setEditingRoom] = useState<Room | null>(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [confirmDeleteRoom, setConfirmDeleteRoom] = useState<Room | null>(null);
  const [deleting, setDeleting] = useState(false);

  const validRange = Boolean(checkInDate && checkOutDate && checkOutDate > checkInDate);
  const totalNights = validRange ? Math.max(1, calculateNights(checkInDate, checkOutDate)) : 0;

  const bookingSources = useMemo(() => {
    const list = settings?.bookingSources;
    return list && list.length > 0 ? list : DEFAULT_BOOKING_SOURCES;
  }, [settings]);

  // Active inspection window: either the focused single night or the full stay range
  const activeStart = focusedNight ?? checkInDate;
  const activeEnd = focusedNight ? addDaysISO(focusedNight, 1) : checkOutDate;

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [roomList, bkList, maintList, settingsData] = await Promise.all([
        api.getRooms(),
        api.getBookings(),
        api.getMaintenances().catch(() => []),
        api.getSettings(),
      ]);
      setRooms(roomList);
      setBookings(bkList);
      setMaintenances(maintList);
      setSettings(settingsData);

      if (checkInDate && checkOutDate && checkOutDate > checkInDate) {
        const lastNight = addDaysISO(checkOutDate, -1);
        const calRes = await api.getCalendarRange(checkInDate, lastNight);
        setRangeDays(calRes.days);
      } else {
        setRangeDays([]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load rooms.');
    } finally {
      setLoading(false);
    }
  }, [checkInDate, checkOutDate]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  // Reset focused night if it falls outside the updated date range
  useEffect(() => {
    if (focusedNight && (!validRange || focusedNight < checkInDate || focusedNight >= checkOutDate)) {
      setFocusedNight(null);
    }
  }, [focusedNight, validRange, checkInDate, checkOutDate]);

  // Compute each room's Key Rack state for [activeStart, activeEnd) — Occupied or Free only.
  // Reservations stay on Front Desk as counts only and never mark/hide room numbers.
  const keySlots = useMemo<KeySlot[]>(() => {
    if (!validRange || rooms.length === 0) return [];

    const overlaps = (bk: Booking) => bk.checkInDate < activeEnd && bk.checkOutDate > activeStart;
    const assignedOccupied = new Map<string, Booking>();

    for (const bk of bookings) {
      if (bk.status !== 'checked_in' || !overlaps(bk)) continue;
      const ids = bk.roomIds.length > 0 ? bk.roomIds : bk.roomId ? [bk.roomId] : [];
      for (const rid of ids) {
        if (!assignedOccupied.has(rid)) assignedOccupied.set(rid, bk);
      }
    }

    return rooms.map<KeySlot>((room) => {
      const occ = assignedOccupied.get(room.id);
      if (occ) {
        return { room, state: 'occupied', stayBooking: occ, maintenance: null };
      }
      const m = maintenances.find(
        (rec) =>
          rec.roomId === room.id &&
          isMaintenanceBlockingRange(rec, activeStart, activeEnd, todayIST),
      );
      if (m) {
        return { room, state: 'maintenance', stayBooking: null, maintenance: m };
      }
      return { room, state: 'free', stayBooking: null, maintenance: null };
    });
  }, [rooms, bookings, maintenances, validRange, activeStart, activeEnd, todayIST]);

  const counts = useMemo(() => {
    let free = 0;
    let occupied = 0;
    let maintenance = 0;
    for (const s of keySlots) {
      if (s.state === 'free') free += 1;
      else if (s.state === 'occupied') occupied += 1;
      else maintenance += 1;
    }
    return { all: keySlots.length, free, occupied, maintenance };
  }, [keySlots]);

  const visibleSlots = useMemo(() => {
    if (filterMode === 'all') return keySlots;
    return keySlots.filter((s) => s.state === filterMode);
  }, [keySlots, filterMode]);

  // Per-room-type summary matching Front Desk (reacts to focusedNight OR full date range)
  const activeSummary = useMemo(() => {
    const days = focusedNight
      ? rangeDays.filter((d) => d.date === focusedNight)
      : rangeDays;
    if (days.length === 0) {
      return {
        isSingleDay: Boolean(focusedNight),
        peakReserved: 0,
        minBookable: counts.free,
        byType: [] as Array<{
          roomType: string;
          total: number;
          occupied: number;
          maintenance: number;
          reserved: number;
          bookable: number;
        }>,
      };
    }

    let peakReserved = 0;
    let minBookable = Infinity;
    const typeMap = new Map<
      string,
      {
        roomType: string;
        total: number;
        occupied: number;
        maintenance: number;
        reserved: number;
        bookable: number;
      }
    >();

    for (const day of days) {
      peakReserved = Math.max(peakReserved, day.reserved);
      minBookable = Math.min(minBookable, day.available);
      for (const item of day.byType) {
        const cur = typeMap.get(item.roomType) ?? {
          roomType: item.roomType,
          total: item.total,
          occupied: 0,
          maintenance: 0,
          reserved: 0,
          bookable: item.total,
        };
        cur.total = Math.max(cur.total, item.total);
        cur.occupied = Math.max(cur.occupied, item.occupied);
        cur.maintenance = Math.max(cur.maintenance, item.maintenance ?? 0);
        cur.reserved = Math.max(cur.reserved, item.reserved);
        cur.bookable = Math.min(cur.bookable, item.available);
        typeMap.set(item.roomType, cur);
      }
    }

    return {
      isSingleDay: days.length === 1,
      peakReserved,
      minBookable: Number.isFinite(minBookable) ? minBookable : counts.free,
      byType: Array.from(typeMap.values()),
    };
  }, [rangeDays, focusedNight, counts.free]);

  // Group visible keys by floor in real hotel floor order
  const floorGroups = useMemo(() => {
    const map = new Map<string, KeySlot[]>();
    for (const slot of visibleSlots) {
      const floorName = slot.room.floor || 'Unassigned floor';
      const list = map.get(floorName) ?? [];
      list.push(slot);
      map.set(floorName, list);
    }
    return Array.from(map.entries()).sort((a, b) => {
      const ia = FLOOR_ORDER.indexOf(a[0] as (typeof FLOOR_ORDER)[number]);
      const ib = FLOOR_ORDER.indexOf(b[0] as (typeof FLOOR_ORDER)[number]);
      return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
    });
  }, [visibleSlots]);

  // Keep a valid room selected (default to first occupied room, matching the reference image)
  useEffect(() => {
    if (keySlots.length === 0) {
      setSelectedRoomId(null);
      return;
    }
    const stillExists = selectedRoomId && keySlots.some((s) => s.room.id === selectedRoomId);
    if (!stillExists) {
      const firstOccupied = keySlots.find((s) => s.state === 'occupied');
      setSelectedRoomId(firstOccupied ? firstOccupied.room.id : keySlots[0].room.id);
    }
  }, [keySlots, selectedRoomId]);

  const selectedSlot = useMemo(
    () => keySlots.find((s) => s.room.id === selectedRoomId) ?? null,
    [keySlots, selectedRoomId],
  );

  const preselectedRoomIds = useMemo(
    () => (preselectRoomId ? [preselectRoomId] : []),
    [preselectRoomId],
  );

  // Stay action handlers
  const handleCheckOut = (bk: Booking) => {
    setCheckOutTarget(bk);
  };

  const openExtendStay = (bk: Booking) => {
    setExtendTarget(bk);
    setExtendCheckOut(addDaysISO(bk.checkOutDate, 1));
    setExtendError(null);
  };

  const handleSaveExtend = async (e: FormEvent) => {
    e.preventDefault();
    if (!extendTarget) return;
    setExtendError(null);
    if (!extendCheckOut || extendCheckOut <= extendTarget.checkInDate) {
      setExtendError('Check-out date must be after check-in date.');
      return;
    }
    setExtending(true);
    try {
      await api.updateBookingDates(extendTarget.id, {
        checkInDate: extendTarget.checkInDate,
        checkOutDate: extendCheckOut,
      });
      showToast(`Updated stay for ${extendTarget.guestName} to ${formatDayShort(extendCheckOut)}.`, 'success');
      setExtendTarget(null);
      await loadData();
    } catch (err) {
      setExtendError(err instanceof Error ? err.message : 'Unable to extend stay.');
    } finally {
      setExtending(false);
    }
  };

  // Admin Manage Rooms handlers
  const openAdd = () => {
    setEditingRoom(null);
    setForm(EMPTY_FORM);
    setFormError(null);
    setFormOpen(true);
  };

  const openEdit = (room: Room) => {
    setEditingRoom(room);
    setForm({
      number: room.number,
      type: room.type,
      pricePerNight: String(room.pricePerNight),
      floor: room.floor ?? '',
      notes: room.notes ?? '',
    });
    setFormError(null);
    setFormOpen(true);
  };

  const handleSaveRoom = async (e: FormEvent) => {
    e.preventDefault();
    setFormError(null);
    const number = form.number.trim();
    const price = Number(form.pricePerNight);
    if (!number) {
      setFormError('Room number is required.');
      return;
    }
    if (!Number.isFinite(price) || price <= 0) {
      setFormError('Enter a valid price per night greater than ₹0.');
      return;
    }
    const payload: RoomInput = {
      number,
      type: form.type,
      pricePerNight: price,
      floor: form.floor.trim() || undefined,
      notes: form.notes.trim() || undefined,
    };
    setSaving(true);
    try {
      if (editingRoom) {
        await api.updateRoom(editingRoom.id, payload);
        showToast(`Room ${number} updated.`, 'success');
      } else {
        await api.createRoom(payload);
        showToast(`Room ${number} added.`, 'success');
      }
      setFormOpen(false);
      setEditingRoom(null);
      await loadData();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Unable to save room.');
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteRoom = async () => {
    if (!confirmDeleteRoom) return;
    setDeleting(true);
    try {
      await api.deleteRoom(confirmDeleteRoom.id);
      showToast(`Room ${confirmDeleteRoom.number} deleted.`, 'success');
      setConfirmDeleteRoom(null);
      await loadData();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Unable to delete room.', 'error');
    } finally {
      setDeleting(false);
    }
  };

  const visibleNightStrip = rangeDays.slice(0, 14);
  const canWalkInNow = activeStart === todayIST;

  return (
    <div className="space-y-4">
      {/* Header matching Rooms · Key Rack image */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-3xl font-bold tracking-tight text-slate-900">
            Rooms · Key Rack
          </h1>
          <p className="mt-0.5 text-sm text-slate-500">
            Pick your dates, then tap a key
          </p>
        </div>

        {isAdmin && (
          <Button variant="secondary" onClick={() => setManageOpen(true)}>
            <Settings2 className="h-4 w-4" />
            Manage rooms
          </Button>
        )}
      </div>

      {/* Date Range Row */}
      <div className="flex flex-wrap items-end gap-3">
        <div className="w-44">
          <DateInput
            label="Check-in"
            value={checkInDate}
            onChange={(next) => {
              setCheckInDate(next);
              if (next && checkOutDate && next >= checkOutDate) {
                setCheckOutDate(addDaysISO(next, 1));
              }
            }}
          />
        </div>
        <div className="w-44">
          <DateInput
            label="Check-out"
            value={checkOutDate}
            min={checkInDate ? addDaysISO(checkInDate, 1) : undefined}
            onChange={setCheckOutDate}
          />
        </div>
        <p className="pb-2.5 text-sm font-bold text-slate-900 tabular-nums">
          {validRange
            ? `${totalNights} ${totalNights === 1 ? 'night' : 'nights'}`
            : 'Invalid range'}
        </p>
        {focusedNight && (
          <button
            type="button"
            onClick={() => setFocusedNight(null)}
            className="mb-1.5 cursor-pointer rounded-lg border border-[#0b7054]/30 bg-[#e3f5ed] px-2.5 py-1 text-xs font-semibold text-[#0b664b] hover:bg-[#d3eee2]"
          >
            Showing {formatDayShort(focusedNight)} · Show all nights
          </button>
        )}
      </div>

      {error && <ErrorBanner message={error} onRetry={() => void loadData()} />}

      {/* Per-night Strip */}
      {validRange && visibleNightStrip.length > 0 && (
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4 lg:grid-cols-7">
          {visibleNightStrip.map((day) => {
            const isSelected = focusedNight === day.date;
            return (
              <button
                key={day.date}
                type="button"
                onClick={() =>
                  setFocusedNight((prev) => (prev === day.date ? null : day.date))
                }
                className={`cursor-pointer rounded-xl border px-3.5 py-2.5 text-left transition ${
                  isSelected
                    ? 'border-[#0b7054] bg-[#e3f5ed] shadow-2xs'
                    : 'border-slate-200 bg-white hover:border-[#0b7054]/50'
                }`}
              >
                <p className="text-sm font-bold text-slate-900 tabular-nums">
                  {formatDayPadded(day.date)}
                </p>
                <p className="mt-0.5 text-xs font-medium text-slate-600 tabular-nums">
                  {day.free ?? Math.max(0, day.total - day.occupied - (day.maintenance ?? 0))} free · {day.occupied} occ
                  {day.reserved > 0 ? (
                    <span className="font-semibold text-amber-800"> · {day.reserved} res</span>
                  ) : null}
                  {(day.maintenance ?? 0) > 0 ? ` · ${day.maintenance} maint` : ''}
                </p>
              </button>
            );
          })}
          {rangeDays.length > 14 && (
            <div className="flex items-center rounded-xl border border-dashed border-slate-300 px-3 py-2 text-xs text-slate-500">
              +{rangeDays.length - 14} more nights
            </div>
          )}
        </div>
      )}

      {/* Filter Pills + Reserved indicator */}
      <div className="flex flex-wrap items-center gap-2">
        {(
          [
            { key: 'all', label: `All ${counts.all}` },
            { key: 'free', label: `Free ${counts.free}` },
            { key: 'occupied', label: `Occupied ${counts.occupied}` },
            { key: 'maintenance', label: `Maintenance ${counts.maintenance}` },
          ] as Array<{ key: FilterMode; label: string }>
        ).map((pill) => {
          const active = filterMode === pill.key;
          return (
            <button
              key={pill.key}
              type="button"
              onClick={() => setFilterMode(pill.key)}
              className={`min-h-9 cursor-pointer rounded-xl px-4 text-sm font-semibold tabular-nums transition ${
                active
                  ? 'border border-[#0b7054] bg-[#0b7054] text-white'
                  : 'border border-[#0b7054]/40 bg-white text-[#0b7054] hover:bg-[#e3f5ed]'
              }`}
            >
              {pill.label}
            </button>
          );
        })}
        {activeSummary.peakReserved > 0 && (
          <span className="inline-flex min-h-9 items-center rounded-xl border border-amber-300 bg-amber-50 px-3.5 text-sm font-semibold tabular-nums text-amber-900">
            Reserved {activeSummary.peakReserved}
          </span>
        )}
      </div>

      {/* Room-type notifying bar (mirrors Front Desk summary pills) */}
      {validRange && activeSummary.byType.length > 0 && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
            <span className="font-semibold text-slate-500">
              {activeSummary.isSingleDay
                ? `On ${formatDateDDMMYYYY(focusedNight ?? activeStart)}:`
                : 'Range by room type:'}
            </span>
            {activeSummary.byType.map((item) => (
              <span
                key={item.roomType}
                className="rounded-full bg-white px-3 py-1 font-medium tabular-nums ring-1 ring-inset ring-slate-200"
              >
                <strong className="text-slate-900">{item.roomType}:</strong>{' '}
                {item.total} total ·{' '}
                <span className="text-rose-700">
                  {activeSummary.isSingleDay ? '' : 'peak '}
                  {item.occupied} occ
                </span>
                {item.maintenance > 0 && (
                  <>
                    {' · '}
                    <span className="text-amber-700">{item.maintenance} maint</span>
                  </>
                )}
                {' · '}
                <span className={item.reserved > 0 ? 'font-semibold text-amber-800' : 'text-slate-500'}>
                  {activeSummary.isSingleDay ? '' : 'peak '}
                  {item.reserved} res
                </span>
                {' · '}
                <span
                  className={`font-semibold ${
                    item.bookable === 0 ? 'text-rose-700' : 'text-emerald-700'
                  }`}
                >
                  {activeSummary.isSingleDay ? '' : 'min '}
                  {item.bookable} bookable
                </span>
              </span>
            ))}
          </div>

          {(filterMode === 'all' || filterMode === 'free') && activeSummary.peakReserved > 0 && (
            <div className="rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-2 text-xs text-amber-950 tabular-nums">
              <strong>Reservation hold active:</strong>{' '}
              <strong>
                {activeSummary.peakReserved} {activeSummary.peakReserved === 1 ? 'room is' : 'rooms are'}
              </strong>{' '}
              reserved (
              {activeSummary.byType
                .filter((t) => t.reserved > 0)
                .map((t) => `${t.reserved}× ${t.roomType}`)
                .join(', ')}
              ){' '}
              {activeSummary.isSingleDay
                ? `on ${formatDateDDMMYYYY(focusedNight ?? activeStart)}`
                : `during ${formatDateDDMMYYYY(checkInDate)} → ${formatDateDDMMYYYY(checkOutDate)}`}
              . Reservations are kept as room-type counts until check-in, so all{' '}
              <strong>{counts.free}</strong> unassigned free key tags are shown below —{' '}
              <strong>{activeSummary.minBookable}</strong> can be newly booked after keeping those reservations.
            </div>
          )}
        </div>
      )}

      {/* Main 2-Column Area: Dark-wood Key Rack + Detail Panel */}
      <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-12">
        {/* LEFT: Dark-wood Key Rack */}
        <div className="rounded-2xl bg-[#4a3222] p-5 shadow-md sm:p-6 xl:col-span-9">
          {loading ? (
            <div className="flex min-h-64 items-center justify-center">
              <Loader2 className="h-6 w-6 animate-spin text-[#e5c989]" />
            </div>
          ) : floorGroups.length === 0 ? (
            <div className="rounded-xl bg-[#3c2719] px-6 py-12 text-center text-sm text-[#e8d9c5]">
              No rooms match this filter for the selected dates.
            </div>
          ) : (
            <div className="space-y-7">
              {floorGroups.map(([floorName, slots]) => (
                <section key={floorName}>
                  <div className="mb-2 flex items-baseline justify-between">
                    <h2 className="text-sm font-semibold text-[#f3e6d3]">
                      {floorName} ({slots.length})
                    </h2>
                  </div>

                  {/* Brass rail */}
                  <div className="mb-4 h-1.5 w-full rounded-full bg-gradient-to-b from-[#dfbe79] via-[#b8904c] to-[#8a652a] shadow-xs" />

                  {/* Key tags row */}
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
                    {slots.map((slot) => {
                      const isSelected = selectedRoomId === slot.room.id;
                      const styleMap: Record<
                        KeyState,
                        { card: string; num: string; state: string; sub: string }
                      > = {
                        occupied: {
                          card: 'border-[#b84a68] bg-[#fce8ec]',
                          num: 'text-[#8f1d3b]',
                          state: 'text-[#8f1d3b]',
                          sub: 'text-[#8f1d3b]',
                        },
                        maintenance: {
                          card: 'border-amber-500 bg-amber-50',
                          num: 'text-amber-900',
                          state: 'text-amber-800',
                          sub: 'text-amber-800',
                        },
                        free: {
                          card: 'border-[#1f8a67] bg-[#e3f6ee]',
                          num: 'text-[#0b664b]',
                          state: 'text-[#0b664b]',
                          sub: 'text-[#0b664b]',
                        },
                      };
                      const st = styleMap[slot.state];
                      const subLabel =
                        slot.state === 'occupied' && slot.stayBooking
                          ? `Out ${formatDayShort(slot.stayBooking.checkOutDate)}`
                          : slot.state === 'maintenance' && slot.maintenance
                            ? slot.maintenance.expectedReadyDate
                              ? todayIST >= slot.maintenance.expectedReadyDate
                                ? 'Overdue'
                                : `Ready ${formatDayShort(slot.maintenance.expectedReadyDate)}`
                              : 'Until fixed'
                            : 'Tap to book';
                      const stateLabel =
                        slot.state === 'occupied'
                          ? 'Occupied'
                          : slot.state === 'maintenance'
                            ? 'Maintenance'
                            : 'Free';

                      return (
                        <button
                          key={slot.room.id}
                          type="button"
                          onClick={() => setSelectedRoomId(slot.room.id)}
                          className={`group relative flex min-h-36 cursor-pointer flex-col items-center justify-start rounded-t-full rounded-b-xl border-2 px-2 pt-3 pb-3 text-center transition hover:-translate-y-0.5 ${st.card} ${
                            isSelected
                              ? 'ring-2 ring-white ring-offset-2 ring-offset-[#4a3222]'
                              : ''
                          }`}
                        >
                          {/* Key punch hole */}
                          <span className="mb-3 h-4 w-4 rounded-full bg-[#3c2719] shadow-inner" />

                          <span
                            className={`text-2xl leading-none font-bold tabular-nums ${st.num}`}
                          >
                            {slot.room.number}
                          </span>
                          <span className="mt-1.5 text-[11px] font-medium text-slate-600">
                            {slot.room.type}
                          </span>
                          <span className={`mt-1 text-xs font-bold ${st.state}`}>
                            {stateLabel}
                          </span>
                          <span className={`mt-0.5 text-[11px] font-medium ${st.sub}`}>
                            {subLabel}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </section>
              ))}
            </div>
          )}
        </div>

        {/* RIGHT: Selected Room Detail Panel */}
        <aside className="rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs xl:sticky xl:top-6 xl:col-span-3">
          {!selectedSlot ? (
            <p className="text-sm text-slate-500">Tap a key on the rack to see details.</p>
          ) : selectedSlot.state === 'occupied' && selectedSlot.stayBooking ? (
            <div className="space-y-4">
              <div>
                <h2 className="text-2xl font-bold tabular-nums text-slate-900">
                  Room {selectedSlot.room.number}
                </h2>
                <p className="mt-0.5 text-sm font-semibold text-[#9b1c3c]">
                  Occupied · {selectedSlot.room.type}
                </p>
              </div>

              <div className="space-y-1 text-sm text-slate-700">
                <p className="font-semibold text-slate-900">
                  {selectedSlot.stayBooking.guestName}
                </p>
                <p className="tabular-nums">
                  Check-out: {formatDayShort(selectedSlot.stayBooking.checkOutDate)}
                </p>
                {selectedSlot.stayBooking.guestPhone && (
                  <p className="text-xs text-slate-500 tabular-nums">
                    {selectedSlot.stayBooking.guestPhone}
                  </p>
                )}
              </div>

              <div className="space-y-2.5 pt-1">
                <button
                  type="button"
                  onClick={() => handleCheckOut(selectedSlot.stayBooking!)}
                  className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center rounded-xl bg-[#0b7054] px-4 text-sm font-semibold text-white transition hover:bg-[#085c44]"
                >
                  Check out
                </button>
                <button
                  type="button"
                  onClick={() => openExtendStay(selectedSlot.stayBooking!)}
                  className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center rounded-xl border border-[#0b7054]/40 bg-white px-4 text-sm font-semibold text-[#0b7054] transition hover:bg-[#e3f5ed]"
                >
                  Extend stay
                </button>
              </div>
            </div>
          ) : selectedSlot.state === 'maintenance' && selectedSlot.maintenance ? (
            <div className="space-y-4">
              <div>
                <h2 className="text-2xl font-bold tabular-nums text-slate-900">
                  Room {selectedSlot.room.number}
                </h2>
                <p className="mt-0.5 text-sm font-semibold text-amber-800">
                  Maintenance · {selectedSlot.room.type}
                </p>
              </div>

              <div className="space-y-1.5 rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-xs text-amber-900">
                <p className="font-semibold text-slate-900">
                  {selectedSlot.maintenance.issueDescription}
                </p>
                <p className="tabular-nums">
                  Started: <strong>{formatDateDDMMYYYY(selectedSlot.maintenance.startDate)}</strong>
                </p>
                <p className="tabular-nums">
                  Expected ready:{' '}
                  <strong>
                    {selectedSlot.maintenance.expectedReadyDate
                      ? formatDateDDMMYYYY(selectedSlot.maintenance.expectedReadyDate)
                      : 'Open-ended (until fixed)'}
                  </strong>
                </p>
                {selectedSlot.maintenance.expectedReadyDate &&
                  todayIST >= selectedSlot.maintenance.expectedReadyDate &&
                  selectedSlot.maintenance.status === 'open' && (
                    <p className="font-semibold text-rose-700">
                      Past expected date — kept blocked until marked fixed.
                    </p>
                  )}
                {selectedSlot.maintenance.notes && (
                  <p className="text-slate-700">{selectedSlot.maintenance.notes}</p>
                )}
              </div>

              {selectedSlot.maintenance.status === 'open' && (
                <button
                  type="button"
                  onClick={() => setFixTarget(selectedSlot.maintenance)}
                  className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-xl bg-[#0b7054] px-4 text-sm font-semibold text-white transition hover:bg-[#085c44]"
                >
                  <Wrench className="h-4 w-4" />
                  Mark as Fixed
                </button>
              )}
            </div>
          ) : (
            <div className="space-y-4">
              <div>
                <h2 className="text-2xl font-bold tabular-nums text-slate-900">
                  Room {selectedSlot.room.number}
                </h2>
                <p className="mt-0.5 text-sm font-semibold text-[#0b664b]">
                  Free · {selectedSlot.room.type}
                </p>
              </div>

              <div className="rounded-xl bg-[#e3f5ed] px-3.5 py-3 text-sm text-[#0b664b]">
                <p className="font-semibold tabular-nums">
                  Standard rate: {formatINR(selectedSlot.room.pricePerNight)} / night
                </p>
                <p className="mt-0.5 text-xs text-slate-600">
                  GST inclusive · editable per booking or by Admin
                </p>
              </div>

              {canWalkInNow ? (
                <button
                  type="button"
                  onClick={() => {
                    setPreselectRoomId(selectedSlot.room.id);
                    setWalkInOpen(true);
                  }}
                  className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center rounded-xl bg-[#0b7054] px-4 text-sm font-semibold text-white transition hover:bg-[#085c44]"
                >
                  Book this room
                </button>
              ) : (
                <div className="space-y-2.5">
                  <p className="text-xs text-slate-500">
                    Walk-in check-in requires today&apos;s date (IST). For{' '}
                    {formatDayShort(activeStart)}, hold a reservation instead.
                  </p>
                  <button
                    type="button"
                    onClick={() => setReservationOpen(true)}
                    className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center rounded-xl bg-[#0b7054] px-4 text-sm font-semibold text-white transition hover:bg-[#085c44]"
                  >
                    Reserve {selectedSlot.room.type}
                  </button>
                  <button
                    type="button"
                    onClick={() => navigate('/front-desk')}
                    className="inline-flex min-h-10 w-full cursor-pointer items-center justify-center rounded-xl border border-[#0b7054]/40 bg-white px-4 text-sm font-semibold text-[#0b7054] transition hover:bg-[#e3f5ed]"
                  >
                    Go to Front Desk
                  </button>
                </div>
              )}

              <button
                type="button"
                onClick={() => setMaintRoom(selectedSlot.room)}
                className="inline-flex min-h-10 w-full cursor-pointer items-center justify-center gap-2 rounded-xl border border-amber-300 bg-amber-50 px-4 text-sm font-semibold text-amber-900 transition hover:bg-amber-100"
              >
                <Wrench className="h-4 w-4" />
                Mark Maintenance
              </button>
            </div>
          )}
        </aside>
      </div>

      {/* Walk-in Modal */}
      <WalkInModal
        open={walkInOpen}
        onClose={() => {
          setWalkInOpen(false);
          setPreselectRoomId(null);
        }}
        onSaved={() => void loadData()}
        bookingSources={bookingSources}
        defaultTaxRate={settings?.defaultTaxRate}
        initialCheckIn={todayIST}
        initialCheckOut={
          checkOutDate > todayIST ? checkOutDate : addDaysISO(todayIST, 1)
        }
        initialRoomIds={preselectedRoomIds}
      />

      {/* Future Reservation Modal (from Free key on future date) */}
      <ReservationModal
        open={reservationOpen}
        onClose={() => setReservationOpen(false)}
        onSaved={() => void loadData()}
        initialCheckIn={activeStart >= todayIST ? activeStart : todayIST}
        initialCheckOut={activeEnd > (activeStart >= todayIST ? activeStart : todayIST) ? activeEnd : addDaysISO(todayIST, 1)}
        initialRoomType={selectedSlot?.room.type}
      />

      {/* Start Maintenance Modal */}
      <StartMaintenanceModal
        open={Boolean(maintRoom)}
        room={maintRoom}
        initialStartDate={activeStart}
        onClose={() => setMaintRoom(null)}
        onSaved={() => void loadData()}
      />

      {/* Mark as Fixed Modal */}
      <MarkFixedModal
        open={Boolean(fixTarget)}
        maintenance={fixTarget}
        onClose={() => setFixTarget(null)}
        onSaved={() => void loadData()}
      />

      {/* Extend Stay Modal */}
      <Modal
        open={Boolean(extendTarget)}
        onClose={() => !extending && setExtendTarget(null)}
        title={`Extend stay · ${extendTarget?.guestName ?? ''}`}
        description="Updates the booking check-out date, checks availability on the server, and recalculates the bill."
        maxWidthClass="max-w-md"
      >
        <form onSubmit={handleSaveExtend} className="space-y-4">
          {extendError && <ErrorBanner message={extendError} />}
          {extendTarget && (
            <p className="text-sm text-slate-600 tabular-nums">
              Current check-in: <strong>{formatDateDDMMYYYY(extendTarget.checkInDate)}</strong> ·
              Current check-out: <strong>{formatDateDDMMYYYY(extendTarget.checkOutDate)}</strong>
            </p>
          )}
          <DateInput
            label="New Check-out Date"
            value={extendCheckOut}
            min={extendTarget ? addDaysISO(extendTarget.checkInDate, 1) : undefined}
            onChange={setExtendCheckOut}
          />
          <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">
            <Button variant="secondary" onClick={() => setExtendTarget(null)} disabled={extending}>
              Cancel
            </Button>
            <Button type="submit" isLoading={extending}>
              Save new check-out
            </Button>
          </div>
        </form>
      </Modal>

      {/* Admin Manage Rooms Modal (Add / Edit / Delete Unused) */}
      {isAdmin && (
        <Modal
          open={manageOpen}
          onClose={() => setManageOpen(false)}
          title="Manage Rooms"
          description="Admin only — add, edit, or delete unused rooms. Base rates are editable anytime."
          maxWidthClass="max-w-3xl"
        >
          <div className="space-y-4">
            <div className="flex justify-end">
              <Button size="sm" onClick={openAdd}>
                <Plus className="h-4 w-4" />
                Add Room
              </Button>
            </div>
            <div className="max-h-96 overflow-y-auto rounded-xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-sm">
                <thead className="bg-slate-50 text-left text-xs font-semibold tracking-wide text-slate-500 uppercase">
                  <tr>
                    <th className="px-4 py-3">Room</th>
                    <th className="px-4 py-3">Type</th>
                    <th className="px-4 py-3 text-right">Base Rate / Night</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {Array.from(
                    rooms.reduce((map, room) => {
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
                    .flatMap(([floorName, floorRooms]) => [
                      <tr key={`hdr-${floorName}`} className="bg-slate-100/80">
                        <td
                          colSpan={4}
                          className="px-4 py-2 text-xs font-bold tracking-wide text-slate-700 uppercase"
                        >
                          {floorName} ({floorRooms.length})
                        </td>
                      </tr>,
                      ...floorRooms.map((room) => (
                        <tr key={room.id}>
                          <td className="px-4 py-3 font-bold tabular-nums text-slate-900">
                            {room.number}
                          </td>
                          <td className="px-4 py-3 text-slate-700">{room.type}</td>
                          <td className="px-4 py-3 text-right font-semibold tabular-nums text-slate-900">
                            {formatINR(room.pricePerNight)}
                          </td>
                          <td className="px-4 py-3 text-right">
                            <div className="inline-flex items-center gap-1">
                              <Button variant="ghost" size="sm" onClick={() => openEdit(room)}>
                                <Pencil className="h-3.5 w-3.5" /> Edit
                              </Button>
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() => setConfirmDeleteRoom(room)}
                                className="text-rose-600 hover:bg-rose-50"
                                aria-label={`Delete room ${room.number}`}
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </Button>
                            </div>
                          </td>
                        </tr>
                      )),
                    ])}
                </tbody>
              </table>
            </div>
          </div>
        </Modal>
      )}

      {/* Add / Edit Room Form Modal */}
      <Modal
        open={formOpen}
        onClose={() => !saving && setFormOpen(false)}
        title={editingRoom ? `Edit Room ${editingRoom.number}` : 'Add New Room'}
        description="Price changes apply to future bookings only; existing invoices stay unchanged."
      >
        <form onSubmit={handleSaveRoom} className="space-y-4" noValidate>
          {formError && <ErrorBanner message={formError} />}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Input
              label="Room Number"
              value={form.number}
              onChange={(e) => setForm((p) => ({ ...p, number: e.target.value }))}
              required
            />
            <div className="space-y-1.5">
              <label htmlFor="rooms-page-type" className="block text-sm font-medium text-slate-700">
                Room Type<span className="ml-0.5 text-rose-600">*</span>
              </label>
              <select
                id="rooms-page-type"
                value={form.type}
                onChange={(e) => {
                  const nextType = e.target.value as RoomType;
                  setForm((p) => ({
                    ...p,
                    type: nextType,
                    pricePerNight: editingRoom
                      ? p.pricePerNight
                      : nextType === '3 Bedroom'
                        ? '2700'
                        : '2000',
                  }));
                }}
                className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm"
              >
                {ROOM_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Input
              label="Price per Night (₹)"
              type="number"
              min="1"
              step="1"
              value={form.pricePerNight}
              onChange={(e) => setForm((p) => ({ ...p, pricePerNight: e.target.value }))}
              className="tabular-nums"
              required
            />
            <Input
              label="Floor (optional)"
              value={form.floor}
              onChange={(e) => setForm((p) => ({ ...p, floor: e.target.value }))}
            />
          </div>
          <Input
            label="Notes (optional)"
            value={form.notes}
            onChange={(e) => setForm((p) => ({ ...p, notes: e.target.value }))}
          />
          <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">
            <Button variant="secondary" onClick={() => setFormOpen(false)} disabled={saving}>
              Cancel
            </Button>
            <Button type="submit" isLoading={saving}>
              {editingRoom ? 'Save Changes' : 'Add Room'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Delete Unused Room Confirmation Modal */}
      <Modal
        open={Boolean(confirmDeleteRoom)}
        onClose={() => !deleting && setConfirmDeleteRoom(null)}
        title={`Delete Room ${confirmDeleteRoom?.number ?? ''}?`}
        description="Rooms with active or past bookings cannot be deleted."
        maxWidthClass="max-w-md"
      >
        <div className="space-y-4">
          <p className="text-sm text-slate-600">
            Remove <strong className="text-slate-900">Room {confirmDeleteRoom?.number}</strong>{' '}
            permanently?
          </p>
          <div className="flex justify-end gap-2">
            <Button
              variant="secondary"
              onClick={() => setConfirmDeleteRoom(null)}
              disabled={deleting}
            >
              Cancel
            </Button>
            <Button variant="danger" isLoading={deleting} onClick={() => void handleDeleteRoom()}>
              Delete Room
            </Button>
          </div>
        </div>
      </Modal>
      <CheckOutModal
        booking={checkOutTarget}
        onClose={() => setCheckOutTarget(null)}
        onCheckedOut={() => void loadData()}
      />
    </div>
  );
}
