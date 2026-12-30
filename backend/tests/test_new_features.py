from datetime import date, timedelta
from io import BytesIO
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.config import settings
from app.models import AdminNotification, Booking
from app.services.auditor_reports import (
    build_auditor_workbook_bytes,
    notify_admin_of_pending_report,
    recover_missed_month_end_report,
)


def _make_room(client: TestClient, number: str = "401", price: str = "2200"):
    res = client.post(
        "/api/rooms",
        json={"number": number, "type": "2 Bedroom", "pricePerNight": price},
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_gender_and_non_chargeable_rules(
    client: TestClient,
    staff_client: TestClient,
):
    room = _make_room(client, number="401", price="2200")
    today = date.today()
    d1 = today.isoformat()
    d2 = (today + timedelta(days=1)).isoformat()

    # Non-Bill allows optional reason, keeps FULL price (₹2,200), sets ONLY GST = 0, and blocks room
    nb_res = staff_client.post(
        "/api/bookings",
        json={
            "guestName": "VIP Guest",
            "guestPhone": "9800000002",
            "guestAddress": "Secret Address 99",
            "gender": "female",
            "roomId": room["id"],
            "checkInDate": d1,
            "checkOutDate": d2,
            "bookingType": "non_bill",
            "nonChargeableReason": "Direct cash",
        },
    )
    assert nb_res.status_code == 201, nb_res.text
    bk = nb_res.json()["booking"]
    bill = nb_res.json()["bill"]
    assert bk["gender"] == "female"
    assert bk["bookingType"] == "non_bill"
    assert bill["totalAmount"] == "0.00"
    assert bill["taxableAmount"] == "0.00"
    assert bill["taxRate"] == "0.00"
    assert bill["cgstAmount"] == "0.00"
    assert bill["sgstAmount"] == "0.00"
    assert bill["balance"] == "0.00"

    # Room is blocked against overlapping bookings
    overlap = client.post(
        "/api/bookings",
        json={
            "guestName": "Other Guest",
            "guestPhone": "9800000003",
            "roomId": room["id"],
            "checkInDate": d1,
            "checkOutDate": d2,
        },
    )
    assert overlap.status_code == 409

    # Non-Billing is strictly for free stays: refuses extra charges & payments
    upd_extra = staff_client.put(
        f"/api/bookings/{bk['id']}/bill",
        json={
            "extraCharges": [{"description": "Tea", "amount": "100"}],
            "discount": "0",
            "taxRate": "5",
            "paymentStatus": "paid",
            "amountReceived": "0",
        },
    )
    assert upd_extra.status_code == 400
    upd_pay = staff_client.put(
        f"/api/bookings/{bk['id']}/bill",
        json={
            "extraCharges": [],
            "discount": "0",
            "taxRate": "5",
            "paymentStatus": "paid",
            "amountReceived": "100",
        },
    )
    assert upd_pay.status_code == 400

    # Separate Non-Bill track endpoint is Admin-only (Staff gets 403)
    assert staff_client.get("/api/admin/non-billing-records").status_code == 403
    assert client.get("/api/admin/non-billing-records").status_code == 200


def test_month_end_audit_two_tabs_and_catchup(
    client: TestClient,
    staff_client: TestClient,
    db_session: Session,
):
    room = _make_room(client, number="403", price="2200")
    ref = date(2026, 11, 10)
    d1 = ref
    d2 = ref + timedelta(days=1)
    d3 = ref + timedelta(days=2)

    from app.models import Guest
    from app.services.billing import create_bill_for_booking

    g1 = Guest(id="g-nov-1", name="Billing Guest Nov", phone="9822000001", phone_digits="9822000001", created_at=d1)
    g2 = Guest(id="g-nov-2", name="NC Guest Nov", phone="9822000002", phone_digits="9822000002", created_at=d2)
    db_session.add_all([g1, g2])
    db_session.flush()
    b1 = Booking(
        id="bk-nov-1", booking_code="BK-NOV1", booking_date=d1, booking_mode="walk_in",
        room_id=room["id"], room_type="2 Bedroom", num_rooms=1, guest_id=g1.id,
        check_in_date=d1, check_out_date=d2, price_per_night_paise=220000,
        booking_type="billing", status="checked_out",
    )
    b2 = Booking(
        id="bk-nov-2", booking_code="BK-NOV2", booking_date=d2, booking_mode="walk_in",
        room_id=room["id"], room_type="2 Bedroom", num_rooms=1, guest_id=g2.id,
        check_in_date=d2, check_out_date=d3, price_per_night_paise=220000,
        booking_type="non_chargeable", non_chargeable_reason="Owner family", status="checked_out",
    )
    db_session.add_all([b1, b2])
    db_session.flush()
    create_bill_for_booking(db_session, b1, invoice_date=d1)
    create_bill_for_booking(db_session, b2, invoice_date=d2)
    db_session.commit()

    xlsx_bytes, meta = build_auditor_workbook_bytes(db_session, date(2026, 11, 1), date(2026, 11, 30), "AUD-TEST-001")
    wb = load_workbook(BytesIO(xlsx_bytes))
    assert wb.sheetnames == ["Billing", "Summary & Validation"]
    b_ws = wb["Billing"]
    sum_ws = wb["Summary & Validation"]
    assert b_ws.cell(row=b_ws.max_row, column=1).value == "TOTAL"
    # Non-Bill stays keep real price (₹2,200) with GST = 0, so both stays appear in Billing audit total (₹4,400)
    assert float(b_ws.cell(row=b_ws.max_row, column=14).value) == 4400.0
    assert meta["billing_count"] == 2
    assert meta["excluded_nc_count"] == 0

    # Old direct 2-tab endpoints are removed
    assert client.get("/api/reports/month-end/download?year=2026&month=11").status_code == 404
    assert client.post("/api/reports/month-end/send?year=2026&month=11").status_code == 404

    # Recovery generates a pending report (never emails auditor directly) and alerts Admin
    with (
        patch.object(settings, "smtp_host", "smtp.gmail.com"),
        patch.object(settings, "smtp_user", "admin@gmail.com"),
        patch.object(settings, "smtp_password", "abcd efgh ijkl mnop"),
        patch.object(settings, "report_email_to", "admin@gmail.com"),
        patch("app.services.emailer.smtplib.SMTP") as mock_smtp,
    ):
        recovered = recover_missed_month_end_report(db_session, year=2026, month=11, triggered_by="scheduler")
        assert recovered is not None
        assert recovered.status == "pending_approval"
        assert notify_admin_of_pending_report(db_session, recovered) is True
        assert mock_smtp.called
        sent_msg = mock_smtp.return_value.send_message.call_args[0][0]
        assert "Action Required: Approve" in sent_msg["Subject"]
        assert list(sent_msg.iter_attachments()) == []
        # Calling recovery again does NOT create duplicates
        assert recover_missed_month_end_report(db_session, year=2026, month=11, triggered_by="scheduler") is None
        notifs = db_session.query(AdminNotification).all()
        assert len(notifs) >= 1


def test_dashboard_analytics_admin_only(
    client: TestClient,
    staff_client: TestClient,
):
    room = _make_room(client, number="404", price="2200")
    today = date.today()
    client.post(
        "/api/bookings",
        json={
            "guestName": "Analytics Guest",
            "guestPhone": "9833000001",
            "roomId": room["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": (today + timedelta(days=2)).isoformat(),
            "bookedThrough": "Agoda",
        },
    )

    params = {
        "startDate": (today - timedelta(days=30)).isoformat(),
        "endDate": (today + timedelta(days=10)).isoformat(),
    }
    assert staff_client.get("/api/dashboard/analytics", params=params).status_code == 403
    res = client.get("/api/dashboard/analytics", params=params)
    assert res.status_code == 200
    body = res.json()
    assert body["totalRooms"] == 1
    assert any(item["website"] == "Agoda" and item["billing"] == 1 for item in body["bookingsByWebsite"])
    assert len(body["monthlyRevenue"]) >= 1
    assert len(body["occupancy"]) >= 1
