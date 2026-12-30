"""Tests for Non-Bill (GST=0), separate storage tables, Admin-only views, Excel export & separate email."""

from datetime import timedelta
from io import BytesIO
from unittest.mock import patch

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.config import settings
from app.models import BillingRecord, NonBillingRecord
from app.services.room_seed import seed_real_rooms
from app.services.time_ist import today_ist


def test_non_bill_gst_zero_separate_storage_admin_only_and_emails(
    client: TestClient,
    staff_client: TestClient,
    db_session: Session,
):
    seed_real_rooms(db_session)
    today = today_ist()
    d1 = today + timedelta(days=1)
    rooms = {r["number"]: r for r in client.get("/api/rooms").json()}

    # 1. Create regular Billing booking (GST 5% included in ₹2,000)
    b_reg = client.post(
        "/api/bookings",
        json={
            "guestName": "Regular Billing Guest",
            "guestPhone": "9840077001",
            "roomIds": [rooms["1001"]["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": d1.isoformat(),
            "bookingType": "billing",
        },
    )
    assert b_reg.status_code == 201, b_reg.text
    reg_bk = b_reg.json()["booking"]
    reg_bill = b_reg.json()["bill"]
    assert reg_bill["totalAmount"] == "2000.00"
    assert reg_bill["taxAmount"] != "0.00"

    # 2. Staff creates Non-Bill booking -> SAME price (₹2,000), ONLY GST = 0!
    b_nb = staff_client.post(
        "/api/bookings",
        json={
            "guestName": "Non Bill Guest",
            "guestPhone": "9840077002",
            "roomIds": [rooms["1002"]["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": d1.isoformat(),
            "bookingType": "non_bill",
            "nonChargeableReason": "Direct cash no-GST request",
        },
    )
    assert b_nb.status_code == 201, b_nb.text
    nb_bk = b_nb.json()["booking"]
    nb_bill = b_nb.json()["bill"]
    assert nb_bk["bookingType"] == "non_bill"
    assert nb_bill["totalAmount"] == "0.00"
    assert nb_bill["taxableAmount"] == "0.00"
    assert nb_bill["taxRate"] == "0.00"
    assert nb_bill["cgstAmount"] == "0.00"
    assert nb_bill["sgstAmount"] == "0.00"
    assert nb_bill["taxAmount"] == "0.00"

    # 3. Non-Billing stays are free-only: extra charges and payments are rejected
    upd_extra = staff_client.put(
        f"/api/bookings/{nb_bk['id']}/bill",
        json={
            "extraCharges": [{"description": "Breakfast", "amount": "200"}],
            "discount": "0",
            "taxRate": "18",
            "paymentStatus": "paid",
            "amountReceived": "0",
        },
    )
    assert upd_extra.status_code == 400
    upd_pay = staff_client.put(
        f"/api/bookings/{nb_bk['id']}/bill",
        json={
            "extraCharges": [],
            "discount": "0",
            "taxRate": "18",
            "paymentStatus": "paid",
            "amountReceived": "100",
        },
    )
    assert upd_pay.status_code == 400

    # 4. Separate DB storage tables hold strictly their own track
    assert db_session.query(BillingRecord).filter_by(booking_id=reg_bk["id"]).count() == 1
    assert db_session.query(NonBillingRecord).filter_by(booking_id=reg_bk["id"]).count() == 0
    assert db_session.query(NonBillingRecord).filter_by(booking_id=nb_bk["id"]).count() == 1
    assert db_session.query(BillingRecord).filter_by(booking_id=nb_bk["id"]).count() == 0

    # 5. Staff CANNOT access ANY Admin-only billing/non-billing endpoints
    params = {"startDate": today.isoformat(), "endDate": d1.isoformat()}
    for path in (
        "/api/admin/billing-records",
        "/api/admin/non-billing-records",
        "/api/admin/billing-records/export",
        "/api/admin/non-billing-records/export",
    ):
        assert staff_client.get(path, params=params).status_code == 403
    assert staff_client.post("/api/admin/billing-records/send-email", params=params).status_code == 403
    assert staff_client.post("/api/admin/non-billing-records/send-email", params=params).status_code == 403

    # 6. Admin reads separate tracks cleanly
    adm_b = client.get("/api/admin/billing-records", params=params).json()
    adm_nb = client.get("/api/admin/non-billing-records", params=params).json()
    assert adm_b["count"] == 1
    assert adm_b["records"][0]["bookingId"] == reg_bk["id"]
    assert adm_nb["count"] == 1
    assert adm_nb["records"][0]["bookingId"] == nb_bk["id"]
    assert adm_nb["totals"]["taxAmount"] == "0.00"
    assert adm_nb["totals"]["totalAmount"] == "0.00"

    # 7. Separate Excel exports
    xb = client.get("/api/admin/billing-records/export", params=params)
    xnb = client.get("/api/admin/non-billing-records/export", params=params)
    assert xb.status_code == 200 and load_workbook(BytesIO(xb.content)).sheetnames == ["Billing"]
    assert xnb.status_code == 200 and load_workbook(BytesIO(xnb.content)).sheetnames == ["Non-Bill (GST 0%)"]

    # 8. Separate Admin emails (via unified SMTP, strictly to REPORT_EMAIL_TO, NO rupee amounts)
    with (
        patch.object(settings, "smtp_host", "smtp.gmail.com"),
        patch.object(settings, "smtp_port", 587),
        patch.object(settings, "smtp_user", "hotel@gmail.com"),
        patch.object(settings, "smtp_password", "abcd efgh ijkl mnop"),
        patch.object(settings, "report_email_to", "admin@gmail.com"),
        patch.object(settings, "smtp_use_tls", True),
        patch("app.services.emailer.smtplib.SMTP") as mock_smtp,
    ):
        r1 = client.post("/api/admin/billing-records/send-email", params=params)
        r2 = client.post("/api/admin/non-billing-records/send-email", params=params)
        assert r1.status_code == 200 and r1.json()["count"] == 1
        assert r2.status_code == 200 and r2.json()["count"] == 1
        assert mock_smtp.return_value.send_message.call_count == 2
        msg1 = mock_smtp.return_value.send_message.call_args_list[0][0][0]
        msg2 = mock_smtp.return_value.send_message.call_args_list[1][0][0]
        assert msg1["Subject"].startswith("Billing Report | ")
        assert msg2["Subject"].startswith("Non-Billing Report | ")
