import { useEffect, useMemo, useRef, useState, type ComponentType, type ClipboardEvent } from 'react';
import { ChevronDown, Loader2, Search, UserRoundCheck } from 'lucide-react';
import * as Flags from 'country-flag-icons/react/3x2';
import {
  getCountryCallingCode,
  parsePhoneNumberFromString,
  type CountryCode,
} from 'libphonenumber-js';
import { api } from '../../services/api';
import type { Guest } from '../../types';
import { getAllCountryOptions, normalizePhone } from '../../utils/validation';

const ALL_COUNTRIES = getAllCountryOptions();
const FLAG_MAP = Flags as unknown as Record<string, ComponentType<{ className?: string; title?: string }>>;

function CountryFlag({ code, name }: { code: CountryCode; name?: string }) {
  const FlagComponent = FLAG_MAP[code];
  if (!FlagComponent) {
    return (
      <span className="inline-flex h-4 w-6 items-center justify-center rounded-[2px] bg-slate-200 text-[9px] font-bold text-slate-600">
        {code}
      </span>
    );
  }
  return <FlagComponent title={name || code} className="h-4 w-6 shrink-0 rounded-[2px] object-cover ring-1 ring-slate-200" />;
}

/** Detect country + national digits from a full value string (handles old 10-digit Indian & E.164). */
function splitValueForCountry(
  rawValue: string,
  preferredCountry: CountryCode,
): { country: CountryCode; national: string } {
  const cleaned = rawValue.trim().replace(/[\s\-()]/g, '');
  if (!cleaned) return { country: preferredCountry, national: '' };

  if (cleaned.startsWith('+')) {
    const parsed = parsePhoneNumberFromString(cleaned);
    if (parsed) {
      const detected = parsed.country;
      const calling = parsed.countryCallingCode;
      // Preserve preferredCountry when it shares the same calling code (e.g. US vs CA for +1)
      // and libphonenumber couldn't definitively pick a different country.
      if (detected) {
        return { country: detected, national: String(parsed.nationalNumber) };
      }
      if (getCountryCallingCode(preferredCountry) === calling) {
        return { country: preferredCountry, national: String(parsed.nationalNumber) };
      }
      const fallback = ALL_COUNTRIES.find((c) => c.dialCode === `+${calling}`);
      if (fallback) {
        return { country: fallback.code, national: String(parsed.nationalNumber) };
      }
    }
    // Partial '+' typing before libphonenumber recognizes it: keep matching preferred dial code first
    const digitsAfterPlus = cleaned.slice(1).replace(/\D/g, '');
    const prefDial = getCountryCallingCode(preferredCountry);
    if (digitsAfterPlus.startsWith(prefDial)) {
      return { country: preferredCountry, national: digitsAfterPlus.slice(prefDial.length) };
    }
    // Longest matching dial code across all countries
    const match = ALL_COUNTRIES.filter((c) =>
      digitsAfterPlus.startsWith(c.dialCode.slice(1)),
    ).sort((a, b) => b.dialCode.length - a.dialCode.length)[0];
    if (match) {
      return {
        country: match.code,
        national: digitsAfterPlus.slice(match.dialCode.length - 1),
      };
    }
    return { country: preferredCountry, national: digitsAfterPlus };
  }

  return { country: preferredCountry, national: cleaned.replace(/\D/g, '') };
}

function buildE164(country: CountryCode, nationalDigits: string): string {
  const digits = nationalDigits.replace(/\D/g, '');
  if (!digits) return '';
  const dial = getCountryCallingCode(country);
  return `+${dial}${digits}`;
}

export interface PhoneInputProps {
  id?: string;
  label?: string;
  value: string;
  onChange: (value: string, country: CountryCode) => void;
  onCountryChange?: (country: CountryCode) => void;
  required?: boolean;
  error?: string | null;
  placeholder?: string;
  /** Shows returning guest autocomplete suggestions as staff type digits. */
  enableGuestAutocomplete?: boolean;
  onSelectGuest?: (guest: Guest) => void;
  /** Optional spinner shown next to label when returning guest lookup runs. */
  loading?: boolean;
}

export function PhoneInput({
  id = 'phone-input',
  label = 'Phone Number',
  value,
  onChange,
  onCountryChange,
  required,
  error,
  placeholder = '9876543210',
  enableGuestAutocomplete = false,
  onSelectGuest,
  loading = false,
}: PhoneInputProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);

  const [country, setCountry] = useState<CountryCode>('IN');
  const [national, setNational] = useState('');
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [countryQuery, setCountryQuery] = useState('');

  // Guest autocomplete suggestions while typing
  const [suggestions, setSuggestions] = useState<Guest[]>([]);
  const [showSuggestions, setShowSuggestions] = useState(false);
  const [loadingSuggestions, setLoadingSuggestions] = useState(false);

  // Sync internal state when parent sets/resets `value` (e.g. opening modal or editing reservation)
  useEffect(() => {
    const trimmed = (value || '').trim();
    if (!trimmed) {
      setNational('');
      return;
    }
    const currentCombined = buildE164(country, national);
    if (normalizePhone(trimmed) === normalizePhone(currentCombined)) return;
    const split = splitValueForCountry(trimmed, trimmed.startsWith('+') ? country : 'IN');
    setCountry(split.country);
    setNational(split.national);
    onCountryChange?.(split.country);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  // Close dropdown / suggestions on outside click
  useEffect(() => {
    const onClickOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setDropdownOpen(false);
        setShowSuggestions(false);
      }
    };
    document.addEventListener('mousedown', onClickOutside);
    return () => document.removeEventListener('mousedown', onClickOutside);
  }, []);

  // Focus search input when country dropdown opens
  useEffect(() => {
    if (dropdownOpen) {
      setCountryQuery('');
      window.setTimeout(() => searchInputRef.current?.focus(), 0);
    }
  }, [dropdownOpen]);

  // Debounced autocomplete query while typing
  useEffect(() => {
    if (!enableGuestAutocomplete || !showSuggestions) {
      setSuggestions([]);
      return;
    }
    const digits = national.replace(/\D/g, '');
    if (digits.length < 3) {
      setSuggestions([]);
      return;
    }
    let active = true;
    setLoadingSuggestions(true);
    const timer = window.setTimeout(() => {
      api
        .getGuests(digits)
        .then((list) => {
          if (active) setSuggestions(list.slice(0, 6));
        })
        .catch(() => {
          if (active) setSuggestions([]);
        })
        .finally(() => {
          if (active) setLoadingSuggestions(false);
        });
    }, 180);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [enableGuestAutocomplete, showSuggestions, national]);

  const selectedCountry = useMemo(
    () => ALL_COUNTRIES.find((c) => c.code === country) ?? ALL_COUNTRIES[0],
    [country],
  );

  const filteredCountries = useMemo(() => {
    const q = countryQuery.trim().toLowerCase();
    if (!q) return ALL_COUNTRIES;
    return ALL_COUNTRIES.filter(
      (c) =>
        c.name.toLowerCase().includes(q) ||
        c.code.toLowerCase().includes(q) ||
        c.dialCode.includes(q) ||
        c.dialCode.slice(1).includes(q),
    );
  }, [countryQuery]);

  const handleSelectCountry = (nextCountry: CountryCode) => {
    setCountry(nextCountry);
    setDropdownOpen(false);
    onCountryChange?.(nextCountry);
    const nextVal = buildE164(nextCountry, national);
    onChange(nextVal, nextCountry);
  };

  const applyRawInput = (raw: string) => {
    const cleaned = raw.trim();
    if (cleaned.startsWith('+')) {
      const split = splitValueForCountry(cleaned, country);
      setCountry(split.country);
      setNational(split.national);
      onCountryChange?.(split.country);
      const nextVal = buildE164(split.country, split.national);
      onChange(nextVal, split.country);
      return;
    }
    const digits = raw.replace(/\D/g, '');
    setNational(digits);
    onChange(buildE164(country, digits), country);
  };

  const handlePaste = (e: ClipboardEvent<HTMLInputElement>) => {
    const text = e.clipboardData.getData('text');
    if (text && text.trim().startsWith('+')) {
      e.preventDefault();
      applyRawInput(text);
      setShowSuggestions(true);
    }
  };

  const handlePickSuggestion = (guest: Guest) => {
    const split = splitValueForCountry(
      guest.phone,
      guest.phone.trim().startsWith('+') ? country : 'IN',
    );
    setCountry(split.country);
    setNational(split.national);
    setShowSuggestions(false);
    onCountryChange?.(split.country);
    onChange(buildE164(split.country, split.national), split.country);
    onSelectGuest?.(guest);
  };

  return (
    <div ref={containerRef} className="relative space-y-1.5">
      <div className="flex items-center justify-between">
        <label htmlFor={id} className="block text-sm font-medium text-slate-700">
          {label}
          {required && <span className="ml-0.5 text-rose-600">*</span>}
        </label>
        {loading && <Loader2 className="h-3.5 w-3.5 animate-spin text-teal-700" />}
      </div>

      <div
        className={`flex min-h-10 w-full items-stretch rounded-lg border bg-white transition focus-within:ring-2 ${
          error
            ? 'border-rose-400 focus-within:border-rose-500 focus-within:ring-rose-500/20'
            : 'border-slate-300 focus-within:border-teal-600 focus-within:ring-teal-600/20'
        }`}
      >
        {/* Country picker button */}
        <button
          type="button"
          onClick={() => {
            setShowSuggestions(false);
            setDropdownOpen((prev) => !prev);
          }}
          aria-label={`Select country code (current: ${selectedCountry.name} ${selectedCountry.dialCode})`}
          aria-expanded={dropdownOpen}
          className="flex shrink-0 cursor-pointer items-center gap-1.5 rounded-l-lg border-r border-slate-200 bg-slate-50 px-2.5 text-sm font-medium text-slate-800 transition hover:bg-slate-100"
        >
          <CountryFlag code={selectedCountry.code} name={selectedCountry.name} />
          <span className="tabular-nums">{selectedCountry.dialCode}</span>
          <ChevronDown className="h-3.5 w-3.5 text-slate-500" />
        </button>

        {/* National / pasted +international input */}
        <input
          id={id}
          type="tel"
          inputMode="tel"
          autoComplete="off"
          placeholder={placeholder}
          value={national}
          onFocus={() => {
            if (enableGuestAutocomplete) setShowSuggestions(true);
          }}
          onPaste={handlePaste}
          onChange={(e) => {
            applyRawInput(e.target.value);
            if (enableGuestAutocomplete) setShowSuggestions(true);
          }}
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              setDropdownOpen(false);
              setShowSuggestions(false);
            }
          }}
          className="min-w-0 flex-1 rounded-r-lg bg-transparent px-3 text-sm tabular-nums text-slate-900 placeholder:text-slate-400 focus:outline-none"
          required={required}
        />
      </div>

      {/* Country Search Dropdown */}
      {dropdownOpen && (
        <div
          role="listbox"
          aria-label="Countries"
          className="absolute left-0 z-50 mt-1 w-full min-w-[260px] max-w-sm overflow-hidden rounded-xl border border-slate-200 bg-white shadow-lg"
        >
          <div className="flex items-center gap-2 border-b border-slate-200 px-3 py-2">
            <Search className="h-4 w-4 shrink-0 text-slate-400" />
            <input
              ref={searchInputRef}
              type="text"
              value={countryQuery}
              onChange={(e) => setCountryQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Escape') setDropdownOpen(false);
              }}
              placeholder="Search country or code (+91, US...)"
              className="w-full text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none"
            />
          </div>
          <ul className="max-h-60 overflow-y-auto py-1">
            {filteredCountries.length === 0 ? (
              <li className="px-3 py-3 text-center text-xs text-slate-500">
                No matching countries found.
              </li>
            ) : (
              filteredCountries.map((c) => {
                const isSelected = c.code === country;
                return (
                  <li key={c.code}>
                    <button
                      type="button"
                      onClick={() => handleSelectCountry(c.code)}
                      className={`flex w-full cursor-pointer items-center justify-between gap-2 px-3 py-2 text-left text-sm transition ${
                        isSelected
                          ? 'bg-teal-50 font-semibold text-teal-900'
                          : 'text-slate-700 hover:bg-slate-50'
                      }`}
                    >
                      <span className="flex min-w-0 items-center gap-2.5">
                        <CountryFlag code={c.code} name={c.name} />
                        <span className="truncate">{c.name}</span>
                      </span>
                      <span className="shrink-0 text-xs font-medium tabular-nums text-slate-500">
                        {c.dialCode}
                      </span>
                    </button>
                  </li>
                );
              })
            )}
          </ul>
        </div>
      )}

      {/* Returning Guest Autocomplete Suggestions */}
      {enableGuestAutocomplete && showSuggestions && !dropdownOpen && national.replace(/\D/g, '').length >= 3 && (suggestions.length > 0 || loadingSuggestions) && (
        <div className="absolute left-0 z-40 mt-1 w-full overflow-hidden rounded-xl border border-slate-200 bg-white shadow-lg">
          {loadingSuggestions && suggestions.length === 0 ? (
            <div className="flex items-center gap-2 px-3 py-2 text-xs text-slate-500">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-teal-700" />
              Searching guests...
            </div>
          ) : (
            <ul className="max-h-48 divide-y divide-slate-100 overflow-y-auto">
              {suggestions.map((guest) => (
                <li key={guest.id}>
                  <button
                    type="button"
                    onMouseDown={(e) => {
                      e.preventDefault();
                      handlePickSuggestion(guest);
                    }}
                    className="flex w-full cursor-pointer items-center justify-between gap-2 px-3 py-2 text-left text-xs transition hover:bg-teal-50"
                  >
                    <span className="flex min-w-0 items-center gap-2">
                      <UserRoundCheck className="h-3.5 w-3.5 shrink-0 text-teal-700" />
                      <span className="truncate font-semibold text-slate-900">{guest.name}</span>
                    </span>
                    <span className="shrink-0 tabular-nums text-slate-500">{guest.phone}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {error && <p className="text-xs font-medium text-rose-600">{error}</p>}
    </div>
  );
}
