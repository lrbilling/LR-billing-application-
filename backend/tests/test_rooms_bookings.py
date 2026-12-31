from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.services.money import paise_to_rupees, rupees_to_paise


def _create_room(client: TestClient, number: str = "101", room_type: str = "2 Bedroom", price: str = "2200"):
    res = client.post(
        "/api/rooms",
        json={"number": number, "type": room_type, "pricePerNight": price, "floor": "1st Floor"},
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_money_helpers_reject_floats():
    with pytest.raises(TypeError):
        rupees_to_paise(2200.5)  # type: ignore[arg-type]

    assert rupees_to_paise("2200") == 220000
    assert rupees_to_paise(Decimal("2095.24")) == 209524
    assert paise_to_rupees(5238) == Decimal("52.38")


def test_room_crud_and_validation(client: TestClient):
    room = _create_room(client, number="1203", price="2200")
    assert room["number"] == "1203"
    assert room["pricePerNight"] == "2200.00"
    assert room["status"] == "available"

    # Duplicate room number rejected
    dup = client.post("/api/rooms", json={"number": "1203", "type": "2 Bedroom", "pricePerNight": "2500"})
    assert dup.status_code == 409

    # Update price & notes
    upd = client.put(
        f"/api/rooms/{room['id']}",
        json={"number": "1203", "type": "2 Bedroom", "pricePerNight": "2400", "notes": "Updated"},
    )
    assert upd.status_code == 200
    assert upd.json()["pricePerNight"] == "2400.00"
    assert upd.json()["type"] == "2 Bedroom"

    # List returns room
    listed = client.get("/api/rooms")
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    # Delete unused room works
    deleted = client.delete(f"/api/rooms/{room['id']}")
    assert deleted.status_code == 204
    assert client.get("/api/rooms").json() == []


def test_booking_no_overlap_and_same_day_turnaround_allowed(client: TestClient):
    room = _create_room(client, number="103", price="2600")
    today = date.today()
    d1 = today.isoformat()
    d3 = (today + timedelta(days=2)).isoformat()
    d5 = (today + timedelta(days=4)).isoformat()

    # Create first booking: [today, today+2)
    b1 = client.post(
        "/api/bookings",
        json={
            "guestName": "Arjun Mehta",
            "guestPhone": "9876543210",
            "guestAddress": "Bengaluru",
            "idChecked": True,
            "roomId": room["id"],
            "checkInDate": d1,
            "checkOutDate": d3,
        },
    )
    assert b1.status_code == 201, b1.text
    b1_data = b1.json()["booking"]
    assert b1_data["pricePerNight"] == "2600.00"

    # Walk-in immediately occupies the room for today
    rooms_now = client.get("/api/rooms").json()
    assert rooms_now[0]["status"] == "occupied"

    # Overlapping booking rejected: [today, today+2) overlaps [today, today+2)
    overlap = client.post(
        "/api/bookings",
        json={
            "guestName": "Overlap Guest",
            "guestPhone": "9999988888",
            "idChecked": False,
            "roomId": room["id"],
            "checkInDate": d1,
            "checkOutDate": d3,
        },
    )
    assert overlap.status_code == 409

    # Same-day check-out (d3) and new check-in (d3) MUST be allowed: [d3, d5)
    # Future stay uses Phone Reservation (walk-ins require checkInDate == today IST)
    b2 = client.post(
        "/api/reservations",
        json={
            "guestName": "Ananya Iyer",
            "guestPhone": "9840098765",
            "roomType": "2 Bedroom",
            "numRooms": 1,
            "agreedTotal": "5200",
            "checkInDate": d3,
            "checkOutDate": d5,
        },
    )
    assert b2.status_code == 201, b2.text

    # Availability query for [d3, d5): free room 103 is still listed (never hidden!),
    # while reservation b2 holds 1 room so selectableCount == 0.
    avail = client.get(
        "/api/rooms/available",
        params={"checkInDate": d3, "checkOutDate": d5, "includeMeta": "true"},
    )
    assert avail.status_code == 200
    avail_data = avail.json()
    assert len(avail_data["rooms"]) == 1
    assert avail_data["byType"][0]["heldForReservations"] == 1
    assert avail_data["byType"][0]["selectableCount"] == 0

    # Excluding booking b2 releases its hold so selectableCount becomes 1
    avail_self = client.get(
        "/api/rooms/available",
        params={
            "checkInDate": d3,
            "checkOutDate": d5,
            "excludeBookingId": b2.json()["id"],
            "includeMeta": "true",
        },
    ).json()
    assert len(avail_self["rooms"]) == 1
    assert avail_self["byType"][0]["heldForReservations"] == 0
    assert avail_self["byType"][0]["selectableCount"] == 1

    # Room with bookings cannot be deleted
    del_room = client.delete(f"/api/rooms/{room['id']}")
    assert del_room.status_code == 409


def test_returning_guest_phone_lookup(client: TestClient):
    room = _create_room(client, number="101", price="1800")
    today = date.today()

    client.post(
        "/api/bookings",
        json={
            "guestName": "Sneha Kulkarni",
            "guestPhone": "+91 9820112233",
            "guestAddress": "Pune, Maharashtra",
            "idChecked": True,
            "roomId": room["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": (today + timedelta(days=1)).isoformat(),
        },
    )

    found = client.get("/api/guests/lookup", params={"phone": "919820112233"})
    assert found.status_code == 200
    assert found.json()["name"] == "Sneha Kulkarni"
    assert found.json()["address"] == "Pune, Maharashtra"

    missing = client.get("/api/guests/lookup", params={"phone": "9000000000"})
    assert missing.status_code == 200
    assert missing.json() is None


def test_edit_dates_lifecycle_and_cancel_frees_room(client: TestClient):
    room = _create_room(client, number="201", price="3600")
    today = date.today()
    d1 = today.isoformat()
    d2 = (today + timedelta(days=1)).isoformat()
    d3 = (today + timedelta(days=2)).isoformat()

    created = client.post(
        "/api/bookings",
        json={
            "guestName": "Vikram Reddy",
            "guestPhone": "9949012345",
            "idChecked": True,
            "roomId": room["id"],
            "checkInDate": d1,
            "checkOutDate": d2,
        },
    ).json()["booking"]

    # Extend stay from 1 night to 2 nights
    extended = client.put(
        f"/api/bookings/{created['id']}/dates",
        json={"checkInDate": d1, "checkOutDate": d3},
    )
    assert extended.status_code == 200
    assert extended.json()["booking"]["checkOutDate"] == d3

    # Editing room price afterwards does NOT change existing booking price snapshot
    client.put(
        f"/api/rooms/{room['id']}",
        json={"number": "201", "type": "2 Bedroom", "pricePerNight": "4000"},
    )
    fetched = client.get(f"/api/bookings/{created['id']}").json()
    assert fetched["pricePerNight"] == "3600.00"

    # Walk-in is already checked_in so derived room status is occupied
    assert created["status"] == "checked_in"
    assert client.get("/api/rooms").json()[0]["status"] == "occupied"

    # Cancel requires reason and frees room immediately
    assert client.post(f"/api/bookings/{created['id']}/cancel", json={"reason": ""}).status_code == 422
    cancelled = client.post(
        f"/api/bookings/{created['id']}/cancel",
        json={"reason": "Guest changed plans"},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["cancellationReason"] == "Guest changed plans"
    assert client.get("/api/rooms").json()[0]["status"] == "available"

    # New booking can now take the exact same dates
    rebook = client.post(
        "/api/bookings",
        json={
            "guestName": "Rohan Desai",
            "guestPhone": "9898123456",
            "idChecked": False,
            "roomId": room["id"],
            "checkInDate": d1,
            "checkOutDate": d3,
        },
    )
    assert rebook.status_code == 201
    # Walk-in starts checked_in -> check-out
    rb_id = rebook.json()["booking"]["id"]
    assert rebook.json()["booking"]["status"] == "checked_in"
    assert client.post(f"/api/bookings/{rb_id}/check-out").status_code == 200
    # Completed stays cannot be cancelled
    assert (
        client.post(f"/api/bookings/{rb_id}/cancel", json={"reason": "Too late"}).status_code
        == 400
    )


def test_new_booking_fields_phone_validation_and_admin_sources(
    client: TestClient,
    staff_client: TestClient,
):
    room = _create_room(client, number="205", price="2200")
    today = date.today()

    # Invalid local mobile (9 digits without country code) rejected
    bad_local = client.post(
        "/api/bookings",
        json={
            "guestName": "Bad Phone",
            "guestPhone": "987654321",
            "roomId": room["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": (today + timedelta(days=1)).isoformat(),
        },
    )
    assert bad_local.status_code == 422

    # Walk-in bookings are always stored as direct "Walk-in" (no website dropdown).
    walkin_ok = client.post(
        "/api/bookings",
        json={
            "guestName": "Other Guest",
            "guestPhone": "9876543210",
            "roomId": room["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": (today + timedelta(days=1)).isoformat(),
            "bookedThrough": "Other",
            "bookedThroughOther": "",
        },
    )
    assert walkin_ok.status_code == 201, walkin_ok.text
    assert walkin_ok.json()["booking"]["bookedThrough"] == "Walk-in"
    assert walkin_ok.json()["booking"]["bookedThroughOther"] is None

    # Reservation booked through 'Other' without text rejected (400)
    bad_res_other = client.post(
        "/api/reservations",
        json={
            "guestName": "Other Res Guest",
            "guestPhone": "9876543211",
            "checkInDate": (today + timedelta(days=5)).isoformat(),
            "checkOutDate": (today + timedelta(days=6)).isoformat(),
            "roomType": "2 Bedroom",
            "numRooms": 1,
            "agreedTotal": "2200",
            "bookedThrough": "Other",
            "bookedThroughOther": "",
        },
    )
    assert bad_res_other.status_code == 400

    # Reservation stores chosen OTA / Other source cleanly
    res_other = client.post(
        "/api/reservations",
        json={
            "guestName": "Sarah Res",
            "guestPhone": "+44 7911123456",
            "checkInDate": (today + timedelta(days=7)).isoformat(),
            "checkOutDate": (today + timedelta(days=9)).isoformat(),
            "roomType": "2 Bedroom",
            "numRooms": 1,
            "agreedTotal": "4400",
            "bookedThrough": "Other",
            "bookedThroughOther": "Corporate Referral",
        },
    )
    assert res_other.status_code == 201, res_other.text
    assert res_other.json()["bookedThrough"] == "Other"
    assert res_other.json()["bookedThroughOther"] == "Corporate Referral"

    # Foreign guest walk-in with all fields accepted (stored as Walk-in)
    room2 = _create_room(client, number="206", price="2200")
    ok = client.post(
        "/api/bookings",
        json={
            "bookingDate": (today - timedelta(days=2)).isoformat(),
            "guestName": "Sarah Jenkins",
            "guestPhone": "+44 7911123456",
            "guestAddress": "London, UK",
            "numPersons": 3,
            "idChecked": True,
            "roomId": room2["id"],
            "checkInDate": today.isoformat(),
            "checkInTime": "14:30",
            "checkOutDate": (today + timedelta(days=2)).isoformat(),
            "checkOutTime": "10:00",
        },
    )
    assert ok.status_code == 201, ok.text
    bk = ok.json()["booking"]
    bill = ok.json()["bill"]
    assert bk["numPersons"] == 3
    assert bk["numDays"] == 2
    assert bk["checkInTime"] == "14:30"
    assert bk["checkOutTime"] == "10:00"
    assert bk["bookedThrough"] == "Walk-in"
    assert bk["bookedThroughOther"] is None
    assert bk["billNumber"] == bill["invoiceNumber"]
    assert bill["numPersons"] == 3
    assert bill["bookedThrough"] == "Walk-in"

    # Admin edits bookingSources; Staff blocked (403)
    settings_data = client.get("/api/settings").json()
    settings_data["bookingSources"] = ["Walk-in", "Expedia", "Direct Phone"]
    assert staff_client.put("/api/settings", json=settings_data).status_code == 403
    upd_s = client.put("/api/settings", json=settings_data)
    assert upd_s.status_code == 200
    assert "Expedia" in upd_s.json()["bookingSources"]
    assert "Other" in upd_s.json()["bookingSources"]  # Always preserved
