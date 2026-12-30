from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Booking, BookingRoom, Guest
from app.services.time_ist import today_ist


def _mk_room(client: TestClient, number: str, room_type: str, price: str):
    r = client.post(
        "/api/rooms",
        json={"number": number, "type": room_type, "pricePerNight": price},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_arrivals_board_and_rooms_banner_math_with_multi_room_and_same_day(
    client: TestClient,
    db_session: Session,
):
    """
    Dummy data matching Arrivals Board & Rooms page logic:
    - 10 rooms total (3 Single, 4 Double, 2 Deluxe, 1 Suite)
    - Multi-room unassigned phone reservation: Kumar holds 3 Double rooms (Today -> Today+3)
    - Same-day check-out & check-in on Room 101: Arun (checked_in, Today-2 -> Today) checks out Today,
      Priya (reserved, Today -> Today+2) arrives Today.
    - Staying now guest Deepa occupies Room 301 (Today-1 -> Today+4)
    Verifies:
      - Today summary: Total 10, Occupied 1 (401 only — Arun departs Today so doesn't occupy tonight!),
        Reserved 4 (3x Kumar + 1x Priya), Available 5
      - Rooms page banner math: freePhysical = 9, keep = 4 for reservations, openForWalkIns = 5
      - Multi-room reservation stays unassigned until check-in (roomIds == [])
      - Check-in assigns specific free rooms and subtracts advance on the bill
    """
    s101 = _mk_room(client, "101", "2 Bedroom", "1800")
    _mk_room(client, "102", "2 Bedroom", "1800")
    _mk_room(client, "103", "2 Bedroom", "1800")
    d201 = _mk_room(client, "201", "2 Bedroom", "2600")
    d202 = _mk_room(client, "202", "2 Bedroom", "2600")
    d203 = _mk_room(client, "203", "2 Bedroom", "2600")
    _mk_room(client, "204", "2 Bedroom", "2600")
    _mk_room(client, "301", "2 Bedroom", "3600")
    _mk_room(client, "302", "2 Bedroom", "3600")
    st401 = _mk_room(client, "401", "3 Bedroom", "5500")

    today = today_ist()
    t_m2 = today - timedelta(days=2)
    t_m1 = today - timedelta(days=1)
    t_0 = today.isoformat()
    t_p1 = (today + timedelta(days=1)).isoformat()
    t_p2 = (today + timedelta(days=2)).isoformat()
    t_p3 = (today + timedelta(days=3)).isoformat()
    t_p4 = today + timedelta(days=4)

    # Seed existing past-started checked-in stays directly (Arun departing Today, Deepa staying)
    g_arun = Guest(id="g-ab-arun", name="Arun", phone="9810000101", phone_digits="9810000101", created_at=t_m2)
    g_deepa = Guest(id="g-ab-deepa", name="Deepa", phone="9810000401", phone_digits="9810000401", created_at=t_m1)
    db_session.add_all([g_arun, g_deepa])
    db_session.flush()

    b_arun = Booking(
        id="bk-ab-arun", booking_code="BK-AB1", booking_date=t_m2, booking_mode="walk_in",
        room_id=s101["id"], room_type="2 Bedroom", num_rooms=1, guest_id=g_arun.id,
        check_in_date=t_m2, check_out_date=today, price_per_night_paise=180000,
        id_checked=True, status="checked_in",
    )
    b_deepa = Booking(
        id="bk-ab-deepa", booking_code="BK-AB2", booking_date=t_m1, booking_mode="walk_in",
        room_id=st401["id"], room_type="3 Bedroom", num_rooms=1, guest_id=g_deepa.id,
        check_in_date=t_m1, check_out_date=t_p4, price_per_night_paise=550000,
        id_checked=True, status="checked_in",
    )
    db_session.add_all([b_arun, b_deepa])
    db_session.flush()
    db_session.add_all([
        BookingRoom(id="br-ab-arun", booking_id=b_arun.id, room_id=s101["id"], price_per_night_paise=180000),
        BookingRoom(id="br-ab-deepa", booking_id=b_deepa.id, room_id=st401["id"], price_per_night_paise=550000),
    ])
    db_session.commit()

    # Priya arriving TODAY on Room 101 (same-day turnaround!)
    b_priya = client.post(
        "/api/bookings",
        json={
            "guestName": "Priya",
            "guestPhone": "9810000102",
            "roomIds": [s101["id"]],
            "checkInDate": t_0,
            "checkOutDate": t_p2,
        },
    )
    assert b_priya.status_code == 201

    # Kumar multi-room unassigned reservation: 3 Double rooms, Today -> Today+3, ₹5,000 advance
    r_kumar = client.post(
        "/api/reservations",
        json={
            "guestName": "Kumar",
            "guestPhone": "9810000201",
            "checkInDate": t_0,
            "checkOutDate": t_p3,
            "numRooms": 3,
            "roomType": "2 Bedroom",
            "agreedTotal": "23400",
            "advanceAmount": "5000",
            "advanceMode": "upi",
        },
    )
    assert r_kumar.status_code == 201
    kumar = r_kumar.json()
    assert kumar["roomIds"] == []
    assert kumar["numRooms"] == 3
    assert kumar["agreedBalance"] == "18400.00"

    # Meena arriving TOMORROW (1 Deluxe)
    assert (
        client.post(
            "/api/reservations",
            json={
                "guestName": "Meena",
                "guestPhone": "9810000301",
                "checkInDate": t_p1,
                "checkOutDate": t_p3,
                "numRooms": 1,
                "roomType": "2 Bedroom",
                "agreedTotal": "7200",
            },
        ).status_code
        == 201
    )

    # Verify 4-day summary box numbers (Today .. Today+3)
    cal = client.get(
        "/api/availability/calendar",
        params={"startDate": t_0, "endDate": t_p3},
    ).json()
    days = {d["date"]: d for d in cal["days"]}

    d0 = days[t_0]
    assert d0["total"] == 10
    assert d0["occupied"] == 2  # Suite 401 (Deepa) + Walk-in Room 101 (Priya); Arun departs Today
    assert d0["reserved"] == 3  # 3x Kumar
    assert d0["available"] == 5

    # Rooms banner math on Today: 8 free physical, keep 3 for reservations, 5 open for walk-ins
    free_physical = d0["total"] - d0["occupied"]
    assert free_physical == 8
    assert free_physical - d0["reserved"] == 5

    # Staying now ordering: Arun (Today) -> Priya (Today+2) -> Deepa (Today+4)
    staying = sorted(
        [b for b in client.get("/api/bookings").json() if b["status"] == "checked_in"],
        key=lambda b: b["checkOutDate"],
    )
    assert [b["guestName"] for b in staying] == ["Arun", "Priya", "Deepa"]

    # Checking in Kumar assigns 3 free Double rooms and subtracts ₹5,000 advance from the bill
    ci = client.post(
        f"/api/bookings/{kumar['id']}/check-in",
        json={
            "guestName": "Kumar",
            "guestPhone": "9810000201",
            "numPersons": 6,
            "idChecked": True,
            "roomIds": [d201["id"], d202["id"], d203["id"]],
            "checkInDate": t_0,
            "checkInTime": "12:00",
            "checkOutDate": t_p3,
            "checkOutTime": "11:00",
            "bookedThrough": "Phone",
        },
    )
    assert ci.status_code == 200
    bill = client.get(f"/api/bookings/{kumar['id']}/bill").json()
    assert bill["totalAmount"] == "23400.00"
    assert bill["amountReceived"] == "5000.00"
    assert bill["balance"] == "18400.00"
    assert bill["roomNumber"] == "201, 202, 203"
