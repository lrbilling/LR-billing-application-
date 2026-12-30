import json
import sqlite3
from pathlib import Path

from app.database import create_db_engine
from app.migrations import DEFAULT_BOOKING_SOURCES, migrate_sqlite_schema


def test_sqlite_migration_preserves_legacy_data_and_is_idempotent(tmp_path: Path):
    db_file = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(db_file))
    # Simulate exact pre-migration schema for rooms, guests, bookings, bills & hotel_settings
    conn.execute(
        """
        CREATE TABLE rooms (
            id VARCHAR(64) PRIMARY KEY,
            number VARCHAR(32) NOT NULL UNIQUE,
            type VARCHAR(32) NOT NULL,
            price_per_night_paise INTEGER NOT NULL
        )
        """
    )
    conn.execute("INSERT INTO rooms VALUES ('room-1203', '1203', 'Deluxe', 220000)")
    conn.execute(
        """
        CREATE TABLE guests (
            id VARCHAR(64) PRIMARY KEY,
            name VARCHAR(160) NOT NULL,
            phone VARCHAR(32) NOT NULL UNIQUE
        )
        """
    )
    conn.execute("INSERT INTO guests VALUES ('guest-1', 'Legacy Guest', '9840011223')")
    conn.execute(
        """
        CREATE TABLE bookings (
            id VARCHAR(64) PRIMARY KEY,
            booking_code VARCHAR(32) NOT NULL UNIQUE,
            room_id VARCHAR(64) NOT NULL,
            guest_id VARCHAR(64) NOT NULL,
            id_checked BOOLEAN NOT NULL DEFAULT 0,
            check_in_date DATE NOT NULL,
            check_out_date DATE NOT NULL,
            price_per_night_paise INTEGER NOT NULL,
            status VARCHAR(24) NOT NULL DEFAULT 'reserved',
            notes TEXT,
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL,
            FOREIGN KEY(room_id) REFERENCES rooms (id),
            FOREIGN KEY(guest_id) REFERENCES guests (id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE bills (
            id VARCHAR(64) PRIMARY KEY,
            booking_id VARCHAR(64) NOT NULL UNIQUE,
            total_paise INTEGER NOT NULL,
            FOREIGN KEY(booking_id) REFERENCES bookings (id) ON DELETE CASCADE
        )
        """
    )
    conn.execute(
        """
        INSERT INTO bookings (
            id, booking_code, room_id, guest_id, id_checked,
            check_in_date, check_out_date, price_per_night_paise,
            status, notes, created_at, updated_at
        ) VALUES (
            'bk-legacy', 'BK-1001', 'room-1203', 'guest-1', 1,
            '2026-12-26', '2026-12-27', 220000,
            'checked_out', 'Keep me safe', '2026-12-25 10:30:00', '2026-12-27 11:00:00'
        )
        """
    )
    conn.execute("INSERT INTO bills VALUES ('bill-legacy', 'bk-legacy', 220000)")
    conn.execute(
        """
        CREATE TABLE hotel_settings (
            id VARCHAR(32) PRIMARY KEY,
            hotel_name VARCHAR(160) NOT NULL,
            tagline VARCHAR(200) NOT NULL,
            hotel_pan VARCHAR(32) NOT NULL,
            hotel_gstin VARCHAR(32) NOT NULL,
            hotel_phone VARCHAR(32) NOT NULL,
            hotel_email VARCHAR(160) NOT NULL,
            hotel_address TEXT NOT NULL,
            place_of_supply VARCHAR(120) NOT NULL,
            logo_url VARCHAR(255) NOT NULL,
            signature_url VARCHAR(255) NOT NULL,
            invoice_terms_json TEXT NOT NULL,
            default_tax_rate_bps INTEGER NOT NULL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO hotel_settings VALUES (
            'default', 'L. R RESIDENCY', 'TAG', 'PAN', 'GST', '999', 'a@b.c',
            'Addr', 'Tamil Nadu', './logo.svg', './sig.svg', '[]', 500
        )
        """
    )
    conn.commit()
    conn.close()

    engine = create_db_engine(f"sqlite:///{db_file}")
    try:
        # First run applies all 7 new columns
        first_changes = migrate_sqlite_schema(engine)
        assert "bookings.booking_date" in first_changes
        assert "bookings.num_persons" in first_changes
        assert "bookings.check_in_time" in first_changes
        assert "bookings.check_out_time" in first_changes
        assert "bookings.booked_through" in first_changes
        assert "bookings.booked_through_other" in first_changes
        assert "bookings.booking_mode" in first_changes
        assert "bookings.room_type" in first_changes
        assert "bookings.num_rooms" in first_changes
        assert "bookings.agreed_total_paise" in first_changes
        assert "bookings.room_id_nullable" in first_changes
        assert "table.booking_rooms" in first_changes
        assert "table.booking_payments" in first_changes
        assert "hotel_settings.booking_sources_json" in first_changes

        # Second run is a clean no-op (idempotent)
        second_changes = migrate_sqlite_schema(engine)
        assert second_changes == []
    finally:
        engine.dispose()

    verify = sqlite3.connect(str(db_file))
    row = verify.execute(
        """
        SELECT id, booking_code, notes, price_per_night_paise,
               booking_date, num_persons, check_in_time, check_out_time,
               booked_through, booked_through_other, booking_mode,
               room_type, num_rooms, agreed_total_paise
        FROM bookings WHERE id = 'bk-legacy'
        """
    ).fetchone()
    assert row is not None
    assert row[0] == "bk-legacy"
    assert row[1] == "BK-1001"
    assert row[2] == "Keep me safe"
    assert row[3] == 220000
    assert row[4] == "2026-12-25"  # backfilled from created_at
    assert row[5] == 1
    assert row[6] == "12:00"
    assert row[7] == "11:00"
    assert row[8] == "Walk-in"
    assert row[9] is None
    assert row[10] == "walk_in"
    assert row[11] == "Deluxe"  # backfilled from rooms.type
    assert row[12] == 1
    assert row[13] == 220000  # backfilled from bills.total_paise
    assert verify.execute("SELECT COUNT(*) FROM bills").fetchone()[0] == 1

    sources_raw = verify.execute(
        "SELECT hotel_name, booking_sources_json FROM hotel_settings WHERE id='default'"
    ).fetchone()
    assert sources_raw[0] == "L. R RESIDENCY"
    assert json.loads(sources_raw[1]) == DEFAULT_BOOKING_SOURCES

    # Verify room_id is now nullable and booking_rooms was backfilled
    room_id_col = [r for r in verify.execute("PRAGMA table_info(bookings)").fetchall() if r[1] == "room_id"][0]
    assert room_id_col[3] == 0  # notnull == 0 (nullable)
    br = verify.execute(
        "SELECT booking_id, room_id, price_per_night_paise FROM booking_rooms WHERE booking_id='bk-legacy'"
    ).fetchall()
    assert br == [("bk-legacy", "room-1203", 220000)]

    # Verify unassigned phone reservation row can be inserted with room_id = NULL
    verify.execute(
        """
        INSERT INTO bookings (
            id, booking_code, booking_date, booking_mode, room_id, room_type, num_rooms,
            agreed_total_paise, guest_id, gender, num_persons, id_checked, check_in_date,
            check_in_time, check_out_date, check_out_time, booked_through, booking_type,
            price_per_night_paise, status, created_at, updated_at
        ) VALUES (
            'bk-res', 'BK-2001', '2026-12-29', 'reservation', NULL, 'Suite', 2,
            1100000, 'guest-1', 'not_specified', 4, 0, '2027-01-10',
            '12:00', '2027-01-12', '11:00', 'Walk-in', 'billing',
            550000, 'reserved', '2026-12-29 10:00:00', '2026-12-29 10:00:00'
        )
        """
    )
    verify.commit()
    verify.close()
