from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from . import requirements

PLATFORMS = ("youtube", "facebook", "instagram", "x")
META_PLATFORMS = ("facebook", "instagram")
KINDS = ("short", "reel", "video", "post", "story")

DEFAULT_DURATION_LIMITS = requirements.duration_defaults()

DEFAULT_TOPIC_SHARE = {"share": None, "days": 14, "min_posts": 4}


@dataclass
class Rules:
    meta_uploads_per_session: int = 3
    meta_uploads_per_hour: Optional[int] = None
    meta_gap_seconds: int = 120
    meta_gap_random_seconds: int = 0
    meta_uploads_per_24h: int = 10
    meta_session_break_minutes: int = 60
    meta_ramp_step: int = 2
    meta_ramp_days: int = 7
    meta_uploads_ceiling_24h: int = 14
    meta_ceiling_reason: Optional[str] = None
    meta_uploads_after_error_24h: Optional[int] = None
    meta_uploads_per_platform_24h: int = 7
    quiet_hours: Optional[dict] = field(default_factory=lambda: {"start": "00:00", "end": "07:00"})
    restriction_codes: list = field(default_factory=lambda: ["1390008", "368", "temporarily-blocked"])
    min_posts_per_day: dict = field(default_factory=dict)
    stories_per_week: dict = field(
        default_factory=lambda: {"min": 1, "max": 2, "platforms": ["instagram", "facebook"]}
    )
    max_consecutive_per_topic: Optional[int] = None
    max_posts_per_day: dict = field(default_factory=dict)
    min_hours_between_posts: dict = field(default_factory=dict)
    max_topic_share: Optional[dict] = None
    link_quota: dict = field(default_factory=dict)
    require_next_video: bool = False
    approval: str = "none"
    duration_limits: dict = field(default_factory=lambda: {k: dict(v) for k, v in DEFAULT_DURATION_LIMITS.items()})

    @property
    def uses_topics(self) -> bool:
        return self.max_consecutive_per_topic is not None or self.max_topic_share is not None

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
    topic: Optional[str] = None
    expires: Optional[datetime] = None
    caption_file: Optional[Path] = None
    next_video: Optional[str] = None
    ends_alone: bool = False

    @property
    def is_story(self) -> bool:
        return self.kind == "story"

    @property
    def counts_as_link_post(self) -> bool:
        return bool(self.link) and not self.is_story

    @property
    def lacks_next_video(self) -> bool:
        return (self.platform == "youtube" and self.kind in ("short", "video")
                and not self.next_video and not self.ends_alone)

    @property
    def is_meta(self) -> bool:
        return self.platform in META_PLATFORMS


@dataclass
class Manifest:
    path: Path
    timezone: ZoneInfo
    rules: Rules
    items: list
    meta_login: str = "meta-default"
    login_declared: bool = False
    handles: dict = field(default_factory=dict)

    def by_id(self, item_id: str) -> Item:
        for it in self.items:
            if it.id == item_id:
                return it
        raise KeyError(item_id)
