import { BedDouble, PhoneCall } from 'lucide-react';
import { formatDateDDMMYYYY } from '../../utils/dates';
import { Modal } from '../ui/Modal';

interface NewBookingChooserModalProps {
  open: boolean;
  onClose: () => void;
  onChooseReservation: () => void;
  onChooseWalkIn: () => void;
  presetCheckIn?: string;
  presetCheckOut?: string;
}

export function NewBookingChooserModal({
  open,
  onClose,
  onChooseReservation,
  onChooseWalkIn,
  presetCheckIn,
  presetCheckOut,
}: NewBookingChooserModalProps) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title="New Booking"
      description={
        presetCheckIn && presetCheckOut
          ? `For ${formatDateDDMMYYYY(presetCheckIn)} → ${formatDateDDMMYYYY(presetCheckOut)}. Choose booking type:`
          : 'What kind of booking are you creating?'
      }
      maxWidthClass="max-w-md"
    >
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <button
          type="button"
          onClick={() => {
            onClose();
            onChooseReservation();
          }}
          className="flex cursor-pointer flex-col items-start gap-2 rounded-xl border border-slate-200 bg-white p-4 text-left transition hover:border-teal-500 hover:bg-teal-50/40"
        >
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-blue-50 text-blue-700">
            <PhoneCall className="h-5 w-5" />
          </div>
          <div>
            <p className="font-semibold text-slate-900">Reservation</p>
            <p className="mt-0.5 text-xs text-slate-500">
              Phone call hold. No room numbers yet; optional advance.
            </p>
          </div>
        </button>

        <button
          type="button"
          onClick={() => {
            onClose();
            onChooseWalkIn();
          }}
          className="flex cursor-pointer flex-col items-start gap-2 rounded-xl border border-slate-200 bg-white p-4 text-left transition hover:border-teal-500 hover:bg-teal-50/40"
        >
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-teal-50 text-teal-700">
            <BedDouble className="h-5 w-5" />
          </div>
          <div>
            <p className="font-semibold text-slate-900">Walk-in</p>
            <p className="mt-0.5 text-xs text-slate-500">
              Full details, ID autofill, assign one or more room numbers now.
            </p>
          </div>
        </button>
      </div>
    </Modal>
  );
}
