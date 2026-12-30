import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  BedDouble,
  CalendarArrowDown,
  CalendarArrowUp,
  CalendarPlus,
  CalendarRange,
  Loader2,
} from 'lucide-react';
import { api } from '../services/api';
import { useToast } from '../context/ToastContext';
import {
  DEFAULT_BOOKING_SOURCES,
  FLOOR_ORDER,
  type AppSettings,
  type Booking,
  type DayAvailability,
  type Room,
} from '../types';
import { formatINR } from '../utils/currency';
import { addDaysISO, formatDateDDMMYYYY, getTodayIST } from '../utils/dates';
import { CheckOutModal } from '../components/bookings/CheckOutModal';
import { NewBookingChooserModal } from '../components/bookings/NewBookingChooserModal';
import { ReservationModal } from '../components/bookings/ReservationModal';
import { WalkInModal } from '../components/bookings/WalkInModal';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { DateInput } from '../components/ui/DateInput';
import { EmptyState } from '../components/ui/EmptyState';
import { ErrorBanner } from '../components/ui/ErrorBanner';

const SHORT_WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MAX_RANGE_DAYS = 62;

function getWeekdayLabel(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number);
  return SHORT_WEEKDAYS[new Date(y, (m || 1) - 1, d || 1).getDay()] ?? '';
}

function diffDaysInclusive(startISO: string, endISO: string): number {
  const [sy, sm, sd] = startISO.split('-').map(Number);
  const [ey, em, ed] = endISO.split('-').map(Number);
  const s = Date.UTC(sy, (sm || 1) - 1, sd || 1);
  const e = Date.UTC(ey, (em || 1) - 1, ed || 1);
  return Math.round((e - s) / 86_400_000) + 1;
}

export function FrontDeskPage() {
  const { showToast } = useToast();
  const todayIST = getTodayIST();

  // Inbuilt default: 10-day range starting today IST ([today, today + 9] inclusive)
  const [fromDate, setFromDate] = useState(todayIST);
  const [toDate, setToDate] = useState(addDaysISO(todayIST, 9));
  // Active single day inside the range used to display the Occupied Rooms section below
  const [activeDay, setActiveDay] = useState(todayIST);

  const [rooms, setRooms] = useState<Room[]>([]);
  const [bookings, setBookings] = useState<Booking[]>([]);
  const [rangeDays, setRangeDays] = useState<DayAvailability[]>([]);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyBookingId, setBusyBookingId] = useState<string | null>(null);

  // Existing Reservation / Walk-in booking flow
  const [chooserOpen, setChooserOpen] = useState(false);
  const [reservationModalOpen, setReservationModalOpen] = useState(false);
  const [walkInModalOpen, setWalkInModalOpen] = useState(false);
  const [checkInTarget, setCheckInTarget] = useState<Booking | null>(null);
  const [checkOutTarget, setCheckOutTarget] = useState<Booking | null>(null);

  const bookingSources = useMemo(() => {
    const list = settings?.bookingSources;
    return list && list.length > 0 ? list : DEFAULT_BOOKING_SOURCES;
  }, [settings]);

  const spanDays =
    fromDate && toDate && toDate >= fromDate ? diffDaysInclusive(fromDate, toDate) : 0;
  const isValidRange = spanDays >= 1 && spanDays <= MAX_RANGE_DAYS + 1;

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [roomList, bkList, settingsData] = await Promise.all([
        api.getRooms(),
        api.getBookings(),
        api.getSettings(),
      ]);
      setRooms(roomList);
      setBookings(bkList);
      setSettings(settingsData);

      if (fromDate && toDate && toDate >= fromDate) {
        const count = diffDaysInclusive(fromDate, toDate);
        if (count > MAX_RANGE_DAYS + 1) {
          setRangeDays([]);
          setError(`Date range cannot exceed ${MAX_RANGE_DAYS + 1} days.`);
        } else {
          const calRes = await api.getCalendarRange(fromDate, toDate);
          setRangeDays(calRes.days);
        }
      } else {
        setRangeDays([]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load front desk data.');
    } finally {
      setLoading(false);
    }
  }, [fromDate, toDate]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  // Keep activeDay inside [fromDate, toDate]
  useEffect(() => {
    if (!fromDate || !toDate || toDate < fromDate) return;
    if (activeDay < fromDate || activeDay > toDate) {
      setActiveDay(todayIST >= fromDate && todayIST <= toDate ? todayIST : fromDate);
    }
  }, [fromDate, toDate, activeDay, todayIST]);

  const resetToNext10Days = () => {
    setFromDate(todayIST);
    setToDate(addDaysISO(todayIST, 9));
    setActiveDay(todayIST);
  };

  // Range aggregate metadata (counts only for Reserved & Available)
  const rangeMeta = useMemo(() => {
    const totalRooms = rooms.length;
    if (rangeDays.length === 0) {
      return {
        totalRooms,
        dayCount: 0,
        peakOccupied: 0,
        peakOccupiedDate: null as string | null,
        peakMaint: 0,
        peakReserved: 0,
        peakReservedDate: null as string | null,
        minAvailable: totalRooms,
        minAvailableDate: null as string | null,
        totalOccNights: 0,
        totalResNights: 0,
        totalAvailNights: 0,
        avgOccPct: 0,
        avgCommittedPct: 0,
        byType: [] as Array<{
          roomType: string;
          total: number;
          peakOccupied: number;
          peakReserved: number;
          minAvailable: number;
        }>,
      };
    }

    let peakOccupied = -1;
    let peakOccupiedDate: string | null = null;
    let peakMaint = 0;
    let peakReserved = -1;
    let peakReservedDate: string | null = null;
    let minAvailable = Infinity;
    let minAvailableDate: string | null = null;
    let totalOccNights = 0;
    let totalResNights = 0;
    let totalAvailNights = 0;
    let totalCapacityNights = 0;

    const typeMap = new Map<
      string,
      { roomType: string; total: number; peakOccupied: number; peakReserved: number; minAvailable: number }
    >();

    for (const day of rangeDays) {
      totalOccNights += day.occupied;
      totalResNights += day.reserved;
      totalAvailNights += day.available;
      totalCapacityNights += day.total;

      if (day.occupied > peakOccupied) {
        peakOccupied = day.occupied;
        peakOccupiedDate = day.date;
      }
      if ((day.maintenance ?? 0) > peakMaint) {
        peakMaint = day.maintenance ?? 0;
      }
      if (day.reserved > peakReserved) {
        peakReserved = day.reserved;
        peakReservedDate = day.date;
      }
      if (day.available < minAvailable) {
        minAvailable = day.available;
        minAvailableDate = day.date;
      }

      for (const item of day.byType) {
        const cur = typeMap.get(item.roomType) ?? {
          roomType: item.roomType,
          total: item.total,
          peakOccupied: 0,
          peakReserved: 0,
          minAvailable: item.total,
        };
        cur.total = Math.max(cur.total, item.total);
        cur.peakOccupied = Math.max(cur.peakOccupied, item.occupied);
        cur.peakReserved = Math.max(cur.peakReserved, item.reserved);
        cur.minAvailable = Math.min(cur.minAvailable, item.available);
        typeMap.set(item.roomType, cur);
      }
    }

    const avgOccPct =
      totalCapacityNights > 0 ? Math.round((totalOccNights / totalCapacityNights) * 100) : 0;
    const avgCommittedPct =
      totalCapacityNights > 0
        ? Math.round(((totalOccNights + totalResNights) / totalCapacityNights) * 100)
        : 0;

    return {
      totalRooms: rangeDays[0].total || totalRooms,
      dayCount: rangeDays.length,
      peakOccupied: Math.max(0, peakOccupied),
      peakOccupiedDate,
      peakMaint,
      peakReserved: Math.max(0, peakReserved),
      peakReservedDate,
      minAvailable: Number.isFinite(minAvailable) ? minAvailable : totalRooms,
      minAvailableDate,
      totalOccNights,
      totalResNights,
      totalAvailNights,
      avgOccPct,
      avgCommittedPct,
      byType: Array.from(typeMap.values()),
    };
  }, [rangeDays, rooms.length]);

  // Per-day arrivals & departures counts (metadata column in the 10-day table)
  const dailyMovement = useMemo(() => {
    const map = new Map<string, { arrivals: number; departures: number }>();
    for (const day of rangeDays) {
      map.set(day.date, { arrivals: 0, departures: 0 });
    }
    for (const bk of bookings) {
      if (bk.status === 'cancelled' || bk.status === 'no_show') continue;
      if (bk.status === 'reserved') {
        const arr = map.get(bk.checkInDate);
        if (arr) arr.arrivals += Math.max(1, bk.numRooms || 1);
      }
      if (bk.status === 'checked_in' || bk.status === 'reserved') {
        const dep = map.get(bk.checkOutDate);
        if (dep) dep.departures += Math.max(1, bk.numRooms || 1);
      }
    }
    return map;
  }, [rangeDays, bookings]);

  // Today's arrivals and departures (always IST today)
  const todayArrivals = useMemo(
    () => bookings.filter((b) => b.status === 'reserved' && b.checkInDate === todayIST),
    [bookings, todayIST],
  );

  const todayDepartures = useMemo(
    () => bookings.filter((b) => b.status === 'checked_in' && b.checkOutDate === todayIST),
    [bookings, todayIST],
  );

  // Occupied rooms for activeDay, grouped by actual DB floor
  const occupiedByFloor = useMemo(() => {
    const occupiedRooms: Array<{ room: Room; booking: Booking }> = [];
    for (const room of rooms) {
      const stay = bookings.find((bk) => {
        if (bk.status !== 'checked_in') return false;
        if (!(bk.checkInDate <= activeDay && bk.checkOutDate > activeDay)) return false;
        return bk.roomIds.includes(room.id) || bk.roomId === room.id;
      });
      if (stay) {
        occupiedRooms.push({ room, booking: stay });
      }
    }

    const map = new Map<string, Array<{ room: Room; booking: Booking }>>();
    for (const item of occupiedRooms) {
      const floorName = item.room.floor || 'Unassigned floor';
      const list = map.get(floorName) ?? [];
      list.push(item);
      map.set(floorName, list);
    }

    return {
      totalOccupied: occupiedRooms.length,
      groups: Array.from(map.entries()).sort((a, b) => {
        const ia = FLOOR_ORDER.indexOf(a[0] as (typeof FLOOR_ORDER)[number]);
        const ib = FLOOR_ORDER.indexOf(b[0] as (typeof FLOOR_ORDER)[number]);
        return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
      }),
    };
  }, [rooms, bookings, activeDay]);

  const handleCheckIn = async (bk: Booking) => {
    // Reservations always go through WalkInModal so room numbers are assigned only at check-in
    if (bk.bookingMode === 'reservation' || bk.roomIds.length === 0) {
      setCheckInTarget(bk);
      setWalkInModalOpen(true);
      return;
    }
    setBusyBookingId(bk.id);
    try {
      await api.checkInBooking(bk.id);
      showToast(`Checked in ${bk.guestName}.`, 'success');
      await loadData();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Check-in failed.', 'error');
    } finally {
      setBusyBookingId(null);
    }
  };

  const handleCheckOut = (bk: Booking) => {
    setCheckOutTarget(bk);
  };

  const reservationDefaultCheckIn = activeDay >= todayIST ? activeDay : todayIST;
  const reservationDefaultCheckOut = addDaysISO(reservationDefaultCheckIn, 1);

  return (
    <div className="space-y-6">
      {/* Header: title, date range selector, Next 10 days preset, and single New booking button */}
      <div className="flex flex-col gap-4 xl:flex-row xl:items-end xl:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
            Front Desk
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Range availability analysis (10-day default), arrivals, departures, and occupied rooms.
          </p>
        </div>

        <div className="flex flex-wrap items-end gap-3">
          <div className="w-40">
            <DateInput
              label="From Date"
              value={fromDate}
              onChange={(next) => {
                if (!next) return;
                setFromDate(next);
                if (toDate && next > toDate) {
                  setToDate(addDaysISO(next, 9));
                }
              }}
            />
          </div>
          <div className="w-40">
            <DateInput
              label="To Date"
              value={toDate}
              min={fromDate || undefined}
              onChange={(next) => {
                if (next) setToDate(next);
              }}
            />
          </div>
          <Button variant="secondary" onClick={resetToNext10Days}>
            <CalendarRange className="h-4 w-4" />
            Next 10 days
          </Button>
          <Button size="lg" onClick={() => setChooserOpen(true)}>
            <CalendarPlus className="h-4 w-4" />
            New booking
          </Button>
        </div>
      </div>

      {error && <ErrorBanner message={error} onRetry={() => void loadData()} />}

      {/* 1. Summary Boxes for Selected Date Range (Reserved & Available are counts only) */}
      <section aria-label="Range summary counts" className="space-y-3">
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <Card className="p-5">
            <p className="text-xs font-semibold tracking-wide text-slate-500 uppercase">Total Rooms</p>
            <p className="mt-2 text-3xl font-bold tabular-nums text-slate-900">
              {rangeMeta.totalRooms}
            </p>
            <p className="mt-1 text-xs text-slate-500 tabular-nums">
              {isValidRange
                ? `${rangeMeta.dayCount || spanDays} ${spanDays === 1 ? 'day' : 'days'} selected${rangeMeta.peakMaint > 0 ? ` · Peak maint: ${rangeMeta.peakMaint}` : ''}`
                : 'Select a valid range'}
            </p>
          </Card>

          <Card className="border-rose-200 bg-rose-50/70 p-5">
            <p className="text-xs font-semibold tracking-wide text-rose-700 uppercase">
              Peak Occupied
            </p>
            <p className="mt-2 text-3xl font-bold tabular-nums text-rose-700">
              {rangeMeta.peakOccupied}
            </p>
            <p className="mt-1 text-xs text-rose-700/80 tabular-nums">
              {rangeMeta.peakOccupiedDate
                ? `Avg ${rangeMeta.avgOccPct}% · Max ${formatDateDDMMYYYY(rangeMeta.peakOccupiedDate)}`
                : 'Checked-in rooms'}
            </p>
          </Card>

          <Card className="border-amber-200 bg-amber-50/70 p-5">
            <p className="text-xs font-semibold tracking-wide text-amber-800 uppercase">
              Peak Reserved
            </p>
            <p className="mt-2 text-3xl font-bold tabular-nums text-amber-800">
              {rangeMeta.peakReserved}
            </p>
            <p className="mt-1 text-xs text-amber-900/80 tabular-nums">
              {rangeMeta.peakReservedDate
                ? `Count only · Max ${formatDateDDMMYYYY(rangeMeta.peakReservedDate)}`
                : 'Count only'}
            </p>
          </Card>

          <Card
            className={
              rangeMeta.minAvailable === 0
                ? 'border-rose-300 bg-rose-50 p-5'
                : 'border-emerald-200 bg-emerald-50/70 p-5'
            }
          >
            <p
              className={`text-xs font-semibold tracking-wide uppercase ${
                rangeMeta.minAvailable === 0 ? 'text-rose-700' : 'text-emerald-700'
              }`}
            >
              Lowest Available
            </p>
            <p
              className={`mt-2 text-3xl font-bold tabular-nums ${
                rangeMeta.minAvailable === 0 ? 'text-rose-700' : 'text-emerald-700'
              }`}
            >
              {rangeMeta.minAvailable}
            </p>
            <p
              className={`mt-1 text-xs tabular-nums ${
                rangeMeta.minAvailable === 0 ? 'text-rose-700/80' : 'text-emerald-800/80'
              }`}
            >
              {rangeMeta.minAvailableDate
                ? `Count only · Min ${formatDateDDMMYYYY(rangeMeta.minAvailableDate)}`
                : 'Count only'}
            </p>
          </Card>
        </div>

        {rangeMeta.byType.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
            <span className="font-semibold text-slate-500">Range by room type:</span>
            {rangeMeta.byType.map((item) => (
              <span
                key={item.roomType}
                className="rounded-full bg-white px-3 py-1 font-medium tabular-nums ring-1 ring-inset ring-slate-200"
              >
                <strong className="text-slate-900">{item.roomType}:</strong>{' '}
                {item.total} total ·{' '}
                <span className="text-rose-700">peak {item.peakOccupied} occ</span> ·{' '}
                <span className="text-amber-800">peak {item.peakReserved} res</span> ·{' '}
                <span
                  className={`font-semibold ${
                    item.minAvailable === 0 ? 'text-rose-700' : 'text-emerald-700'
                  }`}
                >
                  min {item.minAvailable} free
                </span>
              </span>
            ))}
          </div>
        )}
      </section>

      {/* 2. Inbuilt 10-Day (or Custom N-Day) Metadata Table */}
      <Card className="overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50 px-5 py-3.5">
          <div>
            <h2 className="text-sm font-bold text-slate-900">
              {rangeMeta.dayCount === 10
                ? '10-Day Metadata & Outlook'
                : `${rangeMeta.dayCount || spanDays}-Day Metadata & Outlook`}
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Click any date row to view its checked-in occupied rooms below. Reserved and Available are counts only.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs tabular-nums">
            <Badge tone="teal">Avg Occ: {rangeMeta.avgOccPct}%</Badge>
            <Badge tone="blue">Committed: {rangeMeta.avgCommittedPct}%</Badge>
          </div>
        </div>

        {loading && rangeDays.length === 0 ? (
          <div className="flex min-h-40 items-center justify-center p-8">
            <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
          </div>
        ) : rangeDays.length === 0 ? (
          <div className="p-6">
            <EmptyState
              icon={CalendarRange}
              title="No range metadata to display"
              description="Choose a valid From and To date (up to 63 days)."
            />
          </div>
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-sm">
                <thead className="bg-white text-left text-xs font-semibold tracking-wide text-slate-500 uppercase">
                  <tr>
                    <th className="px-4 py-3">Date</th>
                    <th className="px-3 py-3 text-right">Total</th>
                    <th className="px-3 py-3 text-right">Occupied</th>
                    <th className="px-3 py-3 text-right">Maint</th>
                    <th className="px-3 py-3 text-right">Reserved</th>
                    <th className="px-3 py-3 text-right">Available</th>
                    <th className="px-3 py-3">2 Bedroom</th>
                    <th className="px-3 py-3">3 Bedroom</th>
                    <th className="px-3 py-3 text-center">Arr / Dep</th>
                    <th className="px-3 py-3 text-right">Occ %</th>
                    <th className="px-4 py-3 text-right">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {rangeDays.map((day) => {
                    const isToday = day.date === todayIST;
                    const isActive = day.date === activeDay;
                    const type2 = day.byType.find((t) => t.roomType === '2 Bedroom');
                    const type3 = day.byType.find((t) => t.roomType === '3 Bedroom');
                    const mov = dailyMovement.get(day.date) ?? { arrivals: 0, departures: 0 };
                    const committedPct =
                      day.total > 0
                        ? Math.round(((day.occupied + day.reserved) / day.total) * 100)
                        : 0;
                    const statusTone =
                      day.available === 0 ? 'rose' : day.available <= 2 ? 'amber' : 'green';
                    const statusLabel =
                      day.available === 0 ? 'Full' : day.available <= 2 ? 'Low' : 'Open';

                    return (
                      <tr
                        key={day.date}
                        onClick={() => setActiveDay(day.date)}
                        className={`cursor-pointer transition ${
                          isActive ? 'bg-teal-50/70' : 'hover:bg-slate-50'
                        }`}
                      >
                        <td className="px-4 py-3 whitespace-nowrap">
                          <div className="flex items-center gap-2">
                            <span className="font-semibold text-slate-900 tabular-nums">
                              {formatDateDDMMYYYY(day.date)}
                            </span>
                            <span className="text-xs text-slate-500">
                              {getWeekdayLabel(day.date)}
                            </span>
                            {isToday && <Badge tone="teal">Today</Badge>}
                          </div>
                        </td>
                        <td className="px-3 py-3 text-right tabular-nums text-slate-700">
                          {day.total}
                        </td>
                        <td className="px-3 py-3 text-right font-semibold tabular-nums text-rose-700">
                          {day.occupied}
                        </td>
                        <td className="px-3 py-3 text-right font-semibold tabular-nums text-amber-700">
                          {day.maintenance ?? 0}
                        </td>
                        <td className="px-3 py-3 text-right font-semibold tabular-nums text-amber-800">
                          {day.reserved}
                        </td>
                        <td
                          className={`px-3 py-3 text-right font-bold tabular-nums ${
                            day.available === 0 ? 'text-rose-700' : 'text-emerald-700'
                          }`}
                        >
                          {day.available}
                        </td>
                        <td className="px-3 py-3 text-xs whitespace-nowrap tabular-nums text-slate-600">
                          {type2 ? (
                            <>
                              <span
                                className={`font-semibold ${
                                  type2.available === 0 ? 'text-rose-700' : 'text-emerald-700'
                                }`}
                              >
                                {type2.available} free
                              </span>
                              {type2.reserved > 0 && (
                                <span className="text-amber-800"> · {type2.reserved} res</span>
                              )}
                            </>
                          ) : (
                            '—'
                          )}
                        </td>
                        <td className="px-3 py-3 text-xs whitespace-nowrap tabular-nums text-slate-600">
                          {type3 ? (
                            <>
                              <span
                                className={`font-semibold ${
                                  type3.available === 0 ? 'text-rose-700' : 'text-emerald-700'
                                }`}
                              >
                                {type3.available} free
                              </span>
                              {type3.reserved > 0 && (
                                <span className="text-amber-800"> · {type3.reserved} res</span>
                              )}
                            </>
                          ) : (
                            '—'
                          )}
                        </td>
                        <td className="px-3 py-3 text-center text-xs whitespace-nowrap tabular-nums text-slate-600">
                          <span className="text-amber-800">{mov.arrivals} in</span>
                          {' / '}
                          <span className="text-blue-700">{mov.departures} out</span>
                        </td>
                        <td className="px-3 py-3 text-right text-xs font-medium whitespace-nowrap tabular-nums text-slate-700">
                          {committedPct}%
                        </td>
                        <td className="px-4 py-3 text-right whitespace-nowrap">
                          <Badge tone={statusTone}>{statusLabel}</Badge>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {/* Room-nights totals footer */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 bg-slate-50 px-5 py-3 text-xs text-slate-600 tabular-nums">
              <span>
                Totals over <strong className="text-slate-900">{rangeMeta.dayCount}</strong>{' '}
                {rangeMeta.dayCount === 1 ? 'day' : 'days'}:{' '}
                <strong className="text-rose-700">{rangeMeta.totalOccNights}</strong> occupied ·{' '}
                <strong className="text-amber-800">{rangeMeta.totalResNights}</strong> reserved ·{' '}
                <strong className="text-emerald-700">{rangeMeta.totalAvailNights}</strong> free room-nights
              </span>
              <span className="text-slate-500">
                Occ % shows committed share (occupied + reserved) per night.
              </span>
            </div>
          </>
        )}
      </Card>

      {/* 3. Today's Arrivals & Departures (always IST today) */}
      <section
        aria-label="Today's arrivals and departures"
        className="grid grid-cols-1 gap-5 lg:grid-cols-2"
      >
        {/* Today's Arrivals */}
        <Card className="overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-5 py-3.5">
            <div className="flex items-center gap-2">
              <CalendarArrowDown className="h-4 w-4 text-teal-700" />
              <h2 className="text-sm font-bold text-slate-900">
                Today&apos;s arrivals ({formatDateDDMMYYYY(todayIST)})
              </h2>
            </div>
            <Badge tone="amber">{todayArrivals.length}</Badge>
          </div>

          {loading ? (
            <div className="flex min-h-28 items-center justify-center p-6">
              <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
            </div>
          ) : todayArrivals.length === 0 ? (
            <div className="p-6">
              <EmptyState
                icon={CalendarArrowDown}
                title="No arrivals scheduled today"
                description="Reservations checking in today will appear here."
              />
            </div>
          ) : (
            <ul className="divide-y divide-slate-100">
              {todayArrivals.map((bk) => {
                const count = Math.max(1, bk.numRooms || 1);
                const agreed = bk.agreedTotal ?? 0;
                const adv = bk.advanceTotal ?? 0;
                const balance = Math.max(0, agreed - adv);
                return (
                  <li
                    key={bk.id}
                    className="flex flex-wrap items-center justify-between gap-3 px-5 py-4"
                  >
                    <div className="min-w-0 space-y-1">
                      <p className="font-semibold text-slate-900">{bk.guestName}</p>
                      <p className="text-xs text-slate-500 tabular-nums">
                        {bk.guestPhone} ·{' '}
                        {bk.roomCounts && bk.roomCounts.length > 0
                          ? bk.roomCounts.map((rc) => `${rc.count}× ${rc.roomType}`).join(', ')
                          : `${count} × ${bk.roomType || '2 Bedroom'}`}
                      </p>
                      <p className="text-xs text-slate-600 tabular-nums">
                        {formatDateDDMMYYYY(bk.checkInDate)} → {formatDateDDMMYYYY(bk.checkOutDate)}
                        {agreed > 0 && (
                          <>
                            {' '}
                            · Adv {formatINR(adv)} · Bal {formatINR(balance)}
                          </>
                        )}
                      </p>
                    </div>
                    <Button
                      size="sm"
                      isLoading={busyBookingId === bk.id}
                      onClick={() => void handleCheckIn(bk)}
                    >
                      Check in
                    </Button>
                  </li>
                );
              })}
            </ul>
          )}
        </Card>

        {/* Today's Departures */}
        <Card className="overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-5 py-3.5">
            <div className="flex items-center gap-2">
              <CalendarArrowUp className="h-4 w-4 text-teal-700" />
              <h2 className="text-sm font-bold text-slate-900">
                Today&apos;s departures ({formatDateDDMMYYYY(todayIST)})
              </h2>
            </div>
            <Badge tone="blue">{todayDepartures.length}</Badge>
          </div>

          {loading ? (
            <div className="flex min-h-28 items-center justify-center p-6">
              <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
            </div>
          ) : todayDepartures.length === 0 ? (
            <div className="p-6">
              <EmptyState
                icon={CalendarArrowUp}
                title="No departures scheduled today"
                description="Checked-in guests departing today will appear here."
              />
            </div>
          ) : (
            <ul className="divide-y divide-slate-100">
              {todayDepartures.map((bk) => (
                <li
                  key={bk.id}
                  className="flex flex-wrap items-center justify-between gap-3 px-5 py-4"
                >
                  <div className="min-w-0 space-y-1">
                    <p className="font-semibold text-slate-900">{bk.guestName}</p>
                    <p className="text-xs text-slate-500 tabular-nums">
                      Room {bk.roomNumber} · {bk.guestPhone}
                    </p>
                    <p className="text-xs text-slate-600 tabular-nums">
                      Check-out: {formatDateDDMMYYYY(bk.checkOutDate)}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      size="sm"
                      isLoading={busyBookingId === bk.id}
                      onClick={() => void handleCheckOut(bk)}
                    >
                      Check out
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </section>

      {/* 4. Occupied Rooms, Grouped by Floor (for clicked/active day in the range) */}
      <section aria-label="Occupied rooms by floor" className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-bold text-slate-900">
            Occupied rooms ({occupiedByFloor.totalOccupied}) · {formatDateDDMMYYYY(activeDay)}
          </h2>
          <p className="text-xs text-slate-500">
            Click a row in the metadata table above to change this date. Available and reserved are shown as counts only.
          </p>
        </div>

        {loading ? (
          <Card className="flex min-h-40 items-center justify-center p-8">
            <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
          </Card>
        ) : occupiedByFloor.groups.length === 0 ? (
          <Card className="p-8">
            <EmptyState
              icon={BedDouble}
              title={`No occupied rooms on ${formatDateDDMMYYYY(activeDay)}`}
              description="Only rooms with checked-in guests are listed here."
            />
          </Card>
        ) : (
          <div className="space-y-5">
            {occupiedByFloor.groups.map(([floorName, items]) => (
              <div key={floorName} className="space-y-3">
                <h3 className="text-sm font-bold tracking-wide text-slate-700 uppercase">
                  {floorName} ({items.length})
                </h3>
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
                  {items.map(({ room, booking }) => (
                    <Card
                      key={room.id}
                      className="flex flex-col justify-between border-t-4 border-t-rose-600 p-5"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <p className="text-xs font-medium text-slate-500">{room.type}</p>
                          <p className="mt-0.5 text-2xl font-bold tabular-nums text-slate-900">
                            Room {room.number}
                          </p>
                        </div>
                        <Badge tone="rose">Occupied</Badge>
                      </div>

                      <div className="mt-4 rounded-xl bg-rose-50/70 px-3.5 py-3 ring-1 ring-rose-200/70">
                        <p className="text-sm font-bold text-rose-950">{booking.guestName}</p>
                        <p className="mt-1 text-xs font-semibold tabular-nums text-rose-700">
                          Check-out: {formatDateDDMMYYYY(booking.checkOutDate)}
                        </p>
                      </div>
                    </Card>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Shared Reservation / Walk-in Chooser Pop-up */}
      <NewBookingChooserModal
        open={chooserOpen}
        onClose={() => setChooserOpen(false)}
        onChooseReservation={() => setReservationModalOpen(true)}
        onChooseWalkIn={() => {
          setCheckInTarget(null);
          setWalkInModalOpen(true);
        }}
      />

      {/* Existing Reservation Form */}
      <ReservationModal
        open={reservationModalOpen}
        onClose={() => setReservationModalOpen(false)}
        onSaved={() => void loadData()}
        initialCheckIn={reservationDefaultCheckIn}
        initialCheckOut={reservationDefaultCheckOut}
      />

      {/* Existing Walk-in / Check-in Form (preserves ID autofill, Gender, NC, multi-room, rate override) */}
      <WalkInModal
        open={walkInModalOpen}
        onClose={() => {
          setWalkInModalOpen(false);
          setCheckInTarget(null);
        }}
        onSaved={() => void loadData()}
        bookingSources={bookingSources}
        defaultTaxRate={settings?.defaultTaxRate}
        checkInReservation={checkInTarget}
        initialCheckIn={checkInTarget ? undefined : todayIST}
        initialCheckOut={checkInTarget ? undefined : addDaysISO(todayIST, 1)}
      />
      <CheckOutModal
        booking={checkOutTarget}
        onClose={() => setCheckOutTarget(null)}
        onCheckedOut={() => void loadData()}
      />
    </div>
  );
}
