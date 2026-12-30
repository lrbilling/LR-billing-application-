import logging

from apscheduler.schedulers.background import BackgroundScheduler

from app.config import settings
from app.services.backup import create_sqlite_backup

logger = logging.getLogger(__name__)
_scheduler: BackgroundScheduler | None = None


def is_scheduler_running() -> bool:
    return bool(_scheduler is not None and _scheduler.running)


def _run_scheduled_backup() -> None:
    try:
        dest = create_sqlite_backup()
        logger.info("Scheduled SQLite backup created: %s", dest.name)
    except Exception:
        logger.exception("Scheduled SQLite backup failed.")


def run_startup_catchup() -> None:
    """Auto-sending and automatic month-end auditor report generation are disabled."""
    return None


def start_scheduler() -> None:
    """Runs daily local SQLite backups when using SQLite (Postgres uses the Part 2 backup script)."""
    global _scheduler
    if not settings.enable_scheduler or _scheduler is not None:
        return
    if not settings.database_url.startswith("sqlite"):
        return

    scheduler = BackgroundScheduler()
    scheduler.add_job(
        _run_scheduled_backup,
        trigger="cron",
        hour=settings.backup_cron_hour,
        minute=settings.backup_cron_minute,
        id="daily_sqlite_backup",
        replace_existing=True,
    )
    scheduler.start()
    _scheduler = scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
