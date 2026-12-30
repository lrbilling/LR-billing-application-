from collections.abc import Generator
from typing import Any

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import normalize_sqlalchemy_url, settings


class Base(DeclarativeBase):
    pass


def _configure_sqlite_connection(dbapi_connection: Any, _connection_record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


def create_db_engine(database_url: str) -> Engine:
    normalized = normalize_sqlalchemy_url(database_url)
    is_sqlite = normalized.startswith("sqlite")
    if is_sqlite:
        eng = create_engine(
            normalized,
            connect_args={"check_same_thread": False},
            future=True,
        )
        event.listen(eng, "connect", _configure_sqlite_connection)
        return eng
    # PostgreSQL (Neon serverless pooled): enable pool_pre_ping for scale-to-zero reconnects
    return create_engine(
        normalized,
        pool_pre_ping=True,
        pool_recycle=300,
        future=True,
    )


settings.ensure_sqlite_parent_dir()
engine = create_db_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db(target_engine: Engine | None = None) -> None:
    from app import models  # noqa: F401 — ensure ORM tables are registered
    from app.migrations import migrate_sqlite_schema

    eng = target_engine or engine
    if str(eng.url).startswith("sqlite"):
        Base.metadata.create_all(bind=eng)
        migrate_sqlite_schema(eng)
    else:
        # On PostgreSQL/Neon, schema is managed strictly by Alembic migrations.
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
