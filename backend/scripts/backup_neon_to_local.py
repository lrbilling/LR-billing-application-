"""
Cross-platform daily backup: Neon PostgreSQL -> local dated .sql file -> new local Postgres DB -> row-count check.

Works identically on macOS and Windows:
- Uses pathlib only (no hardcoded paths or OS-specific date/shell commands).
- Reads DIRECT_DATABASE_URL, PG_BIN_DIR, LOCAL_PG_HOST, LOCAL_PG_PORT,
  LOCAL_PG_USER, and LOCAL_PG_PASSWORD from backend/.env.
- Never prints or logs passwords, API keys, or full connection strings.
- Passes credentials strictly via subprocess environment variables (PGPASSWORD),
  never as CLI arguments.
- Writes dump to a temporary file first and renames ONLY on exit code 0 + non-empty output
  (never overwrites an existing good backup).
- Stops immediately on any error and writes a timestamped log file.
- Warns if a dump exceeds 100 MB.
- Keeps the last 14 good .sql backups PLUS the first good backup of each month
  (and the matching local backup databases); deletes older ones ONLY AFTER dump,
  restore, AND row-count verification ALL succeed.

Usage:
  macOS:   backend/scripts/backup_neon_to_local.sh
  Windows: backend\\scripts\\backup_neon_to_local.bat
  Direct:  python backend/scripts/backup_neon_to_local.py [--keep 8] [--dump-only]
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

from dotenv import dotenv_values

BACKEND_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = BACKEND_DIR / ".env"
BACKUP_DIR = BACKEND_DIR / "backups"
LOG_DIR = BACKUP_DIR / "logs"
BACKUP_PREFIX = "lr_residency_"
LOCAL_DB_PREFIX = "lr_residency_backup_"
DEFAULT_KEEP = 14
WARN_SIZE_BYTES = 100 * 1024 * 1024  # 100 MiB warning threshold
IST = ZoneInfo("Asia/Kolkata")


class BackupError(RuntimeError):
    """Raised on any backup/restore/verification failure so execution stops immediately."""


class SafeLogger:
    """Writes timestamped lines to stdout and a dedicated log file with secret scrubbing."""

    def __init__(self, log_path: Path, secrets: list[str]) -> None:
        self.log_path = log_path
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._secrets = [s for s in secrets if s and len(s) >= 4]

    def _scrub(self, text: str) -> str:
        clean = text
        for sec in self._secrets:
            clean = clean.replace(sec, "***")
        # Also scrub any embedded user:password@host URLs defensively
        clean = re.sub(r"(postgres(?:ql)?(?:\+\w+)?://[^:/@\s]+):[^@\s]+@", r"\1:***@", clean)
        return clean

    def log(self, level: str, message: str) -> None:
        ts = datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")
        line = f"[{ts}] [{level}] {self._scrub(message)}"
        print(line, flush=True)
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def info(self, message: str) -> None:
        self.log("INFO", message)

    def warning(self, message: str) -> None:
        self.log("WARNING", message)

    def error(self, message: str) -> None:
        self.log("ERROR", message)


def _strip_quotes(val: str) -> str:
    return val.strip().strip('"').strip("'").strip()


def _find_pg_tool(tool_name: str, pg_bin_dir: str) -> Path:
    """Resolves pg_dump / psql / createdb from PG_BIN_DIR (.env) or system PATH."""
    exe_suffix = ".exe" if os.name == "nt" else ""
    candidate_name = f"{tool_name}{exe_suffix}"

    if pg_bin_dir:
        bin_path = Path(pg_bin_dir).expanduser()
        direct = bin_path / candidate_name
        if direct.is_file():
            return direct
        # Allow omitting .exe in edge cases
        alt = bin_path / tool_name
        if alt.is_file():
            return alt
        raise BackupError(
            f"Could not find '{candidate_name}' inside PG_BIN_DIR='{bin_path}'. "
            "Check PG_BIN_DIR in backend/.env."
        )

    found = shutil.which(tool_name)
    if found:
        return Path(found)
    raise BackupError(
        f"'{tool_name}' was not found on PATH. Install PostgreSQL 18 client tools "
        "and/or set PG_BIN_DIR in backend/.env."
    )


def _extract_pg_conn(url: str) -> dict[str, str]:
    """Parses a PostgreSQL URL into libpq environment variables (password never passed as CLI arg)."""
    clean = url.strip()
    if clean.startswith("postgresql+psycopg://"):
        clean = "postgresql://" + clean[len("postgresql+psycopg://"):]
    elif clean.startswith("postgres://"):
        clean = "postgresql://" + clean[len("postgres://"):]

    parts = urlsplit(clean)
    if not parts.hostname or not parts.path.lstrip("/"):
        raise BackupError("DIRECT_DATABASE_URL is invalid (missing host or database name).")

    return {
        "PGHOST": parts.hostname,
        "PGPORT": str(parts.port or 5432),
        "PGDATABASE": unquote(parts.path.lstrip("/")),
        "PGUSER": unquote(parts.username or ""),
        "PGPASSWORD": unquote(parts.password or ""),
    }


def _extract_query_ssl(url: str) -> dict[str, str]:
    """Forwards sslmode / channel_binding query parameters via libpq env vars when present."""
    from urllib.parse import parse_qs

    out: dict[str, str] = {}
    q = parse_qs(urlsplit(url).query)
    if q.get("sslmode"):
        out["PGSSLMODE"] = q["sslmode"][0]
    if q.get("channel_binding"):
        out["PGCHANNELBINDING"] = q["channel_binding"][0]
    return out


def _run(cmd: list[str], env: dict[str, str], logger: SafeLogger, step: str) -> subprocess.CompletedProcess[str]:
    try:
        proc = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise BackupError(f"{step} failed to launch: {exc}") from exc

    if proc.returncode != 0:
        stderr_snippet = (proc.stderr or proc.stdout or "").strip()[:1200]
        raise BackupError(f"{step} failed (exit {proc.returncode}): {stderr_snippet}")
    return proc


def _list_public_table_counts(
    psql_bin: Path,
    pg_env: dict[str, str],
    db_name: str,
    logger: SafeLogger,
    label: str,
) -> dict[str, int]:
    """Queries exact row counts for every table in schema 'public' via psql."""
    env = pg_env.copy()
    env["PGDATABASE"] = db_name
    table_query = (
        "SELECT tablename FROM pg_tables "
        "WHERE schemaname = 'public' ORDER BY tablename;"
    )
    res = _run(
        [str(psql_bin), "-X", "-t", "-A", "-v", "ON_ERROR_STOP=1", "-c", table_query],
        env=env,
        logger=logger,
        step=f"List tables ({label})",
    )
    tables = [line.strip() for line in res.stdout.splitlines() if line.strip()]
    if not tables:
        raise BackupError(f"No tables found in schema 'public' of {label} ({db_name}).")

    # Fetch all row counts in a single fast round-trip
    union_parts = [
        f"SELECT '{tbl}' AS t, COUNT(*)::bigint AS c FROM public.\"{tbl}\""
        for tbl in tables
    ]
    count_sql = " UNION ALL ".join(union_parts) + " ORDER BY t;"
    res_counts = _run(
        [str(psql_bin), "-X", "-t", "-A", "-F", ",", "-v", "ON_ERROR_STOP=1", "-c", count_sql],
        env=env,
        logger=logger,
        step=f"Count rows ({label})",
    )
    counts: dict[str, int] = {}
    for line in res_counts.stdout.splitlines():
        if "," not in line:
            continue
        t_name, raw_cnt = line.rsplit(",", 1)
        counts[t_name.strip()] = int(raw_cnt.strip())
    return counts


def _parse_backup_month_and_stamp(name: str) -> Optional[tuple[str, str]]:
    """
    Extracts ('YYYY-MM', 'YYYYMMDDHHMMSS') from either:
    - SQL backup filename: lr_residency_YYYY-MM-DD_HHMMSS.sql
    - Local DB name:       lr_residency_backup_YYYYMMDD_HHMMSS
    """
    m_sql = re.fullmatch(r"lr_residency_(\d{4})-(\d{2})-(\d{2})_(\d{6})\.sql", name)
    if m_sql:
        y, mo, d, t = m_sql.groups()
        return (f"{y}-{mo}", f"{y}{mo}{d}{t}")
    m_db = re.fullmatch(r"lr_residency_backup_(\d{4})(\d{2})(\d{2})_(\d{6})", name)
    if m_db:
        y, mo, d, t = m_db.groups()
        return (f"{y}-{mo}", f"{y}{mo}{d}{t}")
    return None


def select_backups_to_prune(names: list[str], keep: int) -> list[str]:
    """
    Returns backup names eligible for deletion under the retention rule:
    - Always keep the newest `keep` backups (default 14).
    - Always keep the first (earliest) good backup of each month (`YYYY-MM`).
      When a day-01 backup exists, it is naturally the earliest of that month;
      if the PC was off on the 1st, the earliest backup taken that month is kept.
    - Unrecognized names are never deleted.
    """
    parsed: list[tuple[str, str, str]] = []  # (stamp, month, name)
    for name in names:
        meta = _parse_backup_month_and_stamp(name)
        if meta is not None:
            month, stamp = meta
            parsed.append((stamp, month, name))

    if not parsed:
        return []

    # Newest `keep` names
    by_newest = sorted(parsed, key=lambda x: x[0], reverse=True)
    keep_set = {x[2] for x in by_newest[: max(1, keep)]}

    # First (earliest) good backup per month
    first_of_month: dict[str, str] = {}
    for _stamp, month, name in sorted(parsed, key=lambda x: x[0]):
        if month not in first_of_month:
            first_of_month[month] = name
    keep_set.update(first_of_month.values())

    return [name for _stamp, _month, name in by_newest if name not in keep_set]


def check_dump_size_warning(size_bytes: int, logger: SafeLogger, threshold_bytes: int = WARN_SIZE_BYTES) -> bool:
    """Logs a prominent WARNING when a dump exceeds 100 MB without failing the backup."""
    if size_bytes > threshold_bytes:
        size_mb = size_bytes / (1024 * 1024)
        thresh_mb = threshold_bytes / (1024 * 1024)
        logger.warning(
            f"Dump size {size_mb:.1f} MB exceeds the {thresh_mb:.0f} MB warning threshold! "
            "Check database growth and Neon/local disk storage."
        )
        return True
    return False


def _prune_old_sql_backups(backup_dir: Path, keep: int, logger: SafeLogger) -> None:
    files_by_name = {
        p.name: p for p in backup_dir.glob(f"{BACKUP_PREFIX}*.sql") if p.is_file()
    }
    to_delete = select_backups_to_prune(list(files_by_name.keys()), keep)
    for name in to_delete:
        files_by_name[name].unlink(missing_ok=True)
        logger.info(f"Pruned old SQL backup: {name}")


def _prune_old_local_dbs(
    psql_bin: Path,
    local_env: dict[str, str],
    keep: int,
    logger: SafeLogger,
) -> None:
    admin_env = local_env.copy()
    admin_env["PGDATABASE"] = "postgres"
    sql = (
        f"SELECT datname FROM pg_database "
        f"WHERE datname LIKE '{LOCAL_DB_PREFIX}%' AND NOT datistemplate "
        f"ORDER BY datname DESC;"
    )
    res = _run(
        [str(psql_bin), "-X", "-t", "-A", "-v", "ON_ERROR_STOP=1", "-c", sql],
        env=admin_env,
        logger=logger,
        step="List local backup databases for retention",
    )
    dbs = [line.strip() for line in res.stdout.splitlines() if line.strip()]
    to_delete = select_backups_to_prune(dbs, keep)
    for stale_db in to_delete:
        if not stale_db.startswith(LOCAL_DB_PREFIX) or not re.fullmatch(r"[a-zA-Z0-9_]+", stale_db):
            continue
        drop_sql = f'DROP DATABASE IF EXISTS "{stale_db}";'
        _run(
            [str(psql_bin), "-X", "-v", "ON_ERROR_STOP=1", "-c", drop_sql],
            env=admin_env,
            logger=logger,
            step=f"Drop old local backup database {stale_db}",
        )
        logger.info(f"Pruned old local backup database: {stale_db}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Daily Neon PostgreSQL -> local backup & verify")
    parser.add_argument(
        "--keep",
        type=int,
        default=DEFAULT_KEEP,
        help="Number of recent backups to keep in addition to first-of-each-month (default: 14)",
    )
    parser.add_argument(
        "--dump-only",
        action="store_true",
        help="Only dump Neon to a dated .sql file (skips local Postgres restore & retention pruning).",
    )
    args = parser.parse_args()
    keep_count = max(1, int(args.keep))

    now_ist = datetime.now(IST)
    stamp_file = now_ist.strftime("%Y-%m-%d_%H%M%S")
    stamp_db = now_ist.strftime("%Y%m%d_%H%M%S")
    log_path = LOG_DIR / f"backup_{stamp_file}.log"

    cfg = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
    direct_url = _strip_quotes(str(os.environ.get("DIRECT_DATABASE_URL") or cfg.get("DIRECT_DATABASE_URL") or ""))
    pg_bin_dir = _strip_quotes(str(os.environ.get("PG_BIN_DIR") or cfg.get("PG_BIN_DIR") or ""))
    local_host = _strip_quotes(str(os.environ.get("LOCAL_PG_HOST") or cfg.get("LOCAL_PG_HOST") or "127.0.0.1"))
    local_port = _strip_quotes(str(os.environ.get("LOCAL_PG_PORT") or cfg.get("LOCAL_PG_PORT") or "5432"))
    local_user = _strip_quotes(str(os.environ.get("LOCAL_PG_USER") or cfg.get("LOCAL_PG_USER") or "postgres"))
    local_password = _strip_quotes(str(os.environ.get("LOCAL_PG_PASSWORD") or cfg.get("LOCAL_PG_PASSWORD") or ""))

    secrets_to_scrub: list[str] = [direct_url, local_password]
    if direct_url:
        try:
            neon_pw = _extract_pg_conn(direct_url).get("PGPASSWORD", "")
            if neon_pw:
                secrets_to_scrub.append(neon_pw)
        except BackupError:
            pass

    logger = SafeLogger(log_path, secrets_to_scrub)
    temp_dump_path: Optional[Path] = None

    try:
        logger.info("Starting Neon PostgreSQL backup job ...")
        if not direct_url:
            raise BackupError("DIRECT_DATABASE_URL is not set in backend/.env.")

        pg_dump_bin = _find_pg_tool("pg_dump", pg_bin_dir)
        psql_bin = _find_pg_tool("psql", pg_bin_dir)

        neon_conn_vars = _extract_pg_conn(direct_url)
        neon_conn_vars.update(_extract_query_ssl(direct_url))
        neon_env = os.environ.copy()
        neon_env.update(neon_conn_vars)

        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        final_sql_path = BACKUP_DIR / f"{BACKUP_PREFIX}{stamp_file}.sql"
        if final_sql_path.exists():
            raise BackupError(f"Backup file already exists (refusing to overwrite): {final_sql_path.name}")
        temp_dump_path = BACKUP_DIR / f"{BACKUP_PREFIX}{stamp_file}.sql.tmp"

        # 1. Dump Neon database to temporary .sql.tmp file
        logger.info(f"Running pg_dump from Neon database '{neon_conn_vars['PGDATABASE']}' ...")
        _run(
            [
                str(pg_dump_bin),
                "--format=plain",
                "--no-owner",
                "--no-acl",
                "--encoding=UTF8",
                f"--file={temp_dump_path}",
            ],
            env=neon_env,
            logger=logger,
            step="pg_dump from Neon",
        )

        if not temp_dump_path.exists() or temp_dump_path.stat().st_size == 0:
            raise BackupError("pg_dump produced an empty file.")

        # Atomically promote temp dump -> final dated .sql file
        temp_dump_path.replace(final_sql_path)
        temp_dump_path = None
        dump_size_bytes = final_sql_path.stat().st_size
        size_kb = round(dump_size_bytes / 1024, 1)
        logger.info(f"Dump verified and saved: {final_sql_path.name} ({size_kb} KB)")
        check_dump_size_warning(dump_size_bytes, logger)

        if args.dump_only:
            logger.info("--dump-only specified: skipping local PostgreSQL restore and retention pruning.")
            logger.info(f"Backup log written to: {log_path}")
            return 0

        # 2. Restore into a brand-new dated local PostgreSQL database
        local_env = os.environ.copy()
        local_env["PGHOST"] = local_host
        local_env["PGPORT"] = local_port
        local_env["PGUSER"] = local_user
        if local_password:
            local_env["PGPASSWORD"] = local_password
        else:
            local_env.pop("PGPASSWORD", None)

        new_local_db = f"{LOCAL_DB_PREFIX}{stamp_db}"
        logger.info(f"Creating local PostgreSQL database '{new_local_db}' on {local_host}:{local_port} ...")
        admin_env = local_env.copy()
        admin_env["PGDATABASE"] = "postgres"
        _run(
            [
                str(psql_bin),
                "-X",
                "-v",
                "ON_ERROR_STOP=1",
                "-c",
                f'CREATE DATABASE "{new_local_db}" ENCODING \'UTF8\';',
            ],
            env=admin_env,
            logger=logger,
            step="Create local backup database",
        )

        logger.info(f"Restoring {final_sql_path.name} into local database '{new_local_db}' ...")
        restore_env = local_env.copy()
        restore_env["PGDATABASE"] = new_local_db
        _run(
            [str(psql_bin), "-X", "-v", "ON_ERROR_STOP=1", "-f", str(final_sql_path)],
            env=restore_env,
            logger=logger,
            step="Restore SQL into local database",
        )

        # 3. Compare row counts for EVERY table between Neon and restored local DB
        logger.info("Comparing row counts between Neon and restored local database ...")
        neon_counts = _list_public_table_counts(
            psql_bin, neon_env, neon_conn_vars["PGDATABASE"], logger, "Neon"
        )
        local_counts = _list_public_table_counts(
            psql_bin, local_env, new_local_db, logger, f"Local ({new_local_db})"
        )

        all_tables = sorted(set(neon_counts) | set(local_counts))
        mismatches: list[str] = []
        for tbl in all_tables:
            n_val = neon_counts.get(tbl)
            l_val = local_counts.get(tbl)
            if n_val != l_val:
                mismatches.append(f"{tbl}: neon={n_val} local={l_val}")

        if mismatches:
            raise BackupError(
                f"Row-count mismatch after restore ({len(mismatches)} table(s)): "
                + ", ".join(mismatches[:10])
            )

        total_rows = sum(local_counts.values())
        logger.info(
            f"Verification PASSED: {len(all_tables)} tables, {total_rows} total rows match 100%."
        )

        # 4. ONLY AFTER full success (dump + restore + count match), prune older than last `keep`
        _prune_old_sql_backups(BACKUP_DIR, keep_count, logger)
        _prune_old_local_dbs(psql_bin, local_env, keep_count, logger)

        logger.info("Daily backup completed successfully.")
        logger.info(f"Log saved to: {log_path}")
        return 0

    except BackupError as exc:
        logger.error(str(exc))
        logger.error("Backup stopped. Existing backups and local databases were NOT deleted.")
        if temp_dump_path is not None and temp_dump_path.exists():
            temp_dump_path.unlink(missing_ok=True)
        return 1
    except Exception as exc:
        logger.error(f"Unexpected error: {exc}")
        logger.error("Backup stopped. Existing backups and local databases were NOT deleted.")
        if temp_dump_path is not None and temp_dump_path.exists():
            temp_dump_path.unlink(missing_ok=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
