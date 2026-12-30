import { useEffect, useId, useRef, useState } from 'react';
import { Calendar } from 'lucide-react';
import { formatDateDDMMYYYY, isValidISODate, parseDDMMYYYYToISO } from '../../utils/dates';

interface DateInputProps {
  label?: string;
  /** Internal ISO value YYYY-MM-DD */
  value: string;
  /** Called with YYYY-MM-DD when a valid date is selected/typed, or '' if cleared */
  onChange: (isoDate: string) => void;
  min?: string;
  max?: string;
  required?: boolean;
  disabled?: boolean;
  error?: string;
  hint?: string;
  id?: string;
}

function autoSlashDDMMYYYY(raw: string): string {
  const digits = raw.replace(/\D/g, '').slice(0, 8);
  if (digits.length <= 2) return digits;
  if (digits.length <= 4) return `${digits.slice(0, 2)}/${digits.slice(2)}`;
  return `${digits.slice(0, 2)}/${digits.slice(2, 4)}/${digits.slice(4)}`;
}

export function DateInput({
  label,
  value,
  onChange,
  min,
  max,
  required,
  disabled,
  error,
  hint,
  id,
}: DateInputProps) {
  const generatedId = useId();
  const inputId = id ?? generatedId;
  const nativePickerRef = useRef<HTMLInputElement>(null);

  const [displayValue, setDisplayValue] = useState(value ? formatDateDDMMYYYY(value) : '');
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    setDisplayValue(value && isValidISODate(value) ? formatDateDDMMYYYY(value) : '');
    if (value && isValidISODate(value)) {
      setLocalError(null);
    }
  }, [value]);

  const handleTextChange = (raw: string) => {
    const formatted = autoSlashDDMMYYYY(raw);
    setDisplayValue(formatted);
    setLocalError(null);

    if (formatted === '') {
      onChange('');
      return;
    }

    if (formatted.length === 10) {
      const parsed = parseDDMMYYYYToISO(formatted);
      if (!parsed) {
        setLocalError('Enter a valid date (DD/MM/YYYY).');
        return;
      }
      onChange(parsed);
    }
  };

  const handleBlur = () => {
    if (!displayValue) {
      setLocalError(null);
      return;
    }
    const parsed = parseDDMMYYYYToISO(displayValue);
    if (!parsed) {
      setLocalError('Use DD/MM/YYYY format.');
    } else {
      setLocalError(null);
      onChange(parsed);
    }
  };

  const openPicker = () => {
    if (disabled) return;
    const el = nativePickerRef.current;
    if (!el) return;
    try {
      if (typeof el.showPicker === 'function') {
        el.showPicker();
      } else {
        el.focus();
        el.click();
      }
    } catch {
      el.focus();
      el.click();
    }
  };

  const shownError = error ?? localError;

  return (
    <div className="space-y-1.5">
      {label && (
        <label htmlFor={inputId} className="block text-sm font-medium text-slate-700">
          {label}
          {required && <span className="ml-0.5 text-rose-600">*</span>}
        </label>
      )}
      <div className="relative">
        <input
          id={inputId}
          type="text"
          inputMode="numeric"
          placeholder="DD/MM/YYYY"
          maxLength={10}
          value={displayValue}
          disabled={disabled}
          aria-invalid={shownError ? true : undefined}
          onChange={(e) => handleTextChange(e.target.value)}
          onBlur={handleBlur}
          className={`block min-h-10 w-full rounded-lg border bg-white py-2 pr-10 pl-3 text-sm tabular-nums text-slate-900 placeholder:text-slate-400 transition focus:border-teal-600 focus:ring-2 focus:ring-teal-600/20 focus:outline-none disabled:bg-slate-100 disabled:text-slate-500 ${
            shownError
              ? 'border-rose-400 focus:border-rose-500 focus:ring-rose-500/20'
              : 'border-slate-300'
          }`}
        />

        {/* Hidden native calendar input for convenient mouse/touch picking */}
        <input
          ref={nativePickerRef}
          type="date"
          tabIndex={-1}
          aria-hidden="true"
          value={isValidISODate(value) ? value : ''}
          min={min}
          max={max}
          disabled={disabled}
          onChange={(e) => {
            const nextISO = e.target.value;
            if (nextISO) {
              setLocalError(null);
              setDisplayValue(formatDateDDMMYYYY(nextISO));
              onChange(nextISO);
            }
          }}
          className="pointer-events-none absolute right-0 bottom-0 h-0 w-0 opacity-0"
        />

        <button
          type="button"
          onClick={openPicker}
          disabled={disabled}
          aria-label={`Open calendar for ${label ?? 'date'}`}
          className="absolute top-1/2 right-2 inline-flex h-7 w-7 -translate-y-1/2 cursor-pointer items-center justify-center rounded-md text-slate-500 transition hover:bg-slate-100 hover:text-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Calendar className="h-4 w-4" />
        </button>
      </div>
      {shownError && <p className="text-xs font-medium text-rose-600">{shownError}</p>}
      {!shownError && hint && <p className="text-xs text-slate-500">{hint}</p>}
    </div>
  );
}
