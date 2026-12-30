/**
 * Environment-driven configuration.
 * No server addresses or local file paths are hardcoded in source code.
 */
export const env = {
  // Default to the real FastAPI backend unless explicitly set to 'true' (prevents accidental mock mode in prod).
  useMockApi: import.meta.env.VITE_USE_MOCK_API === 'true',
  apiBaseUrl: (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, ''),
  defaultTaxRate: (() => {
    const raw = import.meta.env.VITE_DEFAULT_TAX_RATE;
    if (raw === undefined || raw === '') return 5;
    const parsed = Number(raw);
    return Number.isFinite(parsed) && parsed >= 0 && parsed <= 100 ? parsed : 5;
  })(),
};
