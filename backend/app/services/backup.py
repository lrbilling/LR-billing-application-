import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.config import settings


def resolve_sqlite_db_path(database_url: Optional[str] = None) -> Path:
    url = database_url or settings.database_url
    if not url.startswith("sqlite:///"):
        raise ValueError("Online backup supports local SQLite databases only.")
    raw = url.removeprefix("sqlite:///")
    if raw == ":memory:":
        raise ValueError("Cannot back up an in-memory SQLite database.")
    return Path(raw).expanduser().resolve()


def create_sqlite_backup(
    *,
    source_db_path: Optional[Path] = None,
    backup_dir: Optional[Path] = None,
    keep_count: Optional[int] = None,
) -> Path:
    """
    Creates a consistent hot backup using SQLite's online backup API (safe with WAL mode),
    then prunes oldest backups beyond keep_count.
    """
    src_path = source_db_path or resolve_sqlite_db_path()
    if not src_path.exists():
        raise FileNotFoundError(f"SQLite database not found at {src_path}")

    target_dir = (backup_dir or Path(settings.backup_dir)).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    dest_path = target_dir / f"hotel_billing_backup_{timestamp}.db"

    src_conn = sqlite3.connect(str(src_path))
    dest_conn = sqlite3.connect(str(dest_path))
    try:
        src_conn.backup(dest_conn)
    finally:
        dest_conn.close()
        src_conn.close()

    # Retention cleanup
    limit = keep_count if keep_count is not None else settings.backup_keep_count
    if limit > 0:
        backups = sorted(
            target_dir.glob("hotel_billing_backup_*.db"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for stale in backups[limit:]:
            stale.unlink(missing_ok=True)

    return dest_path


def list_backups(backup_dir: Optional[Path] = None) -> list[dict[str, object]]:
    target_dir = (backup_dir or Path(settings.backup_dir)).expanduser().resolve()
    if not target_dir.exists():
        return []
    files = sorted(
        target_dir.glob("hotel_billing_backup_*.db"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return [
        {
            "filename": f.name,
            "sizeBytes": f.stat().st_size,
            "createdAt": datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc).isoformat(),
        }
        for f in files
    ]
