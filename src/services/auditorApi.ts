import { env } from '../config/env';

export interface AuditorValidationIssue {
  severity: 'error' | 'warning';
  code: string;
  bookingCode: string;
  message: string;
}

export interface ExcludedNcStay {
  bookingCode: string;
  guestName: string;
  checkInDate: string;
  checkOutDate: string;
  reason: string;
}

export interface AuditorReportEvent {
  id: string;
  eventType: string;
  actor: string;
  message: string;
  createdAt: string;
}

export interface AuditorReport {
  id: string;
  reportCode: string;
  reportType: string;
  yearMonth: string | null;
  startDate: string;
  endDate: string;
  status: string;
  triggeredBy: string;
  approvedById: string | null;
  approvedAt: string | null;
  rejectedReason: string | null;
  sentAt: string | null;
  billingCount: number;
  excludedNcCount: number;
  totalTaxable: string;
  totalCgst: string;
  totalSgst: string;
  totalRevenue: string;
  lateCheckoutTotal: string;
  validationOk: boolean;
  validationIssues: AuditorValidationIssue[];
  excludedNcStays: ExcludedNcStay[];
  excelFilename: string | null;
  excelSha256: string | null;
  errorMessage: string | null;
  createdAt: string;
  updatedAt: string;
  events: AuditorReportEvent[];
}

export interface SmtpStatus {
  configured: boolean;
  envFile: string;
  host: string;
  port: number;
  useTls: boolean;
  sender: string;
  adminRecipient: string;
  auditorRecipient: string;
  reportRecipient: string;
  passwordLoaded: boolean;
  passwordLength: number;
  missingFields: string[];
}

export interface MockEmailItem {
  id: string;
  reportId: string | null;
  recipient: string;
  subject: string;
  body: string;
  attachmentName: string | null;
  attachmentSizeBytes: number;
  status: string;
  createdAt: string;
}

export interface AdminNotificationItem {
  id: string;
  kind: string;
  title: string;
  message: string;
  severity: 'info' | 'warning' | 'error' | 'success';
  linkUrl: string | null;
  isRead: boolean;
  showPopup: boolean;
  popupDismissed: boolean;
  createdAt: string;
}

export interface AdminNotificationsResponse {
  unreadCount: number;
  popupItems: Array<{
    id: string;
    kind: string;
    title: string;
    message: string;
    severity: 'info' | 'warning' | 'error' | 'success';
    linkUrl: string | null;
    createdAt: string;
  }>;
  items: AdminNotificationItem[];
}

export interface AuditorInsights {
  totalReports: number;
  pendingApproval: number;
  approvedReports: number;
  sentReports: number;
  rejectedReports: number;
  approvedRevenue: string;
  approvedLateCheckoutTotal: string;
  totalExcludedNonChargeable: number;
  totalValidationIssues: number;
}

export interface AuditorHealth {
  databaseOk: boolean;
  databaseMessage: string;
  schedulerRunning: boolean;
  backupCount: number;
  latestBackup: { filename: string; sizeBytes: number; modifiedAt?: string } | null;
  mockEmailsCount: number;
  unreadNotifications: number;
  previousMonth: string;
  previousMonthCovered: boolean;
  mode: string;
  smtp?: SmtpStatus;
}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const url = `${env.apiBaseUrl}${path}`;
  const res = await fetch(url, {
    ...init,
    credentials: 'include',
    headers: {
      ...(init.body ? { 'Content-Type': 'application/json' } : {}),
      ...(init.headers ?? {}),
    },
  });
  if (!res.ok) {
    let msg = `Request failed (${res.status}).`;
    try {
      const body = await res.json();
      if (body?.detail) msg = String(body.detail);
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export const auditorApi = {
  getEmailStatus() {
    return req<SmtpStatus>('/api/auditor/email/status');
  },
  testEmailConnection() {
    return req<{ ok: boolean; host: string; port: number; useTls: boolean; sender: string; message: string }>(
      '/api/auditor/email/test-connection',
      { method: 'POST' },
    );
  },
  sendTestEmail(recipient?: string) {
    return req<{ ok: boolean; recipient: string; subject: string; hasAttachment: boolean; message: string }>(
      '/api/auditor/email/send-test',
      {
        method: 'POST',
        body: JSON.stringify({ recipient: recipient || null }),
      },
    );
  },
  generateReport(startDate: string, endDate: string, yearMonth?: string) {
    return req<AuditorReport>('/api/auditor/reports/generate', {
      method: 'POST',
      body: JSON.stringify({ startDate, endDate, yearMonth: yearMonth || null }),
    });
  },
  listReports() {
    return req<AuditorReport[]>('/api/auditor/reports');
  },
  async downloadReport(reportId: string): Promise<Blob> {
    const res = await fetch(`${env.apiBaseUrl}/api/auditor/reports/${encodeURIComponent(reportId)}/download`, {
      credentials: 'include',
    });
    if (!res.ok) throw new Error(`Download failed (${res.status}).`);
    return res.blob();
  },
  sendToAdmin(reportId: string, recipient?: string) {
    return req<{ report: AuditorReport; recipient: string; filename: string }>(
      `/api/auditor/reports/${encodeURIComponent(reportId)}/send-admin`,
      {
        method: 'POST',
        body: JSON.stringify({ recipient: recipient || null }),
      },
    );
  },
  approveReport(reportId: string) {
    return req<{ report: AuditorReport }>(
      `/api/auditor/reports/${encodeURIComponent(reportId)}/approve`,
      { method: 'POST' },
    );
  },
  sendToAuditor(reportId: string, recipient?: string) {
    return req<{ report: AuditorReport; recipient: string; filename: string }>(
      `/api/auditor/reports/${encodeURIComponent(reportId)}/send-auditor`,
      {
        method: 'POST',
        body: JSON.stringify({ recipient: recipient || null }),
      },
    );
  },
  rejectReport(reportId: string, reason: string) {
    return req<AuditorReport>(`/api/auditor/reports/${encodeURIComponent(reportId)}/reject`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    });
  },
  listMockInbox() {
    return req<MockEmailItem[]>('/api/auditor/mock-inbox');
  },
  getNotifications() {
    return req<AdminNotificationsResponse>('/api/auditor/notifications');
  },
  markRead(id: string) {
    return req<{ status: string }>(`/api/auditor/notifications/${encodeURIComponent(id)}/read`, {
      method: 'POST',
    });
  },
  markAllRead() {
    return req<{ updated: number }>('/api/auditor/notifications/read-all', { method: 'POST' });
  },
  dismissPopups() {
    return req<{ dismissed: number }>('/api/auditor/notifications/dismiss-popups', { method: 'POST' });
  },
  getInsights() {
    return req<AuditorInsights>('/api/auditor/insights');
  },
  getHealth() {
    return req<AuditorHealth>('/api/auditor/health');
  },
  runTestValidation(startDate?: string, endDate?: string) {
    const params = new URLSearchParams();
    if (startDate) params.set('startDate', startDate);
    if (endDate) params.set('endDate', endDate);
    const qs = params.toString() ? `?${params.toString()}` : '';
    return req<{
      startDate: string;
      endDate: string;
      billingCount: number;
      excludedNcCount: number;
      ok: boolean;
      errorCount: number;
      warningCount: number;
      issues: AuditorValidationIssue[];
    }>(`/api/auditor/testing-lab/run-validation${qs}`, { method: 'POST' });
  },
  simulateRecovery(year?: number, month?: number) {
    return req<{ status: string; message?: string; report?: AuditorReport }>(
      '/api/auditor/testing-lab/simulate-recovery',
      {
        method: 'POST',
        body: JSON.stringify({ year: year ?? null, month: month ?? null }),
      },
    );
  },
  sendTestMockEmail() {
    return req<{ status: string; mockEmailId: string }>('/api/auditor/testing-lab/test-mock-email', {
      method: 'POST',
    });
  },
};
