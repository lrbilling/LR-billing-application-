"""
Exact 10-sheet Indian GST GSTR-1 Audit Report generator.

Sheets (matching auditor template exactly):
  1. gstr1     - Sales register + Sales Return (0) + Purchase Return (0)
  2. b2b       - Registered recipients (with GSTIN)
  3. b2cl      - Unregistered inter-state invoices > Rs. 2,50,000
  4. b2cs      - All other unregistered supplies grouped by Place of Supply + Rate
  5. cdnr      - Credit/Debit Notes Registered (0)
  6. cdnur     - Credit/Debit Notes Unregistered (0)
  7. exemp     - Nil rated, exempted & non-GST outward supplies (0)
  8. hsn(b2b)  - HSN/SAC summary for B2B (SAC 996311)
  9. hsn(b2c)  - HSN/SAC summary for B2C (SAC 996311)
 10. docs      - Summary of documents issued (Sr. No. From -> To, Total, Cancelled)

Strictly uses ONLY `billing` stays (never `non_bill` / `non_chargeable`).
All money math runs strictly in integer paise / Decimal (never float).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from io import BytesIO
from typing import Any, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models import Bill, Booking, HotelSettings
from app.services.money import paise_to_rupees

# Full Indian GST 2-digit State/UT codes
GST_STATE_CODES: dict[str, str] = {
    "01": "Jammu & Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "26": "Dadra & Nagar Haveli and Daman & Diu",
    "27": "Maharashtra",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman & Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
}

STATE_NAME_TO_CODE: dict[str, str] = {v.lower(): k for k, v in GST_STATE_CODES.items()}
DEFAULT_STATE_CODE = "33"
DEFAULT_STATE_NAME = "Tamil Nadu"
DEFAULT_SAC = "996311"
DEFAULT_UQC = "OTH-OTHERS"
B2CL_THRESHOLD_PAISE = 250000 * 100  # Rs. 2,50,000


def _resolve_state(place_of_supply: Optional[str], gstin: Optional[str] = None) -> tuple[str, str]:
    """Determines (state_code, state_name) from GSTIN prefix first, then Place of Supply string."""
    g = (gstin or "").strip().upper()
    if len(g) >= 2 and g[:2] in GST_STATE_CODES:
        code = g[:2]
        return code, GST_STATE_CODES[code]

    pos = (place_of_supply or "").strip()
    if "-" in pos:
        prefix, rest = pos.split("-", 1)
        if prefix.strip() in GST_STATE_CODES:
            c = prefix.strip()
            return c, GST_STATE_CODES[c]
        if rest.strip().lower() in STATE_NAME_TO_CODE:
            c = STATE_NAME_TO_CODE[rest.strip().lower()]
            return c, GST_STATE_CODES[c]
    if pos.lower() in STATE_NAME_TO_CODE:
        c = STATE_NAME_TO_CODE[pos.lower()]
        return c, GST_STATE_CODES[c]
    return DEFAULT_STATE_CODE, pos or DEFAULT_STATE_NAME


def _fmt_date(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def _bps_to_pct(bps: int) -> Decimal:
    return (Decimal(bps) / Decimal(100)).normalize() if bps % 100 == 0 else (Decimal(bps) / Decimal(100))


def _bps_to_num(bps: int) -> int | float:
    pct = Decimal(bps) / Decimal(100)
    return int(pct) if pct == int(pct) else float(pct)


def _invoice_sort_key(inv_no: str) -> tuple[str, int, str]:
    if "/" in inv_no:
        fy, tail = inv_no.rsplit("/", 1)
        if tail.isdigit():
            return (fy, int(tail), inv_no)
    return (inv_no, 0, inv_no)


def build_gstr1_data(db: Session, start_date: date, end_date: date) -> dict[str, Any]:
    """Collects and classifies all `billing` invoices in [start_date, end_date] for GSTR-1."""
    hs = db.get(HotelSettings, "default")
    hotel_name = hs.hotel_name if hs else "L. R RESIDENCY"
    hotel_phone = hs.hotel_phone if hs else ""
    hotel_state_code, hotel_state_name = _resolve_state(
        hs.place_of_supply if hs else DEFAULT_STATE_NAME,
        hs.hotel_gstin if hs else None,
    )

    # All billing bills with invoice_date in [start_date, end_date]
    bills = list(
        db.execute(
            select(Bill)
            .join(Booking, Bill.booking_id == Booking.id)
            .options(
                joinedload(Bill.booking).joinedload(Booking.guest),
                joinedload(Bill.booking).joinedload(Booking.assigned_rooms),
            )
            .where(
                Booking.booking_type == "billing",
                Bill.invoice_date >= start_date,
                Bill.invoice_date <= end_date,
            )
            .order_by(Bill.invoice_date, Bill.invoice_number)
        )
        .unique()
        .scalars()
        .all()
    )

    active_bills = [b for b in bills if b.booking.status not in ("cancelled", "no_show")]
    cancelled_bills = [b for b in bills if b.booking.status == "cancelled"]

    sales_rows: list[dict[str, Any]] = []
    b2b_rows: list[dict[str, Any]] = []
    b2cl_rows: list[dict[str, Any]] = []
    b2cs_groups: dict[tuple[str, str, int], int] = defaultdict(int)
    hsn_b2b_groups: dict[tuple[str, str, int], dict[str, int]] = defaultdict(
        lambda: {"qty": 0, "total": 0, "taxable": 0, "igst": 0, "cgst": 0, "sgst": 0}
    )
    hsn_b2c_groups: dict[tuple[str, str, int], dict[str, int]] = defaultdict(
        lambda: {"qty": 0, "total": 0, "taxable": 0, "igst": 0, "cgst": 0, "sgst": 0}
    )

    sum_val = 0
    sum_taxable = 0
    sum_cgst = 0
    sum_sgst = 0
    sum_igst = 0
    sum_tax = 0
    b2b_recipients: set[str] = set()

    for bill in active_bills:
        bk = bill.booking
        guest = bk.guest
        gstin = ((bk.guest_gstin or "").strip() or (guest.gstin or "").strip()).upper()
        is_b2b = bool(gstin)

        state_code, state_name = _resolve_state(bill.place_of_supply or hotel_state_name, gstin if is_b2b else None)
        pos_label = f"{state_code}-{state_name}"
        is_interstate = state_code != hotel_state_code

        total_p = int(bill.total_paise or 0)
        taxable_p = int(bill.taxable_paise or 0)
        tax_p = int(bill.tax_paise or 0)
        if is_interstate:
            igst_p = tax_p
            cgst_p = 0
            sgst_p = 0
        else:
            igst_p = 0
            cgst_p = int(bill.cgst_paise or 0)
            sgst_p = int(bill.sgst_paise or 0)

        rate_bps = int(bill.tax_rate_bps or 0)
        rate_num = _bps_to_num(rate_bps)

        room_count = max(1, len(bk.assigned_rooms) if bk.assigned_rooms else (bk.num_rooms or 1))
        qty = max(1, int(bill.nights or 1)) * room_count

        sum_val += total_p
        sum_taxable += taxable_p
        sum_cgst += cgst_p
        sum_sgst += sgst_p
        sum_igst += igst_p
        sum_tax += tax_p

        sales_rows.append(
            {
                "gstin": gstin,
                "customerName": guest.name,
                "stateCode": state_code,
                "stateName": state_name,
                "posLabel": pos_label,
                "invoiceNumber": bill.invoice_number,
                "invoiceDate": _fmt_date(bill.invoice_date),
                "invoiceValue": paise_to_rupees(total_p),
                "taxRate": rate_num,
                "taxableValue": paise_to_rupees(taxable_p),
                "cgst": paise_to_rupees(cgst_p),
                "sgst": paise_to_rupees(sgst_p),
                "igst": paise_to_rupees(igst_p),
                "cess": Decimal("0"),
                "totalTax": paise_to_rupees(tax_p),
            }
        )

        if is_b2b:
            b2b_recipients.add(gstin)
            b2b_rows.append(
                {
                    "gstin": gstin,
                    "receiverName": guest.name,
                    "invoiceNumber": bill.invoice_number,
                    "invoiceDate": _fmt_date(bill.invoice_date),
                    "invoiceValue": paise_to_rupees(total_p),
                    "posLabel": pos_label,
                    "reverseCharge": "N",
                    "applicableRate": "",
                    "invoiceType": "Regular",
                    "ecommerceGstin": "",
                    "rate": rate_num,
                    "taxableValue": paise_to_rupees(taxable_p),
                    "cess": Decimal("0"),
                }
            )
            hg = hsn_b2b_groups[(DEFAULT_SAC, DEFAULT_UQC, rate_bps)]
            hg["qty"] += qty
            hg["total"] += total_p
            hg["taxable"] += taxable_p
            hg["igst"] += igst_p
            hg["cgst"] += cgst_p
            hg["sgst"] += sgst_p
        elif is_interstate and total_p > B2CL_THRESHOLD_PAISE:
            b2cl_rows.append(
                {
                    "invoiceNumber": bill.invoice_number,
                    "invoiceDate": _fmt_date(bill.invoice_date),
                    "invoiceValue": paise_to_rupees(total_p),
                    "posLabel": pos_label,
                    "applicableRate": "",
                    "rate": rate_num,
                    "taxableValue": paise_to_rupees(taxable_p),
                    "cess": Decimal("0"),
                    "ecommerceGstin": "",
                }
            )
            hg = hsn_b2c_groups[(DEFAULT_SAC, DEFAULT_UQC, rate_bps)]
            hg["qty"] += qty
            hg["total"] += total_p
            hg["taxable"] += taxable_p
            hg["igst"] += igst_p
            hg["cgst"] += cgst_p
            hg["sgst"] += sgst_p
        else:
            b2cs_groups[("OE", pos_label, rate_bps)] += taxable_p
            hg = hsn_b2c_groups[(DEFAULT_SAC, DEFAULT_UQC, rate_bps)]
            hg["qty"] += qty
            hg["total"] += total_p
            hg["taxable"] += taxable_p
            hg["igst"] += igst_p
            hg["cgst"] += cgst_p
            hg["sgst"] += sgst_p

    b2cs_rows = [
        {
            "type": supply_type,
            "posLabel": pos_label,
            "applicableRate": "",
            "rate": _bps_to_num(rate_bps),
            "taxableValue": paise_to_rupees(taxable_p),
            "cess": Decimal("0"),
            "ecommerceGstin": "",
        }
        for (supply_type, pos_label, rate_bps), taxable_p in sorted(b2cs_groups.items())
    ]

    def _build_hsn_list(group_map: dict[tuple[str, str, int], dict[str, int]]) -> list[dict[str, Any]]:
        return [
            {
                "hsn": sac,
                "description": "",
                "uqc": uqc,
                "qty": vals["qty"],
                "totalValue": paise_to_rupees(vals["total"]),
                "rate": _bps_to_num(rate_bps),
                "taxableValue": paise_to_rupees(vals["taxable"]),
                "igst": paise_to_rupees(vals["igst"]),
                "cgst": paise_to_rupees(vals["cgst"]),
                "sgst": paise_to_rupees(vals["sgst"]),
                "cess": Decimal("0"),
            }
            for (sac, uqc, rate_bps), vals in sorted(group_map.items())
        ]

    hsn_b2b_rows = _build_hsn_list(hsn_b2b_groups)
    hsn_b2c_rows = _build_hsn_list(hsn_b2c_groups)

    all_inv_numbers = sorted([b.invoice_number for b in bills if b.invoice_number], key=_invoice_sort_key)
    sr_from = all_inv_numbers[0] if all_inv_numbers else ""
    sr_to = all_inv_numbers[-1] if all_inv_numbers else ""

    return {
        "hotelName": hotel_name,
        "hotelPhone": hotel_phone,
        "hotelStateCode": hotel_state_code,
        "hotelStateName": hotel_state_name,
        "startDate": start_date,
        "endDate": end_date,
        "salesRows": sales_rows,
        "b2bRows": b2b_rows,
        "b2bRecipientsCount": len(b2b_recipients),
        "b2clRows": b2cl_rows,
        "b2csRows": b2cs_rows,
        "hsnB2bRows": hsn_b2b_rows,
        "hsnB2cRows": hsn_b2c_rows,
        "docs": {
            "nature": "Invoices for outward supply",
            "srFrom": sr_from,
            "srTo": sr_to,
            "totalNumber": len(all_inv_numbers),
            "cancelled": len(cancelled_bills),
        },
        "totals": {
            "invoiceCount": len(active_bills),
            "invoiceValue": paise_to_rupees(sum_val),
            "taxableValue": paise_to_rupees(sum_taxable),
            "cgst": paise_to_rupees(sum_cgst),
            "sgst": paise_to_rupees(sum_sgst),
            "igst": paise_to_rupees(sum_igst),
            "totalTax": paise_to_rupees(sum_tax),
            "b2bValue": sum((r["invoiceValue"] for r in b2b_rows), Decimal("0.00")),
            "b2bTaxable": sum((r["taxableValue"] for r in b2b_rows), Decimal("0.00")),
            "b2clValue": sum((r["invoiceValue"] for r in b2cl_rows), Decimal("0.00")),
            "b2clTaxable": sum((r["taxableValue"] for r in b2cl_rows), Decimal("0.00")),
            "b2csTaxable": sum((r["taxableValue"] for r in b2cs_rows), Decimal("0.00")),
        },
    }


def serialize_gstr1_preview(data: dict[str, Any]) -> dict[str, Any]:
    """Converts Decimal/date fields to JSON-safe strings for the Audit Report UI preview."""
    totals = data["totals"]
    return {
        "hotelName": data["hotelName"],
        "hotelPhone": data["hotelPhone"],
        "startDate": data["startDate"].isoformat(),
        "endDate": data["endDate"].isoformat(),
        "sheets": [
            "gstr1",
            "b2b",
            "b2cl",
            "b2cs",
            "cdnr",
            "cdnur",
            "exemp",
            "hsn(b2b)",
            "hsn(b2c)",
            "docs",
        ],
        "counts": {
            "invoices": totals["invoiceCount"],
            "b2b": len(data["b2bRows"]),
            "b2cl": len(data["b2clRows"]),
            "b2cs": len(data["b2csRows"]),
            "hsnB2b": len(data["hsnB2bRows"]),
            "hsnB2c": len(data["hsnB2cRows"]),
            "cancelled": data["docs"]["cancelled"],
        },
        "totals": {
            "invoiceValue": str(totals["invoiceValue"]),
            "taxableValue": str(totals["taxableValue"]),
            "cgst": str(totals["cgst"]),
            "sgst": str(totals["sgst"]),
            "igst": str(totals["igst"]),
            "totalTax": str(totals["totalTax"]),
        },
        "docs": data["docs"],
        "salesRows": [
            {
                **r,
                "invoiceValue": str(r["invoiceValue"]),
                "taxableValue": str(r["taxableValue"]),
                "cgst": str(r["cgst"]),
                "sgst": str(r["sgst"]),
                "igst": str(r["igst"]),
                "cess": str(r["cess"]),
                "totalTax": str(r["totalTax"]),
            }
            for r in data["salesRows"]
        ],
    }


def generate_gstr1_xlsx(data: dict[str, Any]) -> bytes:
    """Generates the exact 10-sheet GSTR-1 Audit Excel workbook (.xlsx)."""
    wb = Workbook()

    title_font = Font(bold=True, size=12, color="0F172A")
    hdr_font = Font(bold=True, color="0F172A")
    hdr_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    summary_fill = PatternFill(start_color="E6F4F1", end_color="E6F4F1", fill_type="solid")
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)

    def _style_header(ws: Any, row_idx: int, col_count: int) -> None:
        for col in range(1, col_count + 1):
            cell = ws.cell(row=row_idx, column=col)
            cell.font = hdr_font
            cell.fill = hdr_fill
            cell.alignment = center

    # ── Sheet 1: gstr1 ───────────────────────────────────────────────────────
    ws1 = wb.active
    ws1.title = "gstr1"
    ws1["A1"] = data["hotelName"]
    ws1["A1"].font = title_font
    ws1["A2"] = f"Phone No: {data['hotelPhone']}" if data["hotelPhone"] else ""
    ws1["A5"] = "GSTR-1"
    ws1["A5"].font = Font(bold=True, size=11)
    ws1["A6"] = f"Dated: {_fmt_date(data['startDate'])}-{_fmt_date(data['endDate'])}"
    ws1["A13"] = "Sales"
    ws1["A13"].font = hdr_font

    ws1.append([])  # row 14 set explicitly below
    ws1.cell(row=14, column=1, value="GSTIN")
    ws1.cell(row=14, column=2, value="Customer Name")
    ws1.cell(row=14, column=3, value="Place of supply")
    ws1.merge_cells("C14:D14")
    ws1.cell(row=14, column=5, value="Invoice Details")
    ws1.merge_cells("E14:G14")
    ws1.cell(row=14, column=8, value="Total Tax%")
    ws1.cell(row=14, column=9, value="Taxable Value")
    ws1.cell(row=14, column=10, value="Amount of Tax")
    ws1.merge_cells("J14:N14")

    sub_headers = [
        "", "", "State Code", "State Name", "Invoice Number", "Invoice Date",
        "Invoice value", "", "", "Central Tax Amount", "State/UT Tax Amount",
        "Integrated Tax Amount", "Cess Amt.", "Total Tax Amt.",
    ]
    for col, val in enumerate(sub_headers, start=1):
        ws1.cell(row=15, column=col, value=val)
    _style_header(ws1, 14, 14)
    _style_header(ws1, 15, 14)

    r_idx = 16
    for row in data["salesRows"]:
        vals = [
            row["gstin"],
            row["customerName"],
            int(row["stateCode"]) if row["stateCode"].isdigit() else row["stateCode"],
            row["stateName"],
            row["invoiceNumber"],
            row["invoiceDate"],
            row["invoiceValue"],
            row["taxRate"],
            row["taxableValue"],
            row["cgst"],
            row["sgst"],
            row["igst"],
            row["cess"],
            row["totalTax"],
        ]
        for col, v in enumerate(vals, start=1):
            ws1.cell(row=r_idx, column=col, value=v)
        r_idx += 1

    totals = data["totals"]
    r_idx += 1  # blank row matching template
    ws1.cell(row=r_idx, column=1, value="Total")
    ws1.cell(row=r_idx, column=7, value=totals["invoiceValue"])
    ws1.cell(row=r_idx, column=9, value=totals["taxableValue"])
    ws1.cell(row=r_idx, column=10, value=totals["cgst"])
    ws1.cell(row=r_idx, column=11, value=totals["sgst"])
    ws1.cell(row=r_idx, column=12, value=totals["igst"])
    ws1.cell(row=r_idx, column=13, value=Decimal("0"))
    ws1.cell(row=r_idx, column=14, value=totals["totalTax"])
    for col in range(1, 15):
        ws1.cell(row=r_idx, column=col).font = hdr_font
        ws1.cell(row=r_idx, column=col).fill = summary_fill

    # Empty Sales Return + Purchase Return blocks matching template
    for section_title in ("Sales Return", "Purchase Return"):
        r_idx += 5
        ws1.cell(row=r_idx, column=1, value=section_title).font = hdr_font
        r_idx += 1
        ws1.cell(row=r_idx, column=1, value="GSTIN")
        ws1.cell(row=r_idx, column=2, value="Customer Name")
        ws1.cell(row=r_idx, column=3, value="Place of supply")
        ws1.merge_cells(start_row=r_idx, start_column=3, end_row=r_idx, end_column=4)
        ws1.cell(row=r_idx, column=5, value="Invoice Details")
        ws1.merge_cells(start_row=r_idx, start_column=5, end_row=r_idx, end_column=8)
        ws1.cell(row=r_idx, column=9, value="Total Tax%")
        ws1.cell(row=r_idx, column=10, value="Taxable Value")
        ws1.cell(row=r_idx, column=11, value="Amount of Tax")
        ws1.merge_cells(start_row=r_idx, start_column=11, end_row=r_idx, end_column=15)
        _style_header(ws1, r_idx, 15)
        r_idx += 1
        ret_sub = [
            "", "", "State Code", "State Name", "Invoice Number", "Invoice Date",
            "Invoice value", "Invoice Type", "", "", "Central Tax Amount",
            "State/UT Tax Amount", "Integrated Tax Amount", "Cess Amt.", "Total Tax Amt.",
        ]
        for col, v in enumerate(ret_sub, start=1):
            ws1.cell(row=r_idx, column=col, value=v)
        _style_header(ws1, r_idx, 15)
        r_idx += 2
        ws1.cell(row=r_idx, column=1, value="Total").font = hdr_font
        for col in (7, 10, 11, 12, 13, 14, 15):
            ws1.cell(row=r_idx, column=col, value=0).font = hdr_font

    for col_letter, w in [
        ("A", 18), ("B", 26), ("C", 11), ("D", 15), ("E", 17), ("F", 13), ("G", 14),
        ("H", 11), ("I", 14), ("J", 16), ("K", 16), ("L", 16), ("M", 11), ("N", 14), ("O", 14),
    ]:
        ws1.column_dimensions[col_letter].width = w

    # ── Sheet 2: b2b ─────────────────────────────────────────────────────────
    ws_b2b = wb.create_sheet("b2b")
    ws_b2b["A1"] = "Summary For B2B"
    ws_b2b["A1"].font = title_font
    b2b_sum_hdr = ["No. of Recipients", "", "No. of Invoices", "", "Total Invoice Value", "", "", "", "", "", "", "Total Taxable", "Total Cess"]
    ws_b2b.append(b2b_sum_hdr)
    ws_b2b.append([data["b2bRecipientsCount"], "", len(data["b2bRows"]), "", totals["b2bValue"], "", "", "", "", "", "", totals["b2bTaxable"], Decimal("0")])
    ws_b2b.append([
        "GSTIN/UIN of Recipient", "Receiver Name", "Invoice Number", "Invoice date",
        "Invoice Value", "Place Of Supply", "Reverse Charge", "Applicable % of Tax Rate",
        "Invoice Type", "E-Commerce GSTIN", "Rate", "Taxable Value", "Cess Amount",
    ])
    _style_header(ws_b2b, 4, 13)
    for row in data["b2bRows"]:
        ws_b2b.append([
            row["gstin"], row["receiverName"], row["invoiceNumber"], row["invoiceDate"],
            row["invoiceValue"], row["posLabel"], row["reverseCharge"], row["applicableRate"],
            row["invoiceType"], row["ecommerceGstin"], row["rate"], row["taxableValue"], row["cess"],
        ])

    # ── Sheet 3: b2cl ────────────────────────────────────────────────────────
    ws_b2cl = wb.create_sheet("b2cl")
    ws_b2cl["A1"] = "Summary For B2CL"
    ws_b2cl["A1"].font = title_font
    ws_b2cl.append(["No. of Invoices", "", "Total Invoice Value", "", "", "", "Total Taxable Value", "Total Cess", ""])
    ws_b2cl.append([len(data["b2clRows"]), "", totals["b2clValue"], "", "", "", totals["b2clTaxable"], Decimal("0"), ""])
    ws_b2cl.append([
        "Invoice Number", "Invoice date", "Invoice Value", "Place Of Supply",
        "Applicable % of Tax Rate", "Rate", "Taxable Value", "Cess Amount", "E-Commerce GSTIN",
    ])
    _style_header(ws_b2cl, 4, 9)
    for row in data["b2clRows"]:
        ws_b2cl.append([
            row["invoiceNumber"], row["invoiceDate"], row["invoiceValue"], row["posLabel"],
            row["applicableRate"], row["rate"], row["taxableValue"], row["cess"], row["ecommerceGstin"],
        ])

    # ── Sheet 4: b2cs ────────────────────────────────────────────────────────
    ws_b2cs = wb.create_sheet("b2cs")
    ws_b2cs["A1"] = "Summary For B2CS"
    ws_b2cs["A1"].font = title_font
    ws_b2cs.append(["", "", "", "", "Total Taxable Value", "Total Cess", ""])
    ws_b2cs.append(["", "", "", "", totals["b2csTaxable"], Decimal("0"), ""])
    ws_b2cs.append([
        "Type", "Place Of Supply", "Applicable % of Tax Rate", "Rate",
        "Taxable Value", "Cess Amount", "E-Commerce GSTIN",
    ])
    _style_header(ws_b2cs, 4, 7)
    for row in data["b2csRows"]:
        ws_b2cs.append([
            row["type"], row["posLabel"], row["applicableRate"], row["rate"],
            row["taxableValue"], row["cess"], row["ecommerceGstin"],
        ])

    # ── Sheet 5: cdnr ────────────────────────────────────────────────────────
    ws_cdnr = wb.create_sheet("cdnr")
    ws_cdnr["A1"] = "Summary For CDNR"
    ws_cdnr["A1"].font = title_font
    ws_cdnr.append(["No. of Recipients", "No. of Notes", "", "", "", "", "", "", "Total Note Value", "", "", "Total Taxable Value", "Total Cess"])
    ws_cdnr.append([0, 0, "", "", "", "", "", "", 0, "", "", 0, 0])
    ws_cdnr.append([
        "GSTIN/UIN of Recipient", "Receiver Name", "Note Number", "Note Date", "Note Type",
        "Place Of Supply", "Reverse Charge", "Note Supply Type", "Note Value",
        "Applicable % of Tax Rate", "Rate", "Taxable Value", "Cess Amount",
    ])
    _style_header(ws_cdnr, 4, 13)

    # ── Sheet 6: cdnur ───────────────────────────────────────────────────────
    ws_cdnur = wb.create_sheet("cdnur")
    ws_cdnur["A1"] = "Summary For CDNUR"
    ws_cdnur["A1"].font = title_font
    ws_cdnur.append(["", "No. of Notes/Vouchers", "", "", "", "Total Note Value", "", "", "Total Taxable Value", "Total Cess"])
    ws_cdnur.append(["", 0, "", "", "", 0, "", "", 0, 0])
    ws_cdnur.append([
        "UR Type", "Note Number", "Note Date", "Note Type", "Place Of Supply",
        "Note Value", "Applicable % of Tax Rate", "Rate", "Taxable Value", "Cess Amount",
    ])
    _style_header(ws_cdnur, 4, 10)

    # ── Sheet 7: exemp ───────────────────────────────────────────────────────
    ws_ex = wb.create_sheet("exemp")
    ws_ex["A1"] = "Summary For Nil rated, exempted and non GST outward supplies (8)"
    ws_ex["A1"].font = title_font
    ws_ex.append(["", "Total Nil Rated Supplies", "Total Exempted Supplies", "Total Non-GST Supplies"])
    ws_ex.append(["", 0, 0, 0])
    ws_ex.append(["Description", "Nil Rated Supplies", "Exempted(other than nil rated/non GST supply)", "Non-GST Supplies"])
    _style_header(ws_ex, 4, 4)
    for desc in (
        "Inter-State supplies to registered persons",
        "Intra-State supplies to registered persons",
        "Inter-State supplies to unregistered persons",
        "Intra-State supplies to unregistered persons",
    ):
        ws_ex.append([desc, 0, 0, 0])
    ws_ex.column_dimensions["A"].width = 44

    # ── Sheets 8 & 9: hsn(b2b) & hsn(b2c) ────────────────────────────────────
    for sheet_name, rows in (("hsn(b2b)", data["hsnB2bRows"]), ("hsn(b2c)", data["hsnB2cRows"])):
        ws_h = wb.create_sheet(sheet_name)
        ws_h["A1"] = "Summary For HSN(12)"
        ws_h["A1"].font = title_font
        ws_h.append([
            "No. of HSN", "", "", "", "Total Value", "", "Total Taxable Value",
            "Total Integrated Tax", "Total Central Tax", "Total State/UT Tax", "Total Cess",
        ])
        distinct_hsn = len({r["hsn"] for r in rows})
        ws_h.append([
            distinct_hsn, "", "", "",
            sum((r["totalValue"] for r in rows), Decimal("0.00")), "",
            sum((r["taxableValue"] for r in rows), Decimal("0.00")),
            sum((r["igst"] for r in rows), Decimal("0.00")),
            sum((r["cgst"] for r in rows), Decimal("0.00")),
            sum((r["sgst"] for r in rows), Decimal("0.00")),
            Decimal("0"),
        ])
        ws_h.append([
            "HSN", "Description", "UQC", "Total Quantity", "Total Value", "Rate",
            "Taxable Value", "Integrated Tax Amount", "Central Tax Amount",
            "State/UT Tax Amount", "Cess Amount",
        ])
        _style_header(ws_h, 4, 11)
        for row in rows:
            ws_h.append([
                int(row["hsn"]) if str(row["hsn"]).isdigit() else row["hsn"],
                row["description"], row["uqc"], row["qty"], row["totalValue"], row["rate"],
                row["taxableValue"], row["igst"], row["cgst"], row["sgst"], row["cess"],
            ])

    # ── Sheet 10: docs ───────────────────────────────────────────────────────
    ws_d = wb.create_sheet("docs")
    docs = data["docs"]
    ws_d["A1"] = "Summary of documents issued during the tax period (13)"
    ws_d["A1"].font = title_font
    ws_d.append(["", "", "", "Total Number", "Total Cancelled"])
    ws_d.append(["", "", "", docs["totalNumber"], docs["cancelled"]])
    ws_d.append(["Nature of Document", "Sr. No. From", "Sr. No. To", "Total Number", "Cancelled"])
    _style_header(ws_d, 4, 5)
    ws_d.append([docs["nature"], docs["srFrom"], docs["srTo"], docs["totalNumber"], docs["cancelled"]])
    for col_letter, w in [("A", 28), ("B", 18), ("C", 18), ("D", 14), ("E", 12)]:
        ws_d.column_dimensions[col_letter].width = w

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
