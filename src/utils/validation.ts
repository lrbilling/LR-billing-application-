import {
  getCountries,
  getCountryCallingCode,
  isValidPhoneNumber,
  parsePhoneNumberFromString,
  type CountryCode,
} from 'libphonenumber-js';

export type { CountryCode };

export function normalizePhone(phone: string): string {
  const trimmed = phone.trim().replace(/[\s\-()]/g, '');
  if (!trimmed) return '';
  if (trimmed.startsWith('+')) {
    const parsed = parsePhoneNumberFromString(trimmed);
    if (parsed && parsed.isValid()) return parsed.number;
    return `+${trimmed.slice(1).replace(/\D/g, '')}`;
  }
  const digits = trimmed.replace(/\D/g, '');
  if (!digits) return '';
  const parsed = parsePhoneNumberFromString(digits, 'IN');
  if (parsed && parsed.isValid()) return parsed.number;
  return digits;
}

/** Returns matching digit candidates so old 10-digit Indian numbers match +91 E.164 numbers. */
export function getPhoneLookupCandidates(raw: string): string[] {
  const trimmed = raw.trim().replace(/[\s\-()]/g, '');
  const digits = trimmed.replace(/\D/g, '');
  if (!digits) return [];
  const out = new Set<string>([digits]);
  if (trimmed.startsWith('+91') && digits.length === 12) {
    out.add(digits.slice(2));
  } else if (digits.startsWith('91') && digits.length === 12) {
    out.add(digits.slice(2));
  } else if (!trimmed.startsWith('+') && digits.length === 10) {
    out.add(`91${digits}`);
  }
  return Array.from(out);
}

/** Validates phone number strictly using libphonenumber-js for the selected (or detected) country. */
export function isValidPhone(phone: string, defaultCountry: CountryCode = 'IN'): boolean {
  const cleaned = phone.trim().replace(/[\s\-()]/g, '');
  if (!cleaned) return false;
  if (cleaned.startsWith('+')) {
    return isValidPhoneNumber(cleaned);
  }
  return isValidPhoneNumber(cleaned, defaultCountry);
}

/** Returns a clear country-specific validation error message, or null when valid. */
export function getPhoneValidationError(
  phone: string,
  country: CountryCode = 'IN',
  countryLabel?: string,
): string | null {
  const cleaned = phone.trim().replace(/[\s\-()]/g, '');
  if (!cleaned) return 'Mobile number is required.';
  if (isValidPhone(cleaned, country)) return null;
  const label = countryLabel || country;
  return `Enter a valid phone number for ${label} (+${getCountryCallingCode(country)}).`;
}

export function getAllCountryOptions() {
  const regionNames =
    typeof Intl !== 'undefined' && typeof Intl.DisplayNames === 'function'
      ? new Intl.DisplayNames(['en'], { type: 'region' })
      : null;

  return getCountries()
    .map((code) => ({
      code,
      name: regionNames?.of(code) || code,
      dialCode: `+${getCountryCallingCode(code)}`,
    }))
    .sort((a, b) => {
      if (a.code === 'IN') return -1;
      if (b.code === 'IN') return 1;
      return a.name.localeCompare(b.name);
    });
}

export function isValidHHMM(time: string): boolean {
  return /^([01]\d|2[0-3]):[0-5]\d$/.test(time.trim());
}
