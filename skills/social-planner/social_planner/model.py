from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

PLATFORMS = ("youtube", "facebook", "instagram", "x")
META_PLATFORMS = ("facebook", "instagram")
KINDS = ("short", "reel", "video", "post", "story")

DEFAULT_DURATION_LIMITS = {
    "youtube": {"short": 180},
    "instagram": {"reel": 180},
    "facebook": {"reel": 90, "story": 120},
    "x": {"video": 140},
    "*": {"story": 60},
}


@dataclass
class Rules:
    meta_uploads_per_session: int = 3
    meta_gap_seconds: int = 120
    meta_uploads_per_24h: int = 10
    meta_session_break_minutes: int = 60
    restriction_codes: list = field(default_factory=lambda: ["1390008", "368"])
    min_posts_per_day: dict = field(default_factory=dict)
    stories_per_week: dict = field(
        default_factory=lambda: {"min": 1, "max": 2, "platforms": ["instagram", "facebook"]}
    )
    duration_limits: dict = field(default_factory=lambda: {k: dict(v) for k, v in DEFAULT_DURATION_LIMITS.items()})

    def duration_limit(self, platform: str, kind: str) -> Optional[float]:
        for key in (platform, "*"):
            limit = self.duration_limits.get(key, {}).get(kind)
            if limit is not None:
                return limit
        return None


@dataclass(frozen=True)
class Item:
    id: str
    group: str
    platform: str
    account: str
    kind: str
    render: Optional[Path]
    caption: str
    title: Optional[str]
    language: Optional[str]
    scheduled: datetime
    link: Optional[str]
    replaces: Optional[str]

    @property
    def is_story(self) -> bool:
        return self.kind == "story"

    @property
    def is_meta(self) -> bool:
        return self.platform in META_PLATFORMS


@dataclass
class Manifest:
    path: Path
    timezone: ZoneInfo
    rules: Rules
    items: list

    def by_id(self, item_id: str) -> Item:
        for it in self.items:
            if it.id == item_id:
                return it
        raise KeyError(item_id)
