import { env } from '../config/env';

export interface RetentionStatus {
  dbSizeBytes: number;
  dbSizeMb: number;
  sizeThresholdMb: number;
  ageThresholdYears: number;
  oldestEligibleDate: string | null;
  ageTriggered: boolean;
  sizeTriggered: boolean;
  sizeSuppressedAfterPurge: boolean;
  triggered: boolean;
  triggerReasons: string[];
  archivedUpToDate: string | null;
  lastPurgeAt: string | null;
  lastPurgeYear: number | null;
  lastPurgeNote: string | null;
  postPurgeSizeNote: string;
  isPrimaryPc: boolean;
  archiveConfigured: boolean;
  autoDeleteEnabled: boolean;
}

export interface RetentionPreview {
  eligible: boolean;
  reason?: string;
  year?: number;
  archiveUpToDate?: string;
  confirmPhrase?: string;
  totalRowsToDelete?: number;
  countsByTable?: Record<string, number>;
  moneySummary?: Record<string, Record<string, number>>;
  protectedKept?: {
    activeBookings: number;
    unpaidBills: number;
    referencedGuestsKept: number;
    latest12MonthsCutoff: string;
  };
  postPurgeSizeNote?: string;
}

async function reqJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${env.apiBaseUrl}${path}`, {
    ...init,
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', ...(init.headers ?? {}) },
  });
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: string } | null;
    throw new Error(body?.detail || `Request failed (${res.status}).`);
  }
  return (await res.json()) as T;
}

export const retentionApi = {
  getStatus(): Promise<RetentionStatus> {
    return reqJson<RetentionStatus>('/api/admin/retention/status');
  },
  preview(): Promise<RetentionPreview> {
    return reqJson<RetentionPreview>('/api/admin/retention/preview', { method: 'POST' });
  },
  execute(confirmation: string): Promise<{ ok: boolean; year: number; totalDeleted: number; archiveUpToDate: string; postPurgeSizeNote: string }> {
    return reqJson('/api/admin/retention/execute', {
      method: 'POST',
      body: JSON.stringify({ confirmation }),
    });
  },
};
