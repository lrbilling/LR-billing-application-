import { useEffect, useState, type FormEvent } from 'react';
import { api } from '../../services/api';
import { useToast } from '../../context/ToastContext';
import type { Room, RoomMaintenance } from '../../types';
import { addDaysISO, getTodayIST } from '../../utils/dates';
import { Button } from '../ui/Button';
import { DateInput } from '../ui/DateInput';
import { ErrorBanner } from '../ui/ErrorBanner';
import { Input } from '../ui/Input';
import { Modal } from '../ui/Modal';

interface StartMaintenanceModalProps {
  open: boolean;
  room: Room | null;
  initialStartDate?: string;
  onClose: () => void;
  onSaved: (record: RoomMaintenance) => void;
}

export function StartMaintenanceModal({
  open,
  room,
  initialStartDate,
  onClose,
  onSaved,
}: StartMaintenanceModalProps) {
  const { showToast } = useToast();
  const todayIST = getTodayIST();

  const [startDate, setStartDate] = useState(todayIST);
  const [hasExpectedDate, setHasExpectedDate] = useState(true);
  const [expectedReadyDate, setExpectedReadyDate] = useState(addDaysISO(todayIST, 2));
  const [issueDescription, setIssueDescription] = useState('');
  const [notes, setNotes] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const base = initialStartDate && initialStartDate >= todayIST ? initialStartDate : todayIST;
    setStartDate(base);
    setHasExpectedDate(true);
    setExpectedReadyDate(addDaysISO(base, 2));
    setIssueDescription('');
    setNotes('');
    setError(null);
  }, [open, initialStartDate, todayIST]);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!room) return;
    setError(null);

    const issue = issueDescription.trim();
    if (!issue) {
      setError('Describe the maintenance issue.');
      return;
    }
    if (!startDate) {
      setError('Select a start date.');
      return;
    }
    if (hasExpectedDate && (!expectedReadyDate || expectedReadyDate <= startDate)) {
      setError('Expected ready date must be after the start date (check-ins are allowed on that date).');
      return;
    }

    setSaving(true);
    try {
      const record = await api.startRoomMaintenance(room.id, {
        startDate,
        expectedReadyDate: hasExpectedDate ? expectedReadyDate : null,
        issueDescription: issue,
        notes: notes.trim() || undefined,
      });
      if (record.warnings && record.warnings.length > 0) {
        showToast(
          `Room ${room.number} marked under maintenance. Warning: ${record.warnings[0]}`,
          'info',
        );
      } else {
        showToast(`Room ${room.number} marked under maintenance.`, 'success');
      }
      onSaved(record);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to start maintenance.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={() => !saving && onClose()}
      title={`Mark Maintenance · Room ${room?.number ?? ''}`}
      description="Blocks this room from booking from the start date until the expected ready date (or until marked fixed)."
      maxWidthClass="max-w-lg"
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {error && <ErrorBanner message={error} />}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <DateInput
            label="Start Date"
            value={startDate}
            onChange={(next) => {
              setStartDate(next);
              if (hasExpectedDate && expectedReadyDate && expectedReadyDate <= next) {
                setExpectedReadyDate(addDaysISO(next, 1));
              }
            }}
          />
          {hasExpectedDate ? (
            <DateInput
              label="Expected Ready Date"
              value={expectedReadyDate}
              min={startDate ? addDaysISO(startDate, 1) : undefined}
              onChange={setExpectedReadyDate}
            />
          ) : (
            <div className="flex items-end pb-2 text-xs text-slate-500">
              Open-ended: blocks all dates from start date until marked fixed.
            </div>
          )}
        </div>

        <label className="flex cursor-pointer items-center gap-2 text-xs font-medium text-slate-700">
          <input
            type="checkbox"
            checked={!hasExpectedDate}
            onChange={(e) => setHasExpectedDate(!e.target.checked)}
            className="h-4 w-4 rounded border-slate-300 text-teal-700 focus:ring-teal-600"
          />
          No expected ready date yet (block indefinitely until fixed)
        </label>

        <Input
          label="Issue / Repair Needed"
          value={issueDescription}
          onChange={(e) => setIssueDescription(e.target.value)}
          placeholder="e.g. AC compressor repair, bathroom plumbing leak"
          required
        />

        <div className="space-y-1">
          <label className="block text-sm font-medium text-slate-700">Notes (optional)</label>
          <textarea
            rows={2}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Technician details or extra context..."
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:ring-2 focus:ring-teal-600/20 focus:outline-none"
          />
        </div>

        <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button type="submit" isLoading={saving}>
            Start Maintenance
          </Button>
        </div>
      </form>
    </Modal>
  );
}
