import { env } from '../config/env';

export interface AuditReportSalesRow {
  gstin: string;
  customerName: string;
  stateCode: string;
  stateName: string;
  posLabel: string;
  invoiceNumber: string;
  invoiceDate: string;
  invoiceValue: string;
  taxRate: number;
  taxableValue: string;
  cgst: string;
  sgst: string;
  igst: string;
  cess: string;
  totalTax: string;
}

export interface AuditReportPreview {
  hotelName: string;
  hotelPhone: string;
  startDate: string;
  endDate: string;
  sheets: string[];
  counts: {
    invoices: number;
    b2b: number;
    b2cl: number;
    b2cs: number;
    hsnB2b: number;
    hsnB2c: number;
    cancelled: number;
  };
  totals: {
    invoiceValue: string;
    taxableValue: string;
    cgst: string;
    sgst: string;
    igst: string;
    totalTax: string;
  };
  docs: {
    nature: string;
    srFrom: string;
    srTo: string;
    totalNumber: number;
    cancelled: number;
  };
  salesRows: AuditReportSalesRow[];
}

export const auditReportApi = {
  async getPreview(startDate: string, endDate: string): Promise<AuditReportPreview> {
    const params = new URLSearchParams({ startDate, endDate });
    const res = await fetch(`${env.apiBaseUrl}/api/admin/audit-report?${params.toString()}`, {
      credentials: 'include',
    });
    if (!res.ok) {
      let msg = `Request failed (${res.status})`;
      try {
        const b = (await res.json()) as { detail?: string };
        if (b?.detail) msg = b.detail;
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    return (await res.json()) as AuditReportPreview;
  },

  async downloadExcel(startDate: string, endDate: string): Promise<void> {
    const params = new URLSearchParams({ startDate, endDate });
    const res = await fetch(`${env.apiBaseUrl}/api/admin/audit-report/export?${params.toString()}`, {
      credentials: 'include',
    });
    if (!res.ok) {
      let msg = `Download failed (${res.status})`;
      try {
        const b = (await res.json()) as { detail?: string };
        if (b?.detail) msg = b.detail;
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `GSTR1-Audit-${startDate}_to_${endDate}.xlsx`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },

  async sendEmail(startDate: string, endDate: string): Promise<{ ok: boolean; message: string }> {
    const params = new URLSearchParams({ startDate, endDate });
    const res = await fetch(`${env.apiBaseUrl}/api/admin/audit-report/email?${params.toString()}`, {
      method: 'POST',
      credentials: 'include',
    });
    if (!res.ok) {
      let msg = `Email failed (${res.status})`;
      try {
        const b = (await res.json()) as { detail?: string };
        if (b?.detail) msg = b.detail;
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    return (await res.json()) as { ok: boolean; message: string };
  },
};
