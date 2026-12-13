import json
from dataclasses import fields
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .model import KINDS, PLATFORMS, Item, Manifest, Rules
from .timeutil import parse_local

ITEM_KEYS = {
    "id", "group", "platform", "account", "kind", "render", "caption", "caption_file",
    "title", "language", "scheduled", "link", "story", "replaces",
}
TOP_KEYS = {"version", "timezone", "rules", "items"}


class ManifestError(Exception):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("\n".join(self.problems))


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
    rules.restriction_codes = [str(c) for c in rules.restriction_codes]
    return rules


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
    )


def load_manifest(path: Path) -> Manifest:
    path = Path(path)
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
        problems.append(f"timezone {data.get('timezone')!r} is not an IANA zone name")
        tz = ZoneInfo("UTC")
    rules = _load_rules(data.get("rules"), problems)
    items = [_load_item(raw, path.parent, tz, problems) for raw in data.get("items", [])]
    seen = set()
    for it in items:
        if it.id in seen:
            problems.append(f"duplicate id {it.id}")
        seen.add(it.id)
    if problems:
        raise ManifestError(problems)
    return Manifest(path=path, timezone=tz, rules=rules, items=items)
