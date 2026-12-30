from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import User, UserSession
from app.services.auth import hash_session_token
from tests.conftest import ADMIN_CREDS, STAFF_CREDS


def test_passwords_are_argon2id_hashed_and_not_exposed(anon_client: TestClient, db_session: Session):
    user = db_session.execute(select(User).where(User.username == "admin")).scalar_one()
    assert user.password_hash.startswith("$argon2id$")
    assert ADMIN_CREDS["password"] not in user.password_hash

    res = anon_client.post("/api/auth/login", json=ADMIN_CREDS)
    assert res.status_code == 200
    body = res.json()
    assert body["role"] == "admin"
    assert "password" not in body
    assert "passwordHash" not in body


def test_login_sets_httponly_cookie_and_hashes_session_token(
    anon_client: TestClient, db_session: Session
):
    res = anon_client.post("/api/auth/login", json=ADMIN_CREDS)
    assert res.status_code == 200

    set_cookie = res.headers.get("set-cookie", "")
    assert f"{settings.session_cookie_name}=" in set_cookie
    assert "httponly" in set_cookie.lower()
    assert "samesite=lax" in set_cookie.lower()

    raw_token = res.cookies.get(settings.session_cookie_name)
    assert raw_token is not None

    # Database must store only the SHA-256 hash, never the raw cookie token
    sess = db_session.execute(select(UserSession)).scalar_one()
    assert sess.token_hash != raw_token
    assert sess.token_hash == hash_session_token(raw_token)

    # /api/auth/me returns active user
    me = anon_client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["username"] == "admin"

    # Logout revokes session server-side
    out = anon_client.post("/api/auth/logout")
    assert out.status_code == 204
    assert db_session.execute(select(UserSession)).scalar_one_or_none() is None
    assert anon_client.get("/api/auth/me").json() is None
    assert anon_client.get("/api/rooms").status_code == 401


def test_invalid_credentials_and_unauthenticated_requests_rejected(anon_client: TestClient):
    assert anon_client.get("/api/auth/me").json() is None
    assert anon_client.get("/api/rooms").status_code == 401
    assert anon_client.get("/api/bookings").status_code == 401
    assert anon_client.get("/api/guests").status_code == 401

    bad = anon_client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
    assert bad.status_code == 401

    unknown = anon_client.post("/api/auth/login", json={"username": "nobody", "password": "x"})
    assert unknown.status_code == 401


def test_expired_session_rejected_and_cleaned_up(anon_client: TestClient, db_session: Session):
    res = anon_client.post("/api/auth/login", json=STAFF_CREDS)
    assert res.status_code == 200

    sess = db_session.execute(select(UserSession)).scalar_one()
    sess.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    db_session.commit()

    assert anon_client.get("/api/rooms").status_code == 401
    assert db_session.execute(select(UserSession)).scalar_one_or_none() is None


def test_server_side_rbac_staff_cannot_edit_rooms_or_delete_records(
    client: TestClient,
    staff_client: TestClient,
):
    # Admin creates a room
    room_res = client.post(
        "/api/rooms",
        json={"number": "301", "type": "3 Bedroom", "pricePerNight": "5500"},
    )
    assert room_res.status_code == 201
    room = room_res.json()

    # Staff CAN read rooms
    assert staff_client.get("/api/rooms").status_code == 200

    # Staff CANNOT create, update price, or delete rooms
    assert (
        staff_client.post(
            "/api/rooms",
            json={"number": "302", "type": "2 Bedroom", "pricePerNight": "1800"},
        ).status_code
        == 403
    )
    assert (
        staff_client.put(
            f"/api/rooms/{room['id']}",
            json={"number": "301", "type": "3 Bedroom", "pricePerNight": "100"},
        ).status_code
        == 403
    )
    assert staff_client.delete(f"/api/rooms/{room['id']}").status_code == 403

    # Staff CAN create, edit dates, check in, and cancel bookings
    today = date.today()
    bk_res = staff_client.post(
        "/api/bookings",
        json={
            "guestName": "Guest One",
            "guestPhone": "9876500001",
            "idChecked": True,
            "roomId": room["id"],
            "checkInDate": today.isoformat(),
            "checkOutDate": (today + timedelta(days=1)).isoformat(),
        },
    )
    assert bk_res.status_code == 201
    bk_id = bk_res.json()["booking"]["id"]

    # Hard deletes are disabled for ALL roles (405 Method Not Allowed)
    assert staff_client.delete(f"/api/bookings/{bk_id}").status_code == 405
    assert client.delete(f"/api/bookings/{bk_id}").status_code == 405

    # Cancellation requires a reason, then frees the room
    assert staff_client.post(f"/api/bookings/{bk_id}/cancel", json={"reason": "   "}).status_code == 422
    assert (
        staff_client.post(f"/api/bookings/{bk_id}/cancel", json={"reason": "Guest cancelled"}).status_code
        == 200
    )
    # Room with booking history (even cancelled) cannot be deleted (409)
    assert client.delete(f"/api/rooms/{room['id']}").status_code == 409

    # Admin CAN delete a brand-new unused room
    unused_room = client.post(
        "/api/rooms",
        json={"number": "399", "type": "2 Bedroom", "pricePerNight": "1500"},
    ).json()
    assert client.delete(f"/api/rooms/{unused_room['id']}").status_code == 204
