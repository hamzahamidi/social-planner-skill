from datetime import date, datetime, timezone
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


def local_time_problem(dt: datetime):
    if not isinstance(dt.tzinfo, ZoneInfo):
        return None
    if dt.astimezone(timezone.utc).astimezone(dt.tzinfo).replace(tzinfo=None) != dt.replace(tzinfo=None):
        return "does not exist in that time zone (clocks skip it); pick another time"
    if dt.replace(fold=0).utcoffset() != dt.replace(fold=1).utcoffset():
        return "occurs twice in that time zone (clocks go back); add an explicit offset such as +01:00"
    return None
