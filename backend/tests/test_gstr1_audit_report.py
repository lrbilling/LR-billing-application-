"""Tests for the exact 10-sheet Indian GST GSTR-1 Audit Report."""

from __future__ import annotations

from datetime import date, timedelta
from io import BytesIO

from fastapi.testclient import TestClient
from openpyxl import load_workbook


EXPECTED_SHEETS = [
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
]


def test_staff_blocked_from_audit_report(staff_client: TestClient) -> None:
    d = date.today().isoformat()
    assert staff_client.get(f"/api/admin/audit-report?startDate={d}&endDate={d}").status_code == 403
    assert staff_client.get(f"/api/admin/audit-report/export?startDate={d}&endDate={d}").status_code == 403
    assert staff_client.post(f"/api/admin/audit-report/email?startDate={d}&endDate={d}").status_code == 403


def test_gstr1_ten_sheets_classification_and_totals(client: TestClient) -> None:
    r1 = client.post("/api/rooms", json={"number": "1001", "type": "2 Bedroom", "pricePerNight": "2000"}).json()
    r2 = client.post("/api/rooms", json={"number": "1002", "type": "2 Bedroom", "pricePerNight": "2000"}).json()
    r3 = client.post("/api/rooms", json={"number": "1003", "type": "2 Bedroom", "pricePerNight": "2000"}).json()
    r4 = client.post("/api/rooms", json={"number": "1004", "type": "2 Bedroom", "pricePerNight": "2000"}).json()
    today = date.today()
    t1 = (today + timedelta(days=1)).isoformat()
    t2 = (today + timedelta(days=2)).isoformat()

    # 1. B2C intra-state (Tamil Nadu) billing stay — Rs 2,000
    assert (
        client.post(
            "/api/bookings",
            json={
                "guestName": "Venkatesh",
                "guestPhone": "9876543210",
                "roomId": r1["id"],
                "checkInDate": today.isoformat(),
                "checkOutDate": t1,
            },
        ).status_code
        == 201
    )

    # 2. B2B inter-state (Karnataka GSTIN 29...) billing stay — 2 nights x 2000 = Rs 4,000
    assert (
        client.post(
            "/api/bookings",
            json={
                "guestName": "Infosys Guest",
                "guestPhone": "9876543211",
                "guestGstin": "29ABCDE1234F1Z5",
                "roomId": r2["id"],
                "checkInDate": today.isoformat(),
                "checkOutDate": t2,
            },
        ).status_code
        == 201
    )

    # 3. Non-Bill free stay — MUST be excluded from all GSTR-1 sales sheets
    assert (
        client.post(
            "/api/bookings",
            json={
                "guestName": "VIP Free Guest",
                "guestPhone": "9876543212",
                "roomId": r3["id"],
                "checkInDate": today.isoformat(),
                "checkOutDate": t1,
                "bookingType": "non_bill",
                "nonChargeableReason": "Owner family",
            },
        ).status_code
        == 201
    )

    # 4. Cancelled billing stay — MUST count in docs.cancelled, NOT in sales totals
    bk_canc = client.post(
        "/api/bookings",
        json={
            "guestName": "Cancel Guest",
            "guestPhone": "9876543213",
            "roomId": r4["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": t1,
        },
    ).json()["booking"]
    assert (
        client.post(
            f"/api/bookings/{bk_canc['id']}/cancel",
            json={"reason": "Plan changed"},
        ).status_code
        == 200
    )

    # Preview JSON check
    start_s = (today - timedelta(days=1)).isoformat()
    end_s = (today + timedelta(days=5)).isoformat()
    prev = client.get(f"/api/admin/audit-report?startDate={start_s}&endDate={end_s}")
    assert prev.status_code == 200, prev.text
    p = prev.json()
    assert p["sheets"] == EXPECTED_SHEETS
    assert p["counts"]["invoices"] == 2
    assert p["counts"]["b2b"] == 1
    assert p["counts"]["b2cs"] == 1
    assert p["counts"]["cancelled"] == 1
    assert float(p["totals"]["invoiceValue"]) == 6000.0
    assert float(p["totals"]["igst"]) > 0
    assert float(p["totals"]["cgst"]) > 0
    assert p["docs"]["totalNumber"] == 3  # 2 active + 1 cancelled billing invoices

    # Excel workbook check — exact 10 sheets & content
    exp = client.get(f"/api/admin/audit-report/export?startDate={start_s}&endDate={end_s}")
    assert exp.status_code == 200
    wb = load_workbook(BytesIO(exp.content))
    assert wb.sheetnames == EXPECTED_SHEETS

    assert wb["b2b"]["A5"].value == "29ABCDE1234F1Z5"
    assert wb["b2b"]["F5"].value == "29-Karnataka"
    assert wb["b2cs"]["A5"].value == "OE"
    assert wb["b2cs"]["B5"].value == "33-Tamil Nadu"
    assert wb["hsn(b2b)"]["A5"].value == 996311
    assert wb["hsn(b2c)"]["A5"].value == 996311
    assert wb["hsn(b2c)"]["C5"].value == "OTH-OTHERS"
    assert wb["docs"]["D5"].value == 3
    assert wb["docs"]["E5"].value == 1
