import { env } from '../config/env';

export type ExpenseRoomScope = 'general' | 'single_room' | 'multiple_rooms';
export type ExpensePaymentMode = 'cash' | 'upi' | 'card' | 'bank_transfer' | 'other';

export interface ExpenseCategory {
  id: string;
  name: string;
  kind: string;
  isActive: boolean;
  allowStaff: boolean;
  sortOrder: number;
}

export interface ExpenseFixedAssetDetails {
  assetName?: string | null;
  assetCode?: string | null;
  usefulLifeMonths?: number | null;
  salvageValue?: string | number | null;
  notes?: string | null;
}

export interface ExpenseEvent {
  id: string;
  eventType: string;
  actorName: string;
  actorRole: string;
  message: string;
  createdAt: string;
}

export interface ExpenseItem {
  id: string;
  expenseCode: string;
  expenseDate: string;
  categoryId: string;
  categoryName: string;
  categoryKind: string;
  allowStaff: boolean;
  roomScope: ExpenseRoomScope;
  roomId: string | null;
  roomIds: string[];
  roomNumbers: string[];
  rooms: Array<{ id: string; number: string; type: string }>;
  customType: string | null;
  vendorName: string | null;
  description: string;
  amount: string;
  paymentMode: ExpensePaymentMode;
  status: 'active' | 'voided';
  verificationStatus: 'pending' | 'returned' | 'verified';
  isLocked: boolean;
  verifiedById: string | null;
  verifiedAt: string | null;
  returnReason: string | null;
  returnedById: string | null;
  returnedAt: string | null;
  voidReason: string | null;
  voidedById: string | null;
  voidedAt: string | null;
  createdById: string;
  createdByName: string;
  createdByRole: string;
  notes: string | null;
  fixedAssetDetails: ExpenseFixedAssetDetails | null;
  receiptCount: number;
  createdAt: string;
  updatedAt: string;
  events: ExpenseEvent[];
}

export interface ExpenseReceipt {
  id: string;
  expenseId: string;
  originalFilename: string;
  contentType: string;
  sizeBytes: number;
  uploadedById: string;
  isCurrent: boolean;
  replacedById: string | null;
  removedAt: string | null;
  removedById: string | null;
  createdAt: string;
}

export interface ExpenseSummary {
  count: number;
  voidedCount: number;
  totalAmount: string;
  verifiedAmount: string;
  pendingAmount: string;
  returnedAmount: string;
  byCategory: Array<{ categoryId: string; categoryName: string; count: number; total: string }>;
  byMonth: Array<{ yearMonth: string; count: number; total: string }>;
  byPaymentMode: Array<{ paymentMode: string; total: string }>;
}

export interface ExpenseFilters {
  startDate?: string;
  endDate?: string;
  year?: number;
  month?: number;
  categoryId?: string;
  roomId?: string;
  roomScope?: ExpenseRoomScope;
  status?: string;
  verificationStatus?: string;
  q?: string;
}

function toQS(filters: ExpenseFilters = {}): string {
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([k, v]) => {
    if (v !== undefined && v !== null && String(v).trim() !== '') {
      params.set(k, String(v));
    }
  });
  const s = params.toString();
  return s ? `?${s}` : '';
}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${env.apiBaseUrl}${path}`, {
    ...init,
    credentials: 'include',
    headers: {
      ...(init.body && !(init.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}),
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

export const expensesApi = {
  listCategories(includeInactive = false) {
    return req<ExpenseCategory[]>(`/api/expenses/categories${includeInactive ? '?includeInactive=true' : ''}`);
  },
  updateCategory(categoryId: string, body: { allowStaff?: boolean; isActive?: boolean; name?: string }) {
    return req<ExpenseCategory>(`/api/expenses/categories/${encodeURIComponent(categoryId)}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    });
  },
  createCategory(body: { name: string; kind?: string; allowStaff?: boolean }) {
    return req<ExpenseCategory>('/api/expenses/categories', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },
  listExpenses(filters: ExpenseFilters = {}) {
    return req<ExpenseItem[]>(`/api/expenses${toQS(filters)}`);
  },
  getSummary(filters: ExpenseFilters = {}) {
    return req<ExpenseSummary>(`/api/expenses/summary${toQS(filters)}`);
  },
  async exportExcel(filters: ExpenseFilters = {}): Promise<Blob> {
    const res = await fetch(`${env.apiBaseUrl}/api/expenses/export${toQS(filters)}`, {
      credentials: 'include',
    });
    if (!res.ok) throw new Error(`Export failed (${res.status}).`);
    return res.blob();
  },
  createExpense(body: {
    expenseDate: string;
    categoryId: string;
    roomScope: ExpenseRoomScope;
    roomId?: string;
    roomIds?: string[];
    customType?: string;
    vendorName?: string;
    description: string;
    amount: number;
    paymentMode: ExpensePaymentMode;
    notes?: string;
    fixedAssetDetails?: ExpenseFixedAssetDetails;
  }) {
    return req<ExpenseItem>('/api/expenses', { method: 'POST', body: JSON.stringify(body) });
  },
  updateExpense(
    id: string,
    body: Partial<{
      expenseDate: string;
      categoryId: string;
      roomScope: ExpenseRoomScope;
      roomId: string;
      roomIds: string[];
      customType: string;
      vendorName: string;
      description: string;
      amount: number;
      paymentMode: ExpensePaymentMode;
      notes: string;
      fixedAssetDetails: ExpenseFixedAssetDetails;
    }>,
  ) {
    return req<ExpenseItem>(`/api/expenses/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    });
  },
  verifyExpense(id: string) {
    return req<ExpenseItem>(`/api/expenses/${encodeURIComponent(id)}/verify`, { method: 'POST' });
  },
  returnExpense(id: string, reason: string) {
    return req<ExpenseItem>(`/api/expenses/${encodeURIComponent(id)}/return`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    });
  },
  voidExpense(id: string, reason: string) {
    return req<ExpenseItem>(`/api/expenses/${encodeURIComponent(id)}/void`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    });
  },
  async deleteExpense(id: string): Promise<void> {
    const res = await fetch(`${env.apiBaseUrl}/api/expenses/${encodeURIComponent(id)}`, {
      method: 'DELETE',
      credentials: 'include',
    });
    if (!res.ok) {
      let msg = `Delete failed (${res.status}).`;
      try {
        const body = await res.json();
        if (body?.detail) msg = String(body.detail);
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
  },
  listReceipts(expenseId: string) {
    return req<ExpenseReceipt[]>(`/api/expenses/${encodeURIComponent(expenseId)}/receipts`);
  },
  uploadReceipt(expenseId: string, file: File, replaceReceiptId?: string) {
    const fd = new FormData();
    fd.append('file', file);
    if (replaceReceiptId) fd.append('replaceReceiptId', replaceReceiptId);
    return req<ExpenseReceipt>(`/api/expenses/${encodeURIComponent(expenseId)}/receipts`, {
      method: 'POST',
      body: fd,
    });
  },
  async downloadReceipt(expenseId: string, receiptId: string): Promise<Blob> {
    const res = await fetch(
      `${env.apiBaseUrl}/api/expenses/${encodeURIComponent(expenseId)}/receipts/${encodeURIComponent(receiptId)}/download`,
      { credentials: 'include' },
    );
    if (!res.ok) throw new Error(`Download failed (${res.status}).`);
    return res.blob();
  },
  removeReceipt(expenseId: string, receiptId: string) {
    return req<ExpenseReceipt>(
      `/api/expenses/${encodeURIComponent(expenseId)}/receipts/${encodeURIComponent(receiptId)}`,
      { method: 'DELETE' },
    );
  },
};
