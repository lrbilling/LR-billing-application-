import { env } from '../config/env';

export interface AppNotificationItem {
  id: string;
  kind: string;
  icon: string;
  message: string;
  severity: 'info' | 'success' | 'warning' | 'error';
  linkUrl?: string | null;
  isAdminOnly: boolean;
  isRead: boolean;
  createdAt: string;
}

export interface AppNotificationsResponse {
  items: AppNotificationItem[];
  unreadCount: number;
  windowHours: number;
}

function apiUrl(path: string): string {
  const base = env.apiBaseUrl.replace(/\/+$/, '');
  return `${base}${path}`;
}

async function reqJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(apiUrl(path), {
    ...init,
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: string } | null;
    throw new Error(body?.detail || `Request failed (${res.status})`);
  }
  return (await res.json()) as T;
}

export const notificationsApi = {
  list(): Promise<AppNotificationsResponse> {
    return reqJson<AppNotificationsResponse>('/api/notifications');
  },
  markRead(id: string): Promise<{ ok: boolean }> {
    return reqJson<{ ok: boolean }>(`/api/notifications/${encodeURIComponent(id)}/read`, {
      method: 'POST',
    });
  },
  markAllRead(): Promise<{ ok: boolean; marked: number }> {
    return reqJson<{ ok: boolean; marked: number }>('/api/notifications/mark-all-read', {
      method: 'POST',
    });
  },
  clearOne(id: string): Promise<{ ok: boolean; clearedIds: string[] }> {
    return reqJson<{ ok: boolean; clearedIds: string[] }>(
      `/api/notifications/${encodeURIComponent(id)}/clear`,
      { method: 'POST' },
    );
  },
  clearAll(): Promise<{ ok: boolean; cleared: number; clearedIds: string[] }> {
    return reqJson<{ ok: boolean; cleared: number; clearedIds: string[] }>(
      '/api/notifications/clear-all',
      { method: 'POST' },
    );
  },
  restore(notificationIds: string[]): Promise<{ ok: boolean; restored: number }> {
    return reqJson<{ ok: boolean; restored: number }>('/api/notifications/restore', {
      method: 'POST',
      body: JSON.stringify({ notificationIds }),
    });
  },
};
