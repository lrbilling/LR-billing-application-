import os
from collections.abc import Generator
from pathlib import Path

# ALWAYS isolate pytest from production Neon PostgreSQL before importing app.*
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["DIRECT_DATABASE_URL"] = ""
os.environ["ENABLE_SCHEDULER"] = "false"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.database import Base, create_db_engine, get_db
from app.main import app

settings.enable_scheduler = False
from app.models import User
from app.services.auth import hash_password

ADMIN_CREDS = {"username": "admin", "password": "admin-secret-password"}
STAFF_CREDS = {"username": "staff", "password": "staff-secret-password"}


@pytest.fixture()
def db_session(tmp_path: Path) -> Generator[Session, None, None]:
    db_file = tmp_path / "test_hotel.db"
    engine = create_db_engine(f"sqlite:///{db_file}")
    TestingSessionLocal = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    session.add_all(
        [
            User(
                id="test-admin",
                username=ADMIN_CREDS["username"],
                name="Test Admin",
                role="admin",
                password_hash=hash_password(ADMIN_CREDS["password"]),
                is_active=True,
            ),
            User(
                id="test-staff",
                username=STAFF_CREDS["username"],
                name="Test Staff",
                role="staff",
                password_hash=hash_password(STAFF_CREDS["password"]),
                is_active=True,
            ),
        ]
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def anon_client(db_session: Session) -> Generator[TestClient, None, None]:
    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    """Authenticated Admin client used by domain tests."""

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        res = test_client.post("/api/auth/login", json=ADMIN_CREDS)
        assert res.status_code == 200, res.text
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def staff_client(db_session: Session) -> Generator[TestClient, None, None]:
    """Authenticated Staff client for RBAC tests."""

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        res = test_client.post("/api/auth/login", json=STAFF_CREDS)
        assert res.status_code == 200, res.text
        yield test_client
    app.dependency_overrides.clear()
