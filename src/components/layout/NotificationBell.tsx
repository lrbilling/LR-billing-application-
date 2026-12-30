import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Ban,
  Bell,
  CalendarPlus,
  CheckCheck,
  CheckCircle2,
  Info,
  LogIn,
  LogOut,
  Mail,
  MailX,
  RotateCcw,
  Trash2,
  Wallet,
  Wrench,
  X,
} from 'lucide-react';
import { env } from '../../config/env';
import {
  notificationsApi,
  type AppNotificationItem,
  type AppNotificationsResponse,
} from '../../services/notificationsApi';

function relativeTimeLabel(iso: string): string {
  const ms = Date.now() - new Date(iso).getTime();
  if (!Number.isFinite(ms) || ms < 60_000) return 'just now';
  const mins = Math.floor(ms / 60_000);
  if (mins < 60) return `${mins} min ago`;
  const hrs = Math.floor(mins / 60);
  return `${hrs} hr ago`;
}

function renderIcon(item: AppNotificationItem) {
  const base = 'h-4 w-4 shrink-0';
  switch (item.icon) {
    case 'mail':
      return <Mail className={`${base} text-emerald-600`} />;
    case 'mail_x':
      return <MailX className={`${base} text-rose-600`} />;
    case 'calendar':
      return <CalendarPlus className={`${base} text-teal-700`} />;
    case 'check_in':
      return <LogIn className={`${base} text-emerald-600`} />;
    case 'check_out':
      return <LogOut className={`${base} text-blue-600`} />;
    case 'cancel':
      return <Ban className={`${base} text-amber-600`} />;
    case 'wallet':
      return <Wallet className={`${base} text-emerald-600`} />;
    case 'wrench':
      return <Wrench className={`${base} text-amber-600`} />;
    case 'check':
      return <CheckCircle2 className={`${base} text-emerald-600`} />;
    default:
      return <Info className={`${base} text-slate-600`} />;
  }
}

export function NotificationBell() {
  const navigate = useNavigate();
  const ref = useRef<HTMLDivElement>(null);
  const undoTimerRef = useRef<number | null>(null);

  const [data, setData] = useState<AppNotificationsResponse | null>(null);
  const [open, setOpen] = useState(false);
  const [markingAll, setMarkingAll] = useState(false);
  const [clearingAll, setClearingAll] = useState(false);
  const [busyClearId, setBusyClearId] = useState<string | null>(null);
  const [restoring, setRestoring] = useState(false);
  const [undoState, setUndoState] = useState<{ ids: string[]; label: string } | null>(null);

  const clearUndoTimer = useCallback(() => {
    if (undoTimerRef.current !== null) {
      window.clearTimeout(undoTimerRef.current);
      undoTimerRef.current = null;
    }
  }, []);

  const showUndoBar = useCallback(
    (ids: string[], label: string) => {
      clearUndoTimer();
      setUndoState({ ids, label });
      undoTimerRef.current = window.setTimeout(() => {
        setUndoState(null);
        undoTimerRef.current = null;
      }, 5000);
    },
    [clearUndoTimer],
  );

  useEffect(() => () => clearUndoTimer(), [clearUndoTimer]);

  const fetchNotifications = useCallback(async () => {
    if (env.useMockApi) return;
    try {
      const res = await notificationsApi.list();
      setData(res);
    } catch {
      // Non-blocking in top header
    }
  }, []);

  useEffect(() => {
    void fetchNotifications();
    const id = window.setInterval(() => void fetchNotifications(), 30_000);
    return () => window.clearInterval(id);
  }, [fetchNotifications]);

  useEffect(() => {
    const onOutside = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onOutside);
    return () => document.removeEventListener('mousedown', onOutside);
  }, []);

  const handleMarkAllRead = async () => {
    if (markingAll) return;
    setMarkingAll(true);
    try {
      await notificationsApi.markAllRead();
      await fetchNotifications();
    } catch {
      // ignore
    } finally {
      setMarkingAll(false);
    }
  };

  const handleClearOne = async (item: AppNotificationItem) => {
    if (busyClearId) return;
    setBusyClearId(item.id);
    try {
      await notificationsApi.clearOne(item.id);
      setData((prev) => {
        if (!prev) return prev;
        const nextItems = prev.items.filter((x) => x.id !== item.id);
        const nextUnread = item.isRead ? prev.unreadCount : Math.max(0, prev.unreadCount - 1);
        return { ...prev, items: nextItems, unreadCount: nextUnread };
      });
      showUndoBar([item.id], 'Cleared 1 notification.');
    } catch {
      // ignore
    } finally {
      setBusyClearId(null);
    }
  };

  const handleClearAll = async () => {
    if (clearingAll || !data || data.items.length === 0) return;
    setClearingAll(true);
    try {
      const res = await notificationsApi.clearAll();
      if (res.clearedIds.length > 0) {
        const clearedSet = new Set(res.clearedIds);
        setData((prev) => {
          if (!prev) return prev;
          const remaining = prev.items.filter((x) => !clearedSet.has(x.id));
          const remainingUnread = remaining.filter((x) => !x.isRead).length;
          return { ...prev, items: remaining, unreadCount: remainingUnread };
        });
        showUndoBar(
          res.clearedIds,
          `Cleared ${res.clearedIds.length} notification${res.clearedIds.length === 1 ? '' : 's'}.`,
        );
      }
    } catch {
      // ignore
    } finally {
      setClearingAll(false);
    }
  };

  const handleUndo = async () => {
    if (!undoState || restoring) return;
    const ids = undoState.ids;
    setRestoring(true);
    clearUndoTimer();
    try {
      await notificationsApi.restore(ids);
      setUndoState(null);
      await fetchNotifications();
    } catch {
      // ignore
    } finally {
      setRestoring(false);
    }
  };

  const handleOpenItem = async (item: AppNotificationItem) => {
    if (!item.isRead) {
      try {
        await notificationsApi.markRead(item.id);
        setData((prev) =>
          prev
            ? {
                ...prev,
                unreadCount: Math.max(0, prev.unreadCount - 1),
                items: prev.items.map((x) => (x.id === item.id ? { ...x, isRead: true } : x)),
              }
            : prev,
        );
      } catch {
        // ignore
      }
    }
    setOpen(false);
    if (item.linkUrl) {
      navigate(item.linkUrl);
    }
  };

  if (env.useMockApi) return null;

  const unread = data?.unreadCount ?? 0;
  const items = data?.items ?? [];

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => {
          setOpen((prev) => !prev);
          void fetchNotifications();
        }}
        aria-label={`Notifications (${unread} unread)`}
        className="relative inline-flex min-h-10 min-w-10 cursor-pointer items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 transition hover:bg-slate-50 hover:text-slate-900"
      >
        <Bell className="h-4.5 w-4.5" />
        {unread > 0 && (
          <span className="absolute -top-1 -right-1 flex h-5 min-w-5 items-center justify-center rounded-full bg-rose-600 px-1 text-[10px] font-bold text-white tabular-nums">
            {unread > 99 ? '99+' : unread}
          </span>
        )}
      </button>

      {open && (
        <div className="fixed inset-x-3 top-18 z-50 flex max-h-[75vh] flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl sm:absolute sm:inset-x-auto sm:top-auto sm:right-0 sm:mt-2 sm:w-96">
          <div className="flex shrink-0 items-center justify-between border-b border-slate-200 bg-slate-50 px-4 py-3">
            <div>
              <span className="text-sm font-bold text-slate-900">Notifications</span>
              <span className="ml-1.5 text-[11px] text-slate-500">Last 5 hours</span>
            </div>
            {unread > 0 && (
              <button
                type="button"
                disabled={markingAll}
                onClick={() => void handleMarkAllRead()}
                className="inline-flex cursor-pointer items-center gap-1 rounded-md px-2 py-1 text-xs font-semibold text-teal-700 hover:bg-teal-50 disabled:opacity-50"
              >
                <CheckCheck className="h-3.5 w-3.5" />
                Mark all as read
              </button>
            )}
          </div>

          <ul className="min-h-0 flex-1 divide-y divide-slate-100 overflow-y-auto">
            {items.length === 0 ? (
              <li className="px-4 py-8 text-center text-sm text-slate-500">
                No new notifications
              </li>
            ) : (
              items.map((item) => (
                <li
                  key={item.id}
                  onClick={() => void handleOpenItem(item)}
                  className={`flex cursor-pointer items-center gap-2.5 px-4 py-3 text-xs transition hover:bg-slate-50 ${
                    item.isRead ? 'bg-white text-slate-600' : 'bg-teal-50/40 font-medium text-slate-900'
                  }`}
                >
                  {renderIcon(item)}
                  <span className="min-w-0 flex-1 truncate">
                    {item.message}
                    <span className="ml-1.5 font-normal text-slate-400 tabular-nums">
                      · {relativeTimeLabel(item.createdAt)}
                    </span>
                  </span>
                  {!item.isRead && (
                    <span className="h-2 w-2 shrink-0 rounded-full bg-teal-600" aria-hidden="true" />
                  )}
                  <button
                    type="button"
                    disabled={busyClearId === item.id}
                    onClick={(e) => {
                      e.stopPropagation();
                      void handleClearOne(item);
                    }}
                    aria-label={`Clear notification: ${item.message}`}
                    title="Clear notification"
                    className="inline-flex h-7 w-7 shrink-0 cursor-pointer items-center justify-center rounded-md text-slate-400 transition hover:bg-slate-200/70 hover:text-slate-700 disabled:opacity-40"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </li>
              ))
            )}
          </ul>

          {/* Undo bar (visible for 5s after clearing one or all) */}
          {undoState && (
            <div className="flex shrink-0 items-center justify-between gap-2 border-t border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-950">
              <span>{undoState.label}</span>
              <button
                type="button"
                disabled={restoring}
                onClick={() => void handleUndo()}
                className="inline-flex cursor-pointer items-center gap-1 rounded-md bg-amber-200/70 px-2.5 py-1 font-semibold text-amber-950 transition hover:bg-amber-200 disabled:opacity-50"
              >
                <RotateCcw className="h-3 w-3" />
                Undo
              </button>
            </div>
          )}

          {/* Fixed Clear all footer */}
          {items.length > 0 && (
            <div className="shrink-0 border-t border-slate-200 bg-slate-50 px-4 py-2.5">
              <button
                type="button"
                disabled={clearingAll}
                onClick={() => void handleClearAll()}
                className="flex min-h-9 w-full cursor-pointer items-center justify-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 text-xs font-semibold text-slate-700 transition hover:bg-rose-50 hover:border-rose-200 hover:text-rose-700 disabled:opacity-50"
              >
                <Trash2 className="h-3.5 w-3.5" />
                {clearingAll ? 'Clearing...' : 'Clear all'}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
