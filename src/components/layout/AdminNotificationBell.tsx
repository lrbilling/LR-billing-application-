import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertTriangle, Bell, CheckCheck, Info } from 'lucide-react';
import { env } from '../../config/env';
import { auditorApi, type AdminNotificationsResponse } from '../../services/auditorApi';
import { Button } from '../ui/Button';
import { Modal } from '../ui/Modal';

export function AdminNotificationBell() {
  const navigate = useNavigate();
  const ref = useRef<HTMLDivElement>(null);

  const [data, setData] = useState<AdminNotificationsResponse | null>(null);
  const [open, setOpen] = useState(false);
  const [popupOpen, setPopupOpen] = useState(false);

  const fetchNotifications = useCallback(async (checkPopup = false) => {
    if (env.useMockApi) return;
    try {
      const res = await auditorApi.getNotifications();
      setData(res);
      if (checkPopup && res.popupItems.length > 0) {
        setPopupOpen(true);
      }
    } catch {
      // Non-blocking in header
    }
  }, []);

  useEffect(() => {
    void fetchNotifications(true);
    const id = window.setInterval(() => void fetchNotifications(false), 60_000);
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
    try {
      await auditorApi.markAllRead();
      await fetchNotifications(false);
    } catch {
      // ignore
    }
  };

  const handleDismissPopup = async () => {
    setPopupOpen(false);
    try {
      await auditorApi.dismissPopups();
      await fetchNotifications(false);
    } catch {
      // ignore
    }
  };

  const handleOpenReportsFromPopup = async () => {
    await handleDismissPopup();
    navigate('/reports');
  };

  if (env.useMockApi) return null;

  const unread = data?.unreadCount ?? 0;
  const items = data?.items ?? [];
  const popupItems = data?.popupItems ?? [];

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => {
          setOpen((prev) => !prev);
          void fetchNotifications(false);
        }}
        aria-label={`Admin notifications (${unread} unread)`}
        className="relative inline-flex h-9 w-9 cursor-pointer items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 transition hover:bg-slate-50 hover:text-slate-900"
      >
        <Bell className="h-4 w-4" />
        {unread > 0 && (
          <span className="absolute -top-1 -right-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-rose-600 px-1 text-[10px] font-bold text-white tabular-nums">
            {unread > 9 ? '9+' : unread}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 z-50 mt-2 w-80 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-lg sm:w-96">
          <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-3.5 py-2.5">
            <span className="text-xs font-bold text-slate-900">Admin Alerts</span>
            {unread > 0 && (
              <button
                type="button"
                onClick={() => void handleMarkAllRead()}
                className="inline-flex cursor-pointer items-center gap-1 text-[11px] font-semibold text-teal-700 hover:underline"
              >
                <CheckCheck className="h-3 w-3" /> Mark all read
              </button>
            )}
          </div>
          <ul className="max-h-80 divide-y divide-slate-100 overflow-y-auto">
            {items.length === 0 ? (
              <li className="px-4 py-6 text-center text-xs text-slate-500">
                No notifications yet.
              </li>
            ) : (
              items.map((item) => (
                <li
                  key={item.id}
                  onClick={async () => {
                    if (!item.isRead) {
                      try {
                        await auditorApi.markRead(item.id);
                      } catch {
                        // ignore
                      }
                    }
                    setOpen(false);
                    navigate(item.linkUrl || '/reports');
                  }}
                  className={`cursor-pointer px-3.5 py-3 text-xs transition hover:bg-slate-50 ${
                    item.isRead ? 'bg-white' : 'bg-teal-50/40'
                  }`}
                >
                  <div className="flex items-start gap-2">
                    {item.severity === 'warning' || item.severity === 'error' ? (
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                    ) : (
                      <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-teal-700" />
                    )}
                    <div className="min-w-0 flex-1">
                      <p className="font-semibold text-slate-900">{item.title}</p>
                      <p className="mt-0.5 text-slate-600">{item.message}</p>
                    </div>
                  </div>
                </li>
              ))
            )}
          </ul>
          <div className="border-t border-slate-200 bg-slate-50 px-3.5 py-2 text-right">
            <button
              type="button"
              onClick={() => {
                setOpen(false);
                navigate('/reports');
              }}
              className="cursor-pointer text-xs font-semibold text-teal-700 hover:underline"
            >
              Open Auditor Reports →
            </button>
          </div>
        </div>
      )}

      {/* One-time Admin Login Popup */}
      <Modal
        open={popupOpen && popupItems.length > 0}
        onClose={() => void handleDismissPopup()}
        title="Auditor Report Alert"
        description="Important auditor updates since your last login."
        maxWidthClass="max-w-md"
      >
        <div className="space-y-3">
          <ul className="space-y-2">
            {popupItems.map((p) => (
              <li
                key={p.id}
                className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs"
              >
                <p className="font-bold text-slate-900">{p.title}</p>
                <p className="mt-0.5 text-slate-600">{p.message}</p>
              </li>
            ))}
          </ul>
          <div className="flex justify-end gap-2 border-t border-slate-200 pt-3">
            <Button variant="secondary" onClick={() => void handleDismissPopup()}>
              Dismiss
            </Button>
            <Button onClick={() => void handleOpenReportsFromPopup()}>
              Open Reports
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
