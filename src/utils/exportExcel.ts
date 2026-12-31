import * as XLSX from 'xlsx';
import type { ReportResult } from '../types';
import { formatDateDDMMYYYY } from './dates';

function safeFileDate(isoDate: string): string {
  return formatDateDDMMYYYY(isoDate).replace(/\//g, '-');
}

function formatBookedThrough(source: string, other?: string): string {
  if (source === 'Other' && other) return `Other: ${other}`;
  return source;
}

/**
 * Exports a ReportResult as a genuine .xlsx workbook using browser download.
 * Contains no hardcoded OS file paths so it works identically in web and desktop wrappers.
 */
export function exportReportToExcel(report: ReportResult): void {
  const billRows: Array<Record<string, string | number>> = report.bills.map((bill) => ({
    'Bill No.': bill.invoiceNumber,
    'Invoice Date': formatDateDDMMYYYY(bill.invoiceDate),
    'Booking Date': formatDateDDMMYYYY(bill.bookingDate),
    'Booking Code': bill.bookingCode,
    'Booking Website': formatBookedThrough(bill.bookedThrough, bill.bookedThroughOther),
    Guest: bill.guestName,
    Mobile: bill.guestPhone,
    Persons: bill.numPersons,
    Room: bill.roomNumber,
    'Room Type': bill.roomType,
    'Check-in Date': formatDateDDMMYYYY(bill.checkInDate),
    'Check-in Time': bill.checkInTime,
    'Check-out Date': formatDateDDMMYYYY(bill.checkOutDate),
    'Check-out Time': bill.checkOutTime,
    Days: bill.nights,
    'Rate / Day (INR)': bill.roomPricePerNight,
    'Room Subtotal (INR)': bill.roomSubtotal,
    'Extra Charges (INR)': bill.extraChargesTotal,
    'Discount (INR)': bill.discount,
    'Taxable Amount (INR)': bill.taxableAmount,
    'GST %': bill.taxRate,
    'Included GST Amount (INR)': bill.taxAmount,
    'CGST (INR)': bill.cgstAmount,
    'SGST (INR)': bill.sgstAmount,
    'Total Amount (INR)': bill.totalAmount,
    'Received (INR)': bill.amountReceived,
    'Balance (INR)': bill.balance,
    Status: bill.paymentStatus === 'paid' ? 'Paid' : 'Unpaid',
  }));

  billRows.push({
    'Bill No.': 'TOTAL',
    'Invoice Date': '',
    'Booking Date': '',
    'Booking Code': `${report.totalBills} bills`,
    'Booking Website': '',
    Guest: '',
    Mobile: '',
    Persons: report.bills.reduce((s, b) => s + b.numPersons, 0),
    Room: '',
    'Room Type': '',
    'Check-in Date': '',
    'Check-in Time': '',
    'Check-out Date': '',
    'Check-out Time': '',
    Days: report.bills.reduce((s, b) => s + b.nights, 0),
    'Rate / Day (INR)': '',
    'Room Subtotal (INR)': report.totalRoomRevenue,
    'Extra Charges (INR)': report.totalExtraCharges,
    'Discount (INR)': report.totalDiscounts,
    'Taxable Amount (INR)': report.bills.reduce((s, b) => s + b.taxableAmount, 0),
    'GST %': '',
    'Included GST Amount (INR)': report.totalTax,
    'CGST (INR)': report.bills.reduce((s, b) => s + b.cgstAmount, 0),
    'SGST (INR)': report.bills.reduce((s, b) => s + b.sgstAmount, 0),
    'Total Amount (INR)': report.grandTotal,
    'Received (INR)': report.paidTotal,
    'Balance (INR)': report.unpaidTotal,
    Status: '',
  });

  const billsSheet = XLSX.utils.json_to_sheet(billRows);
  const summarySheet = XLSX.utils.json_to_sheet([
    { Metric: 'Report Start Date', Value: formatDateDDMMYYYY(report.startDate) },
    { Metric: 'Report End Date', Value: formatDateDDMMYYYY(report.endDate) },
    { Metric: 'Total Bills', Value: report.totalBills },
    { Metric: 'Total Persons', Value: report.bills.reduce((s, b) => s + b.numPersons, 0) },
    { Metric: 'Total Days', Value: report.bills.reduce((s, b) => s + b.nights, 0) },
    { Metric: 'Room Revenue (INR)', Value: report.totalRoomRevenue },
    { Metric: 'Extra Charges (INR)', Value: report.totalExtraCharges },
    { Metric: 'Discounts (INR)', Value: report.totalDiscounts },
    { Metric: 'GST Included (INR)', Value: report.totalTax },
    { Metric: 'Grand Total (INR)', Value: report.grandTotal },
    { Metric: 'Paid Total (INR)', Value: report.paidTotal },
    { Metric: 'Unpaid Total (INR)', Value: report.unpaidTotal },
  ]);
  summarySheet['!cols'] = [{ wch: 24 }, { wch: 20 }];

  const workbook = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(workbook, billsSheet, 'Bills');
  XLSX.utils.book_append_sheet(workbook, summarySheet, 'Summary');

  const filename = `hotel-bills-${safeFileDate(report.startDate)}_to_${safeFileDate(report.endDate)}.xlsx`;
  XLSX.writeFile(workbook, filename);
}
