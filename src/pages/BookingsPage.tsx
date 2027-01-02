import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  Ban,
  CalendarCheck,
  CalendarPlus,
  Check,
  Download,
  Loader2,
  Plus,
  ReceiptText,
  Search,
  Settings2,
  Trash2,
  UserCheck,
  Wallet,
  X,
} from 'lucide-react';
import { api } from '../services/api';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import {
  DEFAULT_BOOKING_SOURCES,
  GENDER_LABELS,
  type AppSettings,
  type Bill,
  type Booking,
  type BookingStatus,
} from '../types';
import { formatINR } from '../utils/currency';
import { addDaysISO, formatDateDDMMYYYY, getTodayIST } from '../utils/dates';
import { CheckOutModal } from '../components/bookings/CheckOutModal';
import { EditWalkInModal } from '../components/bookings/EditWalkInModal';
import { NewBookingChooserModal } from '../components/bookings/NewBookingChooserModal';
import { PaymentsModal } from '../components/bookings/PaymentsModal';
import { ReservationModal } from '../components/bookings/ReservationModal';
import { WalkInModal } from '../components/bookings/WalkInModal';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card } from '../components/ui/Card';
import { DateInput } from '../components/ui/DateInput';
import { EmptyState } from '../components/ui/EmptyState';
import { ErrorBanner } from '../components/ui/ErrorBanner';
import { Modal } from '../components/ui/Modal';

function isInquiryBooking(b: Booking): boolean {
  return b.status === 'reserved' && b.bookingMode === 'reservation' && b.netAdvance <= 0;
}

function statusBadge(status: BookingStatus, isInquiry = false) {
  if (isInquiry) {
    return <Badge tone="teal">Inquiry</Badge>;
  }
  switch (status) {
    case 'reserved':
      return <Badge tone="amber">Reserved</Badge>;
    case 'checked_in':
      return <Badge tone="blue">Checked-in</Badge>;
    case 'checked_out':
      return <Badge tone="slate">Checked-out</Badge>;
    case 'cancelled':
      return <Badge tone="rose">Cancelled</Badge>;
    case 'no_show':
      return <Badge tone="slate">No-show</Badge>;
  }
}

export function BookingsPage() {
  const { isAdmin } = useAuth();
  const { showToast } = useToast();
  const [searchParams] = useSearchParams();

  const [bookings, setBookings] = useState<Booking[]>([]);
  const [billsByBookingId, setBillsByBookingId] = useState<Record<string, Bill>>({});
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const todayIST = getTodayIST();
  const [search, setSearch] = useState(() => searchParams.get('q') ?? '');
  const [statusFilter, setStatusFilter] = useState<'all' | 'inquiry' | BookingStatus>('all');
  const [fromDate, setFromDate] = useState(() => searchParams.get('from') ?? searchParams.get('date') ?? '');
  const [toDate, setToDate] = useState(() => searchParams.get('to') ?? searchParams.get('date') ?? '');
  const [windowDays, setWindowDays] = useState<number | null>(15);
  const [detailTarget, setDetailTarget] = useState<Booking | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  // "New booking" chooser modal (Reservation vs Walk-in)
  const [chooserOpen, setChooserOpen] = useState(false);
  const [presetCheckIn, setPresetCheckIn] = useState<string | undefined>(undefined);
  const [presetCheckOut, setPresetCheckOut] = useState<string | undefined>(undefined);

  // Reservation modal
  const [reservationModalOpen, setReservationModalOpen] = useState(false);
  const [editingReservation, setEditingReservation] = useState<Booking | null>(null);

  // Walk-in / Check-in / Edit Walk-in modals
  const [walkInModalOpen, setWalkInModalOpen] = useState(false);
  const [checkInTarget, setCheckInTarget] = useState<Booking | null>(null);
  const [editingWalkIn, setEditingWalkIn] = useState<Booking | null>(null);

  // Payments (advances & refunds) modal
  const [paymentsTarget, setPaymentsTarget] = useState<Booking | null>(null);
  const [checkOutTarget, setCheckOutTarget] = useState<Booking | null>(null);

  // Cancel modal (reason required)
  const [cancellingBooking, setCancellingBooking] = useState<Booking | null>(null);
  const [cancelReason, setCancelReason] = useState('');
  const [cancelError, setCancelError] = useState<string | null>(null);

  // Permanent delete modal (Admin, cancelled / no-show bookings)
  const [deletingBooking, setDeletingBooking] = useState<Booking | null>(null);
  const [exporting, setExporting] = useState(false);

  // Admin booking sources modal
  const [sourcesModalOpen, setSourcesModalOpen] = useState(false);
  const [draftSources, setDraftSources] = useState<string[]>([]);
  const [newSourceName, setNewSourceName] = useState('');
  const [savingSources, setSavingSources] = useState(false);

  const bookingSources = useMemo(() => {
    const list = settings?.bookingSources;
    return list && list.length > 0 ? list : DEFAULT_BOOKING_SOURCES;
  }, [settings]);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [bkList, billList, settingsData] = await Promise.all([
        api.getBookings(),
        api.getBills(),
        api.getSettings(),
      ]);
      setBookings(bkList);
      setSettings(settingsData);
      const map: Record<string, Bill> = {};
      for (const b of billList) map[b.bookingId] = b;
      setBillsByBookingId(map);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load bookings.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const openNewChooser = (checkIn?: string, checkOut?: string) => {
    setPresetCheckIn(checkIn);
    setPresetCheckOut(checkOut);
    setChooserOpen(true);
  };

  const hasCustomRange = Boolean(fromDate || toDate);
  const cutoffDate = useMemo(
    () => (windowDays !== null ? addDaysISO(todayIST, -windowDays) : null),
    [todayIST, windowDays],
  );

  const matchesDateForTab = useCallback(
    (b: Booking, tab: 'all' | 'inquiry' | BookingStatus) => {
      if (hasCustomRange) {
        if (tab === 'checked_in') {
          if (fromDate && b.checkInDate < fromDate) return false;
          if (toDate && b.checkInDate > toDate) return false;
          return true;
        }
        // Overlap match against [fromDate, toDate] inclusive
        if (fromDate && b.checkOutDate < fromDate) return false;
        if (toDate && b.checkInDate > toDate) return false;
        return true;
      }
      if (search.trim() || cutoffDate === null) return true;
      // Active stays (reserved / checked_in) always stay visible in the default 15-day view
      if (b.status === 'reserved' || b.status === 'checked_in') return true;
      return b.checkInDate >= cutoffDate || b.checkOutDate >= cutoffDate;
    },
    [hasCustomRange, fromDate, toDate, search, cutoffDate],
  );

  const hiddenOlderCount = useMemo(() => {
    if (hasCustomRange || search.trim() || cutoffDate === null) return 0;
    return bookings.filter((b) => {
      if (statusFilter === 'inquiry') {
        if (!isInquiryBooking(b)) return false;
      } else if (statusFilter === 'reserved') {
        if (b.status !== 'reserved' || isInquiryBooking(b)) return false;
      } else if (statusFilter !== 'all' && b.status !== statusFilter) {
        return false;
      }
      if (b.status === 'reserved' || b.status === 'checked_in') return false;
      return b.checkInDate < cutoffDate && b.checkOutDate < cutoffDate;
    }).length;
  }, [bookings, statusFilter, hasCustomRange, search, cutoffDate]);

  const counts = useMemo(
    () => ({
      all: bookings.filter((b) => matchesDateForTab(b, 'all')).length,
      inquiry: bookings.filter((b) => isInquiryBooking(b) && matchesDateForTab(b, 'inquiry')).length,
      reserved: bookings.filter(
        (b) => b.status === 'reserved' && !isInquiryBooking(b) && matchesDateForTab(b, 'reserved'),
      ).length,
      checked_in: bookings.filter((b) => b.status === 'checked_in' && matchesDateForTab(b, 'checked_in')).length,
      checked_out: bookings.filter((b) => b.status === 'checked_out' && matchesDateForTab(b, 'checked_out')).length,
      no_show: bookings.filter((b) => b.status === 'no_show' && matchesDateForTab(b, 'no_show')).length,
      cancelled: bookings.filter((b) => b.status === 'cancelled' && matchesDateForTab(b, 'cancelled')).length,
    }),
    [bookings, matchesDateForTab],
  );

  const filteredBookings = useMemo(() => {
    const q = search.trim().toLowerCase();
    return bookings.filter((b) => {
      if (statusFilter === 'inquiry') {
        if (!isInquiryBooking(b)) return false;
      } else if (statusFilter === 'reserved') {
        if (b.status !== 'reserved' || isInquiryBooking(b)) return false;
      } else if (statusFilter !== 'all' && b.status !== statusFilter) {
        return false;
      }
      if (!matchesDateForTab(b, statusFilter)) return false;
      if (!q) return true;
      const billNo = b.billNumber || billsByBookingId[b.id]?.invoiceNumber || '';
      const qDigits = q.replace(/\D/g, '');
      return (
        b.guestName.toLowerCase().includes(q) ||
        b.guestPhone.toLowerCase().includes(q) ||
        (qDigits.length >= 3 && b.guestPhone.replace(/\D/g, '').includes(qDigits)) ||
        b.bookingCode.toLowerCase().includes(q) ||
        b.roomNumber.toLowerCase().includes(q) ||
        b.roomType.toLowerCase().includes(q) ||
        billNo.toLowerCase().includes(q)
      );
    });
  }, [bookings, billsByBookingId, search, statusFilter, matchesDateForTab]);

  const handleCheckInClick = async (booking: Booking) => {
    // Phone reservations (or any unassigned booking) ALWAYS open the prefilled Walk-in form
    if (booking.bookingMode === 'reservation' || booking.roomIds.length === 0) {
      setCheckInTarget(booking);
      setWalkInModalOpen(true);
      return;
    }
    setBusyId(booking.id);
    try {
      await api.checkInBooking(booking.id);
      showToast(`Checked in ${booking.guestName} (${booking.roomNumber}).`, 'success');
      await loadAll();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Check-in failed.', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleCheckOut = (booking: Booking) => {
    setCheckOutTarget(booking);
  };

  const handleNoShow = async (booking: Booking) => {
    setBusyId(booking.id);
    try {
      await api.markNoShow(booking.id);
      showToast(`Marked ${booking.bookingCode} as No-show. Room capacity released.`, 'info');
      await loadAll();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not update status.', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleNcDecision = async (booking: Booking, approved: boolean) => {
    setBusyId(booking.id);
    try {
      await api.decideNonChargeable(booking.id, approved);
      showToast(
        approved
          ? `Approved Non-chargeable ${booking.bookingCode}.`
          : `Rejected Non-chargeable ${booking.bookingCode}; converted to Billing.`,
        approved ? 'success' : 'info',
      );
      await loadAll();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Failed to update approval.', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const confirmCancel = async () => {
    if (!cancellingBooking) return;
    if (!cancelReason.trim()) {
      setCancelError('Please enter a reason for cancellation.');
      return;
    }
    setCancelError(null);
    setBusyId(cancellingBooking.id);
    try {
      await api.cancelBooking(cancellingBooking.id, cancelReason.trim());
      showToast(`Cancelled ${cancellingBooking.bookingCode}. Capacity released.`, 'info');
      setCancellingBooking(null);
      setCancelReason('');
      await loadAll();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Cancel failed.', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const confirmDelete = async () => {
    if (!deletingBooking) return;
    setBusyId(deletingBooking.id);
    try {
      await api.deleteBooking(deletingBooking.id);
      showToast(`Deleted booking ${deletingBooking.bookingCode}.`, 'success');
      setDeletingBooking(null);
      await loadAll();
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Delete failed.', 'error');
    } finally {
      setBusyId(null);
    }
  };

  const handleExportExcel = async () => {
    setExporting(true);
    try {
      await api.exportBookingsExcel({
        fromDate: fromDate || undefined,
        toDate: toDate || undefined,
        status: statusFilter !== 'all' ? statusFilter : undefined,
        q: search.trim() || undefined,
      });
      showToast('Bookings Excel exported.', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Export failed.', 'error');
    } finally {
      setExporting(false);
    }
  };

  const openSourcesModal = () => {
    setDraftSources([...bookingSources]);
    setNewSourceName('');
    setSourcesModalOpen(true);
  };

  const saveSources = async () => {
    if (!settings) return;
    setSavingSources(true);
    try {
      const updated = await api.updateSettings({ ...settings, bookingSources: draftSources });
      setSettings(updated);
      setSourcesModalOpen(false);
      showToast('Booking sources updated.', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Could not save sources.', 'error');
    } finally {
      setSavingSources(false);
    }
  };

  return (
    <div className="space-y-8">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Bookings</h1>
          <p className="mt-1 text-sm text-slate-500">
            Create reservations or walk-ins, search, edit, check in, track advances, and cancel stays.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/front-desk"
            className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            Front Desk
          </Link>
          {isAdmin && (
            <Button variant="secondary" onClick={openSourcesModal}>
              <Settings2 className="h-4 w-4" />
              Manage Sources
            </Button>
          )}
          <Button onClick={() => openNewChooser()}>
            <CalendarPlus className="h-4 w-4" />
            New Booking
          </Button>
        </div>
      </div>

      {error && <ErrorBanner message={error} onRetry={() => void loadAll()} />}

      {/* Bookings & Reservations List */}
      <section aria-label="Bookings list" className="space-y-4">

        <Card className="space-y-3 p-4">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
              <div className="relative w-full sm:w-72">
                <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input
                  type="search"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search guest, phone, bill no., room..."
                  className="block min-h-10 w-full rounded-lg border border-slate-300 bg-white py-2 pr-3 pl-9 text-sm focus:border-teal-600 focus:outline-none"
                />
              </div>

              <div className="flex flex-wrap items-end gap-2">
                <div className="w-40">
                  <DateInput
                    label="From Date"
                    value={fromDate}
                    onChange={(next) => {
                      setFromDate(next);
                      if (next && toDate && next > toDate) setToDate(next);
                    }}
                  />
                </div>
                <div className="w-40">
                  <DateInput
                    label="To Date"
                    value={toDate}
                    min={fromDate || undefined}
                    onChange={setToDate}
                  />
                </div>
                {hasCustomRange && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="min-h-10"
                    onClick={() => {
                      setFromDate('');
                      setToDate('');
                    }}
                  >
                    <X className="h-3.5 w-3.5" />
                    Clear
                  </Button>
                )}
              </div>
            </div>

            <div className="flex shrink-0 items-end gap-2">
              <Button
                variant="secondary"
                className="min-h-10"
                isLoading={exporting}
                onClick={() => void handleExportExcel()}
              >
                <Download className="h-4 w-4" />
                Export Excel
              </Button>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {([
              { key: 'all', label: `All (${counts.all})` },
              { key: 'inquiry', label: `Inquiry (${counts.inquiry})` },
              { key: 'reserved', label: `Reserved (${counts.reserved})` },
              { key: 'checked_in', label: `Checked-in (${counts.checked_in})` },
              { key: 'checked_out', label: `Checked-out (${counts.checked_out})` },
              { key: 'no_show', label: `No-show (${counts.no_show})` },
              { key: 'cancelled', label: `Cancelled (${counts.cancelled})` },
            ] as const).map((tab) => (
              <button
                key={tab.key}
                type="button"
                onClick={() => setStatusFilter(tab.key)}
                className={`min-h-8 cursor-pointer rounded-full px-3 text-xs font-semibold transition ${
                  statusFilter === tab.key
                    ? 'bg-teal-700 text-white'
                    : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </Card>

        {loading ? (
          <Card className="flex min-h-48 items-center justify-center p-10">
            <Loader2 className="h-5 w-5 animate-spin text-teal-700" />
          </Card>
        ) : filteredBookings.length === 0 ? (
          <Card className="p-6">
            <EmptyState
              icon={CalendarCheck}
              title="No bookings found"
              description="Create a Reservation (phone call) or Walk-in booking to get started."
              action={
                <Button onClick={() => openNewChooser()}>
                  <CalendarPlus className="h-4 w-4" /> New Booking
                </Button>
              }
            />
          </Card>
        ) : (
          <Card className="overflow-hidden">
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-sm">
                <thead className="bg-slate-50 text-left text-xs font-semibold tracking-wide text-slate-500 uppercase">
                  <tr>
                    <th className="px-4 py-3">Guest &amp; Type</th>
                    <th className="px-4 py-3">Rooms</th>
                    <th className="px-4 py-3">Stay</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Total / Advance</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {filteredBookings.map((bk) => {
                    const bill = billsByBookingId[bk.id];
                    const busy = busyId === bk.id;
                    const isRes = bk.bookingMode === 'reservation';

                    return (
                      <tr
                        key={bk.id}
                        onClick={() => setDetailTarget(bk)}
                        className="cursor-pointer hover:bg-slate-50/70"
                      >
                        <td className="px-4 py-3.5">
                          <div className="flex flex-wrap items-center gap-1.5 font-semibold text-slate-900">
                            <span className="hover:text-teal-700 hover:underline">{bk.guestName}</span>
                            {isRes && !isInquiryBooking(bk) && <Badge tone="blue">Reservation</Badge>}
                            {(bk.bookingType === 'non_bill' || bk.bookingType === 'non_chargeable') && (
                              <Badge tone="amber">KVB (GST 0%)</Badge>
                            )}
                          </div>
                          <div className="mt-0.5 text-xs tabular-nums text-slate-500">
                            {bk.bookingCode}
                            {bill && bk.status === 'checked_out' ? ` · ${bill.invoiceNumber}` : ''} · {bk.guestPhone} ·{' '}
                            {GENDER_LABELS[bk.gender || 'not_specified']}
                          </div>
                          {bk.status === 'cancelled' && bk.cancellationReason && (
                            <p className="mt-0.5 text-[11px] text-rose-700">
                              Reason: {bk.cancellationReason}
                            </p>
                          )}
                        </td>

                        <td className="px-4 py-3.5">
                          <div className="font-semibold text-slate-900">{bk.roomNumber}</div>
                          <div className="text-xs text-slate-500">
                            {bk.roomType} · {bk.numRooms} {bk.numRooms === 1 ? 'room' : 'rooms'}
                          </div>
                        </td>

                        <td className="px-4 py-3.5 text-xs tabular-nums">
                          <div className="font-medium text-slate-900">
                            {formatDateDDMMYYYY(bk.checkInDate)} → {formatDateDDMMYYYY(bk.checkOutDate)}
                          </div>
                          <div className="text-slate-500">
                            {bk.numDays} {bk.numDays === 1 ? 'night' : 'nights'}
                          </div>
                        </td>

                        <td className="px-4 py-3.5">{statusBadge(bk.status, isInquiryBooking(bk))}</td>

                        <td className="px-4 py-3.5 text-right text-xs tabular-nums">
                          {bill && bk.status === 'checked_out' ? (
                            <div>
                              <div className="font-semibold text-slate-900">
                                {formatINR(bill.totalAmount)}
                              </div>
                              <Badge tone="green">Paid</Badge>
                            </div>
                          ) : isRes ? (
                            <div>
                              <div className="font-semibold text-slate-900">
                                {bk.agreedTotal != null ? formatINR(bk.agreedTotal) : '—'}
                              </div>
                              {bk.netAdvance > 0 && (
                                <div className="text-emerald-700">
                                  Adv {formatINR(bk.netAdvance)}
                                </div>
                              )}
                              {bk.agreedBalance != null && (
                                <div className="text-slate-500">
                                  Bal {formatINR(bk.agreedBalance)}
                                </div>
                              )}
                            </div>
                          ) : (
                            <div>
                              <div className="font-semibold text-slate-900">
                                {bill
                                  ? formatINR(bill.totalAmount)
                                  : bk.agreedTotal != null
                                    ? formatINR(bk.agreedTotal)
                                    : '—'}
                              </div>
                              {bk.netAdvance > 0 && (
                                <div className="text-emerald-700">
                                  Adv {formatINR(bk.netAdvance)}
                                </div>
                              )}
                            </div>
                          )}
                        </td>

                        <td className="px-4 py-3.5" onClick={(e) => e.stopPropagation()}>
                          <div className="flex flex-wrap items-center justify-end gap-1.5">
                            {bk.status === 'reserved' && (
                              <Button
                                size="sm"
                                isLoading={busy}
                                onClick={() => void handleCheckInClick(bk)}
                              >
                                <UserCheck className="h-3.5 w-3.5" />
                                Check In
                              </Button>
                            )}
                            {bk.status === 'checked_in' && (
                              <Button
                                size="sm"
                                variant="secondary"
                                isLoading={busy}
                                onClick={() => void handleCheckOut(bk)}
                              >
                                Check Out
                              </Button>
                            )}
                            {isRes && bk.status === 'reserved' && (
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => {
                                  setEditingReservation(bk);
                                  setReservationModalOpen(true);
                                }}
                              >
                                Edit
                              </Button>
                            )}
                            {bk.status === 'checked_in' && (
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => setEditingWalkIn(bk)}
                              >
                                Edit
                              </Button>
                            )}
                            {(isRes || bk.payments.length > 0) && (
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => setPaymentsTarget(bk)}
                                title="Advances & Refunds"
                              >
                                <Wallet className="h-3.5 w-3.5" />
                              </Button>
                            )}
                            {bill && bk.status === 'checked_out' && (
                              <Link
                                to={`/bookings/${bk.id}/bill`}
                                className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                              >
                                <ReceiptText className="h-3.5 w-3.5" />
                                Edit Bill
                              </Link>
                            )}
                            {isAdmin &&
                              bk.bookingType === 'non_chargeable' &&
                              bk.ncApprovalStatus === 'pending' && (
                                <>
                                  <Button
                                    size="sm"
                                    variant="secondary"
                                    onClick={() => void handleNcDecision(bk, true)}
                                    className="text-emerald-700"
                                  >
                                    <Check className="h-3.5 w-3.5" />
                                  </Button>
                                  <Button
                                    size="sm"
                                    variant="ghost"
                                    onClick={() => void handleNcDecision(bk, false)}
                                    className="text-rose-600"
                                  >
                                    <X className="h-3.5 w-3.5" />
                                  </Button>
                                </>
                              )}
                            {bk.status === 'reserved' && (
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => void handleNoShow(bk)}
                                className="text-slate-600"
                                title="Mark No-show"
                              >
                                No-show
                              </Button>
                            )}
                            {(bk.status === 'reserved' || bk.status === 'checked_in') && (
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => {
                                  setCancellingBooking(bk);
                                  setCancelReason('');
                                  setCancelError(null);
                                }}
                                className="text-amber-700 hover:bg-amber-50"
                                title="Cancel booking"
                              >
                                <Ban className="h-3.5 w-3.5" />
                              </Button>
                            )}
                            {isAdmin && (bk.status === 'cancelled' || bk.status === 'no_show') && (
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => setDeletingBooking(bk)}
                                className="text-rose-600 hover:bg-rose-50"
                                title="Delete booking permanently"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 bg-slate-50 px-4 py-3 text-xs text-slate-600">
              <span>
                {hasCustomRange
                  ? `Showing ${filteredBookings.length} booking(s) for selected date range.`
                  : search.trim()
                    ? `Showing ${filteredBookings.length} matching booking(s).`
                    : windowDays !== null
                      ? `Showing active stays + last ${windowDays} days (${filteredBookings.length} shown${hiddenOlderCount > 0 ? `, ${hiddenOlderCount} older hidden` : ''}).`
                      : `Showing all ${filteredBookings.length} booking records.`}
              </span>
              {!hasCustomRange && !search.trim() && windowDays !== null && (
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => setWindowDays((prev) => (prev ?? 15) + 15)}
                  >
                    View More (+15 days)
                  </Button>
                  {hiddenOlderCount > 0 && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => setWindowDays(null)}
                    >
                      Show All ({filteredBookings.length + hiddenOlderCount})
                    </Button>
                  )}
                </div>
              )}
            </div>
          </Card>
        )}
      </section>

      <NewBookingChooserModal
        open={chooserOpen}
        onClose={() => setChooserOpen(false)}
        presetCheckIn={presetCheckIn}
        presetCheckOut={presetCheckOut}
        onChooseReservation={() => {
          setEditingReservation(null);
          setReservationModalOpen(true);
        }}
        onChooseWalkIn={() => {
          setCheckInTarget(null);
          setWalkInModalOpen(true);
        }}
      />

      <ReservationModal
        open={reservationModalOpen}
        onClose={() => {
          setReservationModalOpen(false);
          setEditingReservation(null);
        }}
        onSaved={() => void loadAll()}
        editing={editingReservation}
        initialCheckIn={presetCheckIn}
        initialCheckOut={presetCheckOut}
      />

      <WalkInModal
        open={walkInModalOpen}
        onClose={() => {
          setWalkInModalOpen(false);
          setCheckInTarget(null);
        }}
        onSaved={() => void loadAll()}
        bookingSources={bookingSources}
        defaultTaxRate={settings?.defaultTaxRate}
        checkInReservation={checkInTarget}
        initialCheckIn={presetCheckIn}
        initialCheckOut={presetCheckOut}
      />

      <PaymentsModal
        booking={paymentsTarget}
        onClose={() => setPaymentsTarget(null)}
        onUpdated={() => void loadAll()}
      />

      {/* Cancel Confirmation Modal */}
      <Modal
        open={Boolean(cancellingBooking)}
        onClose={() => !busyId && setCancellingBooking(null)}
        title={`Cancel ${cancellingBooking?.bookingCode ?? ''}?`}
        description="A reason is required. Capacity is released immediately; record stays for audit."
        maxWidthClass="max-w-md"
      >
        <div className="space-y-4">
          <div className="space-y-1.5">
            <label htmlFor="cancel-reason-input" className="block text-sm font-medium text-slate-700">
              Cancellation Reason<span className="ml-0.5 text-rose-600">*</span>
            </label>
            <textarea
              id="cancel-reason-input"
              rows={2}
              value={cancelReason}
              onChange={(e) => {
                setCancelReason(e.target.value);
                if (cancelError) setCancelError(null);
              }}
              placeholder="e.g. Guest rescheduled / plans changed"
              className="block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:outline-none"
            />
            {cancelError && <p className="text-xs font-medium text-rose-600">{cancelError}</p>}
          </div>
          {cancellingBooking && cancellingBooking.netAdvance > 0 && (
            <p className="rounded-lg bg-amber-50 p-2.5 text-xs text-amber-900">
              This reservation holds <strong>{formatINR(cancellingBooking.netAdvance)}</strong> advance.
              You can record a refund from the Advances &amp; Refunds button after cancelling.
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => setCancellingBooking(null)} disabled={Boolean(busyId)}>
              Keep
            </Button>
            <Button variant="danger" isLoading={Boolean(busyId)} onClick={() => void confirmCancel()}>
              Cancel Booking
            </Button>
          </div>
        </div>
      </Modal>

      {/* Permanent Delete Confirmation Modal (Admin, cancelled / no-show) */}
      <Modal
        open={Boolean(deletingBooking)}
        onClose={() => !busyId && setDeletingBooking(null)}
        title={`Delete ${deletingBooking?.bookingCode ?? ''} permanently?`}
        description="This removes the cancelled/no-show booking record from the database. Its invoice number (if any) will never be reused."
        maxWidthClass="max-w-md"
      >
        <div className="space-y-4">
          {deletingBooking && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900">
              <p className="font-semibold">
                {deletingBooking.guestName} · Room {deletingBooking.roomNumber}
              </p>
              <p className="mt-0.5 tabular-nums text-rose-800">
                {formatDateDDMMYYYY(deletingBooking.checkInDate)} →{' '}
                {formatDateDDMMYYYY(deletingBooking.checkOutDate)} ·{' '}
                {deletingBooking.status === 'no_show' ? 'No-show' : 'Cancelled'}
              </p>
            </div>
          )}
          <div className="flex justify-end gap-2">
            <Button
              variant="secondary"
              onClick={() => setDeletingBooking(null)}
              disabled={Boolean(busyId)}
            >
              Keep
            </Button>
            <Button
              variant="danger"
              isLoading={Boolean(busyId)}
              onClick={() => void confirmDelete()}
            >
              <Trash2 className="h-3.5 w-3.5" />
              Delete Permanently
            </Button>
          </div>
        </div>
      </Modal>

      {/* Admin Manage Booking Sources Modal */}
      <Modal
        open={sourcesModalOpen}
        onClose={() => !savingSources && setSourcesModalOpen(false)}
        title="Manage Booking Sources"
        maxWidthClass="max-w-md"
      >
        <div className="space-y-4">
          <div className="flex gap-2">
            <input
              type="text"
              placeholder="Add source (e.g. Expedia)"
              value={newSourceName}
              onChange={(e) => setNewSourceName(e.target.value)}
              className="min-h-10 flex-1 rounded-lg border border-slate-300 px-3 text-sm"
            />
            <Button
              variant="secondary"
              onClick={() => {
                const v = newSourceName.trim();
                if (!v || draftSources.some((s) => s.toLowerCase() === v.toLowerCase())) return;
                setDraftSources([...draftSources.filter((s) => s.toLowerCase() !== 'other'), v, 'Other']);
                setNewSourceName('');
              }}
            >
              <Plus className="h-4 w-4" /> Add
            </Button>
          </div>
          <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200">
            {draftSources.map((src) => (
              <li key={src} className="flex items-center justify-between px-3 py-2 text-sm">
                <span>{src}</span>
                {src.toLowerCase() === 'other' ? (
                  <Badge tone="slate">Required</Badge>
                ) : (
                  <button
                    type="button"
                    onClick={() => setDraftSources((p) => p.filter((x) => x !== src))}
                    className="cursor-pointer text-rose-600 hover:bg-rose-50 rounded p-1"
                  >
                    <X className="h-4 w-4" />
                  </button>
                )}
              </li>
            ))}
          </ul>
          <div className="flex justify-end gap-2 border-t border-slate-200 pt-3">
            <Button variant="secondary" onClick={() => setSourcesModalOpen(false)}>
              Cancel
            </Button>
            <Button isLoading={savingSources} onClick={() => void saveSources()}>
              Save Sources
            </Button>
          </div>
        </div>
      </Modal>

      <CheckOutModal
        booking={checkOutTarget}
        onClose={() => setCheckOutTarget(null)}
        onCheckedOut={() => void loadAll()}
      />

      <EditWalkInModal
        booking={editingWalkIn}
        onClose={() => setEditingWalkIn(null)}
        onSaved={() => void loadAll()}
      />

      {/* Booking Details Modal (opened by clicking any guest row) */}
      <Modal
        open={Boolean(detailTarget)}
        onClose={() => setDetailTarget(null)}
        title={detailTarget ? `${detailTarget.guestName} — ${detailTarget.bookingCode}` : ''}
        description={
          detailTarget
            ? `${detailTarget.bookingMode === 'reservation' ? 'Phone Reservation' : 'Walk-in Stay'} · ${detailTarget.roomNumber}`
            : ''
        }
        maxWidthClass="max-w-lg"
      >
        {detailTarget && (() => {
          const bill = billsByBookingId[detailTarget.id];
          const isRes = detailTarget.bookingMode === 'reservation';
          const isNonBill =
            detailTarget.bookingType === 'non_bill' ||
            detailTarget.bookingType === 'non_chargeable';
          return (
            <div className="space-y-4 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                {statusBadge(detailTarget.status, isInquiryBooking(detailTarget))}
                {!(isRes && isInquiryBooking(detailTarget)) && (
                  <Badge tone={isRes ? 'blue' : 'teal'}>
                    {isRes ? 'Reservation' : 'Walk-in'}
                  </Badge>
                )}
                <Badge tone={isNonBill ? 'amber' : 'slate'}>
                  {isNonBill ? 'KVB (GST 0%)' : 'Billing'}
                </Badge>
              </div>

              <dl className="grid grid-cols-2 gap-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-xs">
                <div>
                  <dt className="text-slate-500">Phone</dt>
                  <dd className="mt-0.5 font-semibold tabular-nums text-slate-900">
                    {detailTarget.guestPhone}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Room(s)</dt>
                  <dd className="mt-0.5 font-semibold text-slate-900">
                    {detailTarget.roomNumber} ({detailTarget.roomType})
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Check-in</dt>
                  <dd className="mt-0.5 font-semibold tabular-nums text-slate-900">
                    {formatDateDDMMYYYY(detailTarget.checkInDate)} {detailTarget.checkInTime}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Check-out</dt>
                  <dd className="mt-0.5 font-semibold tabular-nums text-slate-900">
                    {formatDateDDMMYYYY(detailTarget.checkOutDate)} {detailTarget.checkOutTime}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Duration &amp; Guests</dt>
                  <dd className="mt-0.5 font-semibold text-slate-900">
                    {detailTarget.numDays} {detailTarget.numDays === 1 ? 'night' : 'nights'} ·{' '}
                    {detailTarget.numPersons} guest(s)
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Source</dt>
                  <dd className="mt-0.5 font-semibold text-slate-900">
                    {detailTarget.bookedThrough === 'Other' && detailTarget.bookedThroughOther
                      ? detailTarget.bookedThroughOther
                      : detailTarget.bookedThrough}
                  </dd>
                </div>
                {detailTarget.guestGstin && (
                  <div className="col-span-2">
                    <dt className="text-slate-500">Customer GSTIN</dt>
                    <dd className="mt-0.5 font-semibold uppercase tabular-nums text-slate-900">
                      {detailTarget.guestGstin}
                    </dd>
                  </div>
                )}
                {detailTarget.guestAddress && (
                  <div className="col-span-2">
                    <dt className="text-slate-500">Address</dt>
                    <dd className="mt-0.5 font-medium text-slate-800">{detailTarget.guestAddress}</dd>
                  </div>
                )}
                <div className="col-span-2 border-t border-slate-200 pt-2.5">
                  <dt className="text-slate-500">
                    {isRes && detailTarget.status !== 'checked_out'
                      ? 'Total / Advance / Balance'
                      : 'Payment'}
                  </dt>
                  <dd className="mt-0.5 font-bold tabular-nums text-slate-900">
                    {bill && detailTarget.status === 'checked_out'
                      ? `Total ${formatINR(bill.totalAmount, true)} · Paid in full`
                      : isRes
                        ? `Total ${formatINR(detailTarget.agreedTotal ?? 0, true)} · Advance ${formatINR(detailTarget.netAdvance)} · Balance ${formatINR(detailTarget.agreedBalance ?? 0)}`
                        : `Total ${formatINR(bill?.totalAmount ?? detailTarget.agreedTotal ?? 0, true)}${detailTarget.netAdvance > 0 ? ` · Advance paid ${formatINR(detailTarget.netAdvance)}` : ''} · Full payment at check-out`}
                  </dd>
                </div>
                {detailTarget.notes && (
                  <div className="col-span-2">
                    <dt className="text-slate-500">Notes</dt>
                    <dd className="mt-0.5 text-slate-700">{detailTarget.notes}</dd>
                  </div>
                )}
                {detailTarget.cancellationReason && (
                  <div className="col-span-2">
                    <dt className="text-rose-700">Cancellation Reason</dt>
                    <dd className="mt-0.5 font-medium text-rose-800">
                      {detailTarget.cancellationReason}
                    </dd>
                  </div>
                )}
              </dl>

              <div className="flex flex-wrap justify-end gap-2 border-t border-slate-200 pt-3">
                {bill && detailTarget.status === 'checked_out' && (
                  <Link
                    to={`/bookings/${detailTarget.id}/bill`}
                    className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <ReceiptText className="h-3.5 w-3.5" />
                    View Bill
                  </Link>
                )}
                {detailTarget.status === 'reserved' && (
                  <Button
                    size="sm"
                    onClick={() => {
                      const target = detailTarget;
                      setDetailTarget(null);
                      void handleCheckInClick(target);
                    }}
                  >
                    <UserCheck className="h-3.5 w-3.5" />
                    Check in
                  </Button>
                )}
                {detailTarget.status === 'checked_in' && (
                  <Button
                    size="sm"
                    onClick={() => {
                      const target = detailTarget;
                      setDetailTarget(null);
                      handleCheckOut(target);
                    }}
                  >
                    Check out
                  </Button>
                )}
                {detailTarget.status !== 'cancelled' &&
                  detailTarget.status !== 'checked_out' && (
                    <Button
                      size="sm"
                      variant="danger"
                      onClick={() => {
                        const target = detailTarget;
                        setDetailTarget(null);
                        setCancellingBooking(target);
                        setCancelReason('');
                        setCancelError(null);
                      }}
                    >
                      <Ban className="h-3.5 w-3.5" />
                      Cancel Booking
                    </Button>
                  )}
                {isAdmin &&
                  (detailTarget.status === 'cancelled' || detailTarget.status === 'no_show') && (
                    <Button
                      size="sm"
                      variant="danger"
                      onClick={() => {
                        const target = detailTarget;
                        setDetailTarget(null);
                        setDeletingBooking(target);
                      }}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      Delete Booking
                    </Button>
                  )}
                <Button size="sm" variant="secondary" onClick={() => setDetailTarget(null)}>
                  Close
                </Button>
              </div>
            </div>
          );
        })()}
      </Modal>
    </div>
  );
}
