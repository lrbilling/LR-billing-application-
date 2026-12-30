from datetime import date, timedelta

from app.models import Guest
from app.services.room_seed import seed_real_rooms
from app.services.time_ist import today_ist


def test_old_indian_record_new_indian_foreign_pasted_invalid_and_shared_plus1(
    client, db_session
):
    seed_real_rooms(db_session)
    today = today_ist()
    tomorrow = today + timedelta(days=1)
    rooms = {r["number"]: r for r in client.get("/api/rooms").json()}

    # 1. Seed an OLD 10-digit Indian record (no country code)
    old_guest = Guest(
        id="guest-old-in",
        name="Old Indian Guest",
        phone="9876543210",
        phone_digits="9876543210",
        address="Kanchipuram",
        created_at=date(2025, 6, 1),
    )
    db_session.add(old_guest)
    db_session.commit()

    # Lookup works with BOTH old 10-digit AND new +91 E.164 format
    assert client.get("/api/guests/lookup", params={"phone": "9876543210"}).json()["id"] == "guest-old-in"
    assert client.get("/api/guests/lookup", params={"phone": "+919876543210"}).json()["id"] == "guest-old-in"

    # Autocomplete while typing matches both formats
    assert any(g["id"] == "guest-old-in" for g in client.get("/api/guests", params={"q": "9876"}).json())
    assert any(g["id"] == "guest-old-in" for g in client.get("/api/guests", params={"q": "+919876"}).json())

    # Booking with +919876543210 MUST reuse existing guest (no duplicate) & keep old record intact
    bk_old = client.post(
        "/api/bookings",
        json={
            "guestName": "Old Indian Guest",
            "guestPhone": "+919876543210",
            "roomIds": [rooms["1001"]["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": tomorrow.isoformat(),
        },
    )
    assert bk_old.status_code == 201, bk_old.text
    assert bk_old.json()["booking"]["guestId"] == "guest-old-in"
    assert len(client.get("/api/guests").json()) == 1
    assert db_session.get(Guest, "guest-old-in").phone == "9876543210"  # Not rewritten!

    # 2. New Indian number saved in E.164 international format
    bk_in = client.post(
        "/api/bookings",
        json={
            "guestName": "New Indian Guest",
            "guestPhone": "9840011223",
            "roomIds": [rooms["1002"]["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": tomorrow.isoformat(),
        },
    )
    assert bk_in.status_code == 201, bk_in.text
    assert bk_in.json()["booking"]["guestPhone"] == "+919840011223"
    assert any(g["phone"] == "+919840011223" for g in client.get("/api/guests", params={"q": "9840"}).json())

    # 3. Foreign number (UK) & 4. Pasted +number with spaces/dashes
    bk_uk = client.post(
        "/api/bookings",
        json={
            "guestName": "UK Guest",
            "guestPhone": "+44 7911 123-456",
            "roomIds": [rooms["1003"]["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": tomorrow.isoformat(),
        },
    )
    assert bk_uk.status_code == 201, bk_uk.text
    assert bk_uk.json()["booking"]["guestPhone"] == "+447911123456"
    assert client.get("/api/guests/lookup", params={"phone": "+447911123456"}).json()["name"] == "UK Guest"

    # 5. Invalid numbers rejected server-side (422)
    for bad in ("+9112345", "12345", "+44123", "+910000000000"):
        resp = client.post(
            "/api/reservations",
            json={
                "guestName": "Bad Phone",
                "guestPhone": bad,
                "checkInDate": tomorrow.isoformat(),
                "checkOutDate": (tomorrow + timedelta(days=1)).isoformat(),
                "roomType": "2 Bedroom",
                "numRooms": 1,
                "agreedTotal": 2000,
            },
        )
        assert resp.status_code == 422, f"Expected 422 for {bad}, got {resp.status_code}: {resp.text}"

    # 6. Two countries sharing +1 (US vs Canada) both validate and save distinctly
    us = client.post(
        "/api/reservations",
        json={
            "guestName": "US Guest",
            "guestPhone": "+1 212 555 0100",
            "checkInDate": tomorrow.isoformat(),
            "checkOutDate": (tomorrow + timedelta(days=1)).isoformat(),
            "roomType": "2 Bedroom",
            "numRooms": 1,
            "agreedTotal": 2000,
        },
    )
    ca = client.post(
        "/api/reservations",
        json={
            "guestName": "Canada Guest",
            "guestPhone": "+1 416 555 0100",
            "checkInDate": tomorrow.isoformat(),
            "checkOutDate": (tomorrow + timedelta(days=1)).isoformat(),
            "roomType": "2 Bedroom",
            "numRooms": 1,
            "agreedTotal": 2000,
        },
    )
    assert us.status_code == 201, us.text
    assert ca.status_code == 201, ca.text
    assert us.json()["guestPhone"] == "+12125550100"
    assert ca.json()["guestPhone"] == "+14165550100"
    assert us.json()["guestId"] != ca.json()["guestId"]
