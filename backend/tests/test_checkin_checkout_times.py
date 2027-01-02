from datetime import timedelta

from app.services.excel_export import generate_report_xlsx
from app.services.reporting import build_report
from app.services.room_seed import seed_real_rooms
from app.services.time_ist import today_ist


def test_checkin_times_3day_stay_and_late_checkout_charge(client, db_session):
    seed_real_rooms(db_session)
    today = today_ist()
    d3 = today + timedelta(days=3)
    rooms = {r["number"]: r for r in client.get("/api/rooms").json()}

    # 1. 3-day stay with edited check-in time and 11:00 AM check-out
    b3_resp = client.post(
        "/api/bookings",
        json={
            "guestName": "Meera Iyer",
            "guestPhone": "9840000101",
            "roomIds": [rooms["1001"]["id"]],
            "checkInDate": today.isoformat(),
            "checkInTime": "14:35",
            "checkOutDate": d3.isoformat(),
            "checkOutTime": "11:00",
            "idChecked": True,
        },
    )
    assert b3_resp.status_code == 201, b3_resp.text
    b3 = b3_resp.json()["booking"]
    bill3 = b3_resp.json()["bill"]
    assert b3["checkInTime"] == "14:35"
    assert b3["checkOutTime"] == "11:00"
    assert b3["numDays"] == 3
    assert bill3["nights"] == 3
    assert bill3["totalAmount"] == "6000.00"  # 3 * 2000

    # Guest stays occupied until check-out completes
    rooms_now = {r["number"]: r for r in client.get("/api/rooms").json()}
    assert rooms_now["1001"]["status"] == "occupied"

    # 2. Negative extra amount rejected (422)
    neg_resp = client.post(
        f"/api/bookings/{b3['id']}/check-out",
        json={
            "actualCheckOutDate": d3.isoformat(),
            "actualCheckOutTime": "14:00",
            "extraAmount": -100,
        },
    )
    assert neg_resp.status_code == 422

    # 3. Late check-out WITH extra amount ₹500 -> adds "Late check-out charge" (GST-inclusive)
    late_resp = client.post(
        f"/api/bookings/{b3['id']}/check-out",
        json={
            "actualCheckOutDate": d3.isoformat(),
            "actualCheckOutTime": "14:30",
            "extraAmount": 500,
        },
    )
    assert late_resp.status_code == 200, late_resp.text
    checked_out = late_resp.json()
    assert checked_out["status"] == "checked_out"
    assert checked_out["actualCheckOutDate"] == d3.isoformat()
    assert checked_out["actualCheckOutTime"] == "14:30"

    bill_after = client.get(f"/api/bookings/{b3['id']}/bill").json()
    assert bill_after["totalAmount"] == "6500.00"  # 6000 + 500
    assert bill_after["extraChargesTotal"] == "500.00"
    assert bill_after["amountReceived"] == "6500.00"
    assert bill_after["balance"] == "0.00"
    assert bill_after["paymentStatus"] == "paid"
    assert any(
        c["description"] == "Late check-out charge" and c["amount"] == "500.00"
        for c in bill_after["extraCharges"]
    )
    # GST-inclusive 5% on 6500: half = round(6500 * 5 / 105 / 2, 2) = 154.76
    assert bill_after["cgstAmount"] == "154.76"
    assert bill_after["sgstAmount"] == "154.76"
    assert bill_after["taxableAmount"] == "6190.48"

    # Excel report export includes the updated extra charges & totals
    report = build_report(db_session, start_date=today, end_date=d3)
    assert str(report.total_extra_charges) == "500.00"
    xlsx_bytes = generate_report_xlsx(report)
    assert xlsx_bytes[:2] == b"PK"

    # 4. On-time check-out (no extra charge added, bill unchanged)
    b_on_time = client.post(
        "/api/bookings",
        json={
            "guestName": "On Time Guest",
            "guestPhone": "9840000102",
            "roomIds": [rooms["1002"]["id"]],
            "checkInDate": today.isoformat(),
            "checkInTime": "12:10",
            "checkOutDate": (today + timedelta(days=1)).isoformat(),
            "checkOutTime": "11:00",
        },
    ).json()["booking"]
    on_time_resp = client.post(
        f"/api/bookings/{b_on_time['id']}/check-out",
        json={
            "actualCheckOutDate": (today + timedelta(days=1)).isoformat(),
            "actualCheckOutTime": "10:45",
            "extraAmount": 0,
        },
    )
    assert on_time_resp.status_code == 200
    bill_on_time = client.get(f"/api/bookings/{b_on_time['id']}/bill").json()
    assert bill_on_time["extraCharges"] == []
    assert bill_on_time["totalAmount"] == "2000.00"

    # 5. Late check-out with extra amount = 0 (no extra charge added)
    b_zero = client.post(
        "/api/bookings",
        json={
            "guestName": "Late Zero Guest",
            "guestPhone": "9840000103",
            "roomIds": [rooms["1003"]["id"]],
            "checkInDate": today.isoformat(),
            "checkInTime": "16:20",
            "checkOutDate": (today + timedelta(days=1)).isoformat(),
            "checkOutTime": "11:00",
        },
    ).json()["booking"]
    zero_resp = client.post(
        f"/api/bookings/{b_zero['id']}/check-out",
        json={
            "actualCheckOutDate": (today + timedelta(days=1)).isoformat(),
            "actualCheckOutTime": "13:15",
            "extraAmount": 0,
        },
    )
    assert zero_resp.status_code == 200
    assert zero_resp.json()["actualCheckOutTime"] == "13:15"
    bill_zero = client.get(f"/api/bookings/{b_zero['id']}/bill").json()
    assert bill_zero["extraCharges"] == []
    assert bill_zero["totalAmount"] == "2000.00"

    # 6. Non-Bill stay is free-only: rejects late check-out charge > 0, allows 0
    b_nb = client.post(
        "/api/bookings",
        json={
            "guestName": "Non-Bill Guest",
            "guestPhone": "9840000104",
            "roomIds": [rooms["1004"]["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": (today + timedelta(days=1)).isoformat(),
            "bookingType": "non_bill",
            "nonChargeableReason": "Owner family",
        },
    ).json()["booking"]
    nb_reject = client.post(
        f"/api/bookings/{b_nb['id']}/check-out",
        json={
            "actualCheckOutDate": (today + timedelta(days=1)).isoformat(),
            "actualCheckOutTime": "15:00",
            "extraAmount": 300,
        },
    )
    assert nb_reject.status_code == 400
    nb_ok = client.post(
        f"/api/bookings/{b_nb['id']}/check-out",
        json={
            "actualCheckOutDate": (today + timedelta(days=1)).isoformat(),
            "actualCheckOutTime": "15:00",
            "extraAmount": 0,
        },
    )
    assert nb_ok.status_code == 200
    nb_bill = client.get(f"/api/bookings/{b_nb['id']}/bill").json()
    assert nb_bill["totalAmount"] == "0.00"
    assert nb_bill["taxAmount"] == "0.00"
    assert nb_bill["taxRate"] == "0.00"

    # Checked-out guests must NOT remain in Dashboard Today's Check-ins
    dash = client.get("/api/dashboard").json()
    assert dash["todayCheckIns"] == []


def test_early_checkout_11am_cutoff_rule(client, db_session):
    """5-day stay: Day 3 <=11:00 -> 2 days; Day 3 >11:00 -> 3 days; same-day -> min 1 day."""
    seed_real_rooms(db_session)
    today = today_ist()
    d2 = today + timedelta(days=2)
    d4 = today + timedelta(days=4)
    d5 = today + timedelta(days=5)
    rooms = {r["number"]: r for r in client.get("/api/rooms").json()}

    def _book_5day(room_num: str, phone: str, btype: str = "billing") -> str:
        resp = client.post(
            "/api/bookings",
            json={
                "guestName": f"Early {room_num}",
                "guestPhone": phone,
                "roomIds": [rooms[room_num]["id"]],
                "checkInDate": today.isoformat(),
                "checkOutDate": d5.isoformat(),
                "bookingType": btype,
                "idChecked": True,
            },
        )
        assert resp.status_code == 201, resp.text
        return resp.json()["booking"]["id"]

    # 1. Day 3 at 10:30 (before 11:00 AM) -> 2 days (₹4,000)
    b_before = _book_5day("1001", "9840001001")
    r_before = client.post(
        f"/api/bookings/{b_before}/check-out",
        json={"actualCheckOutDate": d2.isoformat(), "actualCheckOutTime": "10:30", "extraAmount": 0},
    )
    assert r_before.status_code == 200, r_before.text
    bill_before = client.get(f"/api/bookings/{b_before}/bill").json()
    assert bill_before["nights"] == 2
    assert bill_before["totalAmount"] == "4000.00"
    assert bill_before["amountReceived"] == "4000.00"
    assert bill_before["balance"] == "0.00"
    assert bill_before["paymentStatus"] == "paid"
    assert bill_before["checkOutDate"] == d2.isoformat()
    assert bill_before["checkOutTime"] == "10:30"
    assert round(float(bill_before["taxableAmount"]) + float(bill_before["taxAmount"]), 2) == 4000.0

    # 2. Day 3 at exactly 11:00 AM -> 2 days (₹4,000)
    b_exact = _book_5day("1002", "9840001002")
    assert (
        client.post(
            f"/api/bookings/{b_exact}/check-out",
            json={"actualCheckOutDate": d2.isoformat(), "actualCheckOutTime": "11:00", "extraAmount": 0},
        ).status_code
        == 200
    )
    bill_exact = client.get(f"/api/bookings/{b_exact}/bill").json()
    assert bill_exact["nights"] == 2
    assert bill_exact["totalAmount"] == "4000.00"

    # 3. Day 3 at 11:30 (after 11:00 AM) -> 3 days (₹6,000)
    b_after = _book_5day("1003", "9840001003")
    assert (
        client.post(
            f"/api/bookings/{b_after}/check-out",
            json={"actualCheckOutDate": d2.isoformat(), "actualCheckOutTime": "11:30", "extraAmount": 0},
        ).status_code
        == 200
    )
    bill_after = client.get(f"/api/bookings/{b_after}/bill").json()
    assert bill_after["nights"] == 3
    assert bill_after["totalAmount"] == "6000.00"
    assert bill_after["checkOutDate"] == d2.isoformat()
    assert bill_after["checkOutTime"] == "11:30"
    assert round(float(bill_after["taxableAmount"]) + float(bill_after["taxAmount"]), 2) == 6000.0

    # 4. Same-day early check-out at 15:00 -> minimum 1 day (₹2,000)
    # Must preserve bookings.check_out_date > check_in_date for PostgreSQL ck_bookings_dates_valid!
    b_same = _book_5day("1004", "9840001004")
    # Reject actual check-out before check-in date (400)
    assert (
        client.post(
            f"/api/bookings/{b_same}/check-out",
            json={
                "actualCheckOutDate": (today - timedelta(days=1)).isoformat(),
                "actualCheckOutTime": "10:00",
                "extraAmount": 0,
            },
        ).status_code
        == 400
    )
    same_resp = client.post(
        f"/api/bookings/{b_same}/check-out",
        json={"actualCheckOutDate": today.isoformat(), "actualCheckOutTime": "15:00", "extraAmount": 0},
    )
    assert same_resp.status_code == 200, same_resp.text
    same_bk = same_resp.json()
    assert same_bk["checkOutDate"] > same_bk["checkInDate"]
    assert same_bk["actualCheckOutDate"] == today.isoformat()
    assert same_bk["actualCheckOutTime"] == "15:00"
    bill_same = client.get(f"/api/bookings/{b_same}/bill").json()
    assert bill_same["nights"] == 1
    assert bill_same["totalAmount"] == "2000.00"
    assert bill_same["checkOutDate"] == today.isoformat()
    assert bill_same["checkOutTime"] == "15:00"

    # 5. Day 5 (today+4) at 13:00 -> capped at scheduled 5 days (₹10,000)
    b_cap = _book_5day("1001", "9840001005")
    assert (
        client.post(
            f"/api/bookings/{b_cap}/check-out",
            json={"actualCheckOutDate": d4.isoformat(), "actualCheckOutTime": "13:00", "extraAmount": 0},
        ).status_code
        == 200
    )
    bill_cap = client.get(f"/api/bookings/{b_cap}/bill").json()
    assert bill_cap["nights"] == 5
    assert bill_cap["totalAmount"] == "10000.00"

    # 6. Non-Bill early check-out updates nights to 2 and stays ₹0 / 0% GST
    b_nb = _book_5day("1002", "9840001006", btype="non_bill")
    assert (
        client.post(
            f"/api/bookings/{b_nb}/check-out",
            json={"actualCheckOutDate": d2.isoformat(), "actualCheckOutTime": "10:00", "extraAmount": 0},
        ).status_code
        == 200
    )
    bill_nb = client.get(f"/api/bookings/{b_nb}/bill").json()
    assert bill_nb["nights"] == 2
    assert bill_nb["totalAmount"] == "0.00"
    assert bill_nb["taxAmount"] == "0.00"
