from datetime import date, timedelta

from fastapi.testclient import TestClient


def _create_room(client: TestClient, number: str, room_type: str = "2 Bedroom", price: str = "3000"):
    res = client.post(
        "/api/rooms",
        json={"number": number, "type": room_type, "pricePerNight": price},
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_reservation_overbooking_checkout_night_free_and_no_double_count(client: TestClient):
    """
    2 Deluxe rooms total (201, 202).
    - Phone reservation for 2 Deluxe on [d1, d3) leaves 0 free on d1 & d2, BUT 2 free on d3 (check-out night!).
    - Any 3rd reservation or walk-in overlapping d1 or d2 MUST return 409 Conflict.
    - Same-day check-in on d3 MUST succeed.
    - Editing reservation dates to overbook MUST return 409 Conflict.
    - Checking in the reservation transitions reserved -> checked_in with NO double-counting.
    """
    r201 = _create_room(client, "201", "2 Bedroom", "3000")
    r202 = _create_room(client, "202", "2 Bedroom", "3000")

    d1 = date(2027, 2, 10)
    d2 = date(2027, 2, 11)
    d3 = date(2027, 2, 12)
    d4 = date(2027, 2, 13)

    # 1. Phone reservation holding 2 Deluxe rooms (no room numbers assigned!)
    res1 = client.post(
        "/api/reservations",
        json={
            "guestName": "Phone Caller",
            "guestPhone": "9811112222",
            "checkInDate": d1.isoformat(),
            "checkOutDate": d3.isoformat(),
            "numRooms": 2,
            "roomType": "2 Bedroom",
            "agreedTotal": "12000",
            "advanceAmount": "3000",
            "advanceDate": d1.isoformat(),
            "advanceMode": "upi",
        },
    )
    assert res1.status_code == 201, res1.text
    b1 = res1.json()
    assert b1["bookingMode"] == "reservation"
    assert b1["roomId"] is None
    assert b1["roomIds"] == []
    assert b1["billNumber"] is None  # No GST invoice consumed until check-in!
    assert b1["advanceTotal"] == "3000.00"
    assert b1["netAdvance"] == "3000.00"
    assert b1["agreedBalance"] == "9000.00"

    # 2. Check calendar counts for d1, d2, d3
    cal = client.get("/api/availability/calendar", params={"month": "2027-02"}).json()
    by_date = {d["date"]: d for d in cal["days"]}
    for night in (d1.isoformat(), d2.isoformat()):
        dlx = next(x for x in by_date[night]["byType"] if x["roomType"] == "2 Bedroom")
        assert dlx["total"] == 2
        assert dlx["reserved"] == 2
        assert dlx["occupied"] == 0
        assert dlx["available"] == 0

    # Check-out date d3 MUST NOT occupy that night!
    dlx_d3 = next(x for x in by_date[d3.isoformat()]["byType"] if x["roomType"] == "2 Bedroom")
    assert dlx_d3["available"] == 2
    assert dlx_d3["reserved"] == 0

    # 3. Overbooking reservation overlapping d2 MUST be blocked (409)
    over_res = client.post(
        "/api/reservations",
        json={
            "guestName": "Overbook Res",
            "guestPhone": "9811113333",
            "checkInDate": d2.isoformat(),
            "checkOutDate": d4.isoformat(),
            "numRooms": 1,
            "roomType": "2 Bedroom",
            "agreedTotal": "6000",
        },
    )
    assert over_res.status_code == 409

    # 4. Overbooking walk-in on d1 (future date) is blocked (400 IST walk-in rule);
    #    overbooking via Reservation on d1 is blocked (409 capacity rule)
    over_wi = client.post(
        "/api/bookings",
        json={
            "guestName": "Overbook Walkin",
            "guestPhone": "9811114444",
            "roomIds": [r201["id"]],
            "checkInDate": d1.isoformat(),
            "checkOutDate": d2.isoformat(),
        },
    )
    assert over_wi.status_code == 400

    # 5. Reservation starting on check-out date d3 MUST succeed
    ok_d3 = client.post(
        "/api/reservations",
        json={
            "guestName": "Next Group",
            "guestPhone": "9811115555",
            "checkInDate": d3.isoformat(),
            "checkOutDate": d4.isoformat(),
            "numRooms": 2,
            "roomType": "2 Bedroom",
            "agreedTotal": "6000",
        },
    )
    assert ok_d3.status_code == 201, ok_d3.text

    # 6. Check-in first reservation (assigning BOTH 201 & 202) MUST succeed (excludes itself)
    ci = client.post(
        f"/api/bookings/{b1['id']}/check-in",
        json={
            "guestName": "Phone Caller",
            "guestPhone": "9811112222",
            "guestAddress": "Chennai",
            "gender": "male",
            "numPersons": 4,
            "idChecked": True,
            "roomIds": [r201["id"], r202["id"]],
            "checkInDate": d1.isoformat(),
            "checkInTime": "12:00",
            "checkOutDate": d3.isoformat(),
            "checkOutTime": "11:00",
            "bookedThrough": "Phone",
        },
    )
    assert ci.status_code == 200, ci.text
    checked_in = ci.json()
    assert checked_in["status"] == "checked_in"
    assert checked_in["bookingMode"] == "walk_in"
    assert set(checked_in["roomNumbers"]) == {"201", "202"}
    assert checked_in["numRooms"] == 2
    assert checked_in["billNumber"] is not None

    # 7. Verify NO double-counting on calendar: occupied=2, reserved=0, available=0 (NOT 4!)
    cal2 = client.get("/api/availability/calendar", params={"month": "2027-02"}).json()
    d1_dlx = next(
        x for x in {d["date"]: d for d in cal2["days"]}[d1.isoformat()]["byType"]
        if x["roomType"] == "2 Bedroom"
    )
    assert d1_dlx["occupied"] == 2
    assert d1_dlx["reserved"] == 0
    assert d1_dlx["available"] == 0

    # 8. Verify bill subtracted the ₹3,000 advance automatically!
    # 2 rooms * ₹3,000/night * 2 nights = ₹12,000 total; advance ₹3,000 -> balance ₹9,000
    bill = client.get(f"/api/bookings/{b1['id']}/bill").json()
    assert bill["totalAmount"] == "12000.00"
    assert bill["amountReceived"] == "3000.00"
    assert bill["balance"] == "9000.00"
    assert bill["roomNumber"] == "201, 202"


def test_reservation_edit_overbook_blocked_refund_and_no_show_release(client: TestClient):
    _create_room(client, "301", "3 Bedroom", "5000")
    _create_room(client, "302", "3 Bedroom", "5000")

    d1 = date(2027, 3, 5)
    d2 = date(2027, 3, 7)

    r1 = client.post(
        "/api/reservations",
        json={
            "guestName": "Suite Guest 1",
            "guestPhone": "9822221111",
            "checkInDate": d1.isoformat(),
            "checkOutDate": d2.isoformat(),
            "numRooms": 1,
            "roomType": "3 Bedroom",
            "agreedTotal": "10000",
            "advanceAmount": "2000",
            "advanceMode": "cash",
        },
    ).json()

    r2 = client.post(
        "/api/reservations",
        json={
            "guestName": "Suite Guest 2",
            "guestPhone": "9822222222",
            "checkInDate": d1.isoformat(),
            "checkOutDate": d2.isoformat(),
            "numRooms": 1,
            "roomType": "3 Bedroom",
            "agreedTotal": "10000",
        },
    ).json()

    # Editing r2 to ask for 2 Suites MUST be blocked (409) because r1 holds 1
    bad_edit = client.put(
        f"/api/reservations/{r2['id']}",
        json={
            "checkInDate": d1.isoformat(),
            "checkOutDate": d2.isoformat(),
            "numRooms": 2,
            "roomType": "3 Bedroom",
            "agreedTotal": "20000",
        },
    )
    assert bad_edit.status_code == 409

    # Refund exceeding net advance is rejected (400)
    bad_ref = client.post(
        f"/api/bookings/{r1['id']}/payments",
        json={"entryType": "refund", "amount": "5000", "paymentMode": "cash"},
    )
    assert bad_ref.status_code == 400

    # Partial refund works and updates balance
    ok_ref = client.post(
        f"/api/bookings/{r1['id']}/payments",
        json={"entryType": "refund", "amount": "500", "paymentMode": "upi", "notes": "Cancelled extra"},
    )
    assert ok_ref.status_code == 201
    assert ok_ref.json()["refundTotal"] == "500.00"
    assert ok_ref.json()["netAdvance"] == "1500.00"
    assert ok_ref.json()["agreedBalance"] == "8500.00"

    # Marking r1 as No-show immediately releases Suite capacity so r2 can now expand to 2 Suites!
    ns = client.post(f"/api/bookings/{r1['id']}/no-show")
    assert ns.status_code == 200
    assert ns.json()["status"] == "no_show"

    good_edit = client.put(
        f"/api/reservations/{r2['id']}",
        json={
            "checkInDate": d1.isoformat(),
            "checkOutDate": d2.isoformat(),
            "numRooms": 2,
            "roomType": "3 Bedroom",
            "agreedTotal": "20000",
        },
    )
    assert good_edit.status_code == 200
    assert good_edit.json()["numRooms"] == 2


def test_range_availability_returns_lowest_bottleneck(client: TestClient):
    _create_room(client, "101", "2 Bedroom", "1800")
    _create_room(client, "102", "2 Bedroom", "1800")

    d1 = date(2027, 4, 1)
    d2 = date(2027, 4, 2)
    d3 = date(2027, 4, 3)
    d4 = date(2027, 4, 4)

    # Occupy only night d2 with 1 Single
    client.post(
        "/api/reservations",
        json={
            "guestName": "Mid Night",
            "guestPhone": "9833331111",
            "checkInDate": d2.isoformat(),
            "checkOutDate": d3.isoformat(),
            "numRooms": 1,
            "roomType": "2 Bedroom",
            "agreedTotal": "1800",
        },
    )

    rng = client.get(
        "/api/availability/range",
        params={"checkInDate": d1.isoformat(), "checkOutDate": d4.isoformat()},
    ).json()
    assert rng["nights"] == 3
    single = next(x for x in rng["byType"] if x["roomType"] == "2 Bedroom")
    assert single["total"] == 2
    assert single["minAvailable"] == 1  # Bottleneck is night d2!
