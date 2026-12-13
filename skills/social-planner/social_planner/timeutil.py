from datetime import date, datetime
from zoneinfo import ZoneInfo


def parse_local(value: str, tz: ZoneInfo) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt


def local_date(dt: datetime, tz: ZoneInfo) -> date:
    return dt.astimezone(tz).date()


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")
