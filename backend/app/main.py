from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.database import SessionLocal, engine, init_db
from app.routers import analytics, auditor, auth, billing_tracks, bills, bookings, expenses, guests, id_autofill, notifications, reports, retention, rooms
from app.services.auth import seed_default_users
from app.services.billing import ensure_default_settings
from app.services.billing_tracks import backfill_all_billing_tracks
from app.services.expenses_seed import migrate_expense_tables, seed_expense_categories
from app.services.room_seed import seed_real_rooms
from app.services.scheduler import start_scheduler, stop_scheduler


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    applied_exp = migrate_expense_tables(engine)
    with SessionLocal() as db:
        seed_default_users(db)
        ensure_default_settings(db)
        seed_real_rooms(db)
        seed_expense_categories(
            db, apply_default_permissions=("expense_categories.allow_staff" in applied_exp)
        )
        backfill_all_billing_tracks(db)
    start_scheduler()
    try:
        yield
    finally:
        stop_scheduler()


app = FastAPI(
    title="L. R RESIDENCY — Hotel Billing API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

logger = logging.getLogger(__name__)


@app.exception_handler(IntegrityError)
async def integrity_error_handler(_request: Request, exc: IntegrityError) -> JSONResponse:
    logger.exception("Database integrity error: %s", exc)
    return JSONResponse(
        status_code=409,
        content={"detail": "A database validation rule blocked this update. Please check the entered values and try again."},
    )


@app.get("/api/health", tags=["health"])
def health_check() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(auth.router)
app.include_router(rooms.router)
app.include_router(guests.router)
app.include_router(bookings.router)
app.include_router(bills.router)
app.include_router(billing_tracks.router)
app.include_router(reports.router)
app.include_router(auditor.router)
app.include_router(expenses.router)
app.include_router(notifications.router)
app.include_router(retention.router)
app.include_router(analytics.router)
app.include_router(id_autofill.router)
