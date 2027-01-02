from datetime import date
from decimal import Decimal
from io import BytesIO
from typing import Any, Optional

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
        "Extra Charges (INR)",
        "Discount (INR)",
        "Taxable Amount (INR)",
        "GST %",
        "Included GST Amount (INR)",
        "CGST (INR)",
        "SGST (INR)",
        "Total Amount (INR)",
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="F5EFDD", end_color="F5EFDD", fill_type="solid")
    header_font = Font(bold=True, color="23262B")
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    money_cols = {16, 17, 18, 19, 21, 22, 23, 24}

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
                _dec_val(bill.extra_charges_total),
                _dec_val(bill.discount),
                _dec_val(bill.taxable_amount),
                _dec_val(bill.tax_rate),
                _dec_val(bill.tax_amount),
                _dec_val(bill.cgst_amount),
                _dec_val(bill.sgst_amount),
                _dec_val(bill.total_amount),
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
            _dec_val(report.total_extra_charges),
            _dec_val(report.total_discounts),
            total_taxable,
            "",
            _dec_val(report.total_tax),
            total_cgst,
            total_sgst,
            _dec_val(report.grand_total),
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
        13, 12, 13, 12, 8, 16, 17, 14, 17,
        12, 16, 13, 13, 17,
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


def generate_bookings_xlsx(
    rows: list[dict[str, Any]],
    *,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
    status_filter: Optional[str] = None,
    search_query: Optional[str] = None,
) -> bytes:
    """Generates an in-memory .xlsx workbook containing Bookings and Summary sheets."""
    wb = Workbook()

    ws = wb.active
    ws.title = "Bookings"

    headers = [
        "Booking Code",
        "Invoice No.",
        "Booking Date",
        "Mode",
        "Type",
        "Guest Name",
        "Phone",
        "Gender",
        "Address",
        "GSTIN",
        "Persons",
        "Booking Source",
        "Rooms",
        "Room Type",
        "No. of Rooms",
        "Check-in Date",
        "Check-in Time",
        "Check-out Date",
        "Check-out Time",
        "Nights",
        "Status",
        "Total Amount (INR)",
        "Advance Paid (INR)",
        "Refund (INR)",
        "Net Advance (INR)",
        "Balance (INR)",
        "Payment Status",
        "Cancellation Reason",
        "Notes",
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="F5EFDD", end_color="F5EFDD", fill_type="solid")
    header_font = Font(bold=True, color="23262B")
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    money_cols = {22, 23, 24, 25, 26}
    total_persons = 0
    total_rooms = 0
    total_nights = 0
    total_amount = Decimal("0.00")
    total_advance = Decimal("0.00")
    total_refund = Decimal("0.00")
    total_net_advance = Decimal("0.00")
    total_balance = Decimal("0.00")
    status_counts: dict[str, int] = {}

    for r in rows:
        amt = r["total_amount"]
        adv = r["advance_total"]
        ref = r["refund_total"]
        net_adv = r["net_advance"]
        bal = r["balance"]
        total_persons += int(r["num_persons"])
        total_rooms += int(r["num_rooms"])
        total_nights += int(r["nights"])
        if isinstance(amt, Decimal):
            total_amount += amt
        total_advance += adv
        total_refund += ref
        total_net_advance += net_adv
        if isinstance(bal, Decimal):
            total_balance += bal
        st = str(r["status_key"])
        status_counts[st] = status_counts.get(st, 0) + 1

        ws.append(
            [
                r["booking_code"],
                r["invoice_number"],
                _fmt_ddmmyyyy(r["booking_date"]),
                r["mode_label"],
                r["type_label"],
                r["guest_name"],
                r["guest_phone"],
                r["gender_label"],
                r["guest_address"],
                r["guest_gstin"],
                r["num_persons"],
                r["source_label"],
                r["rooms_label"],
                r["room_type"],
                r["num_rooms"],
                _fmt_ddmmyyyy(r["check_in_date"]),
                r["check_in_time"],
                _fmt_ddmmyyyy(r["check_out_date"]),
                r["check_out_time"],
                r["nights"],
                r["status_label"],
                amt,
                adv,
                ref,
                net_adv,
                bal,
                r["payment_status"],
                r["cancellation_reason"],
                r["notes"],
            ]
        )

    ws.append(
        [
            "TOTAL",
            f"{len(rows)} bookings",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            total_persons,
            "",
            "",
            "",
            total_rooms,
            "",
            "",
            "",
            "",
            total_nights,
            "",
            total_amount,
            total_advance,
            total_refund,
            total_net_advance,
            total_balance,
            "",
            "",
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
        14, 16, 13, 13, 12, 22, 16, 13, 28, 18,
        9, 18, 28, 14, 11, 13, 12, 13, 12, 8,
        13, 17, 16, 14, 16, 15, 14, 24, 26,
    ]
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = width

    ws.freeze_panes = "A2"

    summary_ws = wb.create_sheet(title="Summary")
    summary_ws.append(["Metric", "Value"])
    for cell in summary_ws[1]:
        cell.font = header_font
        cell.fill = header_fill

    summary_rows: list[tuple[str, Any]] = [
        ("From Date", _fmt_ddmmyyyy(from_date) if from_date else "All"),
        ("To Date", _fmt_ddmmyyyy(to_date) if to_date else "All"),
        ("Status Filter", status_filter or "All"),
        ("Search Query", search_query or "—"),
        ("Total Bookings", len(rows)),
        ("Enquiry", status_counts.get("enquiry", 0)),
        ("Reserved", status_counts.get("reserved", 0)),
        ("Checked-in", status_counts.get("checked_in", 0)),
        ("Checked-out", status_counts.get("checked_out", 0)),
        ("No-show", status_counts.get("no_show", 0)),
        ("Cancelled", status_counts.get("cancelled", 0)),
        ("Total Persons", total_persons),
        ("Total Nights", total_nights),
        ("Total Amount (INR)", total_amount),
        ("Total Advance Paid (INR)", total_advance),
        ("Total Refund (INR)", total_refund),
        ("Total Net Advance (INR)", total_net_advance),
        ("Total Balance (INR)", total_balance),
    ]
    for label, value in summary_rows:
        summary_ws.append([label, value])
        val_cell = summary_ws.cell(row=summary_ws.max_row, column=2)
        if isinstance(value, Decimal):
            val_cell.number_format = "#,##0.00"

    summary_ws.column_dimensions["A"].width = 28
    summary_ws.column_dimensions["B"].width = 22

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
