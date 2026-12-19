from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from . import requirements, textlimits, variety
from .lifecycle import DONE, fingerprint, item_state
from .media import MediaError, sha256
from .timeutil import local_time_problem


@dataclass(frozen=True)
class Finding:
    level: str
    item: Optional[str]
    message: str


def validate(manifest, state, now: datetime, probe) -> list:
    findings = []

    def add(level, it, message):
        findings.append(Finding(level, it.id if it else None, message))

    for entry in requirements.stale(now.date()):
        add("warning", None, f"registry entry {entry.id} was last read on {entry.verified}, more than 180 days ago; "
                             f"read {entry.source} again and update it")
    posts = variety.planned_posts(manifest)
    for violation in variety.check(posts, manifest.rules, manifest.timezone):
        add("error", None, violation.message)
    for item_id in variety.without_topic(posts, manifest.rules):
        add("warning", manifest.by_id(item_id), "no topic, so the variety rules cannot count it")

    hashes = {}
    for it in manifest.items:
        problem = local_time_problem(it.scheduled)
        if problem:
            add("error", it, f"scheduled {it.scheduled.replace(tzinfo=None).isoformat()} {problem}")
        if not it.caption.strip() and not it.is_story:
            add("error", it, "caption is empty")
        if it.link and not it.is_story and it.link not in it.caption:
            add("warning", it, f"caption does not contain the link {it.link}")
        for level, message in text_findings(it):
            add(level, it, message)
        confirmed = item_state(state, it.id, fingerprint(it)) in DONE
        if it.scheduled < now and not confirmed:
            add("warning", it, f"scheduled {it.scheduled.isoformat()} is in the past and neither the log nor the last audit confirms it")
        if it.render is None:
            if not it.kind == "post":
                add("warning", it, "no render set")
            continue
        if not it.render.exists():
            add("error", it, f"render not found: {it.render}")
            continue
        digest = sha256(it.render)
        key = (it.platform, it.account, digest)
        if key in hashes:
            add("error", it, f"same render as {hashes[key]} on {it.platform}")
        else:
            hashes[key] = it.id
        try:
            info = probe(it.render)
        except MediaError as exc:
            add("error", it, str(exc))
            continue
        if info.duration_s <= 0 or info.size_bytes <= 0:
            add("error", it, "render has no duration or no size")
        if info.video_codec is None and it.kind != "post":
            add("error", it, "render has no video stream")
        limit = manifest.rules.duration_limit(it.platform, it.kind)
        if limit is not None and info.duration_s > limit:
            entry = requirements.duration_entry(it.platform, it.kind, limit)
            source = f" ({entry.cite()})" if entry else " (manifest rule)"
            add("warning", it, f"{info.duration_s:.1f} s is over the {limit} s limit for a {it.platform} {it.kind}{source}")
    return findings


TEXT_CHECKS = (
    ("caption_length_max", "caption", len, "characters"),
    ("hashtags_max", "caption", textlimits.hashtags, "hashtags"),
    ("mentions_max", "caption", textlimits.mentions, "mentions"),
    ("title_length_max", "title", len, "characters"),
    ("description_length_max", "caption", len, "characters"),
    ("weighted_length_max", "caption", textlimits.x_weighted_length, "weighted characters"),
)


def level_of(entry) -> str:
    return "error" if entry.blocks_web else "warning"


def text_findings(it) -> list:
    found = []
    for check, field_name, measure, unit in TEXT_CHECKS:
        entry = requirements.find(check, it.platform)
        text = getattr(it, field_name) or ""
        if entry is None or not text:
            continue
        count = measure(text)
        if count > entry.value:
            found.append((level_of(entry), f"{field_name} has {count} {unit}, over {entry.value} ({entry.cite()})"))
        if it.platform == "youtube" and ("<" in text or ">" in text):
            found.append((level_of(entry), f"{field_name} contains < or >, which YouTube refuses ({entry.cite()})"))
    return found
