import { ClipboardList } from 'lucide-react';
import { Badge } from '../ui/Badge';
import { Card } from '../ui/Card';

export function AuditReportPanel() {
  return (
    <Card className="p-8 text-center">
      <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-teal-50 text-teal-700 ring-1 ring-teal-200/70">
        <ClipboardList className="h-6 w-6" />
      </div>
      <div className="mt-4 flex items-center justify-center gap-2">
        <h2 className="text-lg font-bold text-slate-900">Audit Report</h2>
        <Badge tone="amber">Format Pending</Badge>
      </div>
      <p className="mx-auto mt-2 max-w-md text-sm text-slate-500">
        The unified Audit Report format and calculations will be added here as soon as you share the Excel template.
        Your existing Billing and Non-Bill records remain safely stored in PostgreSQL.
      </p>
    </Card>
  );
}
