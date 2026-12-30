from datetime import date

from fastapi.testclient import TestClient


def _mk_room(client: TestClient, number: str, room_type: str, price: str):
    r = client.post(
        "/api/rooms",
        json={"number": number, "type": room_type, "pricePerNight": price},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_timeline_busy_week_multi_room_same_day_and_full_house(client: TestClient):
    """
    Dummy dataset covering:
    - Busy week crossing month/year boundary (2026-12-29 .. 2027-01-11, 14 days)
    - Multi-room unassigned phone reservations (e.g. "Kumar · 3 rooms")
    - Overlapping unassigned reservations (must NOT double-count or lose capacity)
    - Same-day check-out & check-in on Room 101
    - Full house on 2026-12-31 (0 Available across all room types)
    """
    # 6 rooms total: 2 Single, 3 Double, 1 Suite
    s101 = _mk_room(client, "101", "2 Bedroom", "1800")
    s102 = _mk_room(client, "102", "2 Bedroom", "1800")
    _mk_room(client, "103", "2 Bedroom", "2600")
    _mk_room(client, "104", "2 Bedroom", "2600")
    _mk_room(client, "105", "2 Bedroom", "2600")
    st301 = _mk_room(client, "301", "3 Bedroom", "5500")

    # 1. Same-day check-out & check-in on Room 101 (Arun 29->31, Priya 31->02)
    b_arun = client.post(
        "/api/bookings",
        json={
            "guestName": "Arun",
            "guestPhone": "9810000001",
            "roomIds": [s101["id"]],
            "checkInDate": "2026-12-29",
            "checkOutDate": "2026-12-31",
            "idChecked": True,
        },
    )
    assert b_arun.status_code == 201
    assert b_arun.json()["booking"]["status"] == "checked_in"

    b_priya = client.post(
        "/api/reservations",
        json={
            "guestName": "Priya",
            "guestPhone": "9810000002",
            "roomType": "2 Bedroom",
            "numRooms": 1,
            "agreedTotal": "3600",
            "checkInDate": "2026-12-31",
            "checkOutDate": "2027-01-02",
        },
    )
    assert b_priya.status_code == 201

    # 2. Single 102 reserved 2026-12-30 -> 2027-01-01
    assert (
        client.post(
            "/api/reservations",
            json={
                "guestName": "Sanjay",
                "guestPhone": "9810000003",
                "roomType": "2 Bedroom",
                "numRooms": 1,
                "agreedTotal": "3600",
                "checkInDate": "2026-12-30",
                "checkOutDate": "2027-01-01",
            },
        ).status_code
        == 201
    )

    # 3. Multi-room unassigned reservation: "Kumar · 3 rooms" (all 3 Double rooms) 30 Dec -> 01 Jan
    r_kumar = client.post(
        "/api/reservations",
        json={
            "guestName": "Kumar",
            "guestPhone": "9810000004",
            "checkInDate": "2026-12-30",
            "checkOutDate": "2027-01-01",
            "numRooms": 3,
            "roomType": "2 Bedroom",
            "agreedTotal": "15600",
            "advanceAmount": "5000",
            "advanceMode": "upi",
        },
    )
    assert r_kumar.status_code == 201
    assert r_kumar.json()["numRooms"] == 3
    assert r_kumar.json()["roomIds"] == []

    # Overlapping Double reservation on 2027-01-01 (checkout day of Kumar!) must succeed -> stacked lane in UI
    r_meena = client.post(
        "/api/reservations",
        json={
            "guestName": "Meena",
            "guestPhone": "9810000005",
            "checkInDate": "2027-01-01",
            "checkOutDate": "2027-01-03",
            "numRooms": 2,
            "roomType": "2 Bedroom",
            "agreedTotal": "10400",
        },
    )
    assert r_meena.status_code == 201

    # 4. Suite 301 occupied 2026-12-29 -> 2027-01-02 (completes FULL HOUSE on 2026-12-31!)
    b_deepa = client.post(
        "/api/bookings",
        json={
            "guestName": "Deepa",
            "guestPhone": "9810000006",
            "roomIds": [st301["id"]],
            "checkInDate": "2026-12-29",
            "checkOutDate": "2027-01-02",
        },
    )
    assert b_deepa.status_code == 201
    assert b_deepa.json()["booking"]["status"] == "checked_in"

    # 7-day range across year boundary
    cal7 = client.get(
        "/api/availability/calendar",
        params={"startDate": "2026-12-29", "endDate": "2027-01-04"},
    )
    assert cal7.status_code == 200
    assert len(cal7.json()["days"]) == 7

    # 14-day range across year boundary
    cal14 = client.get(
        "/api/availability/calendar",
        params={"startDate": "2026-12-29", "endDate": "2027-01-11"},
    )
    assert cal14.status_code == 200
    days_by_date = {d["date"]: d for d in cal14.json()["days"]}
    assert len(days_by_date) == 14

    # Verify FULL HOUSE on 2026-12-31: 6 total, 1 occupied (Suite 301), 5 reserved (101 Priya, 102 Sanjay, 3x Double Kumar), 0 available!
    nye = days_by_date["2026-12-31"]
    assert nye["total"] == 6
    assert nye["occupied"] == 1
    assert nye["reserved"] == 5
    assert nye["available"] == 0
    for t in nye["byType"]:
        assert t["available"] == 0

    # Verify 2026-12-30: 2 occupied (101 Arun, 301 Deepa), 4 reserved (102 Sanjay, 3x Double Kumar), 0 available
    d30 = days_by_date["2026-12-30"]
    assert d30["occupied"] == 2
    assert d30["reserved"] == 4
    assert d30["available"] == 0

    # Verify 2027-01-01: Kumar checked out (0 held by Kumar), Meena holds 2 Double, Priya holds 101, Deepa occupies 301
    jan1 = days_by_date["2027-01-01"]
    assert jan1["occupied"] == 1
    assert jan1["reserved"] == 3
    assert jan1["available"] == 2

    # Attempting to add ANY room on full house 2026-12-31 is rejected (409)
    assert (
        client.post(
            "/api/reservations",
            json={
                "guestName": "Waitlist",
                "guestPhone": "9810000099",
                "checkInDate": "2026-12-31",
                "checkOutDate": "2027-01-01",
                "numRooms": 1,
                "roomType": "2 Bedroom",
                "agreedTotal": "2600",
            },
        ).status_code
        == 409
    )

    # Validation check: endDate < startDate rejected (400)
    assert (
        client.get(
            "/api/availability/calendar",
            params={"startDate": "2027-01-05", "endDate": "2027-01-01"},
        ).status_code
        == 400
    )
    assert date.fromisoformat(cal14.json()["endDate"]) == date(2027, 1, 11)
