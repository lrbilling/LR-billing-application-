import { useEffect, useState, type FormEvent } from 'react';
import { api } from '../../services/api';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import { PAYMENT_MODE_LABELS, type PaymentMode, type RoomMaintenance } from '../../types';
import { formatDateDDMMYYYY, getTodayIST } from '../../utils/dates';
import { Button } from '../ui/Button';
import { DateInput } from '../ui/DateInput';
import { ErrorBanner } from '../ui/ErrorBanner';
import { Input } from '../ui/Input';
import { Modal } from '../ui/Modal';

interface MarkFixedModalProps {
  open: boolean;
  maintenance: RoomMaintenance | null;
  onClose: () => void;
  onSaved: (record: RoomMaintenance) => void;
}

export function MarkFixedModal({
  open,
  maintenance,
  onClose,
  onSaved,
}: MarkFixedModalProps) {
  const { isAdmin } = useAuth();
  const { showToast } = useToast();
  const todayIST = getTodayIST();

  const [fixedDate, setFixedDate] = useState(todayIST);
  const [repairCost, setRepairCost] = useState('0');
  const [paymentMode, setPaymentMode] = useState<PaymentMode>('cash');
  const [vendorName, setVendorName] = useState('');
  const [description, setDescription] = useState('');
  const [notes, setNotes] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open || !maintenance) return;
    const defaultFixed = todayIST >= maintenance.startDate ? todayIST : maintenance.startDate;
    setFixedDate(defaultFixed);
    setRepairCost('0');
    setPaymentMode('cash');
    setVendorName('');
    setDescription(`Room ${maintenance.roomNumber} repair: ${maintenance.issueDescription}`);
    setNotes('');
    setError(null);
  }, [open, maintenance, todayIST]);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!maintenance) return;
    setError(null);

    if (!fixedDate || fixedDate < maintenance.startDate) {
      setError(`Fixed date cannot be before start date (${formatDateDDMMYYYY(maintenance.startDate)}).`);
      return;
    }

    const parsedCost = repairCost.trim() === '' ? 0 : Number(repairCost);
    if (!Number.isFinite(parsedCost) || parsedCost < 0) {
      setError('Enter a valid repair cost (0 or higher).');
      return;
    }

    setSaving(true);
    try {
      const updated = await api.markMaintenanceFixed(maintenance.roomId, maintenance.id, {
        fixedDate,
        repairCost: parsedCost,
        paymentMode,
        vendorName: vendorName.trim() || undefined,
        description: description.trim() || undefined,
        notes: notes.trim() || undefined,
      });
      if (updated.expenseCode) {
        showToast(
          `Room ${maintenance.roomNumber} marked fixed. Expense ${updated.expenseCode} recorded under Rooms Maintenance (pending verification).`,
          'success',
        );
      } else {
        showToast(`Room ${maintenance.roomNumber} marked as fixed and available again.`, 'success');
      }
      onSaved(updated);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to mark room as fixed.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={() => !saving && onClose()}
      title={`Mark Room ${maintenance?.roomNumber ?? ''} as Fixed`}
      description="Re-opens the room from the fixed date and optionally saves the repair cost under Expenses → Rooms Maintenance."
      maxWidthClass="max-w-lg"
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {error && <ErrorBanner message={error} />}

        {maintenance && (
          <div className="rounded-xl border border-amber-200 bg-amber-50/70 px-3.5 py-2.5 text-xs text-amber-900">
            <p className="font-semibold">{maintenance.issueDescription}</p>
            <p className="mt-0.5 tabular-nums">
              Started: {formatDateDDMMYYYY(maintenance.startDate)}
              {maintenance.expectedReadyDate
                ? ` · Expected ready: ${formatDateDDMMYYYY(maintenance.expectedReadyDate)}`
                : ' · Open-ended'}
            </p>
          </div>
        )}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <DateInput
            label="Fixed Date"
            value={fixedDate}
            min={maintenance?.startDate}
            onChange={setFixedDate}
          />
          <Input
            label="Repair Cost (₹, optional)"
            type="number"
            min="0"
            step="0.01"
            value={repairCost}
            onChange={(e) => setRepairCost(e.target.value)}
            placeholder="0"
          />
        </div>

        {Number(repairCost || 0) > 0 && (
          <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
            <p className="text-xs font-medium text-slate-700">
              Linked to existing category <strong>Rooms Maintenance</strong>
              {!isAdmin && ' (saved as Pending until Admin verifies).'}
              {isAdmin && ' (saved as Pending for verification in Expenses).'}
            </p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-1">
                <label className="block text-sm font-medium text-slate-700">Payment Mode</label>
                <select
                  value={paymentMode}
                  onChange={(e) => setPaymentMode(e.target.value as PaymentMode)}
                  className="min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm focus:border-teal-600 focus:ring-2 focus:ring-teal-600/20 focus:outline-none"
                >
                  {(Object.keys(PAYMENT_MODE_LABELS) as PaymentMode[]).map((mode) => (
                    <option key={mode} value={mode}>
                      {PAYMENT_MODE_LABELS[mode]}
                    </option>
                  ))}
                </select>
              </div>
              <Input
                label="Vendor (optional)"
                value={vendorName}
                onChange={(e) => setVendorName(e.target.value)}
                placeholder="Plumber / Electrician name"
              />
            </div>
            <Input
              label="Expense Description"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Repair details"
            />
          </div>
        )}

        <div className="space-y-1">
          <label className="block text-sm font-medium text-slate-700">Notes (optional)</label>
          <textarea
            rows={2}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Resolution summary..."
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:ring-2 focus:ring-teal-600/20 focus:outline-none"
          />
        </div>

        <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button type="submit" isLoading={saving}>
            Save &amp; Mark Fixed
          </Button>
        </div>
      </form>
    </Modal>
  );
}
