from dataclasses import dataclass, replace
from datetime import datetime
from typing import Optional

from . import brand, requirements, textlimits, variety
from .lifecycle import DONE, fingerprint, item_state
from .media import UNPROBED, MediaError, black_first_second, sha256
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
    for violation in variety.check(posts, manifest.rules, manifest.timezone, now):
        add("error", None, violation.message)
    for item_id in variety.without_topic(posts, manifest.rules):
        add("warning", manifest.by_id(item_id), "no topic, so the variety rules cannot count it")

    if manifest.rules.approval == "none":
        add("warning", None, 'rules.approval is "none", so next uploads items the owner never approved; set it to '
                             '"hash" and use plan and approve. "hash" becomes the default in a later major release')
    for level, message in link_findings(manifest):
        add(level, None, message)
    hashes = {}
    for it in manifest.items:
        problem = local_time_problem(it.scheduled)
        if problem:
            add("error", it, f"scheduled {it.scheduled.replace(tzinfo=None).isoformat()} {problem}")
        if not it.caption.strip() and not it.is_story:
            add("error", it, "caption is empty")
        if it.link and not it.is_story and it.link not in it.caption:
            add("warning", it, f"caption does not contain the link {it.link}")
        if it.lacks_next_video:
            add("error" if manifest.rules.require_next_video else "warning", it,
                "no next_video, so viewers have nowhere to go when it ends; set a video id, or false if that is intended")
        for level, message in text_findings(it):
            add(level, it, message)
        confirmed = item_state(state, it.id, fingerprint(it)) in DONE
        if it.expires and it.expires <= now and not confirmed:
            add("warning", it, f"expired at {it.expires.isoformat()} without being uploaded; next will never issue it")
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
        if info.black_start is None and info.video_codec not in (None, UNPROBED) and it.kind != "post":
            info = replace(info, black_start=black_first_second(it.render))
        for level, message in media_findings(it, info):
            add(level, it, message)
        limit = manifest.rules.duration_limit(it.platform, it.kind)
        if limit is not None and info.duration_s > limit:
            entry = requirements.duration_entry(it.platform, it.kind, limit)
            source = f" ({entry.cite()})" if entry else " (manifest rule)"
            add("warning", it, f"{info.duration_s:.1f} s is over the {limit} s limit for a {it.platform} {it.kind}{source}")
    for item_id, message in brand.findings(manifest):
        findings.append(Finding("warning", item_id, message))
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


def media_findings(it, info) -> list:
    if it.kind == "post" or info.video_codec in (None, UNPROBED):
        return []
    found, unchecked = [], []

    def report(entry, message):
        found.append((level_of(entry), f"{message} ({entry.cite()})"))

    entry = requirements.find("audio_present", it.platform, it.kind)
    if entry:
        if info.has_audio is None:
            unchecked.append(entry.id)
        elif not info.has_audio:
            report(entry, "render has no audio stream")
    entry = requirements.find("first_second_not_black", it.platform, it.kind)
    if entry:
        if info.black_start is None:
            unchecked.append(entry.id)
        elif info.black_start:
            report(entry, "the first second of the render is black")
    entry = requirements.find("video_format", it.platform, it.kind)
    if entry:
        rule = entry.value
        if info.video_codec not in rule["codecs"]:
            report(entry, f"video codec {info.video_codec} is not {' or '.join(rule['codecs'])}")
        if info.fps is None:
            unchecked.append(entry.id + " (frame rate)")
        elif not rule["fps"][0] <= info.fps <= rule["fps"][1]:
            report(entry, f"{info.fps:.2f} fps is outside {rule['fps'][0]} to {rule['fps'][1]}")
        if "width_max" in rule and info.width and info.width > rule["width_max"]:
            report(entry, f"{info.width} px wide is over {rule['width_max']}")
    entry = requirements.find("aspect_range", it.platform, it.kind)
    if entry and info.width and info.height:
        ratio = info.width / info.height
        if not entry.value[0] <= ratio <= entry.value[1]:
            report(entry, f"aspect {ratio:.3f} is outside {entry.value[0]} to {entry.value[1]}")
    entry = requirements.find("duration_range", it.platform, it.kind)
    if entry and not entry.value[0] <= info.duration_s <= entry.value[1]:
        report(entry, f"{info.duration_s:.1f} s is outside {entry.value[0]} to {entry.value[1]} s")
    entry = requirements.find("size_max_mb", it.platform, it.kind)
    if entry and info.size_bytes > entry.value * 1024 * 1024:
        report(entry, f"{info.size_bytes / 1048576:.0f} MB is over {entry.value} MB")
    if unchecked:
        found.append(("warning", "not checked, FFmpeg could not measure it: " + ", ".join(unchecked)))
    return found


def link_findings(manifest) -> list:
    counts = {}
    for it in manifest.items:
        if it.counts_as_link_post:
            key = (it.platform, it.scheduled.astimezone(manifest.timezone).strftime("%Y-%m"))
            counts[key] = counts.get(key, 0) + 1
    found = []
    for (platform, month), count in sorted(counts.items()):
        entry = requirements.find("link_quota", platform)
        limit = manifest.rules.link_quota.get(platform, entry.value if entry else None)
        if limit is not None and count > limit:
            cite = f" ({entry.cite()})" if entry else ""
            found.append(("warning", f"{count} {platform} posts with a link are planned in {month}, over {limit}{cite}"))
    return found
