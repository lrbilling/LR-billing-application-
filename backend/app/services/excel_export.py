from datetime import date
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from app.schemas import ReportResultOut


def _fmt_ddmmyyyy(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def _dec_val(val: Decimal) -> Decimal:
    return val


def generate_report_xlsx(report: ReportResultOut) -> bytes:
    """Generates an in-memory .xlsx workbook containing Bills and Summary sheets."""
    wb = Workbook()

    ws = wb.active
    ws.title = "Bills"

    headers = [
        "Bill No.",
        "Invoice Date",
        "Booking Date",
        "Booking Code",
        "Booking Website",
        "Guest",
        "Mobile",
        "Persons",
        "Room",
        "Room Type",
        "Check-in Date",
        "Check-in Time",
        "Check-out Date",
        "Check-out Time",
        "Days",
        "Rate / Day (INR)",
        "Room Subtotal (INR)",
        "Extra Charges (INR)",
        "Discount (INR)",
        "Taxable Amount (INR)",
        "GST %",
        "Included GST Amount (INR)",
        "CGST (INR)",
        "SGST (INR)",
        "Total Amount (INR)",
        "Received (INR)",
        "Balance (INR)",
        "Status",
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="F5EFDD", end_color="F5EFDD", fill_type="solid")
    header_font = Font(bold=True, color="23262B")
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    money_cols = {16, 17, 18, 19, 20, 22, 23, 24, 25, 26, 27}

    for bill in report.bills:
        source_display = (
            f"Other: {bill.booked_through_other}"
            if bill.booked_through == "Other" and bill.booked_through_other
            else bill.booked_through
        )
        ws.append(
            [
                bill.invoice_number,
                _fmt_ddmmyyyy(bill.invoice_date),
                _fmt_ddmmyyyy(bill.booking_date),
                bill.booking_code,
                source_display,
                bill.guest_name,
                bill.guest_phone,
                bill.num_persons,
                bill.room_number,
                bill.room_type,
                _fmt_ddmmyyyy(bill.check_in_date),
                bill.check_in_time,
                _fmt_ddmmyyyy(bill.check_out_date),
                bill.check_out_time,
                bill.nights,
                _dec_val(bill.room_price_per_night),
                _dec_val(bill.room_subtotal),
                _dec_val(bill.extra_charges_total),
                _dec_val(bill.discount),
                _dec_val(bill.taxable_amount),
                _dec_val(bill.tax_rate),
                _dec_val(bill.tax_amount),
                _dec_val(bill.cgst_amount),
                _dec_val(bill.sgst_amount),
                _dec_val(bill.total_amount),
                _dec_val(bill.amount_received),
                _dec_val(bill.balance),
                "Paid" if bill.payment_status == "paid" else "Unpaid",
            ]
        )

    total_taxable = sum((b.taxable_amount for b in report.bills), Decimal("0.00"))
    total_cgst = sum((b.cgst_amount for b in report.bills), Decimal("0.00"))
    total_sgst = sum((b.sgst_amount for b in report.bills), Decimal("0.00"))
    total_days = sum(b.nights for b in report.bills)
    total_persons = sum(b.num_persons for b in report.bills)

    ws.append(
        [
            "TOTAL",
            "",
            "",
            f"{report.total_bills} bills",
            "",
            "",
            "",
            total_persons,
            "",
            "",
            "",
            "",
            "",
            "",
            total_days,
            "",
            _dec_val(report.total_room_revenue),
            _dec_val(report.total_extra_charges),
            _dec_val(report.total_discounts),
            total_taxable,
            "",
            _dec_val(report.total_tax),
            total_cgst,
            total_sgst,
            _dec_val(report.grand_total),
            _dec_val(report.paid_total),
            _dec_val(report.unpaid_total),
            "",
        ]
    )

    totals_row_idx = ws.max_row
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=totals_row_idx, column=col_idx)
        cell.font = Font(bold=True)
        cell.fill = header_fill

    for row_idx in range(2, totals_row_idx + 1):
        for col_idx in money_cols:
            cell = ws.cell(row=row_idx, column=col_idx)
            if isinstance(cell.value, Decimal):
                cell.number_format = "#,##0.00"

    widths = [
        16, 13, 13, 12, 18, 22, 15, 9, 9, 11,
        13, 12, 13, 12, 8, 16, 17, 17, 14, 17,
        12, 13, 13, 14, 17, 15, 14, 10,
    ]
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = width

    summary_ws = wb.create_sheet(title="Summary")
    summary_ws.append(["Metric", "Value"])
    for cell in summary_ws[1]:
        cell.font = header_font
        cell.fill = header_fill

    summary_rows = [
        ("Report Start Date", _fmt_ddmmyyyy(report.start_date)),
        ("Report End Date", _fmt_ddmmyyyy(report.end_date)),
        ("Total Bills", report.total_bills),
        ("Total Persons", total_persons),
        ("Total Days", total_days),
        ("Room Revenue (INR)", report.total_room_revenue),
        ("Extra Charges (INR)", report.total_extra_charges),
        ("Discounts (INR)", report.total_discounts),
        ("Total GST Included (INR)", report.total_tax),
        ("Grand Total (INR)", report.grand_total),
        ("Collected / Paid (INR)", report.paid_total),
        ("Pending / Unpaid (INR)", report.unpaid_total),
    ]
    for label, value in summary_rows:
        summary_ws.append([label, value])
        val_cell = summary_ws.cell(row=summary_ws.max_row, column=2)
        if isinstance(value, Decimal):
            val_cell.number_format = "#,##0.00"

    summary_ws.column_dimensions["A"].width = 28
    summary_ws.column_dimensions["B"].width = 20

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
