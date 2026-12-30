import type { ExtraCharge } from '../types';
import { roundMoney } from './currency';

export const DEFAULT_SERVICE_NAME = 'HOSPITALITY SERVICES';
export const DEFAULT_SAC_CODE = '996311';

/**
 * Computes GST-inclusive bill amounts using the hotel's billing formula:
 * - Total = price * nights + extra charges - discount
 * - CGST = SGST = round(Total * rate / (100 + rate) / 2, 2)
 * - Taxable Amount = Total - CGST - SGST
 *
 * Test check: 1 night at 2200, rate 5%:
 * - Total = 2200
 * - CGST = round(2200 * 5 / 105 / 2, 2) = 52.38
 * - SGST = 52.38
 * - Taxable Amount = 2200 - 52.38 - 52.38 = 2095.24
 */
export function computeBillAmounts(params: {
  nights: number;
  roomPricePerNight: number;
  extraCharges: ExtraCharge[];
  discount: number;
  taxRate: number;
}) {
  const safeNights = Math.max(1, params.nights);
  const roomSubtotal = roundMoney(safeNights * params.roomPricePerNight);
  const extraChargesTotal = roundMoney(
    params.extraCharges.reduce(
      (sum, item) => sum + (Number.isFinite(item.amount) ? item.amount : 0),
      0,
    ),
  );
  const gross = roundMoney(roomSubtotal + extraChargesTotal);
  const clampedDiscount = roundMoney(Math.max(0, Math.min(params.discount || 0, gross)));
  const totalAmount = roundMoney(gross - clampedDiscount);

  const safeTaxRate = Math.max(
    0,
    Math.min(100, Number.isFinite(params.taxRate) ? params.taxRate : 0),
  );

  const halfTax =
    safeTaxRate > 0 ? roundMoney((totalAmount * safeTaxRate) / (100 + safeTaxRate) / 2) : 0;
  const cgstAmount = halfTax;
  const sgstAmount = halfTax;
  const taxAmount = roundMoney(cgstAmount + sgstAmount);
  const taxableAmount = roundMoney(totalAmount - cgstAmount - sgstAmount);

  return {
    nights: safeNights,
    roomSubtotal,
    extraChargesTotal,
    discount: clampedDiscount,
    taxableAmount,
    taxRate: safeTaxRate,
    cgstAmount,
    sgstAmount,
    taxAmount,
    totalAmount,
  };
}

/** Extracts pre-tax rate and tax from a GST-inclusive line amount. */
export function extractInclusiveTax(lineTotal: number, qty: number, taxRate: number) {
  const safeQty = Math.max(1, qty);
  const safeTotal = roundMoney(lineTotal);
  const safeRate = Math.max(0, Math.min(100, Number.isFinite(taxRate) ? taxRate : 0));
  const cgst = safeRate > 0 ? roundMoney((safeTotal * safeRate) / (100 + safeRate) / 2) : 0;
  const sgst = cgst;
  const tax = roundMoney(cgst + sgst);
  const taxable = roundMoney(safeTotal - tax);
  const rateBeforeTax = roundMoney(taxable / safeQty);
  return {
    rateBeforeTax,
    cgst,
    sgst,
    tax,
    taxable,
    total: safeTotal,
  };
}

/**
 * Returns the April–March Indian financial year label for an ISO date (YYYY-MM-DD).
 * Example: 2026-12-26 -> "2026-2027"
 * Example: 2027-02-15 -> "2026-2027"
 * Example: 2027-04-01 -> "2027-2028"
 */
export function getFinancialYear(isoDate: string): string {
  const year = Number(isoDate.slice(0, 4));
  const month = Number(isoDate.slice(5, 7));
  if (!Number.isFinite(year) || !Number.isFinite(month)) {
    const now = new Date();
    const y = now.getFullYear();
    const m = now.getMonth() + 1;
    return m >= 4 ? `${y}-${y + 1}` : `${y - 1}-${y}`;
  }
  return month >= 4 ? `${year}-${year + 1}` : `${year - 1}-${year}`;
}

export function formatInvoiceNumber(financialYear: string, sequence: number): string {
  return `${financialYear}/${sequence}`;
}
