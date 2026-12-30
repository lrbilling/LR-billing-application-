"""
One-shot, verified data migration from local SQLite -> Neon PostgreSQL 18.

Safety guarantees:
- Opens SQLite in READ-ONLY mode (`mode=ro`); NEVER modifies the original .db file.
- Preserves ALL exact IDs, timestamps, invoice numbers, and paise amounts (BigInteger).
- Inserts rows in FK-safe dependency order inside a single PostgreSQL transaction.
- Resets any serial/identity sequences if present via pg_get_serial_sequence + setval.
- Verifies invoice_sequences.next_seq > max numeric suffix in used_invoice_numbers.
- Compares EVERY table's row count AND ALL key money totals (in paise) between SQLite & Postgres.
- Never prints connection strings, passwords, or secrets.

Usage (from backend/ directory):
    MIGRATE_TARGET_URL=... .venv/bin/python scripts/migrate_sqlite_to_postgres.py
  (If MIGRATE_TARGET_URL is omitted, reads DIRECT_DATABASE_URL from backend/.env.)
"""

from __future__ import annotations

import os
import re
import sqlite3
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

# Allow running directly from backend/scripts/
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Integer, MetaData, create_engine, inspect, text

from app import models  # noqa: F401
from app.config import normalize_sqlalchemy_url, settings
from app.database import Base


def _coerce_value(val: Any, col_type: Any) -> Any:
    if val is None:
        return None
    if isinstance(col_type, Boolean):
        return bool(int(val)) if isinstance(val, (int, str)) and str(val).isdigit() else bool(val)
    if isinstance(col_type, Date) and not isinstance(col_type, DateTime):
        if isinstance(val, date):
            return val
        return date.fromisoformat(str(val)[:10])
    if isinstance(col_type, DateTime):
        if isinstance(val, datetime):
            dt = val
        else:
            raw = str(val).strip().replace(" ", "T")
            if raw.endswith("Z"):
                raw = raw[:-1] + "+00:00"
            dt = datetime.fromisoformat(raw)
        if col_type.timezone and dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    if isinstance(col_type, (Integer, BigInteger)):
        return int(val)
    return val


def main() -> int:
    sqlite_path = Path(
        os.environ.get("MIGRATE_SQLITE_PATH", str(BACKEND_DIR / "data" / "hotel_billing.db"))
    ).resolve()
    if not sqlite_path.exists():
        print(f"ERROR: SQLite file not found: {sqlite_path}")
        return 1

    target_raw = (
        os.environ.get("MIGRATE_TARGET_URL", "").strip()
        or settings.direct_database_url.strip()
    )
    if not target_raw:
        print("ERROR: Set MIGRATE_TARGET_URL or DIRECT_DATABASE_URL in backend/.env.")
        return 1

    target_url = normalize_sqlalchemy_url(target_raw)
    if not target_url.startswith("postgresql"):
        print("ERROR: Target database must be PostgreSQL.")
        return 1

    # Open SQLite strictly read-only so source file is guaranteed untouched
    sqlite_uri = sqlite_path.as_uri() + "?mode=ro"
    src_conn = sqlite3.connect(sqlite_uri, uri=True)
    src_conn.row_factory = sqlite3.Row

    pg_engine = create_engine(target_url, future=True)

    try:
        src_tables = {
            r[0]
            for r in src_conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        pg_insp = inspect(pg_engine)
        pg_tables = set(pg_insp.get_table_names())

        # ORM FK-sorted order guarantees parents are inserted before children,
        # followed by any reflected legacy tables (e.g. auditor_*, fixed_assets).
        orm_table_names = {t.name for t in Base.metadata.sorted_tables}
        ordered_tables = [t for t in Base.metadata.sorted_tables if t.name in src_tables and t.name in pg_tables]
        legacy_meta = MetaData()
        legacy_names = sorted(t for t in src_tables if t in pg_tables and t not in orm_table_names and t != "alembic_version")
        if legacy_names:
            legacy_meta.reflect(bind=pg_engine, only=legacy_names)
            ordered_tables.extend([t for t in legacy_meta.sorted_tables if t.name in legacy_names])
        missing_in_pg = sorted(t for t in src_tables if t not in pg_tables and t != "alembic_version")
        if missing_in_pg:
            print(f"ERROR: Tables missing in Postgres (run alembic upgrade head first): {missing_in_pg}")
            return 1

        print(f"Migrating {len(ordered_tables)} tables from {sqlite_path.name} -> PostgreSQL ...")

        with pg_engine.begin() as pg_conn:
            # Guard: refuse to double-insert into non-empty target tables
            non_empty = []
            for table in ordered_tables:
                cnt = pg_conn.execute(text(f'SELECT COUNT(*) FROM "{table.name}"')).scalar_one()
                if cnt > 0:
                    non_empty.append((table.name, cnt))
            if non_empty:
                print(f"ERROR: Target PostgreSQL DB is not empty: {non_empty[:10]}")
                print("Aborting to prevent duplicate rows.")
                return 1

            # Insert every table in FK-safe order preserving exact IDs
            for table in ordered_tables:
                src_cols = [
                    r[1] for r in src_conn.execute(f'PRAGMA table_info("{table.name}")').fetchall()
                ]
                common_cols = [c.name for c in table.columns if c.name in src_cols]
                col_types = {c.name: c.type for c in table.columns if c.name in common_cols}

                quoted_cols = ", ".join('"' + c + '"' for c in common_cols)
                select_sql = f'SELECT {quoted_cols} FROM "{table.name}"'
                rows = src_conn.execute(select_sql).fetchall()
                if not rows:
                    continue

                payload = [
                    {c: _coerce_value(row[c], col_types[c]) for c in common_cols}
                    for row in rows
                ]
                pg_conn.execute(table.insert(), payload)

            # Reset any integer serial/identity sequences if present
            seq_reset_count = 0
            for table in ordered_tables:
                for col in table.columns:
                    if isinstance(col.type, (Integer, BigInteger)):
                        seq = pg_conn.execute(
                            text("SELECT pg_get_serial_sequence(:tbl, :col)"),
                            {"tbl": table.name, "col": col.name},
                        ).scalar_one_or_none()
                        if seq:
                            max_id = pg_conn.execute(
                                text(f'SELECT COALESCE(MAX("{col.name}"), 0) FROM "{table.name}"')
                            ).scalar_one()
                            pg_conn.execute(
                                text("SELECT setval(:seq, :val, true)"),
                                {"seq": seq, "val": max(1, int(max_id))},
                            )
                            seq_reset_count += 1

        print(f"Insert complete (sequences reset: {seq_reset_count}). Running verification ...")

        # Compare EVERY table row count
        mismatches: list[str] = []
        with pg_engine.connect() as pg_conn:
            print("\nTable Row Counts (SQLite vs Postgres):")
            total_src = 0
            total_pg = 0
            for table in ordered_tables:
                c_src = src_conn.execute(f'SELECT COUNT(*) FROM "{table.name}"').fetchone()[0]
                c_pg = pg_conn.execute(text(f'SELECT COUNT(*) FROM "{table.name}"')).scalar_one()
                total_src += c_src
                total_pg += c_pg
                mark = "OK" if c_src == c_pg else "MISMATCH"
                if c_src != c_pg:
                    mismatches.append(f"Row count mismatch on {table.name}: sqlite={c_src} pg={c_pg}")
                print(f"  {table.name:<28} sqlite={c_src:<5} pg={c_pg:<5} [{mark}]")
            print(f"  {'TOTAL':<28} sqlite={total_src:<5} pg={total_pg:<5}")

            # Compare ALL money totals (exact paise integers)
            money_checks = [
                ("bills", "SELECT COUNT(*), COALESCE(SUM(total_paise),0), COALESCE(SUM(tax_paise),0), COALESCE(SUM(amount_received_paise),0), COALESCE(SUM(balance_paise),0) FROM bills"),
                ("billing_records", "SELECT COUNT(*), COALESCE(SUM(total_paise),0), COALESCE(SUM(tax_paise),0), COALESCE(SUM(amount_received_paise),0), COALESCE(SUM(balance_paise),0) FROM billing_records"),
                ("non_billing_records", "SELECT COUNT(*), COALESCE(SUM(total_paise),0), COALESCE(SUM(tax_paise),0), COALESCE(SUM(amount_received_paise),0), COALESCE(SUM(balance_paise),0) FROM non_billing_records"),
                ("booking_payments", "SELECT COUNT(*), COALESCE(SUM(amount_paise),0) FROM booking_payments"),
                ("expenses", "SELECT COUNT(*), COALESCE(SUM(amount_paise),0) FROM expenses"),
            ]
            print("\nMoney Totals in Paise (SQLite vs Postgres):")
            for label, sql in money_checks:
                s_vals = tuple(int(x) for x in src_conn.execute(sql).fetchone())
                p_vals = tuple(int(x) for x in pg_conn.execute(text(sql)).fetchone())
                mark = "OK" if s_vals == p_vals else "MISMATCH"
                if s_vals != p_vals:
                    mismatches.append(f"Money mismatch on {label}: sqlite={s_vals} pg={p_vals}")
                print(f"  {label:<22} sqlite={s_vals} pg={p_vals} [{mark}]")

            # Verify invoice_sequences.next_seq > max numeric suffix in used_invoice_numbers
            seqs = dict(
                pg_conn.execute(text("SELECT financial_year, next_seq FROM invoice_sequences")).fetchall()
            )
            used = pg_conn.execute(
                text("SELECT financial_year, invoice_number FROM used_invoice_numbers")
            ).fetchall()
            max_by_fy: dict[str, int] = {}
            for fy, inv_no in used:
                m = re.search(r"/(\d+)$", str(inv_no))
                if m:
                    max_by_fy[fy] = max(max_by_fy.get(fy, 0), int(m.group(1)))
            print("\nInvoice Sequences Check:")
            for fy, nxt in seqs.items():
                mx = max_by_fy.get(fy, 0)
                ok = int(nxt) > mx
                if not ok:
                    mismatches.append(f"Invoice seq too low for {fy}: next_seq={nxt} <= max_used={mx}")
                print(f"  FY {fy}: next_seq={nxt} max_used={mx} [{'OK' if ok else 'ERROR'}]")

        if mismatches:
            print("\nVERIFICATION FAILED:")
            for msg in mismatches:
                print("  -", msg)
            return 2

        print("\nSUCCESS: All row counts, money totals (paise), and invoice sequences match 100%!")
        return 0
    finally:
        src_conn.close()
        pg_engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
