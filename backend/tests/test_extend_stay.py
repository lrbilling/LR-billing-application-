"""Tests for extending checked-in guest stays."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient


def _create_walk_in(
    client: TestClient,
    *,
    room_id: str,
    guest_name: str,
    guest_phone: str,
    check_in: date,
    check_out: date,
    booking_type: str = "billing",
) -> dict:
    resp = client.post(
        "/api/bookings",
        json={
            "guestName": guest_name,
            "guestPhone": guest_phone,
            "roomId": room_id,
            "checkInDate": check_in.isoformat(),
            "checkOutDate": check_out.isoformat(),
            "bookingType": booking_type,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_extend_stay_updates_bill_and_records_history(client: TestClient) -> None:
    room = client.post(
        "/api/rooms",
        json={"number": "2001", "type": "2 Bedroom", "pricePerNight": "2200"},
    ).json()
    today = date.today()
    out_initial = today + timedelta(days=1)
    out_extended = today + timedelta(days=3)

    created = _create_walk_in(
        client,
        room_id=room["id"],
        guest_name="Arun Kumar",
        guest_phone="9876500001",
        check_in=today,
        check_out=out_initial,
    )
    booking_id = created["booking"]["id"]
    initial_total = float(created["bill"]["totalAmount"])
    assert initial_total == 2200.0

    # Mark initial 1 night as paid before extending — added nights MUST remain unpaid!
    upd = client.put(
        f"/api/bookings/{booking_id}/bill",
        json={
            "extraCharges": [],
            "discount": 0,
            "taxRate": 5,
            "paymentStatus": "paid",
            "amountReceived": 2200,
        },
    )
    assert upd.status_code == 200, upd.text

    ext = client.post(
        f"/api/bookings/{booking_id}/extend",
        json={
            "newCheckOutDate": out_extended.isoformat(),
            "newCheckOutTime": "12:00",
            "reason": "Family requested 2 extra nights",
        },
    )
    assert ext.status_code == 200, ext.text
    body = ext.json()
    assert body["booking"]["status"] == "checked_in"
    assert body["booking"]["checkOutDate"] == out_extended.isoformat()
    assert body["booking"]["checkOutTime"] == "12:00"
    assert body["booking"]["numDays"] == 3

    bill = body["bill"]
    assert bill["nights"] == 3
    assert float(bill["totalAmount"]) == 6600.0
    assert float(bill["amountReceived"]) == 2200.0
    assert float(bill["balance"]) == 4400.0
    assert bill["paymentStatus"] == "unpaid"
    assert float(bill["cgstAmount"]) == float(bill["sgstAmount"])
    assert round(float(bill["taxableAmount"]) + float(bill["taxAmount"]), 2) == 6600.0

    # History endpoint records the extension cleanly
    hist = client.get(f"/api/bookings/{booking_id}/extensions")
    assert hist.status_code == 200
    rows = hist.json()
    assert len(rows) == 1
    assert rows[0]["previousCheckOutDate"] == out_initial.isoformat()
    assert rows[0]["newCheckOutDate"] == out_extended.isoformat()
    assert rows[0]["extraNights"] == 2
    assert float(rows[0]["previousTotal"]) == 2200.0
    assert float(rows[0]["newTotal"]) == 6600.0
    assert rows[0]["reason"] == "Family requested 2 extra nights"


def test_extend_non_bill_keeps_gst_zero(client: TestClient) -> None:
    room = client.post(
        "/api/rooms",
        json={"number": "2002", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    today = date.today()
    created = _create_walk_in(
        client,
        room_id=room["id"],
        guest_name="Owner Guest",
        guest_phone="9876500002",
        check_in=today,
        check_out=today + timedelta(days=1),
        booking_type="non_bill",
    )
    booking_id = created["booking"]["id"]

    ext = client.post(
        f"/api/bookings/{booking_id}/extend",
        json={
            "newCheckOutDate": (today + timedelta(days=3)).isoformat(),
            "newCheckOutTime": "11:00",
        },
    )
    assert ext.status_code == 200, ext.text
    bill = ext.json()["bill"]
    assert bill["nights"] == 3
    assert float(bill["totalAmount"]) == 0.0
    assert float(bill["taxRate"]) == 0.0
    assert float(bill["taxAmount"]) == 0.0
    assert float(bill["cgstAmount"]) == 0.0
    assert float(bill["sgstAmount"]) == 0.0


def test_extend_stay_conflict_returns_409(client: TestClient) -> None:
    room = client.post(
        "/api/rooms",
        json={"number": "2003", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    today = date.today()
    d1 = today + timedelta(days=1)
    d2 = today + timedelta(days=2)

    first = _create_walk_in(
        client,
        room_id=room["id"],
        guest_name="Guest One",
        guest_phone="9876500003",
        check_in=today,
        check_out=d1,
    )
    res = client.post(
        "/api/reservations",
        json={
            "guestName": "Guest Two",
            "guestPhone": "9876500004",
            "checkInDate": d1.isoformat(),
            "checkOutDate": d2.isoformat(),
            "roomType": "2 Bedroom",
            "numRooms": 1,
            "agreedTotal": "2000",
        },
    )
    assert res.status_code == 201, res.text

    resp = client.post(
        f"/api/bookings/{first['booking']['id']}/extend",
        json={"newCheckOutDate": d2.isoformat(), "newCheckOutTime": "11:00"},
    )
    assert resp.status_code == 409, resp.text

    # Pre-check availability endpoint reports conflict clearly + lists room counts
    avail = client.get(
        f"/api/bookings/{first['booking']['id']}/extend-availability?newCheckOutDate={d2.isoformat()}"
    )
    assert avail.status_code == 200, avail.text
    abody = avail.json()
    assert abody["sameRoomsAvailable"] is False
    assert "reserved" in (abody["sameRoomsConflictMessage"] or "").lower()
    assert abody["byType"][0]["heldForReservations"] == 1
    assert abody["byType"][0]["selectableCount"] == 0


def test_extend_availability_shows_free_rooms_when_open(client: TestClient) -> None:
    r1 = client.post(
        "/api/rooms",
        json={"number": "2010", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    client.post(
        "/api/rooms",
        json={"number": "2011", "type": "2 Bedroom", "pricePerNight": "2000"},
    )
    today = date.today()
    d1 = today + timedelta(days=1)
    d2 = today + timedelta(days=3)

    created = _create_walk_in(
        client,
        room_id=r1["id"],
        guest_name="Open Extend",
        guest_phone="9876500010",
        check_in=today,
        check_out=d1,
    )
    avail = client.get(
        f"/api/bookings/{created['booking']['id']}/extend-availability?newCheckOutDate={d2.isoformat()}"
    )
    assert avail.status_code == 200, avail.text
    body = avail.json()
    assert body["sameRoomsAvailable"] is True
    assert body["extraNights"] == 2
    numbers = [r["number"] for r in body["freeRooms"]]
    assert "2010" in numbers and "2011" in numbers
    assert body["byType"][0]["selectableCount"] == 2


def test_extend_and_move_to_different_room_records_history_and_upgrade(client: TestClient) -> None:
    r_101 = client.post(
        "/api/rooms",
        json={"number": "101", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    r_203 = client.post(
        "/api/rooms",
        json={"number": "203", "type": "3 Bedroom", "pricePerNight": "2700"},
    ).json()
    today = date.today()
    d1 = today + timedelta(days=1)
    d3 = today + timedelta(days=3)

    created = _create_walk_in(
        client,
        room_id=r_101["id"],
        guest_name="Move Guest",
        guest_phone="9876500203",
        check_in=today,
        check_out=d1,
    )
    booking_id = created["booking"]["id"]

    # Reserve the only 2 Bedroom room for the extended dates so 101 cannot extend
    res = client.post(
        "/api/reservations",
        json={
            "guestName": "Next 2BR Guest",
            "guestPhone": "9876500204",
            "checkInDate": d1.isoformat(),
            "checkOutDate": d3.isoformat(),
            "roomType": "2 Bedroom",
            "numRooms": 1,
            "agreedTotal": "4000",
        },
    )
    assert res.status_code == 201, res.text

    # Extend-availability shows 101 blocked, but 203 free!
    avail = client.get(
        f"/api/bookings/{booking_id}/extend-availability?newCheckOutDate={d3.isoformat()}"
    )
    assert avail.status_code == 200, avail.text
    abody = avail.json()
    assert abody["sameRoomsAvailable"] is False
    assert any(r["id"] == r_203["id"] and r["number"] == "203" for r in abody["freeRooms"])

    # Extend & switch directly to Room 203 in one step
    ext = client.post(
        f"/api/bookings/{booking_id}/extend",
        json={
            "newCheckOutDate": d3.isoformat(),
            "newCheckOutTime": "11:00",
            "newRoomIds": [r_203["id"]],
            "reason": "101 reserved, moved to 203",
        },
    )
    assert ext.status_code == 200, ext.text
    ebody = ext.json()
    assert ebody["booking"]["roomNumber"] == "203"
    assert ebody["booking"]["roomIds"] == [r_203["id"]]
    # 1st night @ 2000 + 2 extended nights @ 2700 = 7400 (3*2000 + 2*700 upgrade charge)
    assert ebody["bill"]["nights"] == 3
    assert float(ebody["bill"]["totalAmount"]) == 7400.0
    assert any("101 → 203" in c["description"] for c in ebody["bill"]["extraCharges"])
    assert round(float(ebody["bill"]["taxableAmount"]) + float(ebody["bill"]["taxAmount"]), 2) == 7400.0
    assert ebody["bill"]["roomStayHistory"] == [
        {
            "roomNumber": "101",
            "checkInDate": today.isoformat(),
            "checkOutDate": d1.isoformat(),
            "nights": 1,
        },
        {
            "roomNumber": "203",
            "checkInDate": d1.isoformat(),
            "checkOutDate": d3.isoformat(),
            "nights": 2,
        },
    ]

    hist = client.get(f"/api/bookings/{booking_id}/extensions").json()
    assert len(hist) == 1
    assert hist[0]["roomChanged"] is True
    assert hist[0]["previousRoomNumbers"] == "101"
    assert hist[0]["newRoomNumbers"] == "203"
    assert float(hist[0]["previousTotal"]) == 2000.0
    assert float(hist[0]["newTotal"]) == 7400.0


def test_extend_multi_room_separates_available_and_blocked_rooms(client: TestClient) -> None:
    r_1001 = client.post(
        "/api/rooms",
        json={"number": "1001", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    r_1002 = client.post(
        "/api/rooms",
        json={"number": "1002", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    r_1003 = client.post(
        "/api/rooms",
        json={"number": "1003", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    r_1101 = client.post(
        "/api/rooms",
        json={"number": "1101", "type": "3 Bedroom", "pricePerNight": "2700"},
    ).json()
    today = date.today()
    d1 = today + timedelta(days=1)
    d2 = today + timedelta(days=2)

    # Multi-room walk-in: 2x 2BR (1001, 1002) + 1x 3BR (1101)
    created = client.post(
        "/api/bookings",
        json={
            "guestName": "Group Family",
            "guestPhone": "9876500999",
            "roomIds": [r_1001["id"], r_1002["id"], r_1101["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": d1.isoformat(),
        },
    )
    assert created.status_code == 201, created.text
    booking_id = created.json()["booking"]["id"]

    # Reserve the only 3 Bedroom room for tomorrow so 1101 is NOT available, while 2BR rooms ARE free
    res = client.post(
        "/api/reservations",
        json={
            "guestName": "Next 3BR",
            "guestPhone": "9876500998",
            "checkInDate": d1.isoformat(),
            "checkOutDate": d2.isoformat(),
            "roomType": "3 Bedroom",
            "numRooms": 1,
            "agreedTotal": "2700",
        },
    )
    assert res.status_code == 201, res.text

    avail = client.get(
        f"/api/bookings/{booking_id}/extend-availability?newCheckOutDate={d2.isoformat()}"
    )
    assert avail.status_code == 200, avail.text
    abody = avail.json()
    assert abody["sameRoomsAvailable"] is False
    status_by_num = {r["number"]: r["available"] for r in abody["assignedRooms"]}
    assert status_by_num["1001"] is True
    assert status_by_num["1002"] is True
    assert status_by_num["1101"] is False

    # Keep 1001 & 1002, swap only 1101 -> 1003 (2BR)
    ext = client.post(
        f"/api/bookings/{booking_id}/extend",
        json={
            "newCheckOutDate": d2.isoformat(),
            "newCheckOutTime": "11:00",
            "newRoomIds": [r_1001["id"], r_1002["id"], r_1003["id"]],
        },
    )
    assert ext.status_code == 200, ext.text
    hist = client.get(f"/api/bookings/{booking_id}/extensions").json()
    assert hist[0]["roomChanged"] is True
    assert hist[0]["previousRoomNumbers"] == "1001, 1002, 1101"
    assert hist[0]["newRoomNumbers"] == "1001, 1002, 1003"


def test_extend_to_reservation_checkin_day_counts_reservation(client: TestClient) -> None:
    """Extending 12 -> 13 must reserve rooms for a reservation starting 13 -> 14 (guest may arrive 1 AM)."""
    r1 = client.post(
        "/api/rooms",
        json={"number": "201", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    r2 = client.post(
        "/api/rooms",
        json={"number": "301", "type": "3 Bedroom", "pricePerNight": "2700"},
    ).json()
    today = date.today()
    d1 = today + timedelta(days=1)
    d2 = today + timedelta(days=2)

    created = _create_walk_in(
        client,
        room_id=r1["id"],
        guest_name="Current Guest",
        guest_phone="9876501111",
        check_in=today,
        check_out=d1,
    )
    # Reserve 1x 3BR on [d1, d2) — guest extending [today, d1) to d1? Let's test [today, d1) -> d2
    # Wait: test guest checking out d1, extending to d2 while reservation is [d2, d2+1)!
    d3 = today + timedelta(days=3)
    res = client.post(
        "/api/reservations",
        json={
            "guestName": "Early Arrival",
            "guestPhone": "9876501112",
            "checkInDate": d2.isoformat(),
            "checkOutDate": d3.isoformat(),
            "roomCounts": [{"roomType": "2 Bedroom", "count": 1}, {"roomType": "3 Bedroom", "count": 1}],
            "agreedTotal": "4700",
        },
    )
    assert res.status_code == 201, res.text

    avail = client.get(
        f"/api/bookings/{created['booking']['id']}/extend-availability?newCheckOutDate={d2.isoformat()}"
    )
    assert avail.status_code == 200, avail.text
    abody = avail.json()
    by_type = {m["roomType"]: m for m in abody["byType"]}
    assert by_type["2 Bedroom"]["heldForReservations"] == 1
    assert by_type["2 Bedroom"]["selectableCount"] == 0
    assert by_type["3 Bedroom"]["heldForReservations"] == 1
    assert by_type["3 Bedroom"]["selectableCount"] == 0
    assert abody["totals"]["heldForReservations"] == 2
    assert abody["sameRoomsAvailable"] is False
    # Backend POST /extend also strictly blocks taking that reserved room!
    blocked = client.post(
        f"/api/bookings/{created['booking']['id']}/extend",
        json={"newCheckOutDate": d2.isoformat(), "newCheckOutTime": "11:00"},
    )
    assert blocked.status_code == 409, blocked.text
    # Suppress unused warning
    assert r2["id"]


def test_range_availability_reports_checkout_time_turnover_notice(client: TestClient) -> None:
    """When a guest checks out on Jan 14 at 11:00, reserving Jan 14 warns 1 room is free only after 11:00."""
    r1 = client.post(
        "/api/rooms",
        json={"number": "3101", "type": "3 Bedroom", "pricePerNight": "2700"},
    ).json()
    client.post(
        "/api/rooms",
        json={"number": "3102", "type": "3 Bedroom", "pricePerNight": "2700"},
    )
    today = date.today()
    d2 = today + timedelta(days=2)
    d3 = today + timedelta(days=3)

    _create_walk_in(
        client,
        room_id=r1["id"],
        guest_name="Staying Guest",
        guest_phone="9876502222",
        check_in=today,
        check_out=d2,
    )

    resp = client.get(
        f"/api/availability/range?checkInDate={d2.isoformat()}&checkOutDate={d3.isoformat()}"
    )
    assert resp.status_code == 200, resp.text
    by_type = {x["roomType"]: x for x in resp.json()["byType"]}
    br3 = by_type["3 Bedroom"]
    assert br3["minAvailable"] == 2
    assert br3["checkingOutOnCheckIn"] == 1
    assert br3["availableAllDay"] == 1
    assert br3["latestCheckOutTime"] == "11:00"
    assert br3["departingRoomNumbers"] == ["3101"]


def test_extend_stay_validation_errors(client: TestClient) -> None:
    room = client.post(
        "/api/rooms",
        json={"number": "2004", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    today = date.today()
    d1 = today + timedelta(days=1)

    created = _create_walk_in(
        client,
        room_id=room["id"],
        guest_name="Guest Val",
        guest_phone="9876500005",
        check_in=today,
        check_out=d1,
    )
    booking_id = created["booking"]["id"]

    # Reject same date & same time
    r_same = client.post(
        f"/api/bookings/{booking_id}/extend",
        json={"newCheckOutDate": d1.isoformat(), "newCheckOutTime": "11:00"},
    )
    assert r_same.status_code == 400

    # Reject earlier date
    r_earlier = client.post(
        f"/api/bookings/{booking_id}/extend",
        json={"newCheckOutDate": today.isoformat(), "newCheckOutTime": "18:00"},
    )
    assert r_earlier.status_code == 400

    # Check out first, then reject extend on checked-out booking
    assert (
        client.post(
            f"/api/bookings/{booking_id}/check-out",
            json={"actualCheckOutDate": today.isoformat(), "actualCheckOutTime": "10:30", "extraAmount": 0},
        ).status_code
        == 200
    )
    r_after = client.post(
        f"/api/bookings/{booking_id}/extend",
        json={"newCheckOutDate": (d1 + timedelta(days=1)).isoformat(), "newCheckOutTime": "11:00"},
    )
    assert r_after.status_code == 400


def test_extend_same_day_time_extension(client: TestClient) -> None:
    room = client.post(
        "/api/rooms",
        json={"number": "2005", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    today = date.today()
    d1 = today + timedelta(days=1)

    created = _create_walk_in(
        client,
        room_id=room["id"],
        guest_name="Late Guest",
        guest_phone="9876500006",
        check_in=today,
        check_out=d1,
    )
    booking_id = created["booking"]["id"]

    ext = client.post(
        f"/api/bookings/{booking_id}/extend",
        json={"newCheckOutDate": d1.isoformat(), "newCheckOutTime": "16:00", "reason": "Evening train"},
    )
    assert ext.status_code == 200, ext.text
    body = ext.json()
    assert body["booking"]["checkOutDate"] == d1.isoformat()
    assert body["booking"]["checkOutTime"] == "16:00"
    assert body["bill"]["nights"] == 1
    assert float(body["bill"]["totalAmount"]) == 2000.0


def test_extend_with_custom_rate_higher_and_lower(client: TestClient) -> None:
    r_high = client.post(
        "/api/rooms",
        json={"number": "2051", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    r_low = client.post(
        "/api/rooms",
        json={"number": "2052", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    today = date.today()
    d1 = today + timedelta(days=1)
    d3 = today + timedelta(days=3)

    # Higher custom rate: 1n @ 2000 + 2n @ 2500 = 7000
    c_high = _create_walk_in(
        client,
        room_id=r_high["id"],
        guest_name="Custom High",
        guest_phone="9876502051",
        check_in=today,
        check_out=d1,
    )
    ext_high = client.post(
        f"/api/bookings/{c_high['booking']['id']}/extend",
        json={
            "newCheckOutDate": d3.isoformat(),
            "newCheckOutTime": "11:00",
            "customRatePerNight": 2500,
            "reason": "Peak weekend rate",
        },
    )
    assert ext_high.status_code == 200, ext_high.text
    b_high = ext_high.json()["bill"]
    assert b_high["nights"] == 3
    assert float(b_high["totalAmount"]) == 7000.0
    assert any(
        "Custom extension rate (2n)" in c["description"] and float(c["amount"]) == 1000.0
        for c in b_high["extraCharges"]
    )
    assert round(float(b_high["taxableAmount"]) + float(b_high["taxAmount"]), 2) == 7000.0

    # Lower custom rate: 1n @ 2000 + 2n @ 1500 = 5000 (discount 1000)
    c_low = _create_walk_in(
        client,
        room_id=r_low["id"],
        guest_name="Custom Low",
        guest_phone="9876502052",
        check_in=today,
        check_out=d1,
    )
    ext_low = client.post(
        f"/api/bookings/{c_low['booking']['id']}/extend",
        json={
            "newCheckOutDate": d3.isoformat(),
            "newCheckOutTime": "11:00",
            "customRatePerNight": 1500,
            "reason": "Loyalty discount rate",
        },
    )
    assert ext_low.status_code == 200, ext_low.text
    b_low = ext_low.json()["bill"]
    assert b_low["nights"] == 3
    assert float(b_low["discount"]) == 1000.0
    assert float(b_low["totalAmount"]) == 5000.0
    assert round(float(b_low["taxableAmount"]) + float(b_low["taxAmount"]), 2) == 5000.0


def test_extend_non_bill_ignores_custom_rate(client: TestClient) -> None:
    room = client.post(
        "/api/rooms",
        json={"number": "2053", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    today = date.today()
    created = _create_walk_in(
        client,
        room_id=room["id"],
        guest_name="Owner Custom",
        guest_phone="9876502053",
        check_in=today,
        check_out=today + timedelta(days=1),
        booking_type="non_bill",
    )
    ext = client.post(
        f"/api/bookings/{created['booking']['id']}/extend",
        json={
            "newCheckOutDate": (today + timedelta(days=2)).isoformat(),
            "newCheckOutTime": "11:00",
            "customRatePerNight": 3000,
        },
    )
    assert ext.status_code == 200, ext.text
    bill = ext.json()["bill"]
    assert float(bill["totalAmount"]) == 0.0
    assert float(bill["taxRate"]) == 0.0
    assert float(bill["taxAmount"]) == 0.0


def test_edit_checked_out_bill_updates_guest_rate_and_nights(client: TestClient) -> None:
    room = client.post(
        "/api/rooms",
        json={"number": "2060", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    today = date.today()
    created = _create_walk_in(
        client,
        room_id=room["id"],
        guest_name="Old Name",
        guest_phone="9876502060",
        check_in=today,
        check_out=today + timedelta(days=1),
    )
    booking_id = created["booking"]["id"]

    co = client.post(
        f"/api/bookings/{booking_id}/check-out",
        json={
            "actualCheckOutDate": today.isoformat(),
            "actualCheckOutTime": "10:00",
            "extraAmount": 0,
        },
    )
    assert co.status_code == 200, co.text

    # Edit bill AFTER check-out: update guest details, rate, nights, extra charge, discount, GST
    upd = client.put(
        f"/api/bookings/{booking_id}/bill",
        json={
            "extraCharges": [{"description": "Laundry", "amount": 200}],
            "discount": 100,
            "taxRate": 12,
            "paymentStatus": "unpaid",  # checked-out bills must remain paid in full
            "placeOfSupply": "Karnataka",
            "roomPricePerNight": 2500,
            "nights": 2,
            "guestName": "Updated Guest",
            "guestPhone": "9876502061",
            "guestAddress": "12 MG Road, Bengaluru",
            "guestGstin": "29abcde1234f1z5",
        },
    )
    assert upd.status_code == 200, upd.text
    bill = upd.json()
    # 2 * 2500 + 200 - 100 = 5100
    assert bill["nights"] == 2
    assert float(bill["roomPricePerNight"]) == 2500.0
    assert float(bill["roomSubtotal"]) == 5000.0
    assert float(bill["extraChargesTotal"]) == 200.0
    assert float(bill["discount"]) == 100.0
    assert float(bill["totalAmount"]) == 5100.0
    assert float(bill["amountReceived"]) == 5100.0
    assert float(bill["balance"]) == 0.0
    assert bill["paymentStatus"] == "paid"
    assert float(bill["taxRate"]) == 12.0
    assert float(bill["cgstAmount"]) == float(bill["sgstAmount"])
    assert round(float(bill["taxableAmount"]) + float(bill["taxAmount"]), 2) == 5100.0
    assert bill["placeOfSupply"] == "Karnataka"
    assert bill["guestName"] == "Updated Guest"
    assert bill["guestPhone"] == "+919876502061"
    assert bill["guestAddress"] == "12 MG Road, Bengaluru"
    assert bill["guestGstin"] == "29ABCDE1234F1Z5"

    # Verify persisted via GET
    fetched = client.get(f"/api/bookings/{booking_id}/bill")
    assert fetched.status_code == 200, fetched.text
    f_bill = fetched.json()
    assert f_bill["guestName"] == "Updated Guest"
    assert f_bill["guestGstin"] == "29ABCDE1234F1Z5"
    assert float(f_bill["totalAmount"]) == 5100.0
    assert f_bill["paymentStatus"] == "paid"
    assert f_bill["roomStayHistory"] == []


def test_bill_room_stay_history_multi_room_partial_change(client: TestClient) -> None:
    r1 = client.post(
        "/api/rooms",
        json={"number": "3001", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    r2 = client.post(
        "/api/rooms",
        json={"number": "3002", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    r3 = client.post(
        "/api/rooms",
        json={"number": "3003", "type": "3 Bedroom", "pricePerNight": "2500"},
    ).json()
    today = date.today()
    d1 = today + timedelta(days=1)
    d3 = today + timedelta(days=3)
    d4 = today + timedelta(days=4)

    created = client.post(
        "/api/bookings",
        json={
            "guestName": "Group Stay",
            "guestPhone": "9876503001",
            "roomIds": [r1["id"], r2["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": d1.isoformat(),
            "bookingType": "billing",
        },
    )
    assert created.status_code == 201, created.text
    booking_id = created.json()["booking"]["id"]

    # First extend: keep 3001, swap 3002 -> 3003 for d1..d3
    ext1 = client.post(
        f"/api/bookings/{booking_id}/extend",
        json={
            "newCheckOutDate": d3.isoformat(),
            "newCheckOutTime": "11:00",
            "newRoomIds": [r1["id"], r3["id"]],
            "reason": "3002 reserved, moved to 3003",
        },
    )
    assert ext1.status_code == 200, ext1.text

    # Second extend: same rooms (3001, 3003) for d3..d4
    ext2 = client.post(
        f"/api/bookings/{booking_id}/extend",
        json={
            "newCheckOutDate": d4.isoformat(),
            "newCheckOutTime": "11:00",
            "newRoomIds": [r1["id"], r3["id"]],
        },
    )
    assert ext2.status_code == 200, ext2.text

    fetched = client.get(f"/api/bookings/{booking_id}/bill")
    assert fetched.status_code == 200, fetched.text
    history = fetched.json()["roomStayHistory"]
    assert history == [
        {
            "roomNumber": "3001",
            "checkInDate": today.isoformat(),
            "checkOutDate": d4.isoformat(),
            "nights": 4,
        },
        {
            "roomNumber": "3002",
            "checkInDate": today.isoformat(),
            "checkOutDate": d1.isoformat(),
            "nights": 1,
        },
        {
            "roomNumber": "3003",
            "checkInDate": d1.isoformat(),
            "checkOutDate": d4.isoformat(),
            "nights": 3,
        },
    ]
