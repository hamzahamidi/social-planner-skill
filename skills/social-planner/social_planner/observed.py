import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from .model import KINDS, PLATFORMS
from .timeutil import parse_local

STATUSES = ("scheduled", "published", "draft", "failed")
LIVE = ("scheduled", "published")
READING_KEYS = {"platform", "account", "read_at", "source", "range", "items", "complete", "account_handle",
                "rows_seen"}
ITEM_KEYS = {
    "platform_id", "status", "kind", "scheduled", "caption", "caption_complete",
    "duration_s", "has_link_sticker", "note", "topic",
}


class ObservedError(Exception):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("\n".join(self.problems))


@dataclass(frozen=True)
class ObservedItem:
    platform: str
    account: str
    platform_id: Optional[str]
    status: str
    kind: Optional[str]
    scheduled: Optional[datetime]
    caption: str
    caption_complete: bool
    duration_s: Optional[float]
    has_link_sticker: bool
    index: int
    topic: Optional[str] = None

    @property
    def live(self) -> bool:
        return self.status in LIVE


@dataclass
class Reading:
    platform: str
    account: str
    read_at: Optional[datetime]
    source: str
    range_from: Optional[date]
    range_to: Optional[date]
    items: list
    complete: bool = False
    account_handle: Optional[str] = None
    rows_seen: Optional[int] = None

    def covers(self, day: date) -> bool:
        if self.range_from and day < self.range_from:
            return False
        if self.range_to and day > self.range_to:
            return False
        return True


def load_reading(path: Path, tz: ZoneInfo) -> Reading:
    path = Path(path)
    problems = []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ObservedError([f"{path}: {exc.strerror}"])
    except json.JSONDecodeError as exc:
        raise ObservedError([f"{path}: invalid JSON at line {exc.lineno}: {exc.msg}"])
    for key in data:
        if key not in READING_KEYS:
            problems.append(f"{path.name}: unknown key {key}")
    platform = data.get("platform")
    if platform not in PLATFORMS:
        problems.append(f"{path.name}: platform {platform} is not one of {', '.join(PLATFORMS)}")
    account = data.get("account", "main")
    rng = data.get("range") or {}
    range_from = range_to = None
    try:
        range_from = date.fromisoformat(rng["from"]) if rng.get("from") else None
        range_to = date.fromisoformat(rng["to"]) if rng.get("to") else None
    except ValueError:
        problems.append(f"{path.name}: range dates must be YYYY-MM-DD")
    read_at = None
    if data.get("read_at"):
        try:
            read_at = parse_local(data["read_at"], tz)
        except ValueError:
            problems.append(f"{path.name}: read_at is not an ISO date and time")
    items = []
    for index, raw in enumerate(data.get("items", [])):
        label = f"{path.name} item {index + 1}"
        for key in raw:
            if key not in ITEM_KEYS:
                problems.append(f"{label}: unknown key {key}")
        status = raw.get("status")
        if status not in STATUSES:
            problems.append(f"{label}: status {status} is not one of {', '.join(STATUSES)}")
        kind = raw.get("kind")
        if kind is not None and kind not in KINDS:
            problems.append(f"{label}: kind {kind} is not one of {', '.join(KINDS)}")
        scheduled = None
        if raw.get("scheduled"):
            try:
                scheduled = parse_local(raw["scheduled"], tz)
            except ValueError:
                problems.append(f"{label}: scheduled {raw['scheduled']!r} is not an ISO date and time")
        topic = raw.get("topic")
        if topic is not None and (not isinstance(topic, str) or not topic.strip()):
            problems.append(f"{label}: topic must be text")
            topic = None
        items.append(ObservedItem(
            platform=platform,
            account=account,
            platform_id=raw.get("platform_id"),
            status=status,
            kind=kind,
            scheduled=scheduled,
            caption=raw.get("caption") or "",
            caption_complete=raw.get("caption_complete", True),
            duration_s=raw.get("duration_s"),
            has_link_sticker=bool(raw.get("has_link_sticker")),
            index=index,
            topic=topic.strip() if topic else None,
        ))
    complete = data.get("complete", False)
    if not isinstance(complete, bool):
        problems.append(f"{path.name}: complete must be true or false")
    rows_seen = data.get("rows_seen")
    if rows_seen is not None and (not isinstance(rows_seen, int) or rows_seen < len(items)):
        problems.append(f"{path.name}: rows_seen must be a whole number no smaller than the items listed")
    if problems:
        raise ObservedError(problems)
    return Reading(platform, account, read_at, data.get("source", ""), range_from, range_to, items,
                   complete is True, data.get("account_handle"), rows_seen)


def reading_problems(manifest, reading, now, max_age_hours) -> list:
    problems = []
    if reading.read_at is None:
        problems.append(f"{reading.platform} {reading.account}: no read_at, so its age is unknown")
    elif reading.read_at > now + timedelta(minutes=5):
        problems.append(f"{reading.platform} {reading.account}: read_at {reading.read_at.isoformat()} is in the "
                        "future; write the time you read the screen")
    elif now - reading.read_at > timedelta(hours=max_age_hours):
        problems.append(f"{reading.platform} {reading.account}: read at {reading.read_at.isoformat()}, "
                        f"more than {max_age_hours} h ago; read the platform again")
    expected = manifest.handles.get(reading.account)
    if expected and reading.account_handle and reading.account_handle.lstrip("@") != expected.lstrip("@"):
        problems.append(f"{reading.platform} {reading.account}: the reading shows {reading.account_handle}, "
                        f"but the manifest says {expected}")
    return problems
