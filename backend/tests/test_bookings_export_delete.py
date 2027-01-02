"""Tests for Bookings Excel export and permanent delete of cancelled/no-show bookings."""

from __future__ import annotations

from datetime import date, timedelta
from io import BytesIO

from fastapi.testclient import TestClient
from openpyxl import load_workbook


def test_bookings_export_excel_filters_and_sheets(client: TestClient) -> None:
    r1 = client.post(
        "/api/rooms",
        json={"number": "401", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    r2 = client.post(
        "/api/rooms",
        json={"number": "402", "type": "3 Bedroom", "pricePerNight": "2500"},
    ).json()
    today = date.today()
    d1 = today + timedelta(days=1)
    d3 = today + timedelta(days=3)
    future_in = today + timedelta(days=30)
    future_out = today + timedelta(days=32)

    # Booking 1: inside range, extended & moved 401 -> 402
    b1 = client.post(
        "/api/bookings",
        json={
            "guestName": "Export Alice",
            "guestPhone": "9876504001",
            "roomId": r1["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": d1.isoformat(),
            "bookingType": "billing",
        },
    )
    assert b1.status_code == 201, b1.text
    b1_id = b1.json()["booking"]["id"]
    ext = client.post(
        f"/api/bookings/{b1_id}/extend",
        json={
            "newCheckOutDate": d3.isoformat(),
            "newCheckOutTime": "11:00",
            "newRoomIds": [r2["id"]],
        },
    )
    assert ext.status_code == 200, ext.text

    # Booking 2: outside range
    b2 = client.post(
        "/api/reservations",
        json={
            "guestName": "Export Bob",
            "guestPhone": "9876504002",
            "checkInDate": future_in.isoformat(),
            "checkOutDate": future_out.isoformat(),
            "roomType": "2 Bedroom",
            "numRooms": 1,
            "agreedTotal": "4000",
        },
    )
    assert b2.status_code == 201, b2.text

    # Invalid range -> 400
    bad = client.get(
        f"/api/bookings/export?fromDate={d3.isoformat()}&toDate={today.isoformat()}"
    )
    assert bad.status_code == 400

    # Export strictly [today, d3] -> only Export Alice, with room change history in Rooms col
    res = client.get(
        f"/api/bookings/export?fromDate={today.isoformat()}&toDate={d3.isoformat()}"
    )
    assert res.status_code == 200, res.text
    assert "spreadsheetml.sheet" in res.headers["content-type"]
    assert "bookings-" in res.headers["content-disposition"]

    wb = load_workbook(BytesIO(res.content))
    assert wb.sheetnames == ["Bookings", "Summary"]
    ws = wb["Bookings"]
    # Header + 1 booking row + TOTAL row
    assert ws.max_row == 3
    headers = [ws.cell(row=1, column=c).value for c in range(1, ws.max_column + 1)]
    name_col = headers.index("Guest Name") + 1
    rooms_col = headers.index("Rooms") + 1
    assert ws.cell(row=2, column=name_col).value == "Export Alice"
    rooms_val = str(ws.cell(row=2, column=rooms_col).value)
    assert "401 (" in rooms_val and "402 (" in rooms_val

    summary = {wb["Summary"].cell(row=r, column=1).value: wb["Summary"].cell(row=r, column=2).value for r in range(2, wb["Summary"].max_row + 1)}
    assert summary["Total Bookings"] == 1
    assert summary["Checked-in"] == 1

    # Export with status=inquiry matches unpaid reservation only
    inq_res = client.get("/api/bookings/export?status=inquiry")
    assert inq_res.status_code == 200, inq_res.text
    inq_wb = load_workbook(BytesIO(inq_res.content))
    inq_ws = inq_wb["Bookings"]
    assert inq_ws.max_row == 3  # header + Export Bob + TOTAL
    inq_headers = [inq_ws.cell(row=1, column=c).value for c in range(1, inq_ws.max_column + 1)]
    assert inq_ws.cell(row=2, column=inq_headers.index("Guest Name") + 1).value == "Export Bob"
    assert inq_ws.cell(row=2, column=inq_headers.index("Status") + 1).value == "Inquiry"
    inq_summary = {
        inq_wb["Summary"].cell(row=r, column=1).value: inq_wb["Summary"].cell(row=r, column=2).value
        for r in range(2, inq_wb["Summary"].max_row + 1)
    }
    assert inq_summary["Inquiry"] == 1
    assert inq_summary["Reserved"] == 0


def test_lookup_guest_by_gstin(client: TestClient) -> None:
    room = client.post(
        "/api/rooms",
        json={"number": "420", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    today = date.today()
    created = client.post(
        "/api/bookings",
        json={
            "guestName": "GST Corp",
            "guestPhone": "9876504201",
            "guestAddress": "100 Mount Road, Chennai",
            "guestGstin": "33abcde1234f1z5",
            "gender": "male",
            "roomId": room["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": (today + timedelta(days=1)).isoformat(),
        },
    )
    assert created.status_code == 201, created.text

    # Case-insensitive lookup by GSTIN returns saved customer details
    found = client.get("/api/guests/lookup-gstin?gstin=33abcde1234f1z5")
    assert found.status_code == 200, found.text
    g = found.json()
    assert g is not None
    assert g["name"] == "GST Corp"
    assert g["phone"] == "+919876504201"
    assert g["address"] == "100 Mount Road, Chennai"
    assert g["gstin"] == "33ABCDE1234F1Z5"
    assert g["gender"] == "male"

    # Partial search by GSTIN via /api/guests?q=
    searched = client.get("/api/guests?q=33ABCDE")
    assert searched.status_code == 200
    assert any(item["name"] == "GST Corp" for item in searched.json())

    # Unknown GSTIN returns null
    missing = client.get("/api/guests/lookup-gstin?gstin=99ZZZZZ9999Z1Z9")
    assert missing.status_code == 200
    assert missing.json() is None


def test_delete_booking_only_cancelled_or_no_show_and_admin_only(
    client: TestClient,
    staff_client: TestClient,
) -> None:
    room = client.post(
        "/api/rooms",
        json={"number": "410", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    today = date.today()
    d1 = today + timedelta(days=1)

    b1 = client.post(
        "/api/bookings",
        json={
            "guestName": "Mistake Guest",
            "guestPhone": "9876504101",
            "roomId": room["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": d1.isoformat(),
        },
    ).json()
    b1_id = b1["booking"]["id"]
    first_inv = b1["bill"]["invoiceNumber"]

    # Active booking cannot be deleted (405) for either role
    assert client.delete(f"/api/bookings/{b1_id}").status_code == 405
    assert staff_client.delete(f"/api/bookings/{b1_id}").status_code == 405

    # Cancel first
    assert (
        client.post(f"/api/bookings/{b1_id}/cancel", json={"reason": "Duplicate entry"}).status_code
        == 200
    )
    # Staff still blocked (403)
    assert staff_client.delete(f"/api/bookings/{b1_id}").status_code == 403
    # Admin can permanently delete (204)
    assert client.delete(f"/api/bookings/{b1_id}").status_code == 204
    assert client.get(f"/api/bookings/{b1_id}").status_code == 404

    # New booking must NOT recycle deleted booking's invoice number
    b2 = client.post(
        "/api/bookings",
        json={
            "guestName": "Real Guest",
            "guestPhone": "9876504102",
            "roomId": room["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": d1.isoformat(),
        },
    ).json()
    assert b2["bill"]["invoiceNumber"] != first_inv

    # No-show reservation can also be deleted by Admin
    res = client.post(
        "/api/reservations",
        json={
            "guestName": "No Show Guest",
            "guestPhone": "9876504103",
            "checkInDate": (today + timedelta(days=5)).isoformat(),
            "checkOutDate": (today + timedelta(days=6)).isoformat(),
            "roomType": "2 Bedroom",
            "numRooms": 1,
            "agreedTotal": "2000",
        },
    ).json()
    res_id = res["id"]
    assert client.post(f"/api/bookings/{res_id}/no-show").status_code == 200
    assert staff_client.delete(f"/api/bookings/{res_id}").status_code == 403
    assert client.delete(f"/api/bookings/{res_id}").status_code == 204
    assert client.get(f"/api/bookings/{res_id}").status_code == 404
