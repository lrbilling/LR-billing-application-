"""Indian Standard Time (Asia/Kolkata, UTC+05:30) date helpers."""

from datetime import date, datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo

    IST_TZ = ZoneInfo("Asia/Kolkata")
except Exception:
    IST_TZ = timezone(timedelta(hours=5, minutes=30))


def now_ist() -> datetime:
    return datetime.now(IST_TZ)


def today_ist() -> date:
    return now_ist().date()
