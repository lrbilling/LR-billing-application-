from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.config import settings
from app.services.backup import create_sqlite_backup, list_backups
from app.services.emailer import EmailServiceError, send_test_email, verify_smtp_connection


def test_report_totals_and_openpyxl_excel_export(client: TestClient, staff_client: TestClient):
    room = client.post(
        "/api/rooms",
        json={"number": "1203", "type": "2 Bedroom", "pricePerNight": "2200"},
    ).json()
    today = date.today()
    d1 = today.isoformat()
    d2 = (today + timedelta(days=1)).isoformat()
    d3 = (today + timedelta(days=2)).isoformat()

    # Paid booking on Room 1203: ₹2,200 (incl. 5% GST)
    room2 = client.post(
        "/api/rooms",
        json={"number": "1204", "type": "2 Bedroom", "pricePerNight": "2200"},
    ).json()
    bk1 = client.post(
        "/api/bookings",
        json={
            "guestName": "JAYALAKSHMI",
            "guestPhone": "9840011223",
            "idChecked": True,
            "roomId": room["id"],
            "checkInDate": d1,
            "checkOutDate": d2,
        },
    ).json()["booking"]
    client.put(
        f"/api/bookings/{bk1['id']}/bill",
        json={"extraCharges": [], "discount": "0", "taxRate": "5", "paymentStatus": "paid"},
    )

    # Unpaid booking on Room 1204 (walk-in today): ₹2,200 + ₹300 extra = ₹2,500
    bk2 = client.post(
        "/api/bookings",
        json={
            "guestName": "Arjun Mehta",
            "guestPhone": "9876543210",
            "idChecked": True,
            "roomId": room2["id"],
            "checkInDate": d1,
            "checkOutDate": d2,
        },
    ).json()["booking"]
    client.put(
        f"/api/bookings/{bk2['id']}/bill",
        json={
            "extraCharges": [{"description": "Dinner", "amount": "300"}],
            "discount": "0",
            "taxRate": "5",
            "paymentStatus": "unpaid",
        },
    )

    # Staff can fetch report & download Excel
    rep_res = staff_client.get("/api/reports", params={"startDate": d1, "endDate": d3})
    assert rep_res.status_code == 200
    rep = rep_res.json()
    assert rep["totalBills"] == 2
    assert rep["grandTotal"] == "4700.00"
    assert rep["paidTotal"] == "2200.00"
    assert rep["unpaidTotal"] == "2500.00"

    xlsx_res = staff_client.get("/api/reports/export", params={"startDate": d1, "endDate": d3})
    assert xlsx_res.status_code == 200
    assert (
        xlsx_res.headers["content-type"]
        == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

    wb = load_workbook(BytesIO(xlsx_res.content))
    assert wb.sheetnames == ["Bills", "Summary"]
    bills_sheet = wb["Bills"]
    assert bills_sheet.max_row == 4  # Header + 2 bills + TOTAL row
    assert bills_sheet.cell(row=4, column=1).value == "TOTAL"

    # Invalid range rejected
    assert client.get("/api/reports", params={"startDate": d3, "endDate": d1}).status_code == 400


def test_sqlite_online_backup_and_retention(tmp_path: Path, client: TestClient, staff_client: TestClient):
    import sqlite3

    src_db = tmp_path / "source.db"
    conn = sqlite3.connect(str(src_db))
    conn.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, val TEXT)")
    conn.execute("INSERT INTO sample (val) VALUES ('ok')")
    conn.commit()
    conn.close()

    backup_dir = tmp_path / "backups"
    b1 = create_sqlite_backup(source_db_path=src_db, backup_dir=backup_dir, keep_count=2)
    b2 = create_sqlite_backup(source_db_path=src_db, backup_dir=backup_dir, keep_count=2)
    b3 = create_sqlite_backup(source_db_path=src_db, backup_dir=backup_dir, keep_count=2)

    assert b3.exists()
    remaining = list_backups(backup_dir)
    assert len(remaining) == 2
    assert b1.name not in [r["filename"] for r in remaining]
    assert b2.name in [r["filename"] for r in remaining] or b3.name in [r["filename"] for r in remaining]

    # Verify backup is a valid readable SQLite database
    chk = sqlite3.connect(str(b3))
    assert chk.execute("SELECT val FROM sample").fetchone()[0] == "ok"
    chk.close()

    # Backups endpoint is Admin-only
    assert staff_client.get("/api/backups").status_code == 403
    assert staff_client.post("/api/backups").status_code == 403
    assert client.get("/api/backups").status_code == 200


def test_obsolete_direct_email_endpoints_removed(client: TestClient, staff_client: TestClient):
    today = date.today().isoformat()
    # Direct unapproved email endpoints and old 2-tab endpoints were removed
    assert client.post("/api/reports/send-email", params={"startDate": today, "endDate": today}).status_code == 404
    assert client.get("/api/reports/month-end/download").status_code == 404
    assert client.post("/api/reports/month-end/send").status_code == 404

    # New unified SMTP diagnostic endpoints are Admin-only
    assert staff_client.post("/api/auditor/email/test-connection").status_code == 403
    assert staff_client.post("/api/auditor/email/send-test").status_code == 403

    # Missing config produces a clear structured error
    with patch.object(settings, "smtp_host", ""), patch.object(settings, "report_email_to", ""):
        res = client.post("/api/auditor/email/test-connection")
        assert res.status_code == 400
        assert "SMTP_HOST" in res.json()["detail"]

    # With SMTP config, connection test and plain-text test email work without attachments
    with (
        patch.object(settings, "smtp_host", "smtp.gmail.com"),
        patch.object(settings, "smtp_port", 587),
        patch.object(settings, "smtp_user", "sender@gmail.com"),
        patch.object(settings, "smtp_password", "abcd efgh ijkl mnop"),
        patch.object(settings, "report_email_to", "owner@example.local"),
        patch.object(settings, "smtp_use_tls", True),
        patch("app.services.emailer.smtplib.SMTP") as mock_smtp,
    ):
        assert verify_smtp_connection()["ok"] is True
        mock_smtp.return_value.login.assert_called_once_with("sender@gmail.com", "abcdefghijklmnop")
        send_res = send_test_email()
        assert send_res["ok"] is True
        assert send_res["hasAttachment"] is False
        mock_smtp.return_value.send_message.assert_called_once()
