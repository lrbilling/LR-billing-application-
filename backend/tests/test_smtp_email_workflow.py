"""Focused tests for unified SMTP config, error handling, approval gate, and failure alerts."""

from datetime import timedelta
from pathlib import Path
import smtplib
import socket
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import BACKEND_DIR, ENV_FILE_PATH, Settings, settings
from app.models import AdminNotification
from app.services.auditor_reports import notify_admin_of_pending_report, recover_missed_month_end_report
from app.services.room_seed import seed_real_rooms
from app.services.time_ist import today_ist


def test_env_file_anchored_to_backend_dir():
    assert ENV_FILE_PATH == BACKEND_DIR / ".env"
    assert Path(Settings.model_config["env_file"]).resolve() == (BACKEND_DIR / ".env").resolve()


def test_app_password_spaces_stripped_and_never_exposed(client: TestClient):
    with (
        patch.object(settings, "smtp_host", "smtp.gmail.com"),
        patch.object(settings, "smtp_port", 587),
        patch.object(settings, "smtp_user", "hotel@gmail.com"),
        patch.object(settings, "smtp_password", "  abcd efgh ijkl mnop  "),
        patch.object(settings, "report_email_to", "friend@gmail.com"),
        patch.object(settings, "smtp_use_tls", True),
    ):
        assert settings.clean_smtp_password == "abcdefghijklmnop"
        res = client.get("/api/auditor/email/status")
        assert res.status_code == 200
        body = res.json()
        assert body["configured"] is True
        assert body["passwordLoaded"] is True
        assert body["passwordLength"] == 16
        assert "abcdefghijklmnop" not in res.text
        assert "abcd efgh" not in res.text


def test_smtp_error_messages_for_auth_timeout_and_send_failure(client: TestClient):
    base_patches = (
        patch.object(settings, "smtp_host", "smtp.gmail.com"),
        patch.object(settings, "smtp_port", 587),
        patch.object(settings, "smtp_user", "hotel@gmail.com"),
        patch.object(settings, "smtp_password", "abcdefghijklmnop"),
        patch.object(settings, "report_email_to", "friend@gmail.com"),
        patch.object(settings, "smtp_use_tls", True),
    )

    with (
        base_patches[0],
        base_patches[1],
        base_patches[2],
        base_patches[3],
        base_patches[4],
        base_patches[5],
        patch("app.services.emailer.smtplib.SMTP") as mock_smtp,
    ):
        # 1. Authentication failure
        mock_smtp.return_value.login.side_effect = smtplib.SMTPAuthenticationError(535, b"Bad creds")
        r_auth = client.post("/api/auditor/email/test-connection")
        assert r_auth.status_code == 502
        assert "app password" in r_auth.json()["detail"].lower()

        # 2. Connection timeout
        mock_smtp.return_value.login.side_effect = None
        mock_smtp.side_effect = TimeoutError("timed out")
        r_to = client.post("/api/auditor/email/test-connection")
        assert r_to.status_code == 504
        assert "timed out" in r_to.json()["detail"].lower()

        # 3. DNS / connection error
        mock_smtp.side_effect = socket.gaierror("name resolution failed")
        r_conn = client.post("/api/auditor/email/test-connection")
        assert r_conn.status_code == 502
        assert "could not connect" in r_conn.json()["detail"].lower()

        # 4. Submission failure on plain-text test email
        mock_smtp.side_effect = None
        mock_smtp.return_value.send_message.side_effect = smtplib.SMTPRecipientsRefused({"x": (550, b"nope")})
        r_send = client.post("/api/auditor/email/send-test")
        assert r_send.status_code == 502
        assert "recipient" in r_send.json()["detail"].lower()


def test_send_to_admin_and_notification_persists_on_smtp_failure(client: TestClient, db_session: Session):
    seed_real_rooms(db_session)
    today = today_ist()
    tomorrow = today + timedelta(days=1)
    rooms = {r["number"]: r for r in client.get("/api/rooms").json()}
    client.post(
        "/api/bookings",
        json={
            "guestName": "SMTP Test Guest",
            "guestPhone": "9840099999",
            "roomIds": [rooms["1001"]["id"]],
            "checkInDate": today.isoformat(),
            "checkOutDate": tomorrow.isoformat(),
        },
    )
    rep = client.post(
        "/api/auditor/reports/generate",
        json={"startDate": today.isoformat(), "endDate": tomorrow.isoformat()},
    ).json()

    with (
        patch.object(settings, "smtp_host", "smtp.gmail.com"),
        patch.object(settings, "smtp_port", 587),
        patch.object(settings, "smtp_user", "hotel@gmail.com"),
        patch.object(settings, "smtp_password", "abcd efgh ijkl mnop"),
        patch.object(settings, "report_email_to", "friend@gmail.com"),
        patch.object(settings, "smtp_use_tls", True),
        patch("app.services.emailer.smtplib.SMTP") as mock_smtp,
    ):
        # Send to Admin works while still pending approval & does NOT approve/send to auditor
        adm_res = client.post(f"/api/auditor/reports/{rep['id']}/send-admin")
        assert adm_res.status_code == 200
        assert adm_res.json()["report"]["status"] == "pending_approval"
        sent_msg = mock_smtp.return_value.send_message.call_args[0][0]
        assert len(list(sent_msg.iter_attachments())) == 1

        # Send to Auditor still blocked
        assert client.post(f"/api/auditor/reports/{rep['id']}/send-auditor").status_code == 400

        # Explicit approval succeeds
        assert client.post(f"/api/auditor/reports/{rep['id']}/approve").status_code == 200

        # If SMTP fails during Send to Auditor, approval stays intact & error notification appears!
        mock_smtp.return_value.send_message.side_effect = smtplib.SMTPException("relay error")
        fail_res = client.post(f"/api/auditor/reports/{rep['id']}/send-auditor")
        assert fail_res.status_code == 502
        after = client.get(f"/api/auditor/reports/{rep['id']}").json()
        assert after["status"] == "approved"
        assert after["approvedAt"] is not None
        assert after["errorMessage"]
        notifs = client.get("/api/auditor/notifications").json()["items"]
        assert any(n["kind"] == "email_failed" and rep["reportCode"] in n["title"] for n in notifs)

    # Scheduler recovery creates Admin notification even when SMTP fails
    with (
        patch.object(settings, "smtp_host", "smtp.gmail.com"),
        patch.object(settings, "smtp_user", "hotel@gmail.com"),
        patch.object(settings, "smtp_password", "abcdefghijklmnop"),
        patch.object(settings, "report_email_to", "admin@gmail.com"),
        patch("app.services.emailer.smtplib.SMTP", side_effect=TimeoutError("offline")),
    ):
        recovered = recover_missed_month_end_report(db_session, year=2026, month=10, triggered_by="scheduler")
        assert recovered is not None
        assert notify_admin_of_pending_report(db_session, recovered, is_recovery=True) is False
        notifs = db_session.query(AdminNotification).all()
        assert any(n.kind == "recovery_ran" and recovered.report_code in n.title for n in notifs)
        assert any(n.kind == "email_failed" and recovered.report_code in n.title for n in notifs)
