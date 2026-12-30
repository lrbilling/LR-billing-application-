from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.services.billing import (
    allocate_invoice_number,
    compute_inclusive_bill_paise,
    get_financial_year,
)


def _create_room(client: TestClient, number: str = "1203", price: str = "2200"):
    res = client.post(
        "/api/rooms",
        json={"number": number, "type": "2 Bedroom", "pricePerNight": price},
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_gst_inclusive_exact_paise_calculation():
    """Exact specification check: 1 night @ ₹2,200, 5% GST-inclusive."""
    result = compute_inclusive_bill_paise(
        nights=1,
        room_price_per_night_paise=220000,
        extra_charges_paise=[],
        discount_paise=0,
        tax_rate_bps=500,
    )
    assert result["total_paise"] == 220000
    assert result["cgst_paise"] == 5238
    assert result["sgst_paise"] == 5238
    assert result["tax_paise"] == 10476
    assert result["taxable_paise"] == 209524


def test_financial_year_invoice_numbers_and_non_reuse(client: TestClient, db_session: Session):
    assert get_financial_year(date(2026, 12, 26)) == "2026-2027"
    assert get_financial_year(date(2027, 3, 31)) == "2026-2027"
    assert get_financial_year(date(2027, 4, 1)) == "2027-2028"

    inv1 = allocate_invoice_number(db_session, date(2026, 12, 26))
    inv2 = allocate_invoice_number(db_session, date(2027, 2, 10))
    inv_next_fy = allocate_invoice_number(db_session, date(2027, 4, 1))
    db_session.commit()

    assert inv1 == "2026-2027/851"
    assert inv2 == "2026-2027/852"
    assert inv_next_fy == "2027-2028/1"

    # Booking invoice allocation must never recycle cancelled booking's invoice number
    room = _create_room(client, number="101", price="2200")
    today = date.today()
    b1 = client.post(
        "/api/bookings",
        json={
            "guestName": "First Guest",
            "guestPhone": "9876540001",
            "idChecked": True,
            "roomId": room["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": (today + timedelta(days=1)).isoformat(),
        },
    ).json()
    first_inv = b1["bill"]["invoiceNumber"]
    assert client.delete(f"/api/bookings/{b1['booking']['id']}").status_code == 405
    assert (
        client.post(
            f"/api/bookings/{b1['booking']['id']}/cancel",
            json={"reason": "Guest rescheduled"},
        ).status_code
        == 200
    )

    b2 = client.post(
        "/api/bookings",
        json={
            "guestName": "Second Guest",
            "guestPhone": "9876540002",
            "idChecked": True,
            "roomId": room["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": (today + timedelta(days=1)).isoformat(),
        },
    ).json()
    assert b2["bill"]["invoiceNumber"] != first_inv


def test_booking_creates_bill_updates_on_date_change_and_tracks_balances(
    client: TestClient,
    staff_client: TestClient,
):
    room = _create_room(client, number="1203", price="2200")
    today = date.today()
    d1 = today.isoformat()
    d2 = (today + timedelta(days=1)).isoformat()
    d3 = (today + timedelta(days=2)).isoformat()
    d4 = (today + timedelta(days=3)).isoformat()

    # Booking 1: 1 night @ ₹2,200 (default 5% GST-inclusive)
    res1 = client.post(
        "/api/bookings",
        json={
            "guestName": "JAYALAKSHMI",
            "guestPhone": "9840011223",
            "idChecked": True,
            "roomId": room["id"],
            "checkInDate": d1,
            "checkOutDate": d2,
        },
    )
    assert res1.status_code == 201
    bk1 = res1.json()["booking"]
    bill1 = res1.json()["bill"]

    assert bill1["taxableAmount"] == "2095.24"
    assert bill1["cgstAmount"] == "52.38"
    assert bill1["sgstAmount"] == "52.38"
    assert bill1["totalAmount"] == "2200.00"
    assert bill1["balance"] == "2200.00"

    # Update bill: add ₹500 extra charge, ₹200 discount -> Total = 2200 + 500 - 200 = 2500
    upd_bill = staff_client.put(
        f"/api/bookings/{bk1['id']}/bill",
        json={
            "extraCharges": [{"description": "Laundry", "amount": "500"}],
            "discount": "200",
            "taxRate": "5",
            "paymentStatus": "unpaid",
            "amountReceived": "1000",
        },
    )
    assert upd_bill.status_code == 200
    b_data = upd_bill.json()
    assert b_data["totalAmount"] == "2500.00"
    assert b_data["amountReceived"] == "1000.00"
    assert b_data["balance"] == "1500.00"

    # Extending stay from 1 night to 2 nights immediately recalculates bill preserving extras/discount/received
    ext = client.put(
        f"/api/bookings/{bk1['id']}/dates",
        json={"checkInDate": d1, "checkOutDate": d3},
    )
    assert ext.status_code == 200
    ext_bill = ext.json()["bill"]
    assert ext_bill["nights"] == 2
    assert ext_bill["totalAmount"] == "4700.00"  # 4400 + 500 - 200
    assert ext_bill["amountReceived"] == "1000.00"
    assert ext_bill["balance"] == "3700.00"

    # Second booking for same returning guest (future stay uses Reservation; or check bill previousBalance directly)
    res2 = client.post(
        "/api/bookings",
        json={
            "guestName": "JAYALAKSHMI",
            "guestPhone": "9840011223",
            "idChecked": True,
            "roomId": room["id"],
            "checkInDate": d1,
            "checkOutDate": d2,
        },
    )
    assert res2.status_code == 409  # blocked by overlap on room 1203

    # Create a second room for same-day walk-in to verify returning guest Previous Balance = 3700.00
    room2 = _create_room(client, number="1204", price="2200")
    res2_ok = client.post(
        "/api/bookings",
        json={
            "guestName": "JAYALAKSHMI",
            "guestPhone": "9840011223",
            "idChecked": True,
            "roomId": room2["id"],
            "checkInDate": d1,
            "checkOutDate": d2,
        },
    )
    assert res2_ok.status_code == 201
    bill2 = res2_ok.json()["bill"]
    assert bill2["previousBalance"] == "3700.00"
    assert bill2["balance"] == "2200.00"
    assert bill2["currentBalance"] == "5900.00"

    # Dashboard reflects live occupancy & unpaid total (3700 + 2200 = 5900)
    dash = client.get("/api/dashboard").json()
    assert dash["totalRooms"] == 2
    assert dash["occupiedRooms"] == 2
    assert dash["reservedRooms"] == 0
    assert dash["unpaidBillsCount"] == 2
    assert dash["unpaidAmount"] == "5900.00"


def test_settings_and_audit_log_permissions_and_privacy(
    client: TestClient,
    staff_client: TestClient,
):
    # Settings read allowed for Staff; write blocked (403)
    s = staff_client.get("/api/settings")
    assert s.status_code == 200
    assert s.json()["hotelName"] == "L. R RESIDENCY"
    assert s.json()["defaultTaxRate"] == "5.00"
    assert staff_client.put("/api/settings", json=s.json()).status_code == 403

    # Audit logs are Admin-only
    assert staff_client.get("/api/audit-logs").status_code == 403
    logs_res = client.get("/api/audit-logs")
    assert logs_res.status_code == 200
    logs = logs_res.json()
    assert len(logs) >= 1
    raw_logs = str(logs).lower()
    assert "admin-secret-password" not in raw_logs
    assert "staff-secret-password" not in raw_logs
