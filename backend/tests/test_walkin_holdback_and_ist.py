from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Booking, BookingRoom, Guest, Room
from app.services.time_ist import now_ist, today_ist


def _mk_room(client: TestClient, number: str, room_type: str = "2 Bedroom", price: str = "2600"):
    r = client.post(
        "/api/rooms",
        json={"number": number, "type": room_type, "pricePerNight": price},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_ist_past_date_rules_and_boundary(client: TestClient, db_session: Session):
    room = _mk_room(client, "101", "2 Bedroom", "1800")
    today = today_ist()
    yesterday = (today - timedelta(days=1)).isoformat()
    tomorrow = (today + timedelta(days=1)).isoformat()
    day_after = (today + timedelta(days=2)).isoformat()

    # 1. Past reservation blocked (400)
    assert (
        client.post(
            "/api/reservations",
            json={
                "guestName": "Past Res",
                "guestPhone": "9811000001",
                "checkInDate": yesterday,
                "checkOutDate": tomorrow,
                "numRooms": 1,
                "roomType": "2 Bedroom",
                "agreedTotal": "1800",
            },
        ).status_code
        == 400
    )

    # 2. Walk-in with past OR future check-in blocked (400)
    for bad_in, bad_out in [(yesterday, today.isoformat()), (tomorrow, day_after)]:
        assert (
            client.post(
                "/api/bookings",
                json={
                    "guestName": "Bad Walkin",
                    "guestPhone": "9811000002",
                    "roomIds": [room["id"]],
                    "checkInDate": bad_in,
                    "checkOutDate": bad_out,
                },
            ).status_code
            == 400
        )

    # 3. Walk-in with check-out <= check-in blocked (400)
    assert (
        client.post(
            "/api/bookings",
            json={
                "guestName": "Zero Night",
                "guestPhone": "9811000003",
                "roomIds": [room["id"]],
                "checkInDate": today.isoformat(),
                "checkOutDate": today.isoformat(),
            },
        ).status_code
        == 400
    )

    # 4. IST boundary: 2027-01-10 19:00 UTC is ALREADY 2027-01-11 00:30 IST!
    ist_tz = now_ist().tzinfo
    ist_value = datetime(2027, 1, 10, 19, 0, tzinfo=timezone.utc).astimezone(ist_tz)
    with patch("app.services.time_ist.datetime") as mock_dt:
        mock_dt.now.return_value = ist_value
        assert today_ist().isoformat() == "2027-01-11"

    # 5. Existing past record stays viewable AND editable
    guest = Guest(
        id="g-past",
        name="Past Guest",
        phone="9811000099",
        phone_digits="9811000099",
        created_at=today - timedelta(days=10),
    )
    db_session.add(guest)
    past_res = Booking(
        id="bk-past-res",
        booking_code="BK-PAST",
        booking_date=today - timedelta(days=5),
        booking_mode="reservation",
        room_id=None,
        room_type="2 Bedroom",
        num_rooms=1,
        agreed_total_paise=180000,
        guest_id=guest.id,
        check_in_date=today - timedelta(days=3),
        check_out_date=today - timedelta(days=2),
        price_per_night_paise=180000,
        status="reserved",
    )
    db_session.add(past_res)
    db_session.commit()

    assert client.get(f"/api/bookings/{past_res.id}").status_code == 200
    edited = client.put(
        f"/api/reservations/{past_res.id}",
        json={
            "checkInDate": (today - timedelta(days=3)).isoformat(),
            "checkOutDate": (today - timedelta(days=1)).isoformat(),
            "numRooms": 1,
            "roomType": "2 Bedroom",
            "agreedTotal": "3600",
        },
    )
    assert edited.status_code == 200


def test_walkin_holdback_all_five_scenarios(client: TestClient, db_session: Session):
    """
    Covers all 5 required scenarios:
    1. No reservations (10 free -> shows 10)
    2. 2 reserved (10 free, 2 reserved on one night -> shows 8)
    3. All free rooms reserved (2 free, 2 reserved -> shows 0 & server blocks walk-in with 409)
    4. Reserved guest checking in (releases own held count so they get rooms)
    5. Same-day check-out & check-in on the same room
    """
    today = today_ist()
    d0 = today.isoformat()
    d1 = (today + timedelta(days=1)).isoformat()
    d2 = (today + timedelta(days=2)).isoformat()

    # Create 10 Double rooms
    doubles = [_mk_room(client, str(201 + i), "2 Bedroom", "2600") for i in range(10)]

    # --- Scenario 1: No reservations -> all 10 selectable ---
    meta1 = client.get(
        "/api/rooms/available",
        params={"checkInDate": d0, "checkOutDate": d2, "includeMeta": "true"},
    ).json()
    assert len(meta1["rooms"]) == 10
    assert meta1["byType"][0] == {
        "roomType": "2 Bedroom",
        "totalFree": 10,
        "maintenanceCount": 0,
        "heldForReservations": 0,
        "selectableCount": 10,
    }

    # --- Scenario 2: 2 unassigned reservations on night 2 (d1) -> hold back 2, show 8 ---
    r_hold = client.post(
        "/api/reservations",
        json={
            "guestName": "Hold Two",
            "guestPhone": "9822000001",
            "checkInDate": d1,
            "checkOutDate": d2,
            "numRooms": 2,
            "roomType": "2 Bedroom",
            "agreedTotal": "5200",
        },
    ).json()
    assert r_hold["roomIds"] == []  # Never assigns room numbers before check-in

    meta2 = client.get(
        "/api/rooms/available",
        params={"checkInDate": d0, "checkOutDate": d2, "includeMeta": "true"},
    ).json()
    # All 10 physically free rooms stay visible; selectableCount is 8
    assert len(meta2["rooms"]) == 10
    assert meta2["byType"][0] == {
        "roomType": "2 Bedroom",
        "totalFree": 10,
        "maintenanceCount": 0,
        "heldForReservations": 2,
        "selectableCount": 8,
    }

    # Server also blocks trying to walk-in 9 rooms (exceeds 8 available on d1!)
    assert (
        client.post(
            "/api/bookings",
            json={
                "guestName": "Too Many",
                "guestPhone": "9822000002",
                "roomIds": [r["id"] for r in doubles[:9]],
                "checkInDate": d0,
                "checkOutDate": d2,
            },
        ).status_code
        == 409
    )

    # --- Scenario 3: Occupy 8 rooms so 2 are physically free & all 2 are held by reservation ---
    ok_wi = client.post(
        "/api/bookings",
        json={
            "guestName": "Group Eight",
            "guestPhone": "9822000003",
            "roomIds": [r["id"] for r in doubles[:8]],
            "checkInDate": d0,
            "checkOutDate": d2,
        },
    )
    assert ok_wi.status_code == 201, ok_wi.text

    meta3 = client.get(
        "/api/rooms/available",
        params={"checkInDate": d0, "checkOutDate": d2, "includeMeta": "true"},
    ).json()
    # Both physically free rooms stay visible; selectableCount is 0
    assert len(meta3["rooms"]) == 2
    assert meta3["byType"][0] == {
        "roomType": "2 Bedroom",
        "totalFree": 2,
        "maintenanceCount": 0,
        "heldForReservations": 2,
        "selectableCount": 0,
    }

    # Server blocks walk-in for even 1 room on [d0, d2) because all 2 free are reserved
    assert (
        client.post(
            "/api/bookings",
            json={
                "guestName": "Blocked Walkin",
                "guestPhone": "9822000004",
                "roomIds": [doubles[8]["id"]],
                "checkInDate": d0,
                "checkOutDate": d2,
            },
        ).status_code
        == 409
    )

    # --- Scenario 4: Reserved guest checks in -> releases their own held count, gets 2 rooms! ---
    meta4 = client.get(
        "/api/rooms/available",
        params={
            "checkInDate": d1,
            "checkOutDate": d2,
            "excludeBookingId": r_hold["id"],
            "includeMeta": "true",
        },
    ).json()
    assert len(meta4["rooms"]) == 2
    assert meta4["byType"][0]["heldForReservations"] == 0
    assert meta4["byType"][0]["selectableCount"] == 2

    ci = client.post(
        f"/api/bookings/{r_hold['id']}/check-in",
        json={
            "guestName": "Hold Two",
            "guestPhone": "9822000001",
            "numPersons": 4,
            "idChecked": True,
            "roomIds": [doubles[8]["id"], doubles[9]["id"]],
            "checkInDate": d1,
            "checkInTime": "12:00",
            "checkOutDate": d2,
            "checkOutTime": "11:00",
            "bookedThrough": "Phone",
        },
    )
    assert ci.status_code == 200, ci.text
    assert set(ci.json()["roomNumbers"]) == {"209", "210"}

    # --- Scenario 5: Same-day check-out & check-in (Arun checked out Today on Room 101) ---
    s101 = _mk_room(client, "101", "2 Bedroom", "1800")
    g_arun = Guest(
        id="g-arun-turn",
        name="Arun Departing",
        phone="9822000099",
        phone_digits="9822000099",
        created_at=today - timedelta(days=2),
    )
    db_session.add(g_arun)
    bk_arun = Booking(
        id="bk-arun-turn",
        booking_code="BK-TURN",
        booking_date=today - timedelta(days=2),
        booking_mode="walk_in",
        room_id=s101["id"],
        room_type="2 Bedroom",
        num_rooms=1,
        guest_id=g_arun.id,
        check_in_date=today - timedelta(days=2),
        check_out_date=today,  # checks out Today!
        price_per_night_paise=180000,
        status="checked_in",
    )
    db_session.add(bk_arun)
    db_session.flush()
    db_session.add(
        BookingRoom(
            id="br-arun-turn",
            booking_id=bk_arun.id,
            room_id=s101["id"],
            price_per_night_paise=180000,
        )
    )
    db_session.commit()

    # Room 101 MUST be selectable for a walk-in starting Today!
    s_avail = client.get(
        "/api/rooms/available",
        params={"checkInDate": d0, "checkOutDate": d1},
    ).json()
    assert any(r["number"] == "101" for r in s_avail)
    assert (
        client.post(
            "/api/bookings",
            json={
                "guestName": "New Today",
                "guestPhone": "9822000088",
                "roomIds": [s101["id"]],
                "checkInDate": d0,
                "checkOutDate": d1,
            },
        ).status_code
        == 201
    )
