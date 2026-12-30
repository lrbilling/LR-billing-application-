const ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const DISPLAY_DATE_RE = /^(\d{2})\/(\d{2})\/(\d{4})$/;

/** Returns today's local date as YYYY-MM-DD */
export function getTodayISO(): string {
  const now = new Date();
  return toISODate(now);
}

/** Returns today's date in Indian Standard Time (Asia/Kolkata, UTC+05:30) as YYYY-MM-DD */
export function getTodayIST(): string {
  try {
    return new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Asia/Kolkata',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).format(new Date());
  } catch {
    const istMs = Date.now() + 5.5 * 3600_000;
    const d = new Date(istMs);
    return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}-${String(d.getUTCDate()).padStart(2, '0')}`;
  }
}

export function toISODate(date: Date): string {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, '0');
  const d = String(date.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

export function addDaysISO(isoDate: string, days: number): string {
  const match = ISO_DATE_RE.exec(isoDate);
  if (!match) return isoDate;
  const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  date.setDate(date.getDate() + days);
  return toISODate(date);
}

export function isValidISODate(value: string): boolean {
  const match = ISO_DATE_RE.exec(value);
  if (!match) return false;
  const y = Number(match[1]);
  const m = Number(match[2]);
  const d = Number(match[3]);
  const date = new Date(y, m - 1, d);
  return date.getFullYear() === y && date.getMonth() === m - 1 && date.getDate() === d;
}

/** Converts YYYY-MM-DD to DD/MM/YYYY for UI display */
export function formatDateDDMMYYYY(isoDate: string | undefined | null): string {
  if (!isoDate) return '—';
  const match = ISO_DATE_RE.exec(isoDate.slice(0, 10));
  if (!match) return isoDate;
  return `${match[3]}/${match[2]}/${match[1]}`;
}

/** Parses DD/MM/YYYY into YYYY-MM-DD, returning null if invalid */
export function parseDDMMYYYYToISO(displayDate: string): string | null {
  const match = DISPLAY_DATE_RE.exec(displayDate.trim());
  if (!match) return null;
  const iso = `${match[3]}-${match[2]}-${match[1]}`;
  return isValidISODate(iso) ? iso : null;
}

/** Computes nights between check-in and check-out (YYYY-MM-DD). */
export function calculateNights(checkInISO: string, checkOutISO: string): number {
  const startMatch = ISO_DATE_RE.exec(checkInISO);
  const endMatch = ISO_DATE_RE.exec(checkOutISO);
  if (!startMatch || !endMatch) return 0;
  const start = Date.UTC(Number(startMatch[1]), Number(startMatch[2]) - 1, Number(startMatch[3]));
  const end = Date.UTC(Number(endMatch[1]), Number(endMatch[2]) - 1, Number(endMatch[3]));
  return Math.max(0, Math.round((end - start) / 86_400_000));
}

/**
 * Half-open interval overlap check: [checkIn, checkOut).
 * A check-out and a new check-in on the same day do NOT overlap.
 */
export function datesOverlap(
  aCheckIn: string,
  aCheckOut: string,
  bCheckIn: string,
  bCheckOut: string,
): boolean {
  return aCheckIn < bCheckOut && bCheckIn < aCheckOut;
}

export function getMonthStartISO(refISO = getTodayISO()): string {
  return `${refISO.slice(0, 7)}-01`;
}

/** Returns current time in Indian Standard Time (Asia/Kolkata, UTC+05:30) as 24-hour HH:MM */
export function getNowTimeIST(): string {
  try {
    const parts = new Intl.DateTimeFormat('en-GB', {
      timeZone: 'Asia/Kolkata',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    }).formatToParts(new Date());
    const hh = parts.find((p) => p.type === 'hour')?.value ?? '00';
    const mm = parts.find((p) => p.type === 'minute')?.value ?? '00';
    return `${hh === '24' ? '00' : hh}:${mm}`;
  } catch {
    const istMs = Date.now() + 5.5 * 3600_000;
    const d = new Date(istMs);
    return `${String(d.getUTCHours()).padStart(2, '0')}:${String(d.getUTCMinutes()).padStart(2, '0')}`;
  }
}

/** Returns how many minutes `actual` is after `scheduled` (0 or negative if on time/early). */
export function getDateTimeDiffMinutes(
  scheduledDate: string,
  scheduledTime: string,
  actualDate: string,
  actualTime: string,
): number {
  const toUtcMs = (isoDate: string, hhmm: string): number | null => {
    const dm = ISO_DATE_RE.exec(isoDate);
    const tm = /^(\d{2}):(\d{2})$/.exec((hhmm || '').slice(0, 5));
    if (!dm || !tm) return null;
    return Date.UTC(
      Number(dm[1]),
      Number(dm[2]) - 1,
      Number(dm[3]),
      Number(tm[1]),
      Number(tm[2]),
    );
  };
  const s = toUtcMs(scheduledDate, scheduledTime || '11:00');
  const a = toUtcMs(actualDate, actualTime || '00:00');
  if (s === null || a === null) return 0;
  return Math.round((a - s) / 60_000);
}

/** Formats minutes into a concise human label like "2h 30m" or "1d 3h 15m". */
export function formatExtraMinutes(minutes: number): string {
  const safe = Math.max(0, Math.round(minutes));
  const days = Math.floor(safe / 1440);
  const hours = Math.floor((safe % 1440) / 60);
  const mins = safe % 60;
  const parts: string[] = [];
  if (days > 0) parts.push(`${days}d`);
  if (hours > 0) parts.push(`${hours}h`);
  if (mins > 0 || parts.length === 0) parts.push(`${mins}m`);
  return parts.join(' ');
}
