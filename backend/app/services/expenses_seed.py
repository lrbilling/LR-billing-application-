"""
Additive, non-destructive schema migration & idempotent 22-category seed for Expenses.

Rules:
- Reuses existing `expense_categories`, `expenses`, and `expense_receipts` tables.
- Never deletes existing category rows; unmatched legacy rows are marked `is_active = 0`.
- Reuses the 5 matching legacy rows (exact match `Repairs & Maintenance` plus the
  4 approved close matches) without creating duplicates.
- Exactly 22 active categories after seeding: 8 allow_staff=True, 14 allow_staff=False.
- Idempotent: re-running never duplicates rows or overwrites Admin-toggled permissions.
"""

from datetime import datetime, timezone
import uuid

from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from app.models import ExpenseCategory

# (name, kind, allow_staff, sort_order, legacy_id_to_reuse_if_present)
REQUIRED_EXPENSE_CATEGORIES: list[tuple[str, str, bool, int, str | None]] = [
    # --- 8 Admin + Staff categories ---
    ("Bed & Linen Expenses", "operating", True, 1, None),
    ("Toiletries", "operating", True, 2, None),
    ("Repairs & Maintenance", "maintenance", True, 3, "expcat-6beb8b63"),
    ("Rooms Maintenance", "maintenance", True, 4, None),
    ("Pooja Expenses", "operating", True, 5, None),
    ("Printing & Stationery", "operating", True, 6, None),
    ("Water Expenses for Guests", "operating", True, 7, None),
    ("Linen Laundry Expenses", "operating", True, 8, "expcat-laundry"),
    # --- 14 Admin-only categories ---
    ("Power & Fuel Charges", "utility", False, 9, None),
    ("Rental Expenses", "operating", False, 10, None),
    ("Salary & Wages", "operating", False, 11, "expcat-staff-wages"),
    ("Staff Welfare Expenses", "operating", False, 12, None),
    ("Bonus to Staff", "operating", False, 13, None),
    ("Commission Expenses", "operating", False, 14, None),
    ("Bank Charges & Paytm Commission", "operating", False, 15, None),
    ("Telephone Expenses", "utility", False, 16, None),
    ("Subscription Charges", "operating", False, 17, None),
    ("Depreciation", "operating", False, 18, None),
    ("Accounting & Compliance Services", "operating", False, 19, None),
    ("Audit Fee", "operating", False, 20, None),
    ("Fixed Assets", "asset_purchase", False, 21, "expcat-c667374e"),
    ("Others", "other", False, 22, "expcat-other"),
]

REQUIRED_CATEGORY_NAMES = {row[0] for row in REQUIRED_EXPENSE_CATEGORIES}


def _existing_cols(conn, table_name: str) -> set[str]:
    rows = conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
    return {r[1] for r in rows}


def _table_exists(conn, table_name: str) -> bool:
    return (
        conn.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name=:name"),
            {"name": table_name},
        ).fetchone()
        is not None
    )


def migrate_expense_tables(target_engine: Engine) -> list[str]:
    """Applies additive, non-destructive column and helper-table migrations."""
    if not str(target_engine.url).startswith("sqlite"):
        return []

    applied: list[str] = []
    with target_engine.begin() as conn:
        if _table_exists(conn, "expense_categories"):
            cols = _existing_cols(conn, "expense_categories")
            if "allow_staff" not in cols:
                conn.execute(
                    text("ALTER TABLE expense_categories ADD COLUMN allow_staff BOOLEAN NOT NULL DEFAULT 0")
                )
                applied.append("expense_categories.allow_staff")
            if "sort_order" not in cols:
                conn.execute(
                    text("ALTER TABLE expense_categories ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 100")
                )
                applied.append("expense_categories.sort_order")
            if "updated_at" not in cols:
                conn.execute(text("ALTER TABLE expense_categories ADD COLUMN updated_at DATETIME"))
                applied.append("expense_categories.updated_at")

        if _table_exists(conn, "expenses"):
            cols = _existing_cols(conn, "expenses")
            additions = [
                ("room_scope", "VARCHAR(20) NOT NULL DEFAULT 'general'"),
                ("custom_type", "VARCHAR(120)"),
                ("verification_status", "VARCHAR(24) NOT NULL DEFAULT 'pending'"),
                ("is_locked", "BOOLEAN NOT NULL DEFAULT 0"),
                ("verified_by_id", "VARCHAR(64)"),
                ("verified_at", "DATETIME"),
                ("return_reason", "TEXT"),
                ("returned_by_id", "VARCHAR(64)"),
                ("returned_at", "DATETIME"),
                ("fixed_asset_details_json", "TEXT"),
            ]
            for col_name, col_def in additions:
                if col_name not in cols:
                    conn.execute(text(f"ALTER TABLE expenses ADD COLUMN {col_name} {col_def}"))
                    applied.append(f"expenses.{col_name}")

        if _table_exists(conn, "expense_receipts"):
            cols = _existing_cols(conn, "expense_receipts")
            additions = [
                ("is_current", "BOOLEAN NOT NULL DEFAULT 1"),
                ("replaced_by_id", "VARCHAR(64)"),
                ("removed_at", "DATETIME"),
                ("removed_by_id", "VARCHAR(64)"),
            ]
            for col_name, col_def in additions:
                if col_name not in cols:
                    conn.execute(
                        text(f"ALTER TABLE expense_receipts ADD COLUMN {col_name} {col_def}")
                    )
                    applied.append(f"expense_receipts.{col_name}")

        if not _table_exists(conn, "expense_rooms"):
            conn.execute(
                text(
                    """
                    CREATE TABLE expense_rooms (
                        id VARCHAR(64) PRIMARY KEY,
                        expense_id VARCHAR(64) NOT NULL,
                        room_id VARCHAR(64) NOT NULL,
                        CONSTRAINT uq_expense_room UNIQUE (expense_id, room_id),
                        FOREIGN KEY (expense_id) REFERENCES expenses (id) ON DELETE CASCADE,
                        FOREIGN KEY (room_id) REFERENCES rooms (id)
                    )
                    """
                )
            )
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_expense_rooms_expense_id ON expense_rooms (expense_id)")
            )
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_expense_rooms_room_id ON expense_rooms (room_id)")
            )
            applied.append("table.expense_rooms")

        if not _table_exists(conn, "expense_events"):
            conn.execute(
                text(
                    """
                    CREATE TABLE expense_events (
                        id VARCHAR(64) PRIMARY KEY,
                        expense_id VARCHAR(64) NOT NULL,
                        event_type VARCHAR(32) NOT NULL,
                        actor_id VARCHAR(64) NOT NULL,
                        actor_name VARCHAR(120) NOT NULL,
                        actor_role VARCHAR(16) NOT NULL,
                        message TEXT NOT NULL,
                        details_json TEXT,
                        created_at DATETIME NOT NULL,
                        FOREIGN KEY (expense_id) REFERENCES expenses (id) ON DELETE CASCADE
                    )
                    """
                )
            )
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_expense_events_expense_id ON expense_events (expense_id)")
            )
            applied.append("table.expense_events")

    return applied


def seed_expense_categories(
    db: Session,
    *,
    apply_default_permissions: bool = False,
) -> dict[str, int]:
    """
    Reconciles existing expense_categories rows to the exact 22 required categories.
    - Reuses matching legacy IDs (never deleting any row).
    - Marks unmatched legacy rows inactive (`is_active=False, allow_staff=False`).
    - Inserts missing required categories.
    - Applies default `allow_staff` to already-existing exact-match rows ONLY when
      `apply_default_permissions=True` (initial migration), never overwriting Admin edits later.
    """
    now = datetime.now(timezone.utc)
    existing_all = list(db.execute(select(ExpenseCategory)).scalars().all())
    by_id = {c.id: c for c in existing_all}
    by_name_lower = {c.name.strip().lower(): c for c in existing_all}

    reused = 0
    inserted = 0
    deactivated = 0
    active_ids: set[str] = set()

    for name, kind, allow_staff, sort_order, legacy_id in REQUIRED_EXPENSE_CATEGORIES:
        cat = by_name_lower.get(name.lower())
        if cat is not None:
            active_ids.add(cat.id)
            cat.is_active = True
            cat.sort_order = sort_order
            if apply_default_permissions:
                cat.allow_staff = allow_staff
                cat.kind = kind
            cat.updated_at = now
            continue

        if legacy_id and legacy_id in by_id:
            cat = by_id[legacy_id]
            cat.name = name
            cat.kind = kind
            cat.is_active = True
            cat.allow_staff = allow_staff
            cat.sort_order = sort_order
            cat.updated_at = now
            by_name_lower[name.lower()] = cat
            active_ids.add(cat.id)
            reused += 1
            continue

        new_cat = ExpenseCategory(
            id=f"expcat-{uuid.uuid4().hex[:8]}",
            name=name,
            kind=kind,
            is_active=True,
            allow_staff=allow_staff,
            sort_order=sort_order,
            created_at=now,
            updated_at=now,
        )
        db.add(new_cat)
        by_name_lower[name.lower()] = new_cat
        active_ids.add(new_cat.id)
        inserted += 1

    # Mark any unmatched legacy category inactive (never delete!)
    for cat in existing_all:
        if cat.id not in active_ids and cat.name not in REQUIRED_CATEGORY_NAMES:
            if cat.is_active or cat.allow_staff:
                cat.is_active = False
                cat.allow_staff = False
                cat.updated_at = now
                deactivated += 1

    db.commit()
    return {"reused": reused, "inserted": inserted, "deactivated": deactivated}
