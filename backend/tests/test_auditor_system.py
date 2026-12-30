from datetime import timedelta
from io import BytesIO

from openpyxl import load_workbook

from app.services.auditor_reports import previous_month
from app.services.room_seed import seed_real_rooms
from app.services.time_ist import today_ist


def test_auditor_system_all_phases(client, staff_client, db_session):
    seed_real_rooms(db_session)
    today = today_ist()
    tomorrow = today + timedelta(days=1)
    rooms = {r["number"]: r for r in client.get("/api/rooms").json()}

    # 1. Billing stay WITH late check-out charge -> MUST appear in Billing report
    b1 = client.post(
        "/api/bookings",
        json={
            "guestName": "Audit Billing Guest",
            "guestPhone": "9840011111",
            "roomIds": [rooms["1001"]["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": tomorrow.isoformat(),
            "idChecked": True,
        },
    ).json()["booking"]
    assert (
        client.post(
            f"/api/bookings/{b1['id']}/check-out",
            json={
                "actualCheckOutDate": tomorrow.isoformat(),
                "actualCheckOutTime": "14:00",
                "extraAmount": 500,
            },
        ).status_code
        == 200
    )

    # 2. Switching booking to Non-Bill keeps full price & sets GST = 0% (stored separately)
    b_block = client.post(
        "/api/bookings",
        json={
            "guestName": "Non Bill Switch Guest",
            "guestPhone": "9840022222",
            "roomIds": [rooms["1002"]["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": tomorrow.isoformat(),
        },
    ).json()["booking"]
    switch_res = client.put(
        f"/api/bookings/{b_block['id']}/dates",
        json={
            "checkInDate": today.isoformat(),
            "checkOutDate": tomorrow.isoformat(),
            "bookingType": "non_bill",
            "nonChargeableReason": "Direct cash",
        },
    )
    assert switch_res.status_code == 200
    assert switch_res.json()["booking"]["bookingType"] == "non_bill"
    assert switch_res.json()["bill"]["taxAmount"] == "0.00"
    assert switch_res.json()["bill"]["totalAmount"] == "2000.00"

    # 3. Non-Bill stay with real amount appears in auditor report (GST = 0)
    assert (
        client.post(
            "/api/bookings",
            json={
                "guestName": "Non Bill Direct Guest",
                "guestPhone": "9840033333",
                "roomIds": [rooms["1003"]["id"]],
                "checkInDate": today.isoformat(),
                "checkOutDate": tomorrow.isoformat(),
                "bookingType": "non_bill",
                "nonChargeableReason": "Owner family stay",
            },
        ).status_code
        == 201
    )

    # Staff cannot access admin auditor endpoints
    assert staff_client.get("/api/auditor/reports").status_code == 403
    assert staff_client.get("/api/auditor/mock-inbox").status_code == 403
    assert staff_client.get("/api/auditor/notifications").status_code == 403

    # Phase 2: Manual report generation, validation, and Excel
    gen_resp = client.post(
        "/api/auditor/reports/generate",
        json={"startDate": today.isoformat(), "endDate": tomorrow.isoformat()},
    )
    assert gen_resp.status_code == 201, gen_resp.text
    report = gen_resp.json()
    assert report["billingCount"] == 3  # b1 (late check-out), b_block (non-bill), and b3 (non-bill)
    assert report["lateCheckoutTotal"] == "500.00"

    from unittest.mock import patch
    from app.config import settings

    dl = client.get(f"/api/auditor/reports/{report['id']}/download")
    assert dl.status_code == 200
    wb = load_workbook(BytesIO(dl.content))
    assert wb.sheetnames == ["Billing", "Summary & Validation"]

    # Phase 3: Approval gate strictly blocks sending to auditor BEFORE approval
    blocked = client.post(f"/api/auditor/reports/{report['id']}/send-auditor")
    assert blocked.status_code == 400
    assert "approved" in blocked.json()["detail"].lower()

    # Admin explicitly approves first (status becomes 'approved', not yet sent)
    app_resp = client.post(f"/api/auditor/reports/{report['id']}/approve")
    assert app_resp.status_code == 200, app_resp.text
    assert app_resp.json()["report"]["status"] == "approved"

    # Now Send to Auditor succeeds via unified SMTP
    with (
        patch.object(settings, "smtp_host", "smtp.gmail.com"),
        patch.object(settings, "smtp_port", 587),
        patch.object(settings, "smtp_user", "sender@gmail.com"),
        patch.object(settings, "smtp_password", "abcd efgh ijkl mnop"),
        patch.object(settings, "report_email_to", "auditor@example.com"),
        patch.object(settings, "smtp_use_tls", True),
        patch("app.services.emailer.smtplib.SMTP") as mock_smtp,
    ):
        send_resp = client.post(f"/api/auditor/reports/{report['id']}/send-auditor")
        assert send_resp.status_code == 200, send_resp.text
        assert send_resp.json()["report"]["status"] == "sent"
        assert mock_smtp.return_value.send_message.called

    # Reject flow works on a second manual report and also blocks Send to Auditor
    rep2 = client.post(
        "/api/auditor/reports/generate",
        json={"startDate": today.isoformat(), "endDate": tomorrow.isoformat()},
    ).json()
    rej = client.post(f"/api/auditor/reports/{rep2['id']}/reject", json={"reason": "Double-checking GST"})
    assert rej.status_code == 200
    assert rej.json()["status"] == "rejected"
    assert any(ev["eventType"] == "rejected" for ev in rej.json()["events"])
    assert client.post(f"/api/auditor/reports/{rep2['id']}/send-auditor").status_code == 400

    # Phase 4: Notifications bell & popup dismiss
    notifs = client.get("/api/auditor/notifications").json()
    assert notifs["unreadCount"] >= 1
    assert client.post("/api/auditor/notifications/read-all").status_code == 200
    assert client.get("/api/auditor/notifications").json()["unreadCount"] == 0
    assert client.post("/api/auditor/notifications/dismiss-popups").status_code == 200

    # Phase 5: Missed month-end recovery (idempotent — second run returns already_exists)
    py, pm = previous_month()
    rec1 = client.post("/api/auditor/testing-lab/simulate-recovery", json={"year": py, "month": pm}).json()
    assert rec1["status"] == "recovered"
    rec2 = client.post("/api/auditor/testing-lab/simulate-recovery", json={"year": py, "month": pm}).json()
    assert rec2["status"] == "already_exists"

    # Phase 6: History, Insights, Health, and Testing Lab
    history = client.get("/api/auditor/reports").json()
    assert len(history) >= 3
    insights = client.get("/api/auditor/insights").json()
    assert insights["sentReports"] == 1
    assert insights["rejectedReports"] == 1
    health = client.get("/api/auditor/health").json()
    assert health["databaseOk"] is True
    assert health["previousMonthCovered"] is True

    val_lab = client.post(
        f"/api/auditor/testing-lab/run-validation?startDate={today.isoformat()}&endDate={tomorrow.isoformat()}"
    )
    assert val_lab.status_code == 200
    assert val_lab.json()["ok"] is True

    mail_lab = client.post("/api/auditor/testing-lab/test-mock-email")
    assert mail_lab.status_code == 200
    assert len(client.get("/api/auditor/mock-inbox").json()) == 1
