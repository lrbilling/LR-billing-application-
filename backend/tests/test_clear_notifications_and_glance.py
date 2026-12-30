from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import AppNotification, Bill, Booking, Guest, Room
from app.services.time_ist import now_ist, today_ist

IST = ZoneInfo("Asia/Kolkata")


def _mk_room(client: TestClient, number: str, rtype: str = "2 Bedroom", price: str = "2000") -> dict:
    res = client.post(
        "/api/rooms",
        json={"number": number, "type": rtype, "floor": "Ground Floor", "pricePerNight": price},
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_clear_notifications_per_user_undo_and_new_arrivals(
    client: TestClient,
    staff_client: TestClient,
    db_session: Session,
) -> None:
    r1 = _mk_room(client, "1001")
    r2 = _mk_room(client, "1002")
    today = today_ist()
    tomorrow = today + timedelta(days=1)

    # Create 1 Billing stay (visible to both) + 1 Non-Billing stay (Admin only)
    assert (
        staff_client.post(
            "/api/bookings",
            json={
                "guestName": "Guest One",
                "guestPhone": "+919840010001",
                "roomIds": [r1["id"]],
                "checkInDate": today.isoformat(),
                "checkOutDate": tomorrow.isoformat(),
                "bookingType": "billing",
            },
        ).status_code
        == 201
    )
    assert (
        staff_client.post(
            "/api/bookings",
            json={
                "guestName": "Free Guest Two",
                "guestPhone": "+919840010002",
                "roomIds": [r2["id"]],
                "checkInDate": today.isoformat(),
                "checkOutDate": tomorrow.isoformat(),
                "bookingType": "non_bill",
                "nonChargeableReason": "Owner family",
            },
        ).status_code
        == 201
    )

    staff_before = staff_client.get("/api/notifications").json()
    admin_before = client.get("/api/notifications").json()
    assert staff_before["unreadCount"] == 1
    assert admin_before["unreadCount"] == 2

    nb_notif = next(i for i in admin_before["items"] if "Non-Billing" in i["message"])
    # Staff CANNOT clear or restore Admin-only Non-Billing notifications
    assert staff_client.post(f"/api/notifications/{nb_notif['id']}/clear").status_code == 404

    # Staff clears their single notification with "x" -> stays cleared on reload, updates unread badge
    staff_notif_id = staff_before["items"][0]["id"]
    assert staff_client.post(f"/api/notifications/{staff_notif_id}/clear").status_code == 200
    staff_after_clear = staff_client.get("/api/notifications").json()
    assert staff_after_clear["items"] == []
    assert staff_after_clear["unreadCount"] == 0

    # Clearing for Staff does NOT clear it for Admin (per-user!)
    admin_still = client.get("/api/notifications").json()
    assert admin_still["unreadCount"] == 2

    # Cleared is separate from read: Admin restores nothing for Staff; Staff Undo restores it
    restore_res = staff_client.post(
        "/api/notifications/restore",
        json={"notificationIds": [staff_notif_id, nb_notif["id"]]},
    )
    assert restore_res.status_code == 200
    assert restore_res.json()["restored"] == 1  # nb_notif ignored for Staff!
    staff_restored = staff_client.get("/api/notifications").json()
    assert len(staff_restored["items"]) == 1
    assert staff_restored["unreadCount"] == 1

    # Admin uses Clear All -> returns exact cleared IDs
    clear_all_res = client.post("/api/notifications/clear-all")
    assert clear_all_res.status_code == 200
    assert clear_all_res.json()["cleared"] == 2
    assert client.get("/api/notifications").json()["items"] == []
    assert client.get("/api/notifications").json()["unreadCount"] == 0

    # New notification arriving AFTER Clear All MUST remain visible!
    r3 = _mk_room(client, "1003")
    assert (
        client.post(
            "/api/bookings",
            json={
                "guestName": "After Clear Guest",
                "guestPhone": "+919840010003",
                "roomIds": [r3["id"]],
                "checkInDate": today.isoformat(),
                "checkOutDate": tomorrow.isoformat(),
            },
        ).status_code
        == 201
    )
    admin_after_new = client.get("/api/notifications").json()
    assert len(admin_after_new["items"]) == 1
    assert "1003" in admin_after_new["items"][0]["message"]

    # Undo restores the exact previously cleared notifications without disturbing the new one
    assert (
        client.post(
            "/api/notifications/restore",
            json={"notificationIds": clear_all_res.json()["clearedIds"]},
        ).status_code
        == 200
    )
    assert len(client.get("/api/notifications").json()["items"]) == 3


def test_today_at_a_glance_ist_overdue_types_and_staff_unpaid_hidden(
    client: TestClient,
    staff_client: TestClient,
    db_session: Session,
) -> None:
    ist_now = now_ist()
    today = today_ist()
    yesterday = today - timedelta(days=1)
    tomorrow = today + timedelta(days=1)

    r1001 = _mk_room(client, "1001", "2 Bedroom", "2000")
    r1002 = _mk_room(client, "1002", "2 Bedroom", "2000")
    r1003 = _mk_room(client, "1003", "2 Bedroom", "2000")
    r1101 = _mk_room(client, "1101", "3 Bedroom", "2700")

    # 1. Reservation arriving today (not yet checked in) -> arrivalsPending = 1
    assert (
        client.post(
            "/api/reservations",
            json={
                "guestName": "Pending Caller",
                "guestPhone": "+919840020001",
                "checkInDate": today.isoformat(),
                "checkOutDate": tomorrow.isoformat(),
                "roomType": "2 Bedroom",
                "numRooms": 1,
                "agreedTotal": "2000",
            },
        ).status_code
        == 201
    )

    # 2. Overdue guest checked out yesterday (inserted directly into DB to represent past stay)
    g_ov = Guest(
        id="g-ov-1",
        name="Overdue Guest",
        phone="+919840020002",
        phone_digits="919840020002",
        created_at=yesterday,
    )
    db_session.add(g_ov)
    db_session.flush()
    b_ov = Booking(
        id="bk-ov-1",
        booking_code="BK-OV01",
        booking_date=yesterday - timedelta(days=1),
        booking_mode="walk_in",
        room_id=r1001["id"],
        room_type="2 Bedroom",
        num_rooms=1,
        guest_id=g_ov.id,
        check_in_date=yesterday - timedelta(days=1),
        check_in_time="12:00",
        check_out_date=yesterday,
        check_out_time="11:00",
        price_per_night_paise=200000,
        booking_type="billing",
        status="checked_in",
    )
    db_session.add(b_ov)
    db_session.flush()
    bill_ov = Bill(
        id="bill-ov-1",
        invoice_number="2026-2027/9901",
        invoice_date=yesterday,
        booking_id=b_ov.id,
        place_of_supply="Tamil Nadu",
        nights=1,
        room_price_per_night_paise=200000,
        room_subtotal_paise=200000,
        extra_charges_paise=0,
        discount_paise=0,
        taxable_paise=190476,
        tax_rate_bps=500,
        cgst_paise=4762,
        sgst_paise=4762,
        tax_paise=9524,
        total_paise=200000,
        amount_received_paise=0,
        balance_paise=200000,
        payment_status="unpaid",
    )
    db_session.add(bill_ov)
    db_session.commit()

    # 3. Non-Billing stay with artificial balance in DB -> MUST be excluded from unpaid balance!
    g_nb = Guest(
        id="g-nb-legacy",
        name="Legacy NonBill",
        phone="+919840020003",
        phone_digits="919840020003",
        created_at=today,
    )
    db_session.add(g_nb)
    db_session.flush()
    b_nb = Booking(
        id="bk-nb-legacy",
        booking_code="BK-NBL1",
        booking_date=today,
        booking_mode="walk_in",
        room_id=r1002["id"],
        room_type="2 Bedroom",
        num_rooms=1,
        guest_id=g_nb.id,
        check_in_date=today,
        check_in_time="12:00",
        check_out_date=tomorrow,
        check_out_time="11:00",
        price_per_night_paise=200000,
        booking_type="non_bill",
        status="checked_in",
    )
    db_session.add(b_nb)
    db_session.flush()
    db_session.add(
        Bill(
            id="bill-nb-legacy",
            invoice_number="2026-2027/9902",
            invoice_date=today,
            booking_id=b_nb.id,
            place_of_supply="Tamil Nadu",
            nights=1,
            room_price_per_night_paise=200000,
            room_subtotal_paise=200000,
            extra_charges_paise=0,
            discount_paise=0,
            taxable_paise=200000,
            tax_rate_bps=0,
            cgst_paise=0,
            sgst_paise=0,
            tax_paise=0,
            total_paise=200000,
            amount_received_paise=100000,
            balance_paise=100000,
            payment_status="unpaid",
        )
    )
    db_session.commit()

    # 4. Maintenance on room 1003
    assert (
        client.post(
            f"/api/rooms/{r1003['id']}/maintenance",
            json={"startDate": today.isoformat(), "issueDescription": "Fan repair"},
        ).status_code
        == 201
    )

    # Admin dashboard check
    admin_dash = client.get("/api/dashboard").json()
    assert admin_dash["arrivalsPendingCount"] == 1
    assert admin_dash["overdueCount"] == 1
    assert admin_dash["overdueCheckOuts"][0]["bookingCode"] == "BK-OV01"
    # Overdue did NOT add automatic late charge
    assert db_session.get(Bill, "bill-ov-1").extra_charges_paise == 0
    assert admin_dash["maintenanceRooms"] == 1
    # Unpaid balance counts Billing ONLY (2000.00), excludes Non-Billing (1000.00)
    assert admin_dash["unpaidBillsCount"] == 1
    assert admin_dash["unpaidAmount"] == "2000.00"

    # Per-type rooms free tonight: 2BR has 3 total (1 occupied by non_bill today, 1 maintenance) -> 1 free, 1 reserved, 0 bookable
    ft_2br = next(x for x in admin_dash["roomsFreeTonight"] if x["roomType"] == "2 Bedroom")
    ft_3br = next(x for x in admin_dash["roomsFreeTonight"] if x["roomType"] == "3 Bedroom")
    assert ft_2br["total"] == 3
    assert ft_2br["maintenance"] == 1
    assert ft_2br["reserved"] == 1
    assert ft_3br["free"] == 1
    assert ft_3br["bookable"] == 1

    # Staff dashboard check: unpaid balance keys MUST NOT be sent at all!
    staff_dash = staff_client.get("/api/dashboard").json()
    assert "unpaidAmount" not in staff_dash
    assert "unpaidBillsCount" not in staff_dash
    assert staff_dash["overdueCount"] == 1
    assert staff_dash["arrivalsPendingCount"] == 1
