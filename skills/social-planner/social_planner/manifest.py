import json
import re
from dataclasses import fields
from pathlib import Path
from datetime import timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from .model import DEFAULT_TOPIC_SHARE, KINDS, PLATFORMS, Item, Manifest, Rules
from .timeutil import parse_local
from .youtube import video_id

ITEM_KEYS = {
    "id", "group", "platform", "account", "kind", "render", "caption", "caption_file",
    "title", "language", "scheduled", "link", "story", "replaces", "topic", "expires",
    "next_video",
}
TOP_KEYS = {"version", "timezone", "rules", "items", "accounts"}
LOGIN_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
DEFAULT_LOGIN = "meta-default"


class ManifestError(Exception):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("\n".join(self.problems))


def _is_count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _check_variety_rules(rules, problems):
    if rules.max_consecutive_per_topic is not None and not _is_count(rules.max_consecutive_per_topic):
        problems.append("rules: max_consecutive_per_topic must be a whole number of at least 1")
    per_day = rules.max_posts_per_day
    if not isinstance(per_day, dict) or any(k not in PLATFORMS or not _is_count(v) for k, v in per_day.items()):
        problems.append("rules: max_posts_per_day must map a platform to a whole number of at least 1")
    gaps = rules.min_hours_between_posts
    if not isinstance(gaps, dict) or any(
            k not in PLATFORMS or isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= 24
            for k, v in gaps.items()):
        problems.append("rules: min_hours_between_posts must map a platform to hours above 0 and up to 24")
        rules.min_hours_between_posts = {}
    if rules.max_topic_share is None:
        return
    if not isinstance(rules.max_topic_share, dict) or set(rules.max_topic_share) - set(DEFAULT_TOPIC_SHARE):
        problems.append("rules: max_topic_share takes share, days and min_posts")
        return
    rules.max_topic_share = {**DEFAULT_TOPIC_SHARE, **rules.max_topic_share}
    share = rules.max_topic_share["share"]
    if not isinstance(share, (int, float)) or isinstance(share, bool) or not 0 < share <= 1:
        problems.append("rules: max_topic_share needs a share above 0 and up to 1, such as 0.5")
    if not _is_count(rules.max_topic_share["days"]) or not _is_count(rules.max_topic_share["min_posts"]):
        problems.append("rules: max_topic_share days and min_posts must be whole numbers of at least 1")


def _load_rules(raw, problems):
    rules = Rules()
    known = {f.name for f in fields(Rules)}
    for key, value in (raw or {}).items():
        if key not in known:
            problems.append(f"rules: unknown key {key}")
        elif key == "duration_limits":
            for platform, limits in value.items():
                rules.duration_limits.setdefault(platform, {}).update(limits)
        elif key == "stories_per_week":
            rules.stories_per_week.update(value)
        else:
            setattr(rules, key, value)
    _check_variety_rules(rules, problems)
    _check_volume_rules(rules, problems)
    if rules.approval not in ("none", "hash"):
        problems.append('rules: approval must be "none" or "hash"')
    if not isinstance(rules.require_next_video, bool):
        problems.append("rules: require_next_video must be true or false")
    quota = rules.link_quota
    if not isinstance(quota, dict) or any(
            p not in ("facebook", "instagram") or isinstance(n, bool) or not isinstance(n, int) or n < 0
            for p, n in quota.items()):
        problems.append('rules: link_quota must map facebook or instagram to a whole number, such as {"facebook": 8}')
    rules.restriction_codes = [str(c) for c in rules.restriction_codes]
    return rules


DEFAULT_CEILING = 14
COUNT_RULES = ("meta_uploads_per_session", "meta_gap_seconds", "meta_uploads_per_24h", "meta_session_break_minutes",
               "meta_ramp_step", "meta_ramp_days", "meta_uploads_ceiling_24h", "meta_uploads_per_platform_24h")


def _clock_time(text):
    if not isinstance(text, str) or len(text) != 5 or text[2] != ":":
        return None
    try:
        hours, minutes = int(text[:2]), int(text[3:])
    except ValueError:
        return None
    return (hours, minutes) if 0 <= hours < 24 and 0 <= minutes < 60 else None


def _check_volume_rules(rules, problems):
    for key in COUNT_RULES:
        value = getattr(rules, key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            problems.append(f"rules: {key} must be a whole number of at least 1")
            return
    for key in ("meta_uploads_per_hour", "meta_uploads_after_error_24h"):
        value = getattr(rules, key)
        if value is not None and not _is_count(value):
            problems.append(f"rules: {key} must be a whole number of at least 1, or null for off")
            return
    after = rules.meta_uploads_after_error_24h
    if after and after > rules.meta_uploads_per_24h:
        problems.append(f"rules: meta_uploads_after_error_24h ({after}) must not be above meta_uploads_per_24h "
                        f"({rules.meta_uploads_per_24h})")
    extra = rules.meta_gap_random_seconds
    if isinstance(extra, bool) or not isinstance(extra, int) or extra < 0:
        problems.append("rules: meta_gap_random_seconds must be a whole number, 0 for none")
        return
    if rules.meta_uploads_ceiling_24h < rules.meta_uploads_per_24h:
        need = (f"; above {DEFAULT_CEILING} it also needs meta_ceiling_reason with the owner's words"
                if rules.meta_uploads_per_24h > DEFAULT_CEILING else "")
        problems.append(f"rules: meta_uploads_ceiling_24h ({rules.meta_uploads_ceiling_24h}) must not be below "
                        f"meta_uploads_per_24h ({rules.meta_uploads_per_24h}); set meta_uploads_ceiling_24h to at least "
                        f"{rules.meta_uploads_per_24h}{need}")
    if rules.meta_uploads_ceiling_24h > DEFAULT_CEILING and not (
            isinstance(rules.meta_ceiling_reason, str) and rules.meta_ceiling_reason.strip()):
        problems.append(f"rules: a meta_uploads_ceiling_24h above {DEFAULT_CEILING} needs meta_ceiling_reason "
                        "with the owner's words")
    quiet = rules.quiet_hours
    if quiet is not None and not (isinstance(quiet, dict) and set(quiet) == {"start", "end"}
                                  and _clock_time(quiet["start"]) and _clock_time(quiet["end"])):
        problems.append('rules: quiet_hours must be null or {"start": "HH:MM", "end": "HH:MM"}')


def _load_item(raw, base, tz, problems):
    item_id = raw.get("id")
    label = f"item {item_id}" if item_id else "item without id"
    if not item_id:
        problems.append(f"{label}: missing id")
    for key in raw:
        if key not in ITEM_KEYS:
            problems.append(f"{label}: unknown key {key}")
    platform = raw.get("platform")
    if platform not in PLATFORMS:
        problems.append(f"{label}: platform {platform} is not one of {', '.join(PLATFORMS)}")
    kind = "story" if raw.get("story") else raw.get("kind")
    if kind not in KINDS:
        problems.append(f"{label}: kind {kind} is not one of {', '.join(KINDS)}")
    caption = raw.get("caption")
    if "caption_file" in raw:
        try:
            caption = (base / raw["caption_file"]).read_text(encoding="utf-8")
        except OSError as exc:
            problems.append(f"{label}: caption_file unreadable ({exc.strerror})")
            caption = ""
    scheduled = None
    try:
        scheduled = parse_local(str(raw.get("scheduled")), tz)
    except (ValueError, TypeError):
        problems.append(f"{label}: scheduled {raw.get('scheduled')!r} is not an ISO date and time")
    topic = raw.get("topic")
    if topic is not None and (not isinstance(topic, str) or not topic.strip()):
        problems.append(f"{label}: topic must be text")
        topic = None
    expires = None
    if raw.get("expires") is not None:
        try:
            expires = parse_local(str(raw["expires"]), tz)
        except (ValueError, TypeError):
            problems.append(f"{label}: expires {raw.get('expires')!r} is not an ISO date and time")
    next_video = raw.get("next_video")
    if next_video is not None and platform != "youtube":
        problems.append(f"{label}: next_video only works on YouTube")
    elif next_video is not None and next_video is not False and not video_id(next_video):
        problems.append(f"{label}: next_video must be a YouTube video id or link, or false for none")
    render = raw.get("render")
    return Item(
        id=item_id or "",
        group=raw.get("group") or item_id or "",
        platform=platform,
        account=raw.get("account", "main"),
        kind=kind,
        render=(base / render) if render else None,
        caption=caption or "",
        title=raw.get("title"),
        language=raw.get("language"),
        scheduled=scheduled,
        link=raw.get("link"),
        replaces=raw.get("replaces"),
        topic=topic.strip() if topic else None,
        expires=expires,
        caption_file=(base / raw["caption_file"]) if raw.get("caption_file") else None,
        next_video=video_id(next_video),
        ends_alone=next_video is False,
    )


def load_manifest(path: Path) -> Manifest:
    path = Path(path).resolve()
    problems = []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ManifestError([f"{path}: {exc.strerror}"])
    except json.JSONDecodeError as exc:
        raise ManifestError([f"{path}: invalid JSON at line {exc.lineno}: {exc.msg}"])
    for key in data:
        if key not in TOP_KEYS:
            problems.append(f"unknown top-level key {key}")
    if data.get("version") != 1:
        problems.append("version must be 1")
    try:
        tz = ZoneInfo(data.get("timezone") or "")
    except (ZoneInfoNotFoundError, ValueError):
        if not available_timezones():
            problems.append("this system has no time zone database; run: python -m pip install tzdata")
        else:
            problems.append(f"timezone {data.get('timezone')!r} is not an IANA zone name")
        tz = timezone.utc
    rules = _load_rules(data.get("rules"), problems)
    items = [_load_item(raw, path.parent, tz, problems) for raw in data.get("items", [])]
    login = _meta_login(data.get("accounts"), items, problems)
    seen = set()
    for it in items:
        if it.id in seen:
            problems.append(f"duplicate id {it.id}")
        seen.add(it.id)
    if problems:
        raise ManifestError(problems)
    handles = {name: spec["handle"] for name, spec in (data.get("accounts") or {}).items()
               if isinstance(spec, dict) and spec.get("handle")}
    return Manifest(path=path, timezone=tz, rules=rules, items=items, meta_login=login,
                    login_declared=login != DEFAULT_LOGIN, handles=handles)


def _meta_login(accounts, items, problems):
    accounts = accounts or {}
    if not isinstance(accounts, dict):
        problems.append("accounts must be an object keyed by account name")
        return DEFAULT_LOGIN
    for name, spec in accounts.items():
        if not isinstance(spec, dict) or set(spec) - {"login", "handle"}:
            problems.append(f"accounts.{name} may only hold login and handle")
            continue
        if "login" in spec and not LOGIN_PATTERN.match(str(spec["login"])):
            problems.append(f"accounts.{name}.login must be lower case letters, digits, dots, dashes or underscores")
    logins = {(accounts.get(it.account) or {}).get("login", DEFAULT_LOGIN) for it in items if it.is_meta}
    if len(logins) > 1:
        problems.append("all Facebook and Instagram items in one manifest must use one login; found "
                        + ", ".join(sorted(logins)))
    return next(iter(logins), DEFAULT_LOGIN)
