"""Unit tests for Google Drive encrypted Neon backup script."""

from __future__ import annotations

import gzip
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import backup_neon_to_gdrive as gdrive  # noqa: E402


def test_drive_retention_keeps_last_14_and_first_of_each_month() -> None:
    files = []
    # 20 days in December 2026 + 2 days in November 2026 + 1 unrelated file
    for day in range(1, 21):
        files.append({"id": f"dec-{day}", "name": f"lr_residency_2026-12-{day:02d}_100000.sql.gz.enc"})
    files.append({"id": "nov-01", "name": "lr_residency_2026-11-01_100000.sql.gz.enc"})
    files.append({"id": "nov-15", "name": "lr_residency_2026-11-15_100000.sql.gz.enc"})
    files.append({"id": "other", "name": "readme.txt"})

    to_prune = {f["name"] for f in gdrive.select_drive_backups_to_prune(files, keep=14)}

    # Keep Dec 7..20 (14 newest) + Dec 1 (first of Dec) + Nov 1 (first of Nov) + ignore readme.txt
    assert "lr_residency_2026-12-01_100000.sql.gz.enc" not in to_prune
    assert "lr_residency_2026-11-01_100000.sql.gz.enc" not in to_prune
    assert "lr_residency_2026-12-07_100000.sql.gz.enc" not in to_prune
    assert "lr_residency_2026-12-20_100000.sql.gz.enc" not in to_prune
    assert "readme.txt" not in to_prune

    # Dec 2..6 and Nov 15 should be pruned
    assert "lr_residency_2026-12-02_100000.sql.gz.enc" in to_prune
    assert "lr_residency_2026-12-06_100000.sql.gz.enc" in to_prune
    assert "lr_residency_2026-11-15_100000.sql.gz.enc" in to_prune
    assert len(to_prune) == 6

    # keep=0 disables pruning completely (keep forever in Google Drive)
    assert gdrive.select_drive_backups_to_prune(files, keep=0) == []


def test_has_todays_backup_detects_matching_ist_date() -> None:
    files = [
        {"id": "1", "name": "lr_residency_2026-12-29_100000.sql.gz.enc"},
        {"id": "2", "name": "lr_residency_2026-12-30_043000.sql.gz.enc"},
    ]
    assert gdrive.has_todays_backup(files, "2026-12-30") == "lr_residency_2026-12-30_043000.sql.gz.enc"
    assert gdrive.has_todays_backup(files, "2026-12-31") is None


def test_encrypt_decrypt_roundtrip_with_gzip(tmp_path: Path) -> None:
    sql_data = b"CREATE TABLE test_tbl (id int);\nINSERT INTO test_tbl VALUES (1), (2);\n"
    gz_in = tmp_path / "dump.sql.gz"
    enc_file = tmp_path / "dump.sql.gz.enc"
    gz_out = tmp_path / "restored.sql.gz"
    passphrase = "unit-test-strong-passphrase-123"

    with gzip.open(gz_in, "wb") as fh:
        fh.write(sql_data)

    gdrive.encrypt_file_openssl(gz_in, enc_file, passphrase)
    assert enc_file.exists() and enc_file.stat().st_size > 0
    assert sql_data not in enc_file.read_bytes()

    gdrive.decrypt_file_openssl(enc_file, gz_out, passphrase)
    with gzip.open(gz_out, "rb") as fh:
        assert fh.read() == sql_data


def test_scrub_removes_secrets() -> None:
    text = "Error using secret_token_xyz123 and postgresql://u:pw999@host/db"
    scrubbed = gdrive._scrub(text, ["secret_token_xyz123", "pw999"])
    assert "secret_token_xyz123" not in scrubbed
    assert "pw999" not in scrubbed
    assert "***" in scrubbed


def test_backup_folder_path_year_month_week() -> None:
    from datetime import datetime

    assert gdrive.backup_folder_path(datetime(2026, 12, 31, 10, 0)) == ("2026", "12-December", "Week-5")
    assert gdrive.backup_folder_path(datetime(2027, 1, 1, 10, 0)) == ("2027", "01-January", "Week-1")
    assert gdrive.backup_folder_path(datetime(2027, 1, 7, 10, 0)) == ("2027", "01-January", "Week-1")
    assert gdrive.backup_folder_path(datetime(2027, 1, 8, 10, 0)) == ("2027", "01-January", "Week-2")
    assert gdrive.backup_folder_path(datetime(2027, 1, 22, 10, 0)) == ("2027", "01-January", "Week-4")


def test_record_backup_notification_uses_psql_safely(monkeypatch) -> None:
    captured: dict = {}

    class FakeProc:
        returncode = 0
        stderr = ""

    def fake_run(cmd, input=None, env=None, **_kwargs):
        captured["cmd"] = cmd
        captured["input"] = input
        captured["env"] = env
        return FakeProc()

    monkeypatch.setattr(gdrive.shutil, "which", lambda name: "/usr/bin/psql" if name == "psql" else None)
    monkeypatch.setattr(gdrive.subprocess, "run", fake_run)

    ok = gdrive.record_backup_notification(
        {"PGHOST": "example.neon.tech", "PGDATABASE": "neondb"},
        kind="daily_backup_succeeded",
        icon="check",
        message="Daily backup completed successfully (2026-12-31)",
        severity="success",
        secrets=[],
    )
    assert ok is True
    assert "INSERT INTO app_notifications" in captured["input"]
    assert "message=Daily backup completed successfully (2026-12-31)" in captured["cmd"]
    assert "is_admin_only=true" in captured["cmd"]
    assert captured["env"]["PGHOST"] == "example.neon.tech"
