from datetime import timedelta

from app.services.room_seed import seed_real_rooms
from app.services.time_ist import today_ist


def test_16_rooms_6_occupied_multitype_reservation_shows_all_10_free_max_8_selectable(
    client, db_session
):
    """
    User-specified test case:
    - 16 real rooms (14 x 2 Bedroom, 2 x 3 Bedroom)
    - 6 occupied: 5 x 2 Bedroom (1001..1004, 1102) + 1 x 3 Bedroom (1101)
    - 1 unassigned reservation holding BOTH 1 x 2 Bedroom AND 1 x 3 Bedroom in ONE booking
    Verifies:
    - ALL 10 free rooms are returned (none hidden!)
    - Per-type and total limits: Free: 10, Reserved: 2, You can book: 8
    - Exceeding 2 Bedroom or 3 Bedroom limit is rejected on server (409) with exact message
    - Picking any allowed rooms (including highest room number 1206) succeeds
    - Checking in the multi-type reservation excludes its own counts
    """
    seed_real_rooms(db_session)
    today = today_ist()
    d2 = today + timedelta(days=2)
    d3 = today + timedelta(days=3)

    all_rooms = client.get("/api/rooms").json()
    assert len(all_rooms) == 16
    by_num = {r["number"]: r for r in all_rooms}

    # Occupy 6 rooms (5 x 2BR + 1 x 3BR) via a walk-in today -> today+2
    occ_ids = [by_num[n]["id"] for n in ("1001", "1002", "1003", "1004", "1102", "1101")]
    occ_resp = client.post(
        "/api/bookings",
        json={
            "guestName": "Group Occupied",
            "guestPhone": "9810000001",
            "numPersons": 12,
            "idChecked": True,
            "roomIds": occ_ids,
            "checkInDate": today.isoformat(),
            "checkOutDate": d2.isoformat(),
        },
    )
    assert occ_resp.status_code == 201, occ_resp.text

    # Single multi-type reservation: 1 x 2 Bedroom AND 1 x 3 Bedroom (unassigned!)
    res_resp = client.post(
        "/api/reservations",
        json={
            "guestName": "Multi Type Caller",
            "guestPhone": "9810000002",
            "checkInDate": today.isoformat(),
            "checkOutDate": d3.isoformat(),
            "roomCounts": [
                {"roomType": "2 Bedroom", "count": 1},
                {"roomType": "3 Bedroom", "count": 1},
            ],
            "agreedTotal": 9400,
            "advanceAmount": 2000,
            "advanceMode": "upi",
        },
    )
    assert res_resp.status_code == 201, res_resp.text
    multitype_res = res_resp.json()
    assert multitype_res["roomIds"] == []
    assert multitype_res["numRooms"] == 2
    assert "1× 2 Bedroom" in multitype_res["roomNumber"]
    assert "1× 3 Bedroom" in multitype_res["roomNumber"]
    counts_map = {x["roomType"]: x["count"] for x in multitype_res["roomCounts"]}
    assert counts_map == {"2 Bedroom": 1, "3 Bedroom": 1}

    # Room-level statuses: strictly Occupied or Free (available), never Reserved/Held!
    rooms_status = client.get("/api/rooms").json()
    assert len(rooms_status) == 16
    assert sum(1 for r in rooms_status if r["status"] == "occupied") == 6
    assert sum(1 for r in rooms_status if r["status"] == "available") == 10
    assert sum(1 for r in rooms_status if r["status"] not in ("occupied", "available")) == 0

    # Walk-in room picker for [today, today+2): MUST return ALL 10 free rooms!
    avail_resp = client.get(
        "/api/rooms/available",
        params={
            "checkInDate": today.isoformat(),
            "checkOutDate": d2.isoformat(),
            "includeMeta": "true",
        },
    )
    assert avail_resp.status_code == 200, avail_resp.text
    avail = avail_resp.json()
    free_nums = {r["number"] for r in avail["rooms"]}
    assert len(avail["rooms"]) == 10
    assert "1206" in free_nums  # Highest-numbered room must NOT be hidden!
    assert "1201" in free_nums  # Last 3 Bedroom room must still be listed!

    totals = avail["totals"]
    assert totals == {
        "totalFree": 10,
        "maintenanceCount": 0,
        "heldForReservations": 2,
        "selectableCount": 8,
    }

    meta = {m["roomType"]: m for m in avail["byType"]}
    assert meta["2 Bedroom"] == {
        "roomType": "2 Bedroom",
        "totalFree": 9,
        "maintenanceCount": 0,
        "heldForReservations": 1,
        "selectableCount": 8,
    }
    assert meta["3 Bedroom"] == {
        "roomType": "3 Bedroom",
        "totalFree": 1,
        "maintenanceCount": 0,
        "heldForReservations": 1,
        "selectableCount": 0,
    }

    # Server blocks selecting the reserved 3 Bedroom room with exact message
    blocked_3br = client.post(
        "/api/bookings",
        json={
            "guestName": "Over 3BR",
            "guestPhone": "9810000003",
            "roomIds": [by_num["1201"]["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": d2.isoformat(),
        },
    )
    assert blocked_3br.status_code == 409
    assert (
        blocked_3br.json()["detail"]
        == "1 3 Bedroom room is reserved for these dates. You can select only 0."
    )

    # Server blocks selecting all 9 free 2 Bedroom rooms with exact message
    all_9_2br = [by_num[n]["id"] for n in ("1103", "1104", "1105", "1106", "1202", "1203", "1204", "1205", "1206")]
    blocked_2br = client.post(
        "/api/bookings",
        json={
            "guestName": "Over 2BR",
            "guestPhone": "9810000004",
            "roomIds": all_9_2br,
            "checkInDate": today.isoformat(),
            "checkOutDate": d2.isoformat(),
        },
    )
    assert blocked_2br.status_code == 409
    assert (
        blocked_2br.json()["detail"]
        == "1 2 Bedroom room is reserved for these dates. You can select only 8."
    )

    # Selecting 8 free 2 Bedroom rooms INCLUDING the highest room (1206) succeeds!
    pick_8_2br = [by_num[n]["id"] for n in ("1104", "1105", "1106", "1202", "1203", "1204", "1205", "1206")]
    ok_walkin = client.post(
        "/api/bookings",
        json={
            "guestName": "Exact 8 Walkin",
            "guestPhone": "9810000005",
            "roomIds": pick_8_2br,
            "checkInDate": today.isoformat(),
            "checkOutDate": d2.isoformat(),
        },
    )
    assert ok_walkin.status_code == 201, ok_walkin.text

    # Checking in the multi-type reservation MUST exclude its own held counts (1103 + 1201 left!)
    ci_avail = client.get(
        "/api/rooms/available",
        params={
            "checkInDate": today.isoformat(),
            "checkOutDate": d3.isoformat(),
            "excludeBookingId": multitype_res["id"],
            "includeMeta": "true",
        },
    ).json()
    ci_meta = {m["roomType"]: m for m in ci_avail["byType"]}
    assert ci_meta["2 Bedroom"]["heldForReservations"] == 0
    assert ci_meta["2 Bedroom"]["selectableCount"] == 1  # Room 1103
    assert ci_meta["3 Bedroom"]["heldForReservations"] == 0
    assert ci_meta["3 Bedroom"]["selectableCount"] == 1  # Room 1201

    ci_resp = client.post(
        f"/api/bookings/{multitype_res['id']}/check-in",
        json={
            "guestName": "Multi Type Caller",
            "guestPhone": "9810000002",
            "roomIds": [by_num["1103"]["id"], by_num["1201"]["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": d3.isoformat(),
            "numPersons": 5,
            "idChecked": True,
        },
    )
    assert ci_resp.status_code == 200, ci_resp.text
    checked_in = ci_resp.json()
    assert checked_in["status"] == "checked_in"
    assert sorted(checked_in["roomNumbers"]) == ["1103", "1201"]


def test_partial_date_overlaps_and_peak_per_night_hold(client, db_session):
    """
    Verifies:
    - Reservation on [today+1, today+3) holds 0 rooms on [today, today+1) (no overlap!)
    - Partial overlap [today, today+2) holds the reservation's rooms (night today+1 overlaps)
    - Non-same-night reservations (night 1: 1 held, night 2: 2 held) hold peak=2, NOT sum=3
    """
    seed_real_rooms(db_session)
    today = today_ist()
    d1 = today + timedelta(days=1)
    d2 = today + timedelta(days=2)
    d3 = today + timedelta(days=3)

    # Reservation A: 1 x 2BR on night today+1 ([today+1, today+2))
    assert (
        client.post(
            "/api/reservations",
            json={
                "guestName": "Res A",
                "guestPhone": "9820000001",
                "checkInDate": d1.isoformat(),
                "checkOutDate": d2.isoformat(),
                "roomCounts": [{"roomType": "2 Bedroom", "count": 1}],
                "agreedTotal": 2000,
            },
        ).status_code
        == 201
    )
    # Reservation B: 2 x 2BR on night today+2 ([today+2, today+3))
    assert (
        client.post(
            "/api/reservations",
            json={
                "guestName": "Res B",
                "guestPhone": "9820000002",
                "checkInDate": d2.isoformat(),
                "checkOutDate": d3.isoformat(),
                "roomCounts": [{"roomType": "2 Bedroom", "count": 2}],
                "agreedTotal": 4000,
            },
        ).status_code
        == 201
    )

    # [today, today+1): check-out today+1 does NOT overlap Reservation A -> 0 held!
    no_ov = client.get(
        "/api/rooms/available",
        params={"checkInDate": today.isoformat(), "checkOutDate": d1.isoformat(), "includeMeta": "true"},
    ).json()
    meta_no_ov = {m["roomType"]: m for m in no_ov["byType"]}
    assert meta_no_ov["2 Bedroom"]["heldForReservations"] == 0
    assert meta_no_ov["2 Bedroom"]["selectableCount"] == 14

    # [today, today+2): overlaps night today+1 (Res A = 1 held) ONLY
    part_ov = client.get(
        "/api/rooms/available",
        params={"checkInDate": today.isoformat(), "checkOutDate": d2.isoformat(), "includeMeta": "true"},
    ).json()
    meta_part = {m["roomType"]: m for m in part_ov["byType"]}
    assert meta_part["2 Bedroom"]["heldForReservations"] == 1
    assert meta_part["2 Bedroom"]["selectableCount"] == 13

    # [today, today+3): spans both nights -> peak per night = max(1, 2) = 2 (NOT 3!)
    span_both = client.get(
        "/api/rooms/available",
        params={"checkInDate": today.isoformat(), "checkOutDate": d3.isoformat(), "includeMeta": "true"},
    ).json()
    meta_span = {m["roomType"]: m for m in span_both["byType"]}
    assert meta_span["2 Bedroom"]["heldForReservations"] == 2
    assert meta_span["2 Bedroom"]["selectableCount"] == 12
    assert len([r for r in span_both["rooms"] if r["type"] == "2 Bedroom"]) == 14  # All 14 free shown!
