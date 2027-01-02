import { Mail, MapPin, Phone } from 'lucide-react';
import type { AppSettings, Bill } from '../../types';
import { DEFAULT_SAC_CODE, DEFAULT_SERVICE_NAME, extractInclusiveTax } from '../../utils/billing';
import { formatDateDDMMYYYY } from '../../utils/dates';
import { amountToIndianWords } from '../../utils/numberToWords';
import { roundMoney } from '../../utils/currency';

interface TaxInvoiceProps {
  bill: Bill;
  settings: AppSettings;
}

function formatDateDots(isoDate: string | undefined | null): string {
  if (!isoDate) return '—';
  return formatDateDDMMYYYY(isoDate).replace(/\//g, '.');
}

function formatNum(value: number, forceTwoDecimals = true): string {
  const safe = Number.isFinite(value) ? value : 0;
  return new Intl.NumberFormat('en-IN', {
    minimumFractionDigits: forceTwoDecimals ? 2 : 0,
    maximumFractionDigits: 2,
  }).format(safe);
}

/** Exact format matching the reference bill: whole amounts like "₹ 2,200" & "₹ 0", decimals preserved when non-zero. */
function formatCleanINR(value: number): string {
  const safe = roundMoney(Number.isFinite(value) ? value : 0);
  const hasPaise = Math.abs(safe - Math.trunc(safe)) > 0.001;
  return `₹ ${formatNum(safe, hasPaise)}`;
}

function formatCleanNum(value: number): string {
  const safe = roundMoney(Number.isFinite(value) ? value : 0);
  const hasPaise = Math.abs(safe - Math.trunc(safe)) > 0.001;
  return formatNum(safe, hasPaise);
}

/** Delicate antique gold corner ornament matching the uploaded L. R RESIDENCY invoice. */
function GoldCorner({ className = '' }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 72 72"
      className={`pointer-events-none absolute h-[58px] w-[58px] text-[#c4a657] ${className}`}
      fill="none"
      aria-hidden="true"
    >
      {/* Straight outer frame lines ending in subtle dots */}
      <path d="M4 68 L4 18 Q4 4 18 4 L68 4" stroke="currentColor" strokeWidth="1.2" />
      <path d="M9 56 L9 20 Q9 9 20 9 L56 9" stroke="currentColor" strokeWidth="0.65" opacity="0.6" />
      {/* Corner floral medallion */}
      <path
        d="M15 15 C 12 6, 22 6, 20 15 C 29 12, 29 22, 20 20 C 22 29, 12 29, 15 20 C 6 22, 6 12, 15 15 Z"
        stroke="currentColor"
        strokeWidth="0.85"
        fill="#f5efdd"
      />
      <circle cx="17.5" cy="17.5" r="2.1" fill="currentColor" />
      {/* Side leaf curls */}
      <path d="M27 7 C 33 11, 39 8, 45 4" stroke="currentColor" strokeWidth="0.85" />
      <path d="M7 27 C 11 33, 8 39, 4 45" stroke="currentColor" strokeWidth="0.85" />
      {/* Terminal accent beads */}
      <circle cx="56" cy="4" r="1.7" fill="currentColor" />
      <circle cx="62" cy="4" r="1.1" fill="currentColor" opacity="0.7" />
      <circle cx="4" cy="56" r="1.7" fill="currentColor" />
      <circle cx="4" cy="62" r="1.1" fill="currentColor" opacity="0.7" />
    </svg>
  );
}

export function TaxInvoice({ bill, settings }: TaxInvoiceProps) {
  const halfRate = roundMoney(bill.taxRate / 2);

  // Build service line items (room + extra charges + discount adjustment)
  const roomLine = extractInclusiveTax(bill.roomSubtotal, bill.nights, bill.taxRate);
  const serviceRows: Array<{
    no: number;
    description: string;
    sac: string;
    qtyLabel: string;
    qtyCount: number;
    rate: number;
    tax: number;
    total: number;
  }> = [
    {
      no: 1,
      description: DEFAULT_SERVICE_NAME,
      sac: DEFAULT_SAC_CODE,
      qtyLabel: `${bill.nights} UNT`,
      qtyCount: bill.nights,
      rate: roomLine.rateBeforeTax,
      tax: roomLine.tax,
      total: roomLine.total,
    },
  ];

  bill.extraCharges.forEach((charge, idx) => {
    const line = extractInclusiveTax(charge.amount, 1, bill.taxRate);
    serviceRows.push({
      no: idx + 2,
      description: charge.description.toUpperCase(),
      sac: charge.sac || DEFAULT_SAC_CODE,
      qtyLabel: '1 UNT',
      qtyCount: 1,
      rate: line.rateBeforeTax,
      tax: line.tax,
      total: line.total,
    });
  });

  if (bill.discount > 0) {
    const discLine = extractInclusiveTax(bill.discount, 1, bill.taxRate);
    serviceRows.push({
      no: serviceRows.length + 1,
      description: 'DISCOUNT',
      sac: DEFAULT_SAC_CODE,
      qtyLabel: '1',
      qtyCount: 0,
      rate: -discLine.rateBeforeTax,
      tax: -discLine.tax,
      total: -discLine.total,
    });
  }

  const totalQtyCount = serviceRows.reduce((sum, row) => sum + row.qtyCount, 0);
  const totalWords = amountToIndianWords(bill.totalAmount);
  const roomStayHistory = bill.roomStayHistory ?? [];
  const hasRoomStayHistory = roomStayHistory.length > 0;
  const headerRoomNumbers = hasRoomStayHistory
    ? Array.from(new Set(roomStayHistory.map((seg) => seg.roomNumber))).join(', ')
    : bill.roomNumber;

  return (
    <article
      aria-label={`Tax Invoice ${bill.invoiceNumber}`}
      className="invoice-sheet mx-auto flex flex-col bg-white p-[7mm] text-[#23262b] shadow-lg ring-1 ring-slate-200 print:p-0 print:shadow-none print:ring-0"
    >
      {/* Outer decorative gold border matching uploaded bill */}
      <div className="relative flex flex-1 flex-col border-[1.5px] border-[#c4a657] px-6 py-5">
        <GoldCorner className="-top-[1px] -left-[1px]" />
        <GoldCorner className="-top-[1px] -right-[1px] rotate-90" />
        <GoldCorner className="-right-[1px] -bottom-[1px] rotate-180" />
        <GoldCorner className="-bottom-[1px] -left-[1px] -rotate-90" />

        {/* 1. HEADER: Logo + Hotel info + TAX INVOICE badge */}
        <header className="flex items-start justify-between gap-4 border-b-[1.5px] border-[#c4a657] pb-4 pt-1">
          <div className="flex items-start gap-4">
            <img
              src={settings.logoUrl || './assets/logo-placeholder.svg'}
              alt={`${settings.hotelName} logo`}
              className="h-[96px] w-[96px] shrink-0 rounded-[10px] object-contain"
            />
            <div className="space-y-1 pt-0.5 text-[#23262b]">
              <h1
                className="text-[23px] font-bold leading-tight tracking-[0.02em] text-[#23262b]"
                style={{ fontFamily: 'var(--font-serif-invoice)' }}
              >
                {settings.hotelName}
              </h1>
              <p className="text-[10.5px] font-medium tracking-[0.07em] text-[#525760] uppercase">
                {settings.tagline}
              </p>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 pt-0.5 text-[11px] text-[#3a3f47]">
                <span>
                  Pan No <strong className="font-semibold text-[#23262b]">{settings.hotelPan}</strong>
                </span>
                <span>
                  GSTIN <strong className="font-semibold text-[#23262b]">{settings.hotelGstin}</strong>
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-0.5 pt-0.5 text-[11px] text-[#3a3f47]">
                <span className="inline-flex items-center gap-1.5 tabular-nums">
                  <Phone className="h-3.5 w-3.5 text-[#c4a657]" strokeWidth={1.9} />
                  {settings.hotelPhone}
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <Mail className="h-3.5 w-3.5 text-[#c4a657]" strokeWidth={1.9} />
                  {settings.hotelEmail}
                </span>
              </div>
              <p className="inline-flex items-start gap-1.5 pt-0.5 text-[11px] leading-snug text-[#3a3f47]">
                <MapPin className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#c4a657]" strokeWidth={1.9} />
                <span>{settings.hotelAddress}</span>
              </p>
            </div>
          </div>

          <div className="shrink-0 pt-1 text-right">
            <p className="text-[15px] font-bold tracking-[0.03em] text-[#23262b]">TAX INVOICE</p>
            <div className="mt-1.5 inline-block border border-[#525760] px-2.5 py-1 text-[8.5px] font-semibold tracking-[0.06em] text-[#3a3f47] uppercase">
              ORIGINAL FOR RECIPIENT
            </div>
          </div>
        </header>

        {/* 2. INVOICE META ROW (exact labels & date separators + times, kept compact for 1 A4 page) */}
        <section className="border-b-[1.5px] border-[#c4a657] py-2.5 text-[10.5px]">
          <div className="grid grid-cols-5 gap-3">
            <div>
              <p className="font-semibold text-[#23262b]">Invoice No.</p>
              <p className="mt-0.5 tabular-nums text-[#3a3f47]">{bill.invoiceNumber}</p>
            </div>
            <div>
              <p className="font-semibold text-[#23262b]">Invoice Date</p>
              <p className="mt-0.5 tabular-nums text-[#3a3f47]">
                {formatDateDDMMYYYY(bill.invoiceDate)}
              </p>
            </div>
            <div>
              <p className="font-semibold text-[#23262b]">Check - in</p>
              <p className="mt-0.5 tabular-nums text-[#3a3f47]">
                {formatDateDots(bill.checkInDate)}
                {bill.checkInTime ? ` ${bill.checkInTime}` : ''}
              </p>
            </div>
            <div>
              <p className="font-semibold text-[#23262b]">check - out</p>
              <p className="mt-0.5 tabular-nums text-[#3a3f47]">
                {formatDateDots(bill.checkOutDate)}
                {bill.checkOutTime ? ` ${bill.checkOutTime}` : ''}
              </p>
            </div>
            <div>
              <p className="font-semibold uppercase text-[#23262b]">ROOM NUMBER</p>
              <p className="mt-0.5 tabular-nums text-[#3a3f47]">{headerRoomNumbers}</p>
            </div>
          </div>
          {hasRoomStayHistory && (
            <div className="mt-2 flex flex-wrap items-baseline gap-x-2 gap-y-0.5 border-t border-[#efe4c3] pt-1.5 text-[10px] text-[#3a3f47]">
              <span className="font-semibold text-[#23262b]">Room Stay Details:</span>
              <span className="tabular-nums">
                {roomStayHistory
                  .map(
                    (seg) =>
                      `${seg.roomNumber} (${formatDateDots(seg.checkInDate)} - ${formatDateDots(seg.checkOutDate)})`,
                  )
                  .join(', ')}
              </span>
            </div>
          )}
        </section>

        {/* 3. BILL TO, PLACE OF SUPPLY & BOOKING DETAILS */}
        <section className="grid grid-cols-12 gap-4 py-3 text-[11px]">
          <div className="col-span-7">
            <p className="font-semibold text-[#23262b]">Bill To</p>
            <p className="mt-0.5 text-[12.5px] font-bold uppercase tracking-wide text-[#23262b]">
              {bill.guestName}
            </p>
            {bill.guestGstin && (
              <p className="mt-0.5 text-[10.5px] font-semibold uppercase tabular-nums text-[#23262b]">
                GSTIN: {bill.guestGstin}
              </p>
            )}
            {bill.guestAddress && (
              <p className="mt-0.5 text-[10.5px] leading-snug text-[#525760]">{bill.guestAddress}</p>
            )}
            <p className="mt-0.5 text-[10.5px] tabular-nums text-[#3a3f47]">
              <span className="font-medium text-[#23262b]">Mobile:</span> {bill.guestPhone}
              {' · '}
              <span className="font-medium text-[#23262b]">Place of Supply</span>{' '}
              {bill.placeOfSupply || settings.placeOfSupply}
            </p>
          </div>
          <div className="col-span-5 text-right text-[10.5px] leading-relaxed text-[#3a3f47]">
            <p>
              <span className="font-medium text-[#23262b]">Booking Date:</span>{' '}
              <span className="tabular-nums">{formatDateDDMMYYYY(bill.bookingDate || bill.invoiceDate)}</span>
            </p>
            <p>
              <span className="font-medium text-[#23262b]">Persons:</span>{' '}
              <span className="tabular-nums">{bill.numPersons || 1}</span>
              {' · '}
              <span className="font-medium text-[#23262b]">Days:</span>{' '}
              <span className="tabular-nums">{bill.nights}</span>
            </p>
            <p>
              <span className="font-medium text-[#23262b]">Booking Website:</span>{' '}
              {bill.bookedThrough === 'Other' && bill.bookedThroughOther
                ? bill.bookedThroughOther
                : bill.bookedThrough || 'Walk-in'}
            </p>
          </div>
        </section>

        {/* 4. SERVICES TABLE (exact cream tint #f5efdd) */}
        <section className="flex flex-1 flex-col">
          <table className="w-full border-collapse text-[11.5px]">
            <thead>
              <tr className="bg-[#f5efdd] text-[#23262b]">
                <th className="w-10 py-2.5 pr-2 pl-3 text-center font-semibold">No</th>
                <th className="px-2 py-2.5 text-left font-semibold uppercase">SERVICES</th>
                <th className="w-20 px-2 py-2.5 text-center font-semibold uppercase">SAC</th>
                <th className="w-20 px-2 py-2.5 text-center font-semibold">Qty.</th>
                <th className="w-24 px-2 py-2.5 text-right font-semibold">Rate</th>
                <th className="w-24 px-2 py-2.5 text-right font-semibold">Tax</th>
                <th className="w-24 py-2.5 pr-3 pl-2 text-right font-semibold">Total</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#f0ebd8]">
              {serviceRows.map((row) => (
                <tr key={`${row.no}-${row.description}`} className="align-top text-[#23262b]">
                  <td className="py-3 pr-2 pl-3 text-center tabular-nums">{row.no}</td>
                  <td className="px-2 py-3 font-medium">{row.description}</td>
                  <td className="px-2 py-3 text-center tabular-nums">{row.sac}</td>
                  <td className="px-2 py-3 text-center tabular-nums">{row.qtyLabel}</td>
                  <td className="px-2 py-3 text-right tabular-nums">
                    {formatNum(row.rate, true)}
                  </td>
                  <td className="px-2 py-3 text-right tabular-nums">
                    <div>{formatNum(row.tax, true)}</div>
                    <div className="text-[9.5px] text-[#525760]">({formatCleanNum(bill.taxRate)}%)</div>
                  </td>
                  <td className="py-3 pr-3 pl-2 text-right tabular-nums font-medium">
                    {formatCleanNum(row.total)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          {/* Spacious open white body tuned so invoice always fits on 1 A4 page */}
          <div className="min-h-[110px] flex-1" />

          {/* SUBTOTAL BAR */}
          <div className="grid grid-cols-[40px_1fr_80px_80px_96px_96px_96px] items-center bg-[#f5efdd] py-2.5 text-[11.5px] font-semibold text-[#23262b]">
            <span />
            <span className="px-2 uppercase">SUBTOTAL</span>
            <span />
            <span className="px-2 text-center tabular-nums">{totalQtyCount}</span>
            <span />
            <span className="px-2 text-right tabular-nums">
              ₹ {formatNum(bill.taxAmount, true)}
            </span>
            <span className="pr-3 pl-2 text-right tabular-nums">
              {formatCleanINR(bill.totalAmount)}
            </span>
          </div>
        </section>

        {/* 5. TERMS (LEFT) & TOTALS (RIGHT) */}
        <section className="mt-5 grid grid-cols-12 gap-6 text-[11px]">
          <div className="col-span-6 pr-2">
            <h2 className="font-semibold text-[#23262b]">Terms &amp; Conditions</h2>
            <ol className="mt-1.5 space-y-1 text-[10.5px] leading-relaxed text-[#525760]">
              {settings.invoiceTerms.map((term, index) => (
                <li key={term}>
                  {index + 1}. {term}
                </li>
              ))}
            </ol>
          </div>

          <div className="col-span-6">
            <dl className="space-y-1.5 tabular-nums text-[11.5px]">
              <div className="flex items-center justify-between text-[#525760]">
                <dt>Taxable Amount</dt>
                <dd>₹ {formatNum(bill.taxableAmount, true)}</dd>
              </div>
              <div className="flex items-center justify-between text-[#525760]">
                <dt>CGST @{formatCleanNum(halfRate)}%</dt>
                <dd>₹ {formatNum(bill.cgstAmount, true)}</dd>
              </div>
              <div className="flex items-center justify-between text-[#525760]">
                <dt>SGST @{formatCleanNum(halfRate)}%</dt>
                <dd>₹ {formatNum(bill.sgstAmount, true)}</dd>
              </div>

              <div className="mt-1.5 flex items-center justify-between border-t border-[#c4a657] pt-2 text-[12.5px] font-bold text-[#23262b]">
                <dt>Total Amount</dt>
                <dd>{formatCleanINR(bill.totalAmount)}</dd>
              </div>

              <div className="flex items-center justify-between border-t border-[#dfd7bf] pt-2 font-semibold text-[#23262b]">
                <dt>Received Amount</dt>
                <dd>{formatCleanINR(bill.totalAmount)}</dd>
              </div>
            </dl>
          </div>
        </section>

        {/* 6. TOTAL IN WORDS & SIGNATURE BOX */}
        <footer className="mt-6 grid grid-cols-12 pb-3">
          <div className="col-span-6" />
          <div className="col-span-6 space-y-4">
            <div>
              <p className="text-[11px] font-bold text-[#23262b]">Total Amount (in words)</p>
              <p className="mt-0.5 text-[11px] leading-snug text-[#525760]">{totalWords}</p>
            </div>

            <div className="rounded-lg border border-[#d5be7b] px-4 py-3 text-center">
              <div className="flex h-16 items-center justify-center">
                <img
                  src={settings.signatureUrl || './assets/signature-placeholder.svg'}
                  alt="Authorized signature"
                  className="max-h-14 w-auto object-contain"
                />
              </div>
              <p className="mt-1 text-[10.5px] font-semibold text-[#23262b]">Signature</p>
              <p className="text-[10.5px] tracking-wide text-[#525760] uppercase">
                {settings.hotelName}
              </p>
            </div>
          </div>
        </footer>
      </div>
    </article>
  );
}
