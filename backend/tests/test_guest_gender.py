"""Tests for saving and returning guest gender on the guest profile."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient


def test_guest_profile_saves_returns_and_preserves_gender(client: TestClient) -> None:
    room = client.post(
        "/api/rooms",
        json={"number": "3001", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    today = date.today()
    t1 = (today + timedelta(days=1)).isoformat()

    # 1. Walk-in with gender='female' saves to guest profile
    created = client.post(
        "/api/bookings",
        json={
            "guestName": "Priya Nair",
            "guestPhone": "9876543299",
            "gender": "female",
            "roomId": room["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": t1,
        },
    )
    assert created.status_code == 201, created.text

    # 2. Both list/autocomplete and lookup return gender='female'
    listed = client.get("/api/guests?q=43299").json()
    assert len(listed) == 1
    assert listed[0]["gender"] == "female"

    found = client.get("/api/guests/lookup?phone=%2B919876543299").json()
    assert found is not None
    assert found["gender"] == "female"

    # 3. Reservation (no gender passed) must NOT wipe saved gender
    res = client.post(
        "/api/reservations",
        json={
            "guestName": "Priya Nair",
            "guestPhone": "9876543299",
            "checkInDate": (today + timedelta(days=5)).isoformat(),
            "checkOutDate": (today + timedelta(days=6)).isoformat(),
            "roomType": "2 Bedroom",
            "numRooms": 1,
            "agreedTotal": "2000",
        },
    )
    assert res.status_code == 201, res.text
    found_after_res = client.get("/api/guests/lookup?phone=9876543299").json()
    assert found_after_res["gender"] == "female"

    # 4. Updating booking gender updates guest profile
    booking_id = created.json()["booking"]["id"]
    upd = client.put(
        f"/api/bookings/{booking_id}/dates",
        json={
            "checkInDate": today.isoformat(),
            "checkOutDate": t1,
            "gender": "other",
        },
    )
    assert upd.status_code == 200, upd.text
    assert client.get("/api/guests/lookup?phone=9876543299").json()["gender"] == "other"
