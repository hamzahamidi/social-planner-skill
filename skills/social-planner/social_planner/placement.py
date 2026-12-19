import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from . import brand, pacing, requirements, textlimits, variety
from .manifest import ManifestError, _clock_time, _load_item
from .model import PLATFORMS
from .timeutil import local_time_problem

PLACEHOLDER = "2000-01-01T00:00"
DAY = timedelta(hours=24)


@dataclass(frozen=True)
class Candidates:
    items: list
    raw: dict
    priority: dict
    slots: dict


def _slot_times(raw, problems):
    if not isinstance(raw, dict) or not raw:
        problems.append('candidates: slots must map a platform or "*" to times, such as {"*": ["19:00"]}')
        return {}
    slots = {}
    for key, times in raw.items():
        if key != "*" and key not in PLATFORMS:
            problems.append(f"candidates: slots.{key} is not a platform or *")
            continue
        parsed = [_clock_time(t) for t in times] if isinstance(times, list) else [None]
        if not parsed or None in parsed:
            problems.append(f'candidates: slots.{key} must be a list of "HH:MM" times')
            continue
        slots[key] = sorted(set(parsed))
    return slots


def load_candidates(path, manifest) -> Candidates:
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ManifestError([f"{path}: {exc.strerror}"])
    except json.JSONDecodeError as exc:
        raise ManifestError([f"{path}: invalid JSON at line {exc.lineno}: {exc.msg}"])
    problems = []
    if not isinstance(data, dict) or set(data) - {"slots", "items"}:
        raise ManifestError([f"{path}: the candidates file takes slots and items"])
    slots = _slot_times(data.get("slots"), problems)
    items, raw_by_id, priority = [], {}, {}
    for raw in data.get("items") or []:
        if not isinstance(raw, dict):
            problems.append("candidates: every item must be an object")
            continue
        label = f"item {raw.get('id')}"
        if "scheduled" in raw:
            problems.append(f"{label}: scheduled is set; place picks the time, so leave it out")
        rank = raw.get("priority", 0)
        if isinstance(rank, bool) or not isinstance(rank, int):
            problems.append(f"{label}: priority must be a whole number")
            rank = 0
        clean = {k: v for k, v in raw.items() if k not in ("priority", "scheduled")}
        it = _load_item(dict(clean, scheduled=PLACEHOLDER), manifest.path.parent, manifest.timezone, problems)
        if it.id in raw_by_id:
            problems.append(f"duplicate id {it.id}")
        items.append(it)
        raw_by_id[it.id] = clean
        priority[it.id] = rank
    if problems:
        raise ManifestError(problems)
    return Candidates(items, raw_by_id, priority, slots)


def _local(dt, tz):
    return dt.astimezone(tz).strftime("%Y-%m-%dT%H:%M")


class _Calendar:
    def __init__(self, manifest, state):
        self.manifest = manifest
        self.rules = manifest.rules
        self.tz = manifest.timezone
        others = variety.from_log([p for posts in state.other_posts.values() for p in posts], self.tz)
        self.posts = variety.planned_posts(manifest) + others
        self.stories = [(it.platform, it.account, it.scheduled, it.id) for it in manifest.items if it.is_story]
        self.meta = [(it.scheduled, it.platform) for it in manifest.items if it.is_meta]
        self.meta += [(p.when, p.platform) for p in others if p.platform in ("facebook", "instagram")]
        self.links = [(it.platform, it.scheduled) for it in manifest.items if it.counts_as_link_post]
        profile, _ = brand.load(manifest.path)
        self.policy = (profile or {}).get("link_policy", {})
        self.before = self._keys(self.posts)

    def _keys(self, posts):
        return {(v.rule, v.platform, v.account, v.topic) for v in variety.check(posts, self.rules, self.tz)}

    def _slot_owner(self, it, when):
        for p in self.posts:
            if (p.platform, p.account, p.when) == (it.platform, it.account, when):
                return p.label
        for platform, account, scheduled, label in self.stories:
            if (platform, account, scheduled) == (it.platform, it.account, when) and it.is_story:
                return label
        return None

    def _meta_problem(self, it, when):
        if not it.is_meta:
            return None
        times = self.meta + [(when, it.platform)]
        checks = (("meta_uploads_per_24h", self.rules.meta_uploads_per_24h, None, "Facebook and Instagram"),
                  ("meta_uploads_per_platform_24h", self.rules.meta_uploads_per_platform_24h, it.platform, it.platform))
        for rule, limit, platform, name in checks:
            counted = sorted(t for t, p in times if platform is None or p == platform)
            for end in counted:
                if not when <= end < when + DAY:
                    continue
                count = sum(1 for t in counted if end - DAY < t <= end)
                if count > limit:
                    return rule, (f"{name} would have {count} posts in the 24 h up to {_local(end, self.tz)}, "
                                  f"maximum {limit}")
        return None

    def _link_problem(self, it, when):
        url_capped = (not it.is_story and self.policy.get(it.platform) == "no-url-after-quota"
                      and textlimits.URL.search(it.caption))
        if not (it.counts_as_link_post or url_capped):
            return None
        entry = requirements.find("link_quota", it.platform)
        limit = self.rules.link_quota.get(it.platform, entry.value if entry else None)
        month = when.astimezone(self.tz).strftime("%Y-%m")
        count = sum(1 for p, t in self.links if p == it.platform and t.astimezone(self.tz).strftime("%Y-%m") == month)
        if limit is None or count < limit:
            return None
        if it.counts_as_link_post:
            return "link_quota", f"{it.platform} already has {count} posts with a link in {month}, maximum {limit}"
        return "link_policy", (f"the caption has a URL and {it.platform} already has {count} posts with a link in "
                               f"{month}; brand.json link policy is no-url-after-quota")

    def _variety_problem(self, it, when):
        if it.is_story:
            return None
        post = variety.Post(it.platform, it.account, when, it.topic, it.id)
        for v in variety.check(self.posts + [post], self.rules, self.tz):
            if it.id in v.posts or (v.rule, v.platform, v.account, v.topic) not in self.before:
                return v.rule, v.message
        return None

    def problem(self, it, when):
        if it.is_meta and pacing.in_quiet_hours(self.rules, self.tz, when):
            quiet = self.rules.quiet_hours
            return "quiet_hours", f"inside quiet hours {quiet['start']} to {quiet['end']}"
        owner = self._slot_owner(it, when)
        if owner:
            return "slot", f"{it.platform} {it.account} already has {owner} at {when.astimezone(self.tz):%H:%M}"
        return (self._link_problem(it, when) or self._meta_problem(it, when) or self._variety_problem(it, when))

    def add(self, it, when):
        if it.is_story:
            self.stories.append((it.platform, it.account, when, it.id))
        else:
            self.posts.append(variety.Post(it.platform, it.account, when, it.topic, it.id))
        if it.is_meta:
            self.meta.append((when, it.platform))
        if it.counts_as_link_post:
            self.links.append((it.platform, when))
        self.before = self._keys(self.posts)


def _slots(times, start, days, tz):
    for n in range(days):
        day = start + timedelta(days=n)
        for hour, minute in times:
            when = datetime.combine(day, time(hour, minute), tzinfo=tz)
            if not local_time_problem(when):
                yield when


def _rank(cands):
    def key(it):
        return (it.expires is None, it.expires or datetime.min, -cands.priority[it.id], it.id)
    return sorted(cands.items, key=key)


def place(manifest, state, cands, start: date, days: int, now: datetime) -> dict:
    """Greedy placement. Same inputs give the same output; nothing is written."""
    tz = manifest.timezone
    end = start + timedelta(days=days - 1)
    known = {it.id for it in manifest.items}
    cal = _Calendar(manifest, state)
    add, placed, unplaced = [], [], []
    for it in _rank(cands):
        if it.id in known:
            unplaced.append({"item": it.id, "reason": "already in the manifest", "refused": []})
            continue
        times = cands.slots.get(it.platform, cands.slots.get("*"))
        if not times:
            unplaced.append({"item": it.id, "reason": f"no slot times for {it.platform} in the candidates file",
                             "refused": []})
            continue
        refused, chosen, expired = [], None, False
        for when in _slots(times, start, days, tz):
            if when <= now:
                continue
            if it.expires and when >= it.expires:
                expired = True
                break
            found = cal.problem(it, when)
            if found is None:
                chosen = when
                break
            refused.append({"slot": _local(when, tz), "rule": found[0], "reason": found[1]})
        if chosen is None:
            unplaced.append({"item": it.id, "reason": _why(it, refused, expired, start, end, tz), "refused": refused})
            continue
        cal.add(it, chosen)
        row = dict(cands.raw[it.id])
        row["scheduled"] = _local(chosen, tz)
        add.append(row)
        placed.append({"item": it.id, "scheduled": row["scheduled"], "skipped": refused})
    return {"manifest": manifest.path.name, "from": start.isoformat(), "to": end.isoformat(),
            "add": add, "placed": placed, "unplaced": unplaced}


def _why(it, refused, expired, start, end, tz):
    if expired and not refused:
        return f"expires at {_local(it.expires, tz)}, before the first open slot"
    text = f"no free slot from {start.isoformat()} to {end.isoformat()}"
    if expired:
        text += f" before it expires at {_local(it.expires, tz)}"
    if not refused:
        return text + ": every slot in that range is in the past"
    rules = {}
    for r in refused:
        rules[r["rule"]] = rules.get(r["rule"], 0) + 1
    counts = ", ".join(f"{rule} {n}" for rule, n in sorted(rules.items()))
    return f"{text}; first refusal {refused[0]['slot']}: {refused[0]['reason']} (refused slots by rule: {counts})"


def text(result) -> str:
    lines = [f"Proposed additions to the items of {result['manifest']}, from {result['from']} to {result['to']}. "
             "Nothing is written: show the owner, and add them only after they agree."]
    for row in result["add"]:
        lines.append("+ " + json.dumps(row, ensure_ascii=False))
    for p in result["placed"]:
        for s in p["skipped"]:
            lines.append(f"  {p['item']} skipped {s['slot']}: {s['reason']}")
    if not result["add"]:
        lines.append("Nothing placed.")
    if result["unplaced"]:
        lines.append(f"Not placed ({len(result['unplaced'])})")
        lines.extend(f"  {u['item']}: {u['reason']}" for u in result["unplaced"])
    return "\n".join(lines)
