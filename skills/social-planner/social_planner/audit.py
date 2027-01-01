from dataclasses import dataclass, field
from datetime import timedelta

from . import variety
from .stories import story_weeks
from .match import _slot, caption_status, match
from .timeutil import iso, local_date


@dataclass
class AuditReport:
    matches: list
    missing: list
    caption_problems: list
    ambiguous: list
    unplanned: list
    ghosts: list
    thin_days: list
    story_weeks: list = field(default_factory=list)
    variety: list = field(default_factory=list)
    no_topic: list = field(default_factory=list)
    other_posts: list = field(default_factory=list)
    reading_warnings: list = field(default_factory=list)
    id_problems: list = field(default_factory=list)
    moved: list = field(default_factory=list)

    def live_matches(self) -> dict:
        return {
            m.item.id: m.observed.platform_id
            for m in self.matches
            if m.item is not None and m.observed is not None
        }

    def verified_live(self) -> dict:
        return {
            m.item.id: m.observed.platform_id
            for m in self.matches
            if m.item is not None and m.observed is not None and (m.how in ("id", "caption") or m.caption_ok is True)
            and m.caption_ok is not False
        }

    def caption_ok_items(self) -> list:
        return [m.item.id for m in self.matches if m.item is not None and m.observed is not None and m.caption_ok]

    def summary(self) -> dict:
        return {
            "matched": len(self.live_matches()),
            "missing": len(self.missing),
            "caption_problems": len(self.caption_problems),
            "ambiguous": len(self.ambiguous),
            "unplanned": len(self.unplanned),
            "ghosts": len(self.ghosts),
            "thin_days": len(self.thin_days),
            "story_weeks_off": sum(1 for w in self.story_weeks if w.status != "ok"),
            "variety": len(self.variety),
            "reading_warnings": len(self.reading_warnings),
            "id_problems": len(self.id_problems),
            "moved": len(self.moved),
        }


def _thin_days(manifest, readings):
    tz = manifest.timezone
    thin = []
    for r in readings:
        minimum = manifest.rules.min_posts_per_day.get(r.platform, 0)
        if not minimum or not (r.range_from and r.range_to):
            continue
        day = r.range_from
        while day <= r.range_to:
            count = sum(1 for o in r.items if o.live and o.kind != "story" and o.scheduled
                        and local_date(o.scheduled, tz) == day)
            if count < minimum:
                thin.append((r.platform, day, count, minimum))
            day += timedelta(days=1)
    return thin


def run_audit(manifest, readings, state, durations, now) -> AuditReport:
    matches = match(manifest, readings, state, durations)
    posts = variety.combined_posts(manifest, matches)
    return AuditReport(
        matches=matches,
        missing=[m for m in matches if m.how == "missing"],
        caption_problems=[m for m in matches if m.item is not None and m.observed is not None and m.caption_ok is not True],
        ambiguous=[m for m in matches if m.how == "ambiguous"],
        unplanned=[m.observed for m in matches if m.how == "unplanned"],
        ghosts=[o for r in readings for o in r.items if o.status == "failed"],
        thin_days=_thin_days(manifest, readings),
        story_weeks=story_weeks(manifest, readings, now),
        variety=variety.check(posts, manifest.rules, manifest.timezone, now),
        no_topic=variety.without_topic(posts, manifest.rules),
        other_posts=variety.unplanned_posts(matches, manifest.timezone),
        id_problems=_id_problems(matches, state),
        moved=[m for m in matches if m.moved],
    )


def _id_problems(matches, state):
    problems = []
    for m in matches:
        if m.item is None or m.observed is None or not m.observed.platform_id or m.how == "ambiguous":
            continue
        recorded = sorted(i for i in state.uploaded.get(m.item.id, ()) if i != "?")
        if recorded and m.observed.platform_id not in recorded:
            problems.append(f"{m.item.id}: recorded as {', '.join(recorded)}, but the platform shows "
                            f"{m.observed.platform_id} for this post")
    return problems


def _failed_item(manifest, state, row, taken):
    same = [it for it in manifest.items if (it.platform, it.account) == (row.platform, row.account)
            and it.id not in taken]
    by_id = [it for it in same if row.platform_id and row.platform_id in state.platform_ids.get(it.id, [])]
    if len(by_id) == 1:
        return by_id[0]
    by_slot = [it for it in same if row.scheduled and _slot(it.scheduled) == _slot(row.scheduled)
               and row.caption.strip() and caption_status(it, row)]
    return by_slot[0] if len(by_slot) == 1 else None


def evidence(manifest, readings, state, report):
    read_at = {(r.platform, r.account): iso(r.read_at) if r.read_at else None for r in readings}
    observations = {}
    for m in report.matches:
        if m.item is not None and m.observed is not None and m.how != "ambiguous":
            o = m.observed
            observations[m.item.id] = {"status": o.status, "platform_id": o.platform_id, "caption_ok": m.caption_ok,
                                       "read_at": read_at.get((o.platform, o.account))}
    for row in report.ghosts:
        it = _failed_item(manifest, state, row, observations)
        if it is not None:
            observations[it.id] = {"status": "failed", "platform_id": row.platform_id,
                                   "caption_ok": caption_status(it, row),
                                   "read_at": read_at.get((row.platform, row.account))}
    unsure = {m.item.id for m in report.ambiguous if m.item is not None}
    absent = {}
    for it in manifest.items:
        if it.id in observations or it.id in unsure:
            continue
        covering = [r for r in readings if r.complete and r.read_at and (r.platform, r.account) == (it.platform, it.account)
                    and r.covers(local_date(it.scheduled, manifest.timezone))]
        if covering:
            absent[it.id] = iso(min(r.read_at for r in covering))
    return observations, absent
