import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from backup_neon_to_local import (  # noqa: E402
    DEFAULT_KEEP,
    WARN_SIZE_BYTES,
    SafeLogger,
    check_dump_size_warning,
    select_backups_to_prune,
)


def test_default_keep_is_14_and_100mb_warning() -> None:
    assert DEFAULT_KEEP == 14
    assert WARN_SIZE_BYTES == 100 * 1024 * 1024


def test_retention_keeps_last_14_plus_first_of_each_month_sql() -> None:
    # Oct: 01, 02, 15 (no overlap with last 14) -> keep 01 only
    # Nov: 05 (day 01 missing!), 10, 20 -> fallback keeps earliest (Nov 05)
    # Dec: 01 + 17..30 (14 days) -> keep all 14 newest (17..30) PLUS Dec 01
    names = [
        "lr_residency_2026-10-01_020000.sql",
        "lr_residency_2026-10-02_020000.sql",
        "lr_residency_2026-10-15_020000.sql",
        "lr_residency_2026-11-05_020000.sql",
        "lr_residency_2026-11-10_020000.sql",
        "lr_residency_2026-11-20_020000.sql",
        "lr_residency_2026-12-01_020000.sql",
        "lr_residency_2026-12-01_090000.sql",  # second run on Dec 01 -> can prune
        "lr_residency_2026-12-10_020000.sql",
    ] + [f"lr_residency_2026-12-{day:02d}_020000.sql" for day in range(17, 31)]
    names.append("unrelated_manual_file.sql")

    to_delete = select_backups_to_prune(names, keep=14)
    kept = set(names) - set(to_delete)

    # All 14 newest Dec 17..30 kept
    for day in range(17, 31):
        assert f"lr_residency_2026-12-{day:02d}_020000.sql" in kept

    # First of each month kept (exact 01 for Oct & Dec; earliest 05 for Nov)
    assert "lr_residency_2026-10-01_020000.sql" in kept
    assert "lr_residency_2026-11-05_020000.sql" in kept
    assert "lr_residency_2026-12-01_020000.sql" in kept

    # Unrelated files never touched
    assert "unrelated_manual_file.sql" in kept

    # Old non-first-of-month entries pruned
    assert set(to_delete) == {
        "lr_residency_2026-10-02_020000.sql",
        "lr_residency_2026-10-15_020000.sql",
        "lr_residency_2026-11-10_020000.sql",
        "lr_residency_2026-11-20_020000.sql",
        "lr_residency_2026-12-01_090000.sql",
        "lr_residency_2026-12-10_020000.sql",
    }


def test_retention_matches_local_postgres_database_names() -> None:
    dbs = [
        "lr_residency_backup_20261101_023000",
        "lr_residency_backup_20261112_023000",
    ] + [f"lr_residency_backup_202612{day:02d}_023000" for day in range(17, 31)]

    to_delete = select_backups_to_prune(dbs, keep=14)
    assert to_delete == ["lr_residency_backup_20261112_023000"]


def test_100mb_warning_logged_without_failing(tmp_path: Path) -> None:
    log_file = tmp_path / "test.log"
    logger = SafeLogger(log_file, secrets=["supersecretpassword"])

    # Under threshold -> no warning
    assert check_dump_size_warning(50 * 1024 * 1024, logger) is False
    assert check_dump_size_warning(100 * 1024 * 1024, logger) is False
    assert "[WARNING]" not in (log_file.read_text(encoding="utf-8") if log_file.exists() else "")

    # Over 100 MB -> logs warning
    assert check_dump_size_warning(105 * 1024 * 1024, logger) is True
    log_text = log_file.read_text(encoding="utf-8")
    assert "[WARNING]" in log_text
    assert "105.0 MB" in log_text

    # Secret scrubbing works
    logger.error("postgresql://user:supersecretpassword@host/db failed")
    assert "supersecretpassword" not in log_file.read_text(encoding="utf-8")
