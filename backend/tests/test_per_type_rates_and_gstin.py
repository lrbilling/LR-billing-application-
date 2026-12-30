"""Tests for dynamic per-room-type custom nightly rates and optional Customer GST ID (GSTIN)."""

from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.services.room_seed import seed_real_rooms
from app.services.time_ist import today_ist


def test_per_room_type_custom_rates_and_optional_gstin(client: TestClient, db_session: Session):
    seed_real_rooms(db_session)
    today = today_ist()
    d2 = today + timedelta(days=2)
    rooms = {r["number"]: r for r in client.get("/api/rooms").json()}

    # 1. Book 1x 2 Bedroom (1001) @ ₹2,300/night + 1x 3 Bedroom (1101) @ ₹3,100/night for 2 nights
    #    Total/night = ₹5,400 -> 2 nights = ₹10,800. Also provide Customer GSTIN.
    res = client.post(
        "/api/bookings",
        json={
            "guestName": "Acme Corp Guest",
            "guestPhone": "9840066001",
            "guestAddress": "Chennai",
            "guestGstin": "33abcde1234f1z5",
            "roomIds": [rooms["1001"]["id"], rooms["1101"]["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": d2.isoformat(),
            "pricePerNightByType": {
                "2 Bedroom": 2300,
                "3 Bedroom": 3100,
            },
        },
    )
    assert res.status_code == 201, res.text
    bk = res.json()["booking"]
    bill = res.json()["bill"]

    assert bk["pricePerNight"] == "5400.00"
    assert bill["roomSubtotal"] == "10800.00"
    assert bill["totalAmount"] == "10800.00"
    assert bk["guestGstin"] == "33ABCDE1234F1Z5"
    assert bill["guestGstin"] == "33ABCDE1234F1Z5"

    # Returning guest lookup also returns saved GSTIN
    lookup = client.get("/api/guests/lookup?phone=9840066001")
    assert lookup.status_code == 200
    assert lookup.json()["gstin"] == "33ABCDE1234F1Z5"

    # 2. Booking without GSTIN works normally (optional)
    res2 = client.post(
        "/api/bookings",
        json={
            "guestName": "Walk In No GSTIN",
            "guestPhone": "9840066002",
            "roomIds": [rooms["1002"]["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": (today + timedelta(days=1)).isoformat(),
        },
    )
    assert res2.status_code == 201, res2.text
    assert res2.json()["booking"]["guestGstin"] is None
    assert res2.json()["bill"]["guestGstin"] is None
