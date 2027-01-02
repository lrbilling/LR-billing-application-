import sqlite3
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base, create_db_engine
from app.models import Expense, User
from app.services.auth import hash_password
from app.services.expenses_seed import migrate_expense_tables, seed_expense_categories
from app.services.room_seed import seed_real_rooms
from app.services.time_ist import today_ist


def test_expense_migration_reuses_legacy_15_rows_idempotently(tmp_path: Path):
    db_file = tmp_path / "exp_legacy.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute(
        """
        CREATE TABLE expense_categories (
            id VARCHAR(64) PRIMARY KEY,
            name VARCHAR(80) NOT NULL,
            is_active BOOLEAN NOT NULL,
            created_at DATETIME NOT NULL,
            kind VARCHAR(24) NOT NULL DEFAULT 'operating'
        )
        """
    )
    legacy_rows = [
        ("expcat-6beb8b63", "Repairs & Maintenance", 1, "2026-12-29 18:00:00", "maintenance"),
        ("expcat-laundry", "Laundry", 1, "2026-12-29 18:00:00", "operating"),
        ("expcat-staff-wages", "Staff Wages", 1, "2026-12-29 18:00:00", "operating"),
        ("expcat-c667374e", "Capital Assets (Equipment/Furniture)", 1, "2026-12-29 18:00:00", "asset_purchase"),
        ("expcat-other", "Other", 1, "2026-12-29 18:00:00", "operating"),
        ("expcat-housekeeping", "Housekeeping", 1, "2026-12-29 18:00:00", "operating"),
        ("expcat-supplies", "Supplies", 1, "2026-12-29 18:00:00", "operating"),
    ]
    conn.executemany("INSERT INTO expense_categories VALUES (?, ?, ?, ?, ?)", legacy_rows)
    conn.commit()
    conn.close()

    eng = create_db_engine(f"sqlite:///{db_file}")
    applied1 = migrate_expense_tables(eng)
    assert "expense_categories.allow_staff" in applied1
    assert "table.expense_rooms" in applied1
    assert "table.expense_events" in applied1

    # Second run is a clean no-op
    assert migrate_expense_tables(eng) == []

    SessionLocal = sessionmaker(bind=eng)
    with SessionLocal() as db:
        s1 = seed_expense_categories(db, apply_default_permissions=True)
        assert s1["reused"] == 4  # Laundry, Staff Wages, Capital Assets, Other
        assert s1["deactivated"] == 2  # Housekeeping, Supplies
        assert s1["inserted"] == 17  # 22 - 1 exact - 4 reused

        s2 = seed_expense_categories(db, apply_default_permissions=False)
        assert s2 == {"reused": 0, "inserted": 0, "deactivated": 0}

    conn = sqlite3.connect(str(db_file))
    active = conn.execute("SELECT COUNT(*) FROM expense_categories WHERE is_active=1").fetchone()[0]
    staff = conn.execute("SELECT COUNT(*) FROM expense_categories WHERE is_active=1 AND allow_staff=1").fetchone()[0]
    admin_only = conn.execute("SELECT COUNT(*) FROM expense_categories WHERE is_active=1 AND allow_staff=0").fetchone()[0]
    inactive = conn.execute("SELECT COUNT(*) FROM expense_categories WHERE is_active=0").fetchone()[0]
    conn.close()
    eng.dispose()
    assert (active, staff, admin_only, inactive) == (22, 8, 14, 2)


def test_expenses_phase1_admin_and_staff_permissions(
    client: TestClient,
    staff_client: TestClient,
    db_session: Session,
):
    seed_real_rooms(db_session)
    seed_expense_categories(db_session, apply_default_permissions=True)
    today = today_ist().isoformat()
    rooms = {r["number"]: r for r in client.get("/api/rooms").json()}

    # Add a second staff user to test cross-user isolation
    other_staff = User(
        id="test-staff-2",
        username="staff2",
        name="Other Staff",
        role="staff",
        password_hash=hash_password("staff2-secret-password"),
        is_active=True,
    )
    db_session.add(other_staff)
    db_session.commit()

    # 1. Category counts by role
    admin_cats = client.get("/api/expenses/categories").json()
    staff_cats = staff_client.get("/api/expenses/categories").json()
    assert len(admin_cats) == 22
    assert len(staff_cats) == 8
    assert all(c["allowStaff"] for c in staff_cats)

    staff_cat = next(c for c in staff_cats if c["name"] == "Toiletries")
    admin_only_cat = next(c for c in admin_cats if c["name"] == "Salary & Wages")
    fixed_asset_cat = next(c for c in admin_cats if c["name"] == "Fixed Assets")
    others_cat = next(c for c in admin_cats if c["name"] == "Others")

    # 2. Staff CANNOT add expense in Admin-only category (403)
    bad_staff_cat = staff_client.post(
        "/api/expenses",
        json={
            "expenseDate": today,
            "categoryId": admin_only_cat["id"],
            "description": "Unauthorized salary entry",
            "amount": 5000,
        },
    )
    assert bad_staff_cat.status_code == 403

    # 3. Staff CANNOT toggle category permissions (403)
    assert (
        staff_client.patch(
            f"/api/expenses/categories/{admin_only_cat['id']}",
            json={"allowStaff": True},
        ).status_code
        == 403
    )

    # 4. Staff creates own general expense in allowed category (201)
    s_exp_resp = staff_client.post(
        "/api/expenses",
        json={
            "expenseDate": today,
            "categoryId": staff_cat["id"],
            "roomScope": "general",
            "vendorName": "Local Store",
            "description": "Soap and shampoo refill",
            "amount": 850.50,
            "paymentMode": "cash",
        },
    )
    assert s_exp_resp.status_code == 201, s_exp_resp.text
    s_exp = s_exp_resp.json()
    assert s_exp["amount"] == "850.50"
    assert s_exp["verificationStatus"] == "pending"

    # Staff can edit own pending expense
    upd = staff_client.put(
        f"/api/expenses/{s_exp['id']}",
        json={"amount": 900, "description": "Soap, shampoo & dental kits"},
    )
    assert upd.status_code == 200
    assert upd.json()["amount"] == "900.00"

    # 5. Admin creates single-room, multiple-room, custom-type, and fixed-asset expenses
    single_rm = client.post(
        "/api/expenses",
        json={
            "expenseDate": today,
            "categoryId": staff_cat["id"],
            "roomScope": "single_room",
            "roomId": rooms["1001"]["id"],
            "description": "Room 1001 toiletries",
            "amount": 250,
        },
    )
    assert single_rm.status_code == 201
    assert single_rm.json()["roomNumbers"] == ["1001"]

    multi_rm = client.post(
        "/api/expenses",
        json={
            "expenseDate": today,
            "categoryId": staff_cat["id"],
            "roomScope": "multiple_rooms",
            "roomIds": [rooms["1001"]["id"], rooms["1002"]["id"]],
            "description": "Shared floor restock",
            "amount": 600,
        },
    )
    assert multi_rm.status_code == 201
    assert sorted(multi_rm.json()["roomNumbers"]) == ["1001", "1002"]

    asset_exp = client.post(
        "/api/expenses",
        json={
            "expenseDate": today,
            "categoryId": fixed_asset_cat["id"],
            "roomScope": "single_room",
            "roomId": rooms["1101"]["id"],
            "description": "New split AC",
            "amount": 38000,
            "fixedAssetDetails": {
                "assetName": "Daikin 1.5T AC",
                "usefulLifeMonths": 60,
                "salvageValue": 5000,
            },
        },
    )
    assert asset_exp.status_code == 201
    assert asset_exp.json()["fixedAssetDetails"]["assetName"] == "Daikin 1.5T AC"

    custom_exp = client.post(
        "/api/expenses",
        json={
            "expenseDate": today,
            "categoryId": others_cat["id"],
            "customType": "Festival Decoration",
            "description": "Pongal entrance decor",
            "amount": 1200,
        },
    )
    assert custom_exp.status_code == 201
    assert custom_exp.json()["customType"] == "Festival Decoration"

    # 6. Staff sees ONLY their own expense (not Admin's 4 expenses!)
    staff_list = staff_client.get("/api/expenses").json()
    assert [e["id"] for e in staff_list] == [s_exp["id"]]
    assert staff_client.get(f"/api/expenses/{multi_rm.json()['id']}").status_code == 403
    assert staff_client.put(f"/api/expenses/{multi_rm.json()['id']}", json={"amount": 1}).status_code == 403

    # 7. Hard delete is blocked for BOTH Staff and Admin (405)
    assert staff_client.delete(f"/api/expenses/{s_exp['id']}").status_code == 405
    assert client.delete(f"/api/expenses/{s_exp['id']}").status_code == 405

    # 8. Locked/verified expense cannot be edited by Staff (403)
    exp_row = db_session.get(Expense, s_exp["id"])
    exp_row.verification_status = "verified"
    exp_row.is_locked = True
    db_session.commit()
    assert staff_client.put(f"/api/expenses/{s_exp['id']}", json={"amount": 100}).status_code == 403

    # Returned expense CAN be edited by Staff and resets to pending
    exp_row.verification_status = "returned"
    exp_row.is_locked = False
    exp_row.return_reason = "Fix bill amount"
    db_session.commit()
    resub = staff_client.put(f"/api/expenses/{s_exp['id']}", json={"amount": 920})
    assert resub.status_code == 200
    assert resub.json()["verificationStatus"] == "pending"
    assert resub.json()["returnReason"] is None


def test_expenses_year_month_filter_postgres_portable(client: TestClient, db_session: Session) -> None:
    """Year/month filters must use SQLAlchemy extract() (not SQLite-only func.strftime)."""
    seed_real_rooms(db_session)
    seed_expense_categories(db_session, apply_default_permissions=True)

    cats = client.get("/api/expenses/categories").json()
    cat_id = cats[0]["id"]
    today = today_ist()
    other_year = today.year - 1

    r1 = client.post(
        "/api/expenses",
        json={
            "expenseDate": today.isoformat(),
            "categoryId": cat_id,
            "description": "Current month expense",
            "amount": 500,
        },
    )
    assert r1.status_code == 201, r1.text
    r2 = client.post(
        "/api/expenses",
        json={
            "expenseDate": f"{other_year:04d}-01-15",
            "categoryId": cat_id,
            "description": "Previous year expense",
            "amount": 750,
        },
    )
    assert r2.status_code == 201, r2.text

    # List, summary, and Excel export with year & month filters all succeed and filter accurately
    listed = client.get(f"/api/expenses?year={today.year}&month={today.month}")
    assert listed.status_code == 200, listed.text
    assert [e["description"] for e in listed.json()] == ["Current month expense"]

    summary = client.get(f"/api/expenses/summary?year={today.year}&month={today.month}")
    assert summary.status_code == 200, summary.text
    assert summary.json()["count"] == 1
    assert summary.json()["totalAmount"] == "500.00"

    export = client.get(f"/api/expenses/export?year={today.year}&month={today.month}")
    assert export.status_code == 200, export.text
    assert export.content[:2] == b"PK"

    prev_only = client.get(f"/api/expenses?year={other_year}&month=1")
    assert prev_only.status_code == 200, prev_only.text
    assert [e["description"] for e in prev_only.json()] == ["Previous year expense"]


def test_delete_voided_expense_admin_only_and_unlinks_maintenance(
    client: TestClient,
    staff_client: TestClient,
    db_session: Session,
) -> None:
    seed_real_rooms(db_session)
    seed_expense_categories(db_session, apply_default_permissions=True)
    today = today_ist().isoformat()

    cats = client.get("/api/expenses/categories").json()
    staff_cat = next(c for c in cats if c["allowStaff"])

    # Create an expense linked to a room maintenance fix so FK unlinking is tested too
    rooms = client.get("/api/rooms").json()
    room_id = rooms[0]["id"]
    mnt = client.post(
        f"/api/rooms/{room_id}/maintenance",
        json={"startDate": today, "issueDescription": "Fan repair"},
    )
    assert mnt.status_code == 201, mnt.text
    mnt_id = mnt.json()["id"]
    fixed = client.post(
        f"/api/rooms/{room_id}/maintenance/{mnt_id}/fix",
        json={"fixedDate": today, "repairCost": 450},
    )
    assert fixed.status_code == 200, fixed.text
    exp_id = fixed.json()["expenseId"]
    assert exp_id

    # Active expense cannot be deleted (405) by either role
    assert client.delete(f"/api/expenses/{exp_id}").status_code == 405
    assert staff_client.delete(f"/api/expenses/{exp_id}").status_code == 405

    # Void the expense
    voided = client.post(f"/api/expenses/{exp_id}/void", json={"reason": "Entered in error"})
    assert voided.status_code == 200, voided.text

    # Staff still blocked (403)
    assert staff_client.delete(f"/api/expenses/{exp_id}").status_code == 403

    # Admin can permanently delete (204) and maintenance row remains intact with expenseId=None
    deleted = client.delete(f"/api/expenses/{exp_id}")
    assert deleted.status_code == 204, deleted.text
    assert client.get(f"/api/expenses/{exp_id}").status_code == 404
    mnt_list = client.get(f"/api/rooms/{room_id}/maintenance").json()
    assert any(m["id"] == mnt_id and m["expenseId"] is None for m in mnt_list)

    # Also verify a regular staff-created voided expense follows same RBAC
    s_exp = staff_client.post(
        "/api/expenses",
        json={"expenseDate": today, "categoryId": staff_cat["id"], "description": "Typo", "amount": 99},
    ).json()
    assert client.post(f"/api/expenses/{s_exp['id']}/void", json={"reason": "Typo"}).status_code == 200
    assert staff_client.delete(f"/api/expenses/{s_exp['id']}").status_code == 403
    assert client.delete(f"/api/expenses/{s_exp['id']}").status_code == 204
