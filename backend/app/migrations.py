"""
Idempotent, non-destructive SQLite schema migrations.

Never drops tables or deletes existing rows. Inspects `PRAGMA table_info(<table>)`
and runs `ALTER TABLE ... ADD COLUMN` only for missing columns.

Can run automatically during app startup (`init_db`) or standalone:
    .venv/bin/python3 -m app.migrations
"""

import json
from datetime import date

from sqlalchemy import text
from sqlalchemy.engine import Engine

DEFAULT_BOOKING_SOURCES = [
    "Walk-in",
    "Booking.com",
    "MakeMyTrip",
    "Goibibo",
    "Agoda",
    "Other",
]

DEFAULT_BOOKING_SOURCES_JSON = json.dumps(DEFAULT_BOOKING_SOURCES)


def _get_table_info(conn, table_name: str):
    return conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()


def _get_existing_columns(conn, table_name: str) -> set[str]:
    return {str(row[1]) for row in _get_table_info(conn, table_name)}


def _is_column_notnull(conn, table_name: str, column_name: str) -> bool:
    for row in _get_table_info(conn, table_name):
        if str(row[1]) == column_name:
            return int(row[3]) == 1
    return False


def _rebuild_bookings_nullable_room_id(target_engine: Engine) -> None:
    """
    Rebuilds `bookings` with `room_id` nullable so phone reservations do not hold a room number.
    Uses a raw SQLite connection in autocommit mode so `PRAGMA foreign_keys=OFF` actually takes
    effect before the explicit transaction starts (preventing `bills.booking_id` ON DELETE CASCADE
    from deleting bills during the table swap).
    """
    raw_conn = target_engine.raw_connection()
    orig_isolation = raw_conn.isolation_level
    raw_conn.isolation_level = None
    cur = raw_conn.cursor()
    try:
        cur.execute("PRAGMA foreign_keys=OFF")
        cur.execute("BEGIN")
        try:
            cur.execute("DROP TABLE IF EXISTS bookings_new")
            cur.execute(
                """
                CREATE TABLE bookings_new (
                    id VARCHAR(64) NOT NULL,
                    booking_code VARCHAR(32) NOT NULL,
                    booking_date DATE NOT NULL,
                    booking_mode VARCHAR(20) NOT NULL DEFAULT 'walk_in',
                    room_id VARCHAR(64),
                    room_type VARCHAR(32) NOT NULL DEFAULT '2 Bedroom',
                    num_rooms INTEGER NOT NULL DEFAULT 1,
                    agreed_total_paise INTEGER,
                    guest_id VARCHAR(64) NOT NULL,
                    guest_gstin VARCHAR(32),
                    gender VARCHAR(20) NOT NULL DEFAULT 'not_specified',
                    num_persons INTEGER NOT NULL DEFAULT 1,
                    id_checked BOOLEAN NOT NULL,
                    check_in_date DATE NOT NULL,
                    check_in_time VARCHAR(5) NOT NULL DEFAULT '12:00',
                    check_out_date DATE NOT NULL,
                    check_out_time VARCHAR(5) NOT NULL DEFAULT '11:00',
                    actual_check_out_date DATE,
                    actual_check_out_time VARCHAR(5),
                    booked_through VARCHAR(64) NOT NULL DEFAULT 'Walk-in',
                    booked_through_other VARCHAR(120),
                    booking_type VARCHAR(24) NOT NULL DEFAULT 'billing',
                    non_chargeable_reason TEXT,
                    nc_approval_status VARCHAR(16),
                    nc_approved_by_id VARCHAR(64),
                    nc_approved_at DATETIME,
                    cancellation_reason TEXT,
                    cancelled_by_id VARCHAR(64),
                    cancelled_at DATETIME,
                    price_per_night_paise INTEGER NOT NULL,
                    status VARCHAR(24) NOT NULL,
                    notes TEXT,
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL,
                    PRIMARY KEY (id),
                    FOREIGN KEY(room_id) REFERENCES rooms (id),
                    FOREIGN KEY(guest_id) REFERENCES guests (id)
                )
                """
            )
            cur.execute(
                """
                INSERT INTO bookings_new (
                    id, booking_code, booking_date, booking_mode, room_id, room_type,
                    num_rooms, agreed_total_paise, guest_id, guest_gstin, gender, num_persons,
                    id_checked, check_in_date, check_in_time, check_out_date,
                    check_out_time, actual_check_out_date, actual_check_out_time,
                    booked_through, booked_through_other,
                    booking_type, non_chargeable_reason, nc_approval_status,
                    nc_approved_by_id, nc_approved_at, cancellation_reason,
                    cancelled_by_id, cancelled_at, price_per_night_paise,
                    status, notes, created_at, updated_at
                )
                SELECT
                    id, booking_code, COALESCE(booking_date, DATE(created_at)),
                    COALESCE(booking_mode, 'walk_in'), room_id,
                    COALESCE(room_type, '2 Bedroom'), COALESCE(num_rooms, 1),
                    agreed_total_paise, guest_id, guest_gstin, COALESCE(gender, 'not_specified'),
                    COALESCE(num_persons, 1), id_checked, check_in_date,
                    COALESCE(check_in_time, '12:00'), check_out_date,
                    COALESCE(check_out_time, '11:00'),
                    actual_check_out_date, actual_check_out_time,
                    COALESCE(booked_through, 'Walk-in'), booked_through_other,
                    COALESCE(booking_type, 'billing'), non_chargeable_reason,
                    nc_approval_status, nc_approved_by_id, nc_approved_at,
                    cancellation_reason, cancelled_by_id, cancelled_at,
                    price_per_night_paise, status, notes, created_at, updated_at
                FROM bookings
                """
            )
            cur.execute("DROP TABLE bookings")
            cur.execute("ALTER TABLE bookings_new RENAME TO bookings")

            index_stmts = [
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_bookings_booking_code ON bookings (booking_code)",
                "CREATE INDEX IF NOT EXISTS ix_bookings_booking_date ON bookings (booking_date)",
                "CREATE INDEX IF NOT EXISTS ix_bookings_booking_mode ON bookings (booking_mode)",
                "CREATE INDEX IF NOT EXISTS ix_bookings_room_id ON bookings (room_id)",
                "CREATE INDEX IF NOT EXISTS ix_bookings_room_type ON bookings (room_type)",
                "CREATE INDEX IF NOT EXISTS ix_bookings_guest_id ON bookings (guest_id)",
                "CREATE INDEX IF NOT EXISTS ix_bookings_check_in_date ON bookings (check_in_date)",
                "CREATE INDEX IF NOT EXISTS ix_bookings_check_out_date ON bookings (check_out_date)",
                "CREATE INDEX IF NOT EXISTS ix_bookings_booked_through ON bookings (booked_through)",
                "CREATE INDEX IF NOT EXISTS ix_bookings_booking_type ON bookings (booking_type)",
                "CREATE INDEX IF NOT EXISTS ix_bookings_status ON bookings (status)",
            ]
            for stmt in index_stmts:
                cur.execute(stmt)

            fk_errors = cur.execute("PRAGMA foreign_key_check").fetchall()
            if fk_errors:
                raise RuntimeError(f"Foreign key integrity check failed: {fk_errors}")
            cur.execute("COMMIT")
        except Exception:
            cur.execute("ROLLBACK")
            raise
    finally:
        try:
            cur.execute("PRAGMA foreign_keys=ON")
        finally:
            cur.close()
            raw_conn.isolation_level = orig_isolation
            raw_conn.close()


def _table_exists(conn, table_name: str) -> bool:
    row = conn.execute(
        text("SELECT name FROM sqlite_master WHERE type='table' AND name=:name"),
        {"name": table_name},
    ).fetchone()
    return row is not None


def migrate_sqlite_schema(target_engine: Engine) -> list[str]:
    """
    Applies missing column migrations safely in a transaction.
    Returns a list of applied migration descriptions.
    """
    if not str(target_engine.url).startswith("sqlite"):
        return []

    applied: list[str] = []
    today_iso = date.today().isoformat()

    with target_engine.begin() as conn:
        # --- bookings table ---
        if _table_exists(conn, "bookings"):
            cols = _get_existing_columns(conn, "bookings")

            if "booking_date" not in cols:
                conn.execute(text("ALTER TABLE bookings ADD COLUMN booking_date DATE"))
                conn.execute(
                    text(
                        "UPDATE bookings SET booking_date = COALESCE(DATE(created_at), :today) "
                        "WHERE booking_date IS NULL"
                    ),
                    {"today": today_iso},
                )
                applied.append("bookings.booking_date")

            if "num_persons" not in cols:
                conn.execute(
                    text("ALTER TABLE bookings ADD COLUMN num_persons INTEGER NOT NULL DEFAULT 1")
                )
                applied.append("bookings.num_persons")

            if "check_in_time" not in cols:
                conn.execute(
                    text(
                        "ALTER TABLE bookings ADD COLUMN check_in_time VARCHAR(5) NOT NULL DEFAULT '12:00'"
                    )
                )
                applied.append("bookings.check_in_time")

            if "check_out_time" not in cols:
                conn.execute(
                    text(
                        "ALTER TABLE bookings ADD COLUMN check_out_time VARCHAR(5) NOT NULL DEFAULT '11:00'"
                    )
                )
                applied.append("bookings.check_out_time")

            if "actual_check_out_date" not in cols:
                conn.execute(text("ALTER TABLE bookings ADD COLUMN actual_check_out_date DATE"))
                applied.append("bookings.actual_check_out_date")

            if "actual_check_out_time" not in cols:
                conn.execute(text("ALTER TABLE bookings ADD COLUMN actual_check_out_time VARCHAR(5)"))
                applied.append("bookings.actual_check_out_time")

            if "booked_through" not in cols:
                conn.execute(
                    text(
                        "ALTER TABLE bookings ADD COLUMN booked_through VARCHAR(64) NOT NULL DEFAULT 'Walk-in'"
                    )
                )
                applied.append("bookings.booked_through")

            if "booked_through_other" not in cols:
                conn.execute(
                    text("ALTER TABLE bookings ADD COLUMN booked_through_other VARCHAR(120)")
                )
                applied.append("bookings.booked_through_other")

            if "gender" not in cols:
                conn.execute(
                    text(
                        "ALTER TABLE bookings ADD COLUMN gender VARCHAR(20) NOT NULL DEFAULT 'not_specified'"
                    )
                )
                applied.append("bookings.gender")

            if "booking_type" not in cols:
                conn.execute(
                    text(
                        "ALTER TABLE bookings ADD COLUMN booking_type VARCHAR(24) NOT NULL DEFAULT 'billing'"
                    )
                )
                applied.append("bookings.booking_type")

            if "non_chargeable_reason" not in cols:
                conn.execute(text("ALTER TABLE bookings ADD COLUMN non_chargeable_reason TEXT"))
                applied.append("bookings.non_chargeable_reason")

            if "nc_approval_status" not in cols:
                conn.execute(text("ALTER TABLE bookings ADD COLUMN nc_approval_status VARCHAR(16)"))
                applied.append("bookings.nc_approval_status")

            if "nc_approved_by_id" not in cols:
                conn.execute(text("ALTER TABLE bookings ADD COLUMN nc_approved_by_id VARCHAR(64)"))
                applied.append("bookings.nc_approved_by_id")

            if "nc_approved_at" not in cols:
                conn.execute(text("ALTER TABLE bookings ADD COLUMN nc_approved_at DATETIME"))
                applied.append("bookings.nc_approved_at")

            if "cancellation_reason" not in cols:
                conn.execute(text("ALTER TABLE bookings ADD COLUMN cancellation_reason TEXT"))
                applied.append("bookings.cancellation_reason")

            if "cancelled_by_id" not in cols:
                conn.execute(text("ALTER TABLE bookings ADD COLUMN cancelled_by_id VARCHAR(64)"))
                applied.append("bookings.cancelled_by_id")

            if "cancelled_at" not in cols:
                conn.execute(text("ALTER TABLE bookings ADD COLUMN cancelled_at DATETIME"))
                applied.append("bookings.cancelled_at")

            if "booking_mode" not in cols:
                conn.execute(
                    text(
                        "ALTER TABLE bookings ADD COLUMN booking_mode VARCHAR(20) NOT NULL DEFAULT 'walk_in'"
                    )
                )
                applied.append("bookings.booking_mode")

            if "room_type" not in cols:
                conn.execute(
                    text(
                        "ALTER TABLE bookings ADD COLUMN room_type VARCHAR(32) NOT NULL DEFAULT '2 Bedroom'"
                    )
                )
                if _table_exists(conn, "rooms"):
                    conn.execute(
                        text(
                            """
                            UPDATE bookings
                            SET room_type = COALESCE(
                                (SELECT rooms.type FROM rooms WHERE rooms.id = bookings.room_id),
                                '2 Bedroom'
                            )
                            WHERE room_id IS NOT NULL
                            """
                        )
                    )
                applied.append("bookings.room_type")

            if "num_rooms" not in cols:
                conn.execute(
                    text(
                        "ALTER TABLE bookings ADD COLUMN num_rooms INTEGER NOT NULL DEFAULT 1"
                    )
                )
                applied.append("bookings.num_rooms")

            if "agreed_total_paise" not in cols:
                conn.execute(
                    text("ALTER TABLE bookings ADD COLUMN agreed_total_paise INTEGER")
                )
                if _table_exists(conn, "bills"):
                    conn.execute(
                        text(
                            """
                            UPDATE bookings
                            SET agreed_total_paise = (
                                SELECT bills.total_paise FROM bills WHERE bills.booking_id = bookings.id
                            )
                            WHERE agreed_total_paise IS NULL
                            """
                        )
                    )
                applied.append("bookings.agreed_total_paise")

        # --- booking_rooms table (multi-room support) ---
        if not _table_exists(conn, "booking_rooms"):
            conn.execute(
                text(
                    """
                    CREATE TABLE booking_rooms (
                        id VARCHAR(64) NOT NULL PRIMARY KEY,
                        booking_id VARCHAR(64) NOT NULL,
                        room_id VARCHAR(64) NOT NULL,
                        price_per_night_paise INTEGER NOT NULL,
                        UNIQUE (booking_id, room_id),
                        FOREIGN KEY(booking_id) REFERENCES bookings (id) ON DELETE CASCADE,
                        FOREIGN KEY(room_id) REFERENCES rooms (id)
                    )
                    """
                )
            )
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_booking_rooms_booking_id ON booking_rooms (booking_id)")
            )
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_booking_rooms_room_id ON booking_rooms (room_id)")
            )
            applied.append("table.booking_rooms")

        # Backfill booking_rooms from any existing bookings that already have room_id assigned
        if _table_exists(conn, "bookings") and _table_exists(conn, "booking_rooms"):
            backfilled = conn.execute(
                text(
                    """
                    INSERT INTO booking_rooms (id, booking_id, room_id, price_per_night_paise)
                    SELECT
                        'br-' || b.id || '-' || b.room_id,
                        b.id,
                        b.room_id,
                        b.price_per_night_paise
                    FROM bookings b
                    WHERE b.room_id IS NOT NULL
                      AND NOT EXISTS (
                          SELECT 1 FROM booking_rooms br
                          WHERE br.booking_id = b.id AND br.room_id = b.room_id
                      )
                    """
                )
            ).rowcount
            if backfilled and backfilled > 0:
                applied.append(f"backfill.booking_rooms({backfilled})")

        # Ensure room_type is aligned with assigned rooms for legacy rows
        if _table_exists(conn, "bookings") and _table_exists(conn, "rooms"):
            conn.execute(
                text(
                    """
                    UPDATE bookings
                    SET room_type = (
                        SELECT rooms.type FROM rooms WHERE rooms.id = bookings.room_id
                    )
                    WHERE room_id IS NOT NULL
                      AND EXISTS (SELECT 1 FROM rooms WHERE rooms.id = bookings.room_id)
                      AND room_type != (SELECT rooms.type FROM rooms WHERE rooms.id = bookings.room_id)
                    """
                )
            )

        # Ensure agreed_total_paise is populated from linked bills when NULL
        if _table_exists(conn, "bookings") and _table_exists(conn, "bills"):
            conn.execute(
                text(
                    """
                    UPDATE bookings
                    SET agreed_total_paise = (
                        SELECT bills.total_paise FROM bills WHERE bills.booking_id = bookings.id
                    )
                    WHERE agreed_total_paise IS NULL
                      AND EXISTS (SELECT 1 FROM bills WHERE bills.booking_id = bookings.id)
                    """
                )
            )

        # --- booking_payments table (advances & refunds) ---
        if not _table_exists(conn, "booking_payments"):
            conn.execute(
                text(
                    """
                    CREATE TABLE booking_payments (
                        id VARCHAR(64) NOT NULL PRIMARY KEY,
                        booking_id VARCHAR(64) NOT NULL,
                        entry_type VARCHAR(16) NOT NULL,
                        amount_paise INTEGER NOT NULL,
                        payment_date DATE NOT NULL,
                        payment_mode VARCHAR(24) NOT NULL,
                        notes TEXT,
                        recorded_by_id VARCHAR(64),
                        created_at DATETIME NOT NULL,
                        FOREIGN KEY(booking_id) REFERENCES bookings (id) ON DELETE CASCADE
                    )
                    """
                )
            )
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_booking_payments_booking_id ON booking_payments (booking_id)")
            )
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_booking_payments_entry_type ON booking_payments (entry_type)")
            )
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_booking_payments_payment_date ON booking_payments (payment_date)")
            )
            applied.append("table.booking_payments")

        # --- reservation_room_types table (multi-type unassigned reservations) ---
        if not _table_exists(conn, "reservation_room_types"):
            conn.execute(
                text(
                    """
                    CREATE TABLE reservation_room_types (
                        id VARCHAR(64) PRIMARY KEY,
                        booking_id VARCHAR(64) NOT NULL,
                        room_type VARCHAR(32) NOT NULL,
                        count INTEGER NOT NULL DEFAULT 1,
                        CONSTRAINT uq_res_booking_room_type UNIQUE (booking_id, room_type),
                        FOREIGN KEY (booking_id) REFERENCES bookings (id) ON DELETE CASCADE
                    )
                    """
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_reservation_room_types_booking_id "
                    "ON reservation_room_types (booking_id)"
                )
            )
            if _table_exists(conn, "bookings"):
                conn.execute(
                    text(
                        """
                        INSERT OR IGNORE INTO reservation_room_types (id, booking_id, room_type, count)
                        SELECT 'rrt-' || id, id, room_type, MAX(1, num_rooms)
                        FROM bookings
                        WHERE booking_mode = 'reservation' AND room_id IS NULL
                        """
                    )
                )
            applied.append("table.reservation_room_types")

        # --- hotel_settings table ---
        if _table_exists(conn, "hotel_settings"):
            cols = _get_existing_columns(conn, "hotel_settings")

            if "booking_sources_json" not in cols:
                conn.execute(
                    text(
                        "ALTER TABLE hotel_settings ADD COLUMN booking_sources_json TEXT NOT NULL DEFAULT '[]'"
                    )
                )
                conn.execute(
                    text(
                        "UPDATE hotel_settings SET booking_sources_json = :default_json "
                        "WHERE booking_sources_json = '[]' OR booking_sources_json IS NULL"
                    ),
                    {"default_json": DEFAULT_BOOKING_SOURCES_JSON},
                )
                applied.append("hotel_settings.booking_sources_json")

        # --- room_maintenances table (additive only) ---
        if not _table_exists(conn, "room_maintenances"):
            conn.execute(
                text(
                    """
                    CREATE TABLE room_maintenances (
                        id VARCHAR(64) NOT NULL PRIMARY KEY,
                        room_id VARCHAR(64) NOT NULL,
                        status VARCHAR(16) NOT NULL DEFAULT 'open',
                        start_date DATE NOT NULL,
                        expected_ready_date DATE,
                        fixed_date DATE,
                        issue_description TEXT NOT NULL,
                        notes TEXT,
                        expense_id VARCHAR(64) UNIQUE,
                        created_by_id VARCHAR(64) NOT NULL,
                        created_by_name VARCHAR(120) NOT NULL,
                        fixed_by_id VARCHAR(64),
                        fixed_by_name VARCHAR(120),
                        fixed_at DATETIME,
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL,
                        FOREIGN KEY(room_id) REFERENCES rooms (id),
                        FOREIGN KEY(expense_id) REFERENCES expenses (id),
                        FOREIGN KEY(created_by_id) REFERENCES users (id),
                        FOREIGN KEY(fixed_by_id) REFERENCES users (id)
                    )
                    """
                )
            )
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_room_maintenances_room_id ON room_maintenances (room_id)")
            )
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_room_maintenances_status ON room_maintenances (status)")
            )
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_room_maintenances_start_date ON room_maintenances (start_date)")
            )
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_room_maintenances_expected_ready_date ON room_maintenances (expected_ready_date)")
            )
            applied.append("table.room_maintenances")

        if _table_exists(conn, "bookings"):
            cols = _get_existing_columns(conn, "bookings")
            if "guest_gstin" not in cols:
                conn.execute(text("ALTER TABLE bookings ADD COLUMN guest_gstin VARCHAR(32)"))
                applied.append("bookings.guest_gstin")
        if _table_exists(conn, "guests"):
            gcols = _get_existing_columns(conn, "guests")
            if "gstin" not in gcols:
                conn.execute(text("ALTER TABLE guests ADD COLUMN gstin VARCHAR(32)"))
                applied.append("guests.gstin")

        # --- Separate storage tables for Billing and Non-Bill (GST = 0) ---
        for tbl_name, extra_col in (
            ("billing_records", ""),
            ("non_billing_records", ",\n                        reason TEXT"),
        ):
            if not _table_exists(conn, tbl_name):
                conn.execute(
                    text(
                        f"""
                        CREATE TABLE {tbl_name} (
                            id VARCHAR(64) NOT NULL PRIMARY KEY,
                            booking_id VARCHAR(64) NOT NULL UNIQUE,
                            bill_id VARCHAR(64),
                            booking_code VARCHAR(32) NOT NULL,
                            invoice_number VARCHAR(32),
                            record_date DATE NOT NULL,
                            check_in_date DATE NOT NULL,
                            check_out_date DATE NOT NULL,
                            nights INTEGER NOT NULL DEFAULT 1,
                            guest_name VARCHAR(160) NOT NULL,
                            guest_phone VARCHAR(32) NOT NULL,
                            room_number VARCHAR(120) NOT NULL,
                            room_type VARCHAR(64) NOT NULL,
                            booked_through VARCHAR(120) NOT NULL DEFAULT 'Walk-in',
                            booking_status VARCHAR(24) NOT NULL DEFAULT 'checked_in',
                            room_subtotal_paise INTEGER NOT NULL DEFAULT 0,
                            extra_charges_paise INTEGER NOT NULL DEFAULT 0,
                            discount_paise INTEGER NOT NULL DEFAULT 0,
                            taxable_paise INTEGER NOT NULL DEFAULT 0,
                            tax_rate_bps INTEGER NOT NULL DEFAULT 0,
                            cgst_paise INTEGER NOT NULL DEFAULT 0,
                            sgst_paise INTEGER NOT NULL DEFAULT 0,
                            tax_paise INTEGER NOT NULL DEFAULT 0,
                            total_paise INTEGER NOT NULL DEFAULT 0,
                            amount_received_paise INTEGER NOT NULL DEFAULT 0,
                            balance_paise INTEGER NOT NULL DEFAULT 0,
                            payment_status VARCHAR(16) NOT NULL DEFAULT 'unpaid'{extra_col},
                            created_at DATETIME NOT NULL,
                            updated_at DATETIME NOT NULL,
                            FOREIGN KEY(booking_id) REFERENCES bookings (id) ON DELETE CASCADE
                        )
                        """
                    )
                )
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{tbl_name}_booking_id ON {tbl_name} (booking_id)"))
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{tbl_name}_record_date ON {tbl_name} (record_date)"))
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{tbl_name}_check_in_date ON {tbl_name} (check_in_date)"))
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{tbl_name}_check_out_date ON {tbl_name} (check_out_date)"))
                applied.append(f"table.{tbl_name}")

        # Additive activity notification tables (Staff/Admin bell, 5-hour window, per-user read state)
        if not _table_exists(conn, "app_notifications"):
            conn.execute(
                text(
                    """
                    CREATE TABLE app_notifications (
                        id VARCHAR(64) NOT NULL PRIMARY KEY,
                        kind VARCHAR(40) NOT NULL,
                        icon VARCHAR(32) NOT NULL DEFAULT 'info',
                        message VARCHAR(240) NOT NULL,
                        severity VARCHAR(16) NOT NULL DEFAULT 'info',
                        link_url VARCHAR(200),
                        is_admin_only BOOLEAN NOT NULL DEFAULT 0,
                        actor_user_id VARCHAR(64),
                        created_at DATETIME NOT NULL
                    )
                    """
                )
            )
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_app_notifications_kind ON app_notifications (kind)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_app_notifications_is_admin_only ON app_notifications (is_admin_only)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_app_notifications_created_at ON app_notifications (created_at)"))
            applied.append("table.app_notifications")

        if not _table_exists(conn, "app_notification_reads"):
            conn.execute(
                text(
                    """
                    CREATE TABLE app_notification_reads (
                        notification_id VARCHAR(64) NOT NULL,
                        user_id VARCHAR(64) NOT NULL,
                        read_at DATETIME NOT NULL,
                        PRIMARY KEY (notification_id, user_id),
                        FOREIGN KEY(notification_id) REFERENCES app_notifications (id) ON DELETE CASCADE,
                        FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
                    )
                    """
                )
            )
            applied.append("table.app_notification_reads")

        if not _table_exists(conn, "app_notification_clears"):
            conn.execute(
                text(
                    """
                    CREATE TABLE app_notification_clears (
                        notification_id VARCHAR(64) NOT NULL,
                        user_id VARCHAR(64) NOT NULL,
                        cleared_at DATETIME NOT NULL,
                        PRIMARY KEY (notification_id, user_id),
                        FOREIGN KEY(notification_id) REFERENCES app_notifications (id) ON DELETE CASCADE,
                        FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
                    )
                    """
                )
            )
            applied.append("table.app_notification_clears")

    # Rebuild bookings table outside the transaction above if room_id is still NOT NULL
    with target_engine.connect() as check_conn:
        if _table_exists(check_conn, "bookings") and _is_column_notnull(
            check_conn, "bookings", "room_id"
        ):
            _rebuild_bookings_nullable_room_id(target_engine)
            applied.append("bookings.room_id_nullable")

    return applied


if __name__ == "__main__":
    from app.database import engine, init_db
    from app.services.backup import create_sqlite_backup

    backup_path = create_sqlite_backup()
    print(f"Backup created: {backup_path}")
    init_db(engine)
    changes = migrate_sqlite_schema(engine)
    if changes:
        print("Applied migrations:", ", ".join(changes))
    else:
        print("Schema already up to date.")
