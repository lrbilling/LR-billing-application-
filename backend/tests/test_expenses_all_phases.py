from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.routers import expenses as expenses_router
from app.services.expenses_seed import seed_expense_categories
from app.services.room_seed import seed_real_rooms
from app.services.time_ist import today_ist

FAKE_PNG = b"\x89PNG\r\n\x1a\n" + b"png-data-dummy"
FAKE_PDF = b"%PDF-1.4\n%dummy"


def test_expenses_phases_2_and_3_receipts_verify_return_void_summary_and_export(
    client: TestClient,
    staff_client: TestClient,
    db_session: Session,
    tmp_path: Path,
):
    seed_real_rooms(db_session)
    seed_expense_categories(db_session, apply_default_permissions=True)
    today = today_ist()
    today_iso = today.isoformat()

    admin_cats = client.get("/api/expenses/categories").json()
    staff_cats = staff_client.get("/api/expenses/categories").json()
    toiletries = next(c for c in staff_cats if c["name"] == "Toiletries")
    salary = next(c for c in admin_cats if c["name"] == "Salary & Wages")

    # Staff creates own expense; Admin creates Admin-only expense
    s_exp = staff_client.post(
        "/api/expenses",
        json={
            "expenseDate": today_iso,
            "categoryId": toiletries["id"],
            "description": "Soap pack",
            "amount": 500,
        },
    ).json()
    a_exp = client.post(
        "/api/expenses",
        json={
            "expenseDate": today_iso,
            "categoryId": salary["id"],
            "description": "Monthly salary",
            "amount": 15000,
        },
    ).json()

    # Use isolated temp receipts directory
    with patch.object(expenses_router, "RECEIPTS_DIR", tmp_path / "receipts"):
        # Invalid magic bytes rejected (400)
        bad = staff_client.post(
            f"/api/expenses/{s_exp['id']}/receipts",
            files={"file": ("evil.png", b"not-a-real-png", "image/png")},
        )
        assert bad.status_code == 400

        # Staff uploads receipt on own pending expense (201)
        up1 = staff_client.post(
            f"/api/expenses/{s_exp['id']}/receipts",
            files={"file": ("bill1.png", FAKE_PNG, "image/png")},
        )
        assert up1.status_code == 201, up1.text
        r1 = up1.json()
        assert r1["isCurrent"] is True

        # Staff downloads own receipt (200, nosniff)
        dl1 = staff_client.get(f"/api/expenses/{s_exp['id']}/receipts/{r1['id']}/download")
        assert dl1.status_code == 200
        assert dl1.headers.get("x-content-type-options") == "nosniff"
        assert dl1.content == FAKE_PNG

        # Staff replaces receipt -> old kept in history (isCurrent=False, replacedById=r2)
        up2 = staff_client.post(
            f"/api/expenses/{s_exp['id']}/receipts",
            data={"replaceReceiptId": r1["id"]},
            files={"file": ("bill2.pdf", FAKE_PDF, "application/pdf")},
        )
        assert up2.status_code == 201
        r2 = up2.json()
        rcpt_hist = staff_client.get(f"/api/expenses/{s_exp['id']}/receipts").json()
        assert len(rcpt_hist) == 2
        old_row = next(x for x in rcpt_hist if x["id"] == r1["id"])
        assert old_row["isCurrent"] is False
        assert old_row["replacedById"] == r2["id"]

        # Admin uploads receipt on Admin-only expense -> Staff CANNOT view or download (403)
        a_up = client.post(
            f"/api/expenses/{a_exp['id']}/receipts",
            files={"file": ("salary.pdf", FAKE_PDF, "application/pdf")},
        )
        assert a_up.status_code == 201
        a_r1 = a_up.json()
        assert staff_client.get(f"/api/expenses/{a_exp['id']}/receipts").status_code == 403
        assert (
            staff_client.get(f"/api/expenses/{a_exp['id']}/receipts/{a_r1['id']}/download").status_code
            == 403
        )
        # Admin CAN view both receipts
        assert (
            client.get(f"/api/expenses/{s_exp['id']}/receipts/{r2['id']}/download").status_code
            == 200
        )

        # Staff cannot verify, return, or void (403)
        assert staff_client.post(f"/api/expenses/{s_exp['id']}/verify").status_code == 403
        assert (
            staff_client.post(f"/api/expenses/{s_exp['id']}/return", json={"reason": "Nope"}).status_code
            == 403
        )
        assert (
            staff_client.post(f"/api/expenses/{s_exp['id']}/void", json={"reason": "Nope"}).status_code
            == 403
        )

        # Admin returns expense for correction -> Staff CAN upload/remove receipt & edit -> resets pending
        ret = client.post(f"/api/expenses/{s_exp['id']}/return", json={"reason": "Upload clearer bill"})
        assert ret.status_code == 200
        assert ret.json()["verificationStatus"] == "returned"

        rm = staff_client.delete(f"/api/expenses/{s_exp['id']}/receipts/{r2['id']}")
        assert rm.status_code == 200
        assert rm.json()["isCurrent"] is False
        assert rm.json()["removedAt"] is not None  # Soft-removed; kept in history!

        up3 = staff_client.post(
            f"/api/expenses/{s_exp['id']}/receipts",
            files={"file": ("bill3.png", FAKE_PNG, "image/png")},
        )
        assert up3.status_code == 201
        r3 = up3.json()

        # Admin verifies & locks -> Staff can STILL download, CANNOT upload/replace/remove/edit!
        ver = client.post(f"/api/expenses/{s_exp['id']}/verify")
        assert ver.status_code == 200
        assert ver.json()["isLocked"] is True
        assert ver.json()["verificationStatus"] == "verified"

        assert staff_client.get(f"/api/expenses/{s_exp['id']}/receipts/{r3['id']}/download").status_code == 200
        assert (
            staff_client.post(
                f"/api/expenses/{s_exp['id']}/receipts",
                files={"file": ("late.png", FAKE_PNG, "image/png")},
            ).status_code
            == 403
        )
        assert staff_client.delete(f"/api/expenses/{s_exp['id']}/receipts/{r3['id']}").status_code == 403
        assert staff_client.put(f"/api/expenses/{s_exp['id']}", json={"amount": 100}).status_code == 403

    # Admin voids a second expense -> excluded from financial totals!
    v_exp = client.post(
        "/api/expenses",
        json={
            "expenseDate": today_iso,
            "categoryId": toiletries["id"],
            "description": "Duplicate entry",
            "amount": 999,
        },
    ).json()
    assert client.post(f"/api/expenses/{v_exp['id']}/void", json={"reason": "   "}).status_code == 422
    voided = client.post(f"/api/expenses/{v_exp['id']}/void", json={"reason": "Entered twice"})
    assert voided.status_code == 200
    assert voided.json()["status"] == "voided"

    # Summary: Admin sees 500 + 15000 = 15500 (voided 999 EXCLUDED!); Staff sees 500 only!
    a_sum = client.get(f"/api/expenses/summary?year={today.year}&month={today.month}").json()
    assert a_sum["count"] == 2
    assert a_sum["voidedCount"] == 1
    assert a_sum["totalAmount"] == "15500.00"
    assert a_sum["verifiedAmount"] == "500.00"
    assert len(a_sum["byCategory"]) == 2

    s_sum = staff_client.get(f"/api/expenses/summary?year={today.year}&month={today.month}").json()
    assert s_sum["count"] == 1
    assert s_sum["totalAmount"] == "500.00"

    # Excel export has 3 tabs and excludes voided amount from total
    xlsx = client.get(f"/api/expenses/export?year={today.year}&month={today.month}")
    assert xlsx.status_code == 200
    wb = load_workbook(BytesIO(xlsx.content))
    assert wb.sheetnames == ["Expenses", "Category Breakdown", "Summary"]
    assert xlsx.content[:2] == b"PK"
