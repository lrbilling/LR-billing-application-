"""Expense summary aggregation and openpyxl Excel workbook export."""

from collections import defaultdict
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from app.models import Expense
from app.services.money import paise_to_rupees


def build_expense_summary(expenses: list[Expense]) -> dict:
    """Computes financial totals STRICTLY excluding voided expenses."""
    active = [e for e in expenses if e.status != "voided"]
    voided = [e for e in expenses if e.status == "voided"]

    total_paise = sum(e.amount_paise for e in active)
    verified_paise = sum(e.amount_paise for e in active if e.verification_status == "verified")
    pending_paise = sum(e.amount_paise for e in active if e.verification_status == "pending")
    returned_paise = sum(e.amount_paise for e in active if e.verification_status == "returned")

    by_cat_map: dict[str, dict] = {}
    by_month_map: dict[str, dict] = {}
    by_mode_map: dict[str, int] = defaultdict(int)

    for e in active:
        cat_name = e.category.name if e.category else "Unknown"
        cat_entry = by_cat_map.get(cat_name) or {
            "categoryId": e.category_id,
            "categoryName": cat_name,
            "count": 0,
            "totalPaise": 0,
        }
        cat_entry["count"] += 1
        cat_entry["totalPaise"] += e.amount_paise
        by_cat_map[cat_name] = cat_entry

        ym = f"{e.expense_date.year:04d}-{e.expense_date.month:02d}"
        m_entry = by_month_map.get(ym) or {"yearMonth": ym, "count": 0, "totalPaise": 0}
        m_entry["count"] += 1
        m_entry["totalPaise"] += e.amount_paise
        by_month_map[ym] = m_entry

        by_mode_map[e.payment_mode] += e.amount_paise

    by_category = sorted(
        [
            {
                "categoryId": v["categoryId"],
                "categoryName": v["categoryName"],
                "count": v["count"],
                "total": str(paise_to_rupees(v["totalPaise"])),
            }
            for v in by_cat_map.values()
        ],
        key=lambda x: float(x["total"]),
        reverse=True,
    )
    by_month = [
        {
            "yearMonth": v["yearMonth"],
            "count": v["count"],
            "total": str(paise_to_rupees(v["totalPaise"])),
        }
        for _, v in sorted(by_month_map.items())
    ]
    by_mode = [
        {"paymentMode": k, "total": str(paise_to_rupees(v))}
        for k, v in sorted(by_mode_map.items())
    ]

    return {
        "count": len(active),
        "voidedCount": len(voided),
        "totalAmount": str(paise_to_rupees(total_paise)),
        "verifiedAmount": str(paise_to_rupees(verified_paise)),
        "pendingAmount": str(paise_to_rupees(pending_paise)),
        "returnedAmount": str(paise_to_rupees(returned_paise)),
        "byCategory": by_category,
        "byMonth": by_month,
        "byPaymentMode": by_mode,
    }


def generate_expenses_xlsx(expenses: list[Expense], summary: dict) -> bytes:
    wb = Workbook()
    header_fill = PatternFill(start_color="E6F4F1", end_color="E6F4F1", fill_type="solid")
    header_font = Font(bold=True, color="0F172A")

    # Tab 1: Expenses
    ws = wb.active
    ws.title = "Expenses"
    headers = [
        "Expense Code",
        "Date",
        "Category",
        "Custom Type",
        "Room Scope",
        "Rooms",
        "Vendor",
        "Description",
        "Amount (INR)",
        "Payment Mode",
        "Verification",
        "Status",
        "Created By",
        "Void / Return Reason",
    ]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for e in expenses:
        rooms = [er.room.number for er in (e.expense_rooms or []) if er.room]
        if not rooms and e.room:
            rooms = [e.room.number]
        reason = e.void_reason if e.status == "voided" else (e.return_reason or "")
        ws.append(
            [
                e.expense_code,
                e.expense_date.strftime("%d/%m/%Y"),
                e.category.name if e.category else "",
                e.custom_type or "",
                e.room_scope,
                ", ".join(sorted(rooms)),
                e.vendor_name or "",
                e.description,
                paise_to_rupees(e.amount_paise),
                e.payment_mode,
                e.verification_status,
                e.status,
                e.created_by_name,
                reason,
            ]
        )

    ws.append(
        [
            "TOTAL (ACTIVE ONLY)",
            f"{summary['count']} active / {summary['voidedCount']} voided",
            "",
            "",
            "",
            "",
            "",
            "",
            summary["totalAmount"],
            "",
            "",
            "",
            "",
            "",
        ]
    )
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=ws.max_row, column=col_idx)
        c.font = Font(bold=True)
        c.fill = header_fill

    # Tab 2: Category Breakdown
    cat_ws = wb.create_sheet(title="Category Breakdown")
    cat_ws.append(["Category", "Active Count", "Total (INR)"])
    for cell in cat_ws[1]:
        cell.font = header_font
        cell.fill = header_fill
    for item in summary["byCategory"]:
        cat_ws.append([item["categoryName"], item["count"], item["total"]])

    # Tab 3: Summary
    sum_ws = wb.create_sheet(title="Summary")
    sum_ws.append(["Metric", "Value"])
    for cell in sum_ws[1]:
        cell.font = header_font
        cell.fill = header_fill
    for label, val in [
        ("Active Expense Count", summary["count"]),
        ("Voided Expense Count (excluded from totals)", summary["voidedCount"]),
        ("Total Active Expenses (INR)", summary["totalAmount"]),
        ("Verified Amount (INR)", summary["verifiedAmount"]),
        ("Pending Amount (INR)", summary["pendingAmount"]),
        ("Returned Amount (INR)", summary["returnedAmount"]),
    ]:
        sum_ws.append([label, val])

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
