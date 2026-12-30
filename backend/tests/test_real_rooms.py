from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Room
from app.services.room_seed import seed_real_rooms
from app.services.time_ist import today_ist
from datetime import timedelta


def test_real_room_seed_counts_floors_and_idempotency(client: TestClient, db_session: Session):
    inserted_first = seed_real_rooms(db_session)
    assert inserted_first == 16

    # Re-running seed must NOT create duplicates
    assert seed_real_rooms(db_session) == 0

    rooms = client.get("/api/rooms").json()
    assert len(rooms) == 16

    # Split 4 Ground, 6 First, 6 Second
    by_floor: dict[str, list[str]] = {}
    by_type: dict[str, int] = {}
    for r in rooms:
        by_floor.setdefault(r["floor"], []).append(r["number"])
        by_type[r["type"]] = by_type.get(r["type"], 0) + 1

    assert by_floor["Ground floor"] == ["1001", "1002", "1003", "1004"]
    assert by_floor["First floor"] == ["1101", "1102", "1103", "1104", "1105", "1106"]
    assert by_floor["Second floor"] == ["1201", "1202", "1203", "1204", "1205", "1206"]
    assert by_type == {"2 Bedroom": 14, "3 Bedroom": 2}

    # Admin edits Room 1101 price; re-running seed MUST NOT overwrite edited price
    r1101 = next(r for r in rooms if r["number"] == "1101")
    assert r1101["pricePerNight"] == "2700.00"
    upd = client.put(
        f"/api/rooms/{r1101['id']}",
        json={
            "number": "1101",
            "type": "3 Bedroom",
            "pricePerNight": "3200",
            "floor": "First floor",
        },
    )
    assert upd.status_code == 200
    assert seed_real_rooms(db_session) == 0
    refetched = db_session.get(Room, r1101["id"])
    assert refetched is not None and refetched.price_per_night_paise == 320000

    # Old room types rejected (422)
    bad = client.post(
        "/api/rooms",
        json={"number": "9999", "type": "Deluxe", "pricePerNight": "2000"},
    )
    assert bad.status_code == 422


def test_real_room_availability_and_rate_override(client: TestClient, db_session: Session):
    seed_real_rooms(db_session)
    today = today_ist()
    d0 = today.isoformat()
    d1 = (today + timedelta(days=1)).isoformat()

    # Reserve both 3 Bedroom rooms
    res = client.post(
        "/api/reservations",
        json={
            "guestName": "Big Family",
            "guestPhone": "9811110001",
            "checkInDate": d0,
            "checkOutDate": d1,
            "numRooms": 2,
            "roomType": "3 Bedroom",
            "agreedTotal": "5400",
        },
    )
    assert res.status_code == 201

    # Calendar reports 14 available 2 Bedroom and 0 available 3 Bedroom
    cal = client.get("/api/availability/calendar", params={"startDate": d0, "endDate": d0}).json()
    by_t = {x["roomType"]: x for x in cal["days"][0]["byType"]}
    assert by_t["2 Bedroom"]["total"] == 14
    assert by_t["2 Bedroom"]["available"] == 14
    assert by_t["3 Bedroom"]["total"] == 2
    assert by_t["3 Bedroom"]["reserved"] == 2
    assert by_t["3 Bedroom"]["available"] == 0

    # High-demand walk-in rate override on 2 Bedroom room 1001 (₹2,000 base -> ₹2,500 override)
    wi = client.post(
        "/api/bookings",
        json={
            "guestName": "Peak Guest",
            "guestPhone": "9811110002",
            "roomIds": ["room-1001"],
            "checkInDate": d0,
            "checkOutDate": d1,
            "pricePerNightOverride": "2500",
        },
    )
    assert wi.status_code == 201, wi.text
    assert wi.json()["bill"]["totalAmount"] == "2500.00"
    assert wi.json()["booking"]["pricePerNight"] == "2500.00"
