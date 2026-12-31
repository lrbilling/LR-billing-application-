"""Tests for Admin-only Analytics suite and customizable Dashboard widget pinning."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient


def test_staff_blocked_from_admin_analytics(staff_client: TestClient) -> None:
    today = date.today().isoformat()
    assert staff_client.get(f"/api/admin/analytics?startDate={today}&endDate={today}").status_code == 403
    assert staff_client.get("/api/admin/analytics/dashboard-widgets").status_code == 403
    assert (
        staff_client.put(
            "/api/admin/analytics/dashboard-widgets",
            json={"pinnedWidgets": ["booking_sources"]},
        ).status_code
        == 403
    )


def test_admin_analytics_and_widget_preferences(client: TestClient) -> None:
    # Seed 2 rooms + 1 walk-in + 1 reservation (MakeMyTrip) + advance payment
    r1 = client.post("/api/rooms", json={"number": "1001", "type": "2 Bedroom", "pricePerNight": "2000"}).json()
    client.post("/api/rooms", json={"number": "1101", "type": "3 Bedroom", "pricePerNight": "2700"})
    today = date.today()
    ci_start = (today - timedelta(days=30)).isoformat()
    ci_end = (today + timedelta(days=5)).isoformat()

    bk = client.post(
        "/api/bookings",
        json={
            "guestName": "Anita Rao",
            "guestPhone": "9876543210",
            "roomId": r1["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": (today + timedelta(days=2)).isoformat(),
        },
    )
    assert bk.status_code == 201, bk.text

    res = client.post(
        "/api/reservations",
        json={
            "guestName": "Rahul Mehta",
            "guestPhone": "9876543211",
            "checkInDate": (today + timedelta(days=2)).isoformat(),
            "checkOutDate": (today + timedelta(days=4)).isoformat(),
            "roomType": "2 Bedroom",
            "numRooms": 1,
            "agreedTotal": "4000",
            "bookedThrough": "MakeMyTrip",
            "advanceAmount": "1000",
            "advanceDate": today.isoformat(),
            "advanceMode": "upi",
        },
    )
    assert res.status_code == 201, res.text

    # Fetch analytics
    resp = client.get(f"/api/admin/analytics?startDate={ci_start}&endDate={ci_end}")
    assert resp.status_code == 200, resp.text
    data = resp.json()

    expected_keys = {
        "summary",
        "bookingSources",
        "newVsReturning",
        "customerGrowth",
        "bookingTrend",
        "paymentModes",
        "revenueVsExpense",
        "cumulativeProfit",
        "occupancyTrend",
        "roomRevenue",
        "roomStatus",
        "roomPerformance",
        "weeklyOccupancyHeatmap",
        "sourceOccupancyTrend",
        "expenseCategories",
        "expenseMonthlyTrend",
        "expenseRoomVsGeneral",
        "expensePaymentModes",
        "expenseVerificationStatus",
        "expenseTopVendors",
        "stayLengthDist",
        "bookingOutcomes",
    }
    assert expected_keys.issubset(set(data.keys()))
    assert data["summary"]["totalBookings"] == 2
    assert data["roomStatus"]["total"] == 2
    assert data["roomStatus"]["occupied"] == 1
    assert data["roomStatus"]["free"] == 1
    sources = {s["source"] for s in data["bookingSources"]}
    assert "Walk-in" in sources
    assert "MakeMyTrip" in sources
    assert any(pm["mode"] == "UPI" and pm["amount"] == 1000.0 for pm in data["paymentModes"])
    assert len(data["weeklyOccupancyHeatmap"]) == 7

    # Default pinned widgets on dashboard & expenses
    pref0 = client.get("/api/admin/analytics/dashboard-widgets?page=dashboard")
    assert pref0.status_code == 200
    assert len(pref0.json()["pinnedWidgets"]) == 3

    exp0 = client.get("/api/admin/analytics/dashboard-widgets?page=expenses")
    assert exp0.status_code == 200
    assert "expense_categories" in exp0.json()["pinnedWidgets"]

    # Unlimited pinning allowed (> 3 widgets succeeds!)
    five_widgets = [
        "weekly_occupancy_heatmap",
        "payment_modes",
        "booking_sources",
        "room_revenue",
        "expense_monthly_trend",
    ]
    upd = client.put(
        "/api/admin/analytics/dashboard-widgets?page=dashboard",
        json={"pinnedWidgets": five_widgets},
    )
    assert upd.status_code == 200
    assert upd.json()["pinnedWidgets"] == five_widgets

    # Independent expenses widget list
    exp_upd = client.put(
        "/api/admin/analytics/dashboard-widgets?page=expenses",
        json={"pinnedWidgets": ["expense_top_vendors", "expense_verification_status"]},
    )
    assert exp_upd.status_code == 200
    assert exp_upd.json()["pinnedWidgets"] == ["expense_top_vendors", "expense_verification_status"]

    # Confirm both persisted independently
    assert client.get("/api/admin/analytics/dashboard-widgets?page=dashboard").json()["pinnedWidgets"] == five_widgets
    assert client.get("/api/admin/analytics/dashboard-widgets?page=expenses").json()["pinnedWidgets"] == [
        "expense_top_vendors",
        "expense_verification_status",
    ]

    # Reject unknown widget ID
    assert (
        client.put(
            "/api/admin/analytics/dashboard-widgets",
            json={"pinnedWidgets": ["not_a_real_widget"]},
        ).status_code
        == 400
    )
