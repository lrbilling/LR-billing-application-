from datetime import timedelta

from app.services.room_seed import seed_real_rooms
from app.services.time_ist import today_ist


def test_front_desk_summary_reservation_walkin_and_checkin(client, db_session):
    """End-to-end check for Front Desk summary math, reservation, walk-in, and check-in."""
    seed_real_rooms(db_session)
    today = today_ist()
    tomorrow = today + timedelta(days=1)
    day_after = today + timedelta(days=2)

    # 1. Baseline summary numbers for today (16 real rooms: 14 x 2 Bedroom, 2 x 3 Bedroom)
    cal = client.get(f"/api/availability/calendar?startDate={today}&endDate={today}")
    assert cal.status_code == 200, cal.text
    day = cal.json()["days"][0]
    assert day["total"] == 16
    assert day["occupied"] == 0
    assert day["reserved"] == 0
    assert day["available"] == 16
    by_type = {item["roomType"]: item for item in day["byType"]}
    assert by_type["2 Bedroom"]["total"] == 14
    assert by_type["3 Bedroom"]["total"] == 2

    # 2. Create a phone Reservation arriving today (no room number assigned)
    res_resp = client.post(
        "/api/reservations",
        json={
            "guestName": "Anita Rao",
            "guestPhone": "9876543210",
            "checkInDate": today.isoformat(),
            "checkOutDate": day_after.isoformat(),
            "numRooms": 1,
            "roomType": "2 Bedroom",
            "agreedTotal": 4000,
            "advanceAmount": 1000,
            "advanceDate": today.isoformat(),
            "advanceMode": "upi",
        },
    )
    assert res_resp.status_code == 201, res_resp.text
    reservation = res_resp.json()
    assert reservation["status"] == "reserved"
    assert reservation["roomIds"] == []
    assert reservation["roomNumber"].startswith("Unassigned")

    # Summary immediately updates: reserved = 1, available = 15, total = 16
    cal = client.get(f"/api/availability/calendar?startDate={today}&endDate={today}")
    assert cal.status_code == 200
    day = cal.json()["days"][0]
    assert (day["total"], day["occupied"], day["reserved"], day["available"]) == (16, 0, 1, 15)
    by_type = {item["roomType"]: item for item in day["byType"]}
    assert by_type["2 Bedroom"]["reserved"] == 1
    assert by_type["2 Bedroom"]["available"] == 13

    # Walk-in selectable rooms hold back 1 room of 2 Bedroom for the reservation
    sel = client.get(
        f"/api/rooms/available?checkInDate={today}&checkOutDate={tomorrow}&includeMeta=true"
    )
    assert sel.status_code == 200, sel.text
    sel_data = sel.json()
    meta_by_type = {m["roomType"]: m for m in sel_data["byType"]}
    assert meta_by_type["2 Bedroom"]["totalFree"] == 14
    assert meta_by_type["2 Bedroom"]["heldForReservations"] == 1
    assert meta_by_type["2 Bedroom"]["selectableCount"] == 13

    # 3. Create a Walk-in today assigning a specific room (1001, 2 Bedroom)
    room_1001 = next(r for r in sel_data["rooms"] if r["number"] == "1001")
    walkin_resp = client.post(
        "/api/bookings",
        json={
            "guestName": "Vikram Nair",
            "guestPhone": "9123456789",
            "numPersons": 2,
            "idChecked": True,
            "roomIds": [room_1001["id"]],
            "checkInDate": today.isoformat(),
            "checkInTime": "12:00",
            "checkOutDate": tomorrow.isoformat(),
            "checkOutTime": "11:00",
            "bookedThrough": "Walk-in",
        },
    )
    assert walkin_resp.status_code == 201, walkin_resp.text
    walkin = walkin_resp.json()
    assert walkin["booking"]["status"] == "checked_in"
    assert walkin["booking"]["roomNumber"] == "1001"
    assert float(walkin["bill"]["totalAmount"]) == 2000.0

    # Summary: total=16, occupied=1, reserved=1, available=14
    cal = client.get(f"/api/availability/calendar?startDate={today}&endDate={today}")
    day = cal.json()["days"][0]
    assert (day["total"], day["occupied"], day["reserved"], day["available"]) == (16, 1, 1, 14)

    # 4. Check in the reservation (releases hold, assigns free room 1002)
    room_1002 = next(r for r in sel_data["rooms"] if r["number"] == "1002")
    checkin_resp = client.post(
        f"/api/bookings/{reservation['id']}/check-in",
        json={
            "guestName": "Anita Rao",
            "guestPhone": "9876543210",
            "roomIds": [room_1002["id"]],
            "checkInDate": today.isoformat(),
            "checkInTime": "12:00",
            "checkOutDate": day_after.isoformat(),
            "checkOutTime": "11:00",
            "numPersons": 2,
            "idChecked": True,
            "bookedThrough": "Phone",
        },
    )
    assert checkin_resp.status_code == 200, checkin_resp.text
    checked_in = checkin_resp.json()
    assert checked_in["status"] == "checked_in"
    assert checked_in["roomNumber"] == "1002"

    # Summary: total=16, occupied=2, reserved=0, available=14
    cal = client.get(f"/api/availability/calendar?startDate={today}&endDate={today}")
    day = cal.json()["days"][0]
    assert (day["total"], day["occupied"], day["reserved"], day["available"]) == (16, 2, 0, 14)

    # Check bill reflects the advance subtracted from balance due
    bill_resp = client.get(f"/api/bookings/{reservation['id']}/bill")
    assert bill_resp.status_code == 200, bill_resp.text
    bill = bill_resp.json()
    assert float(bill["amountReceived"]) == 1000.0
    assert float(bill["totalAmount"]) - float(bill["amountReceived"]) == 3000.0

    # Summary on future date after Vikram checks out (tomorrow): only Anita occupies a room
    cal_tmrw = client.get(f"/api/availability/calendar?startDate={tomorrow}&endDate={tomorrow}")
    tmrw = cal_tmrw.json()["days"][0]
    assert (tmrw["total"], tmrw["occupied"], tmrw["reserved"], tmrw["available"]) == (16, 1, 0, 15)
