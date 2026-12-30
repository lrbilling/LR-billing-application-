from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import settings
from app.models import AppNotification
from app.services.emailer import EmailServiceError
from app.services.time_ist import today_ist


def _create_room(client: TestClient, number: str = "1001", rtype: str = "2 Bedroom", price: str = "2000") -> dict:
    res = client.post(
        "/api/rooms",
        json={"number": number, "type": rtype, "floor": "Ground Floor", "pricePerNight": price},
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_combined_and_track_emails_privacy_and_formatting(
    client: TestClient,
    staff_client: TestClient,
    monkeypatch,
) -> None:
    today = today_ist()
    tomorrow = today + timedelta(days=1)

    r1 = _create_room(client, "1001")
    r2 = _create_room(client, "1002")

    # 1 Billing walk-in + 1 Non-Billing free walk-in
    b_res = staff_client.post(
        "/api/bookings",
        json={
            "guestName": "Billing Test Guest",
            "guestPhone": "+919840012345",
            "roomIds": [r1["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": tomorrow.isoformat(),
            "bookingType": "billing",
        },
    )
    assert b_res.status_code == 201, b_res.text

    nb_res = staff_client.post(
        "/api/bookings",
        json={
            "guestName": "Free Guest",
            "guestPhone": "+919840054321",
            "roomIds": [r2["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": tomorrow.isoformat(),
            "bookingType": "non_bill",
            "nonChargeableReason": "Owner relative",
        },
    )
    assert nb_res.status_code == 201, nb_res.text
    nb_data = nb_res.json()
    assert nb_data["bill"]["totalAmount"] == "0.00"
    assert nb_data["bill"]["taxAmount"] == "0.00"

    # Non-Billing strictly refuses payments, extra charges, and late check-out charges
    nb_id = nb_data["booking"]["id"]
    assert (
        staff_client.post(
            f"/api/bookings/{nb_id}/payments",
            json={"entryType": "advance", "amount": "500", "paymentMode": "cash"},
        ).status_code
        == 400
    )
    assert (
        staff_client.put(
            f"/api/bookings/{nb_id}/bill",
            json={"extraCharges": [{"description": "Tea", "amount": "100"}], "discount": "0", "taxRate": "0", "paymentStatus": "paid"},
        ).status_code
        == 400
    )
    assert (
        staff_client.put(
            f"/api/bookings/{nb_id}/bill",
            json={"extraCharges": [], "discount": "0", "taxRate": "0", "paymentStatus": "paid", "amountReceived": "100"},
        ).status_code
        == 400
    )
    assert (
        staff_client.post(
            f"/api/bookings/{nb_id}/check-out",
            json={"actualCheckOutDate": tomorrow.isoformat(), "actualCheckOutTime": "14:00", "extraAmount": 300},
        ).status_code
        == 400
    )

    # Staff cannot view or download Non-Billing records directly
    assert staff_client.get("/api/admin/non-billing-records").status_code == 403
    assert staff_client.get("/api/admin/non-billing-records/export").status_code == 403
    assert staff_client.post("/api/admin/non-billing-records/send-email").status_code == 403

    monkeypatch.setattr(settings, "report_email_to", "admin-test@example.com")
    captured: list[dict] = []

    def fake_send_email(**kwargs):
        captured.append(kwargs)
        return {
            "ok": True,
            "recipients": [kwargs["recipient"]],
            "subject": kwargs["subject"],
            "hasAttachment": bool(kwargs.get("attachments")),
            "attachmentCount": len(kwargs.get("attachments") or []),
        }

    # Wrong dates and empty future range are blocked
    assert (
        staff_client.post(
            f"/api/reports/send-combined-email?startDate={tomorrow.isoformat()}&endDate={today.isoformat()}"
        ).status_code
        == 400
    )
    future = today + timedelta(days=30)
    assert (
        staff_client.post(
            f"/api/reports/send-combined-email?startDate={future.isoformat()}&endDate={future.isoformat()}"
        ).status_code
        == 400
    )

    # Staff sends combined email -> strictly to REPORT_EMAIL_TO, ignores recipient override, leaks NO Non-Bill metadata
    with patch("app.routers.billing_tracks.send_email", side_effect=fake_send_email):
        resp = staff_client.post(
            f"/api/reports/send-combined-email?startDate={today.isoformat()}&endDate={tomorrow.isoformat()}&recipient=hacker@evil.com"
        )
    assert resp.status_code == 200, resp.text
    body_json = resp.json()
    assert "includedNonBill" not in body_json
    assert len(captured) == 1
    sent = captured[0]
    assert sent["recipient"] == "admin-test@example.com"
    assert sent["subject"] == f"Billing & Non-Billing Report | {today.strftime('%d/%m/%Y')} to {tomorrow.strftime('%d/%m/%Y')}"
    assert "Please find attached" in sent["body"]
    assert "IST" in sent["body"]
    assert "₹" not in sent["body"]
    assert "2000" not in sent["body"]
    assert len(sent["attachments"]) == 2
    filenames = {name for name, _ in sent["attachments"]}
    assert any(n.startswith("billing-") for n in filenames)
    assert any(n.startswith("non-billing-") for n in filenames)

    # Failed email logs a notification and returns HTTP error
    def fail_send_email(**_kwargs):
        raise EmailServiceError("SMTP auth failed.", code="auth_failed", http_status=502)

    with patch("app.routers.billing_tracks.send_email", side_effect=fail_send_email):
        fail_resp = client.post(
            f"/api/admin/billing-records/send-email?startDate={today.isoformat()}&endDate={tomorrow.isoformat()}"
        )
    assert fail_resp.status_code == 502

    # Admin single-track email sends only 1 attachment with NO rupee amounts
    captured.clear()
    with patch("app.routers.billing_tracks.send_email", side_effect=fake_send_email):
        nb_email_resp = client.post(
            f"/api/admin/non-billing-records/send-email?startDate={today.isoformat()}&endDate={tomorrow.isoformat()}"
        )
    assert nb_email_resp.status_code == 200, nb_email_resp.text
    assert captured[0]["subject"] == f"Non-Billing Report | {today.strftime('%d/%m/%Y')} to {tomorrow.strftime('%d/%m/%Y')}"
    assert "₹" not in captured[0]["body"]
    assert len(captured[0]["attachments"]) == 1


def test_combined_email_with_only_billing_sends_and_notes_empty_non_bill(
    client: TestClient,
    monkeypatch,
) -> None:
    today = today_ist()
    tomorrow = today + timedelta(days=1)
    r1 = _create_room(client, "1003")
    res = client.post(
        "/api/bookings",
        json={
            "guestName": "Only Billing",
            "guestPhone": "+919840099999",
            "roomIds": [r1["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": tomorrow.isoformat(),
            "bookingType": "billing",
        },
    )
    assert res.status_code == 201
    monkeypatch.setattr(settings, "report_email_to", "admin-test@example.com")
    captured: list[dict] = []

    def fake_send(**kwargs):
        captured.append(kwargs)
        return {"ok": True, "recipients": [kwargs["recipient"]], "subject": kwargs["subject"], "hasAttachment": True, "attachmentCount": 1}

    with patch("app.routers.billing_tracks.send_email", side_effect=fake_send):
        r = client.post(
            f"/api/reports/send-combined-email?startDate={today.isoformat()}&endDate={tomorrow.isoformat()}"
        )
    assert r.status_code == 200
    assert r.json()["includedBilling"] is True
    assert r.json()["includedNonBill"] is False
    assert "No Non-Billing records" in captured[0]["body"]
    assert len(captured[0]["attachments"]) == 1


def test_notifications_window_admin_filter_per_user_read_and_resilience(
    client: TestClient,
    staff_client: TestClient,
    db_session: Session,
) -> None:
    today = today_ist()
    tomorrow = today + timedelta(days=1)
    r1 = _create_room(client, "1004")
    r2 = _create_room(client, "1102")

    # Create 1 Billing + 1 Non-Billing stay
    assert (
        staff_client.post(
            "/api/bookings",
            json={
                "guestName": "Normal Guest",
                "guestPhone": "+919840011111",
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
                "guestName": "Secret Free Guest",
                "guestPhone": "+919840022222",
                "roomIds": [r2["id"]],
                "checkInDate": today.isoformat(),
                "checkOutDate": tomorrow.isoformat(),
                "bookingType": "non_bill",
                "nonChargeableReason": "VIP family",
            },
        ).status_code
        == 201
    )

    # Insert an expired notification (>5 hours old)
    old_row = AppNotification(
        id="ntf-old-6h",
        kind="booking_created",
        icon="calendar",
        message="Old room event 6h ago",
        severity="info",
        link_url="/bookings",
        is_admin_only=False,
        created_at=datetime.now(timezone.utc) - timedelta(hours=6),
    )
    db_session.add(old_row)
    db_session.commit()

    # Admin sees both Billing & Non-Billing, NOT the 6h-old entry
    admin_feed = client.get("/api/notifications").json()
    admin_msgs = [i["message"] for i in admin_feed["items"]]
    assert any("1004" in m for m in admin_msgs)
    assert any("Non-Billing" in m and "1102" in m for m in admin_msgs)
    assert all("Old room event" not in m for m in admin_msgs)
    # Never expose phone numbers or rupee amounts
    for m in admin_msgs:
        assert "98400" not in m
        assert "₹" not in m
        assert "2000" not in m

    # Staff sees Billing ONLY — never Non-Billing!
    staff_feed = staff_client.get("/api/notifications").json()
    staff_msgs = [i["message"] for i in staff_feed["items"]]
    assert any("1004" in m for m in staff_msgs)
    assert all("Non-Billing" not in m and "1102" not in m for m in staff_msgs)

    # Per-user mark all as read: Admin marking all read keeps Staff unread
    assert client.post("/api/notifications/mark-all-read").status_code == 200
    assert client.get("/api/notifications").json()["unreadCount"] == 0
    assert staff_client.get("/api/notifications").json()["unreadCount"] >= 1

    # Resilience: notification failure must NEVER undo a booking
    r3 = _create_room(client, "1103")
    with patch("app.services.notifications.AppNotification", side_effect=RuntimeError("boom")):
        bk_ok = client.post(
            "/api/bookings",
            json={
                "guestName": "Resilient Guest",
                "guestPhone": "+919840033333",
                "roomIds": [r3["id"]],
                "checkInDate": today.isoformat(),
                "checkOutDate": tomorrow.isoformat(),
            },
        )
    assert bk_ok.status_code == 201, bk_ok.text
