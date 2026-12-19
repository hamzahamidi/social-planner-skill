from dataclasses import dataclass, field
from datetime import timedelta

from . import variety
from .stories import story_weeks
from .match import match
from .timeutil import local_date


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
        variety=variety.check(posts, manifest.rules, manifest.timezone),
        no_topic=variety.without_topic(posts, manifest.rules),
        other_posts=variety.unplanned_posts(matches, manifest.timezone),
    )
