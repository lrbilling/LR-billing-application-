"""Tests for optional initial advance payment during walk-in check-in."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient


def test_walk_in_records_optional_advance_and_updates_bill(client: TestClient) -> None:
    room = client.post(
        "/api/rooms",
        json={"number": "4001", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    today = date.today()
    t2 = (today + timedelta(days=2)).isoformat()

    resp = client.post(
        "/api/bookings",
        json={
            "guestName": "Walk-in Advance Guest",
            "guestPhone": "9876504001",
            "roomId": room["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": t2,
            "idChecked": True,
            "advanceAmount": "1000",
            "advanceDate": today.isoformat(),
            "advanceMode": "upi",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    booking = body["booking"]
    bill = body["bill"]

    assert float(booking["advanceTotal"]) == 1000.0
    assert float(booking["netAdvance"]) == 1000.0
    assert len(booking["payments"]) == 1
    assert booking["payments"][0]["entryType"] == "advance"
    assert booking["payments"][0]["paymentMode"] == "upi"
    assert float(booking["payments"][0]["amount"]) == 1000.0

    assert float(bill["totalAmount"]) == 4000.0
    assert float(bill["amountReceived"]) == 1000.0
    assert float(bill["balance"]) == 3000.0
    assert bill["paymentStatus"] == "unpaid"


def test_walk_in_rejects_excess_or_non_bill_advance(client: TestClient) -> None:
    room = client.post(
        "/api/rooms",
        json={"number": "4002", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    today = date.today()
    t1 = (today + timedelta(days=1)).isoformat()

    too_high = client.post(
        "/api/bookings",
        json={
            "guestName": "Too Much",
            "guestPhone": "9876504002",
            "roomId": room["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": t1,
            "advanceAmount": "5000",
        },
    )
    assert too_high.status_code == 400

    nb = client.post(
        "/api/bookings",
        json={
            "guestName": "Free Stay",
            "guestPhone": "9876504003",
            "roomId": room["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": t1,
            "bookingType": "non_bill",
            "advanceAmount": "500",
        },
    )
    assert nb.status_code == 400


def test_edit_walk_in_updates_guest_and_booking_details(client: TestClient) -> None:
    room = client.post(
        "/api/rooms",
        json={"number": "4005", "type": "2 Bedroom", "pricePerNight": "2000"},
    ).json()
    today = date.today()
    t1 = (today + timedelta(days=1)).isoformat()

    created = client.post(
        "/api/bookings",
        json={
            "guestName": "Old Name",
            "guestPhone": "9876504005",
            "roomId": room["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": t1,
            "idChecked": True,
        },
    )
    assert created.status_code == 201, created.text
    booking_id = created.json()["booking"]["id"]

    upd = client.put(
        f"/api/bookings/{booking_id}/dates",
        json={
            "guestName": "Corrected Name",
            "guestPhone": "+919876504009",
            "guestAddress": "12 Gandhi Street, Kanchipuram",
            "guestGstin": "33ABCDE1234F1Z5",
            "gender": "female",
            "numPersons": 3,
            "checkInDate": today.isoformat(),
            "checkOutDate": t1,
            "idChecked": True,
            "notes": "Updated at desk",
        },
    )
    assert upd.status_code == 200, upd.text
    bk = upd.json()["booking"]
    assert bk["guestName"] == "Corrected Name"
    assert bk["guestPhone"] == "+919876504009"
    assert bk["guestAddress"] == "12 Gandhi Street, Kanchipuram"
    assert bk["guestGstin"] == "33ABCDE1234F1Z5"
    assert bk["gender"] == "female"
    assert bk["numPersons"] == 3
    assert bk["notes"] == "Updated at desk"
