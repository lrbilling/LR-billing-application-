"""
Room Maintenance tests run strictly on an isolated COPY of the real hotel_billing.db.

Covers:
- Free room 1001 maintenance, walk-in exclusion, check-in allowed on expected ready date
- 3 Bedroom room (1101) with a 3 Bedroom reservation (Free = Total - Occ - Maint, Bookable = Free - Res)
- Future maintenance date (free today, blocked from future start date)
- Overdue and open-ended maintenance (stays blocked until marked fixed)
- fixed_date < start_date rejected
- Cancel on popup leaves room open & zero expenses created
- Atomic Mark as Fixed + single linked 'Rooms Maintenance' expense (pending for Staff, retry-safe)
"""

from datetime import timedelta
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.database import create_db_engine, get_db, init_db
from app.main import app
from app.models import Expense, ExpenseCategory, RoomMaintenance
from app.services.auth import hash_password
from app.services.expenses_seed import migrate_expense_tables, seed_expense_categories
from app.services.time_ist import today_ist

LIVE_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "hotel_billing.db"


def _make_copy_clients(tmp_path: Path):
    """Creates a consistent WAL-safe snapshot COPY of the live database and returns (admin_client, staff_client, SessionLocal, engine)."""
    copy_db = tmp_path / "hotel_billing_copy.db"
    src_conn = sqlite3.connect(str(LIVE_DB_PATH))
    dst_conn = sqlite3.connect(str(copy_db))
    src_conn.backup(dst_conn)
    dst_conn.close()
    src_conn.close()
    engine = create_db_engine(f"sqlite:///{copy_db}")
    init_db(engine)
    migrate_expense_tables(engine)
    SessionCopy = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    # Ensure deterministic test credentials on the COPY only (never touches live DB)
    from app.models import User

    with SessionCopy() as s:
        seed_expense_categories(s, apply_default_permissions=False)
        for uname, role in [("__mnt_admin__", "admin"), ("__mnt_staff__", "staff")]:
            existing = s.execute(select(User).where(User.username == uname)).scalar_one_or_none()
            if not existing:
                s.add(
                    User(
                        id=f"u-{uname}",
                        username=uname,
                        name=f"Test {role.title()}",
                        role=role,
                        password_hash=hash_password("test-pass-123"),
                        is_active=True,
                    )
                )
        s.commit()

    def override_get_db():
        with SessionCopy() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db
    admin_client = TestClient(app)
    staff_client = TestClient(app)
    assert admin_client.post("/api/auth/login", json={"username": "__mnt_admin__", "password": "test-pass-123"}).status_code == 200
    assert staff_client.post("/api/auth/login", json={"username": "__mnt_staff__", "password": "test-pass-123"}).status_code == 200
    return admin_client, staff_client, SessionCopy, engine


def test_maintenance_full_rules_on_db_copy(tmp_path: Path):
    admin_client, staff_client, SessionCopy, engine = _make_copy_clients(tmp_path)
    try:
        today = today_ist()
        d1 = today + timedelta(days=1)
        d2 = today + timedelta(days=2)
        d5 = today + timedelta(days=5)
        d8 = today + timedelta(days=8)

        rooms = {r["number"]: r for r in admin_client.get("/api/rooms").json()}
        r1001 = rooms["1001"]
        r1002 = rooms["1002"]
        r1101 = rooms["1101"]
        r1201 = rooms["1201"]
        assert r1001["type"] == "2 Bedroom"
        assert r1101["type"] == "3 Bedroom"
        assert r1201["type"] == "3 Bedroom"

        # Baseline availability before maintenance
        base_day = admin_client.get(
            f"/api/availability/calendar?startDate={today.isoformat()}&endDate={today.isoformat()}"
        ).json()["days"][0]
        base_2br = next(x for x in base_day["byType"] if x["roomType"] == "2 Bedroom")
        base_3br = next(x for x in base_day["byType"] if x["roomType"] == "3 Bedroom")

        # 1. Start maintenance on free room 1001: [today, today+2)
        m1001 = staff_client.post(
            f"/api/rooms/{r1001['id']}/maintenance",
            json={
                "startDate": today.isoformat(),
                "expectedReadyDate": d2.isoformat(),
                "issueDescription": "AC gas refill",
            },
        )
        assert m1001.status_code == 201, m1001.text
        m1001_id = m1001.json()["id"]

        # Live status of 1001 is 'maintenance'
        live_rooms = {r["number"]: r for r in admin_client.get("/api/rooms").json()}
        assert live_rooms["1001"]["status"] == "maintenance"

        # Free drops by 1 and Maintenance increases by 1 on today
        day_after = admin_client.get(
            f"/api/availability/calendar?startDate={today.isoformat()}&endDate={d2.isoformat()}"
        ).json()["days"]
        today_2br = next(x for x in day_after[0]["byType"] if x["roomType"] == "2 Bedroom")
        assert today_2br["maintenance"] == base_2br["maintenance"] + 1
        assert today_2br["free"] == base_2br["free"] - 1
        # On expected_ready_date (d2), 1001 is NOT blocked anymore!
        ready_2br = next(x for x in day_after[2]["byType"] if x["roomType"] == "2 Bedroom")
        assert ready_2br["maintenance"] == base_2br["maintenance"]

        # Walk-in rooms for [today, d1) exclude 1001; for [d2, d2+1) INCLUDE 1001
        free_now = [r["number"] for r in admin_client.get(
            f"/api/rooms/available?checkInDate={today.isoformat()}&checkOutDate={d1.isoformat()}"
        ).json()]
        assert "1001" not in free_now
        free_on_ready = [r["number"] for r in admin_client.get(
            f"/api/rooms/available?checkInDate={d2.isoformat()}&checkOutDate={(d2 + timedelta(days=1)).isoformat()}"
        ).json()]
        assert "1001" in free_on_ready

        # Direct walk-in booking on 1001 during maintenance is blocked (409)
        bad_bk = admin_client.post(
            "/api/bookings",
            json={
                "guestName": "Blocked Maint Guest",
                "guestPhone": "9840088111",
                "roomIds": [r1001["id"]],
                "checkInDate": today.isoformat(),
                "checkOutDate": d1.isoformat(),
            },
        )
        assert bad_bk.status_code == 409

        # 2. Reservation for 3 Bedroom + maintenance on 3 Bedroom room 1101
        res_3br = admin_client.post(
            "/api/reservations",
            json={
                "guestName": "Three Bedroom Caller",
                "guestPhone": "9840088222",
                "checkInDate": today.isoformat(),
                "checkOutDate": d2.isoformat(),
                "roomType": "3 Bedroom",
                "numRooms": 1,
                "agreedTotal": "2700",
            },
        )
        assert res_3br.status_code == 201, res_3br.text
        assert res_3br.json()["roomIds"] == []  # Reservations never hold room numbers

        m1101 = admin_client.post(
            f"/api/rooms/{r1101['id']}/maintenance",
            json={
                "startDate": today.isoformat(),
                "expectedReadyDate": d2.isoformat(),
                "issueDescription": "Bathroom pipe leak",
            },
        )
        assert m1101.status_code == 201, m1101.text

        # Check exact formulas on 3 Bedroom: Free = Total - Occ - Maint, Bookable = Free - Reserved
        d_chk = admin_client.get(
            f"/api/availability/calendar?startDate={today.isoformat()}&endDate={today.isoformat()}"
        ).json()["days"][0]
        t3 = next(x for x in d_chk["byType"] if x["roomType"] == "3 Bedroom")
        assert t3["free"] == max(0, t3["total"] - t3["occupied"] - t3["maintenance"])
        assert t3["available"] == max(0, t3["free"] - t3["reserved"])
        assert t3["bookable"] == t3["available"]
        assert t3["maintenance"] == base_3br["maintenance"] + 1
        assert t3["reserved"] == base_3br["reserved"] + 1

        # Trying to walk in 1201 (3 Bedroom) when Bookable == 0 is blocked with 409!
        if t3["available"] == 0:
            blocked_3br = admin_client.post(
                "/api/bookings",
                json={
                    "guestName": "Overbook 3BR",
                    "guestPhone": "9840088333",
                    "roomIds": [r1201["id"]],
                    "checkInDate": today.isoformat(),
                    "checkOutDate": d1.isoformat(),
                },
            )
            assert blocked_3br.status_code == 409

        # Putting 1201 in maintenance too triggers a warning about existing 3BR reservation
        m1201 = admin_client.post(
            f"/api/rooms/{r1201['id']}/maintenance",
            json={
                "startDate": today.isoformat(),
                "expectedReadyDate": d2.isoformat(),
                "issueDescription": "Window latch repair",
            },
        )
        assert m1201.status_code == 201
        assert len(m1201.json()["warnings"]) >= 1

        # 3. Future maintenance date on room 1002: free TODAY, blocked on d5..d8
        m1002 = admin_client.post(
            f"/api/rooms/{r1002['id']}/maintenance",
            json={
                "startDate": d5.isoformat(),
                "expectedReadyDate": d8.isoformat(),
                "issueDescription": "Planned painting",
            },
        )
        assert m1002.status_code == 201
        live_after_future = {r["number"]: r for r in admin_client.get("/api/rooms").json()}
        assert live_after_future["1002"]["status"] == "available"
        free_d5 = [r["number"] for r in admin_client.get(
            f"/api/rooms/available?checkInDate={d5.isoformat()}&checkOutDate={(d5 + timedelta(days=1)).isoformat()}"
        ).json()]
        assert "1002" not in free_d5
        free_d8 = [r["number"] for r in admin_client.get(
            f"/api/rooms/available?checkInDate={d8.isoformat()}&checkOutDate={(d8 + timedelta(days=1)).isoformat()}"
        ).json()]
        assert "1002" in free_d8

        # 4. Overdue open maintenance (expected_ready_date in past) & open-ended stay blocked until fixed
        with SessionCopy() as s:
            s.add(
                RoomMaintenance(
                    id="mnt-overdue-test",
                    room_id=rooms["1003"]["id"],
                    status="open",
                    start_date=today - timedelta(days=4),
                    expected_ready_date=today - timedelta(days=1),
                    issue_description="Overdue plumbing",
                    created_by_id="u-__mnt_admin__",
                    created_by_name="Test Admin",
                )
            )
            s.add(
                RoomMaintenance(
                    id="mnt-openended-test",
                    room_id=rooms["1004"]["id"],
                    status="open",
                    start_date=today,
                    expected_ready_date=None,
                    issue_description="Open-ended ceiling leak",
                    created_by_id="u-__mnt_admin__",
                    created_by_name="Test Admin",
                )
            )
            s.commit()

        rooms_chk = {r["number"]: r for r in admin_client.get("/api/rooms").json()}
        assert rooms_chk["1003"]["status"] == "maintenance"
        assert rooms_chk["1004"]["status"] == "maintenance"
        free_future_check = [r["number"] for r in admin_client.get(
            f"/api/rooms/available?checkInDate={d5.isoformat()}&checkOutDate={(d5 + timedelta(days=1)).isoformat()}"
        ).json()]
        assert "1003" not in free_future_check
        assert "1004" not in free_future_check

        # 5. fixed_date < start_date rejected
        bad_fix = staff_client.post(
            f"/api/rooms/{r1001['id']}/maintenance/{m1001_id}/fix",
            json={"fixedDate": (today - timedelta(days=1)).isoformat(), "repairCost": "500"},
        )
        assert bad_fix.status_code == 400

        # 6. Simulating Cancel on the fixed popup -> no fix request sent, 1001 stays open & 0 linked expenses
        with SessionCopy() as s:
            before_exp_count = s.query(Expense).count()
            m_row = s.get(RoomMaintenance, m1001_id)
            assert m_row is not None and m_row.status == "open" and m_row.expense_id is None

        # 7. Staff marks 1001 as Fixed WITH ₹850 cost -> atomic + linked 'Rooms Maintenance' + pending
        fix_res = staff_client.post(
            f"/api/rooms/{r1001['id']}/maintenance/{m1001_id}/fix",
            json={
                "fixedDate": today.isoformat(),
                "repairCost": "850",
                "paymentMode": "cash",
                "vendorName": "Local AC Tech",
                "description": "AC gas refill for 1001",
            },
        )
        assert fix_res.status_code == 200, fix_res.text
        fixed_body = fix_res.json()
        assert fixed_body["status"] == "fixed"
        assert fixed_body["expenseId"] is not None
        assert fixed_body["expenseAmount"] == "850.00"
        assert fixed_body["expenseVerificationStatus"] == "pending"

        # Retry the exact same fix request -> NO duplicate expense created!
        retry_res = staff_client.post(
            f"/api/rooms/{r1001['id']}/maintenance/{m1001_id}/fix",
            json={
                "fixedDate": today.isoformat(),
                "repairCost": "850",
                "paymentMode": "cash",
                "vendorName": "Local AC Tech",
            },
        )
        assert retry_res.status_code == 200
        assert retry_res.json()["expenseId"] == fixed_body["expenseId"]

        with SessionCopy() as s:
            assert s.query(Expense).count() == before_exp_count + 1
            exp = s.get(Expense, fixed_body["expenseId"])
            assert exp is not None
            cat = s.get(ExpenseCategory, exp.category_id)
            assert cat is not None and cat.name == "Rooms Maintenance"
            # Verify no duplicate 'Maintenance' category was activated/created
            maint_cats = s.execute(
                select(ExpenseCategory).where(ExpenseCategory.name == "Maintenance")
            ).scalars().all()
            assert all(not c.is_active for c in maint_cats)

        # Staff cannot verify their own repair expense; Admin can
        assert staff_client.post(f"/api/expenses/{fixed_body['expenseId']}/verify").status_code == 403
        assert admin_client.post(f"/api/expenses/{fixed_body['expenseId']}/verify").status_code == 200

        # Room 1001 is immediately available again from today
        after_fix_rooms = {r["number"]: r for r in admin_client.get("/api/rooms").json()}
        assert after_fix_rooms["1001"]["status"] == "available"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
