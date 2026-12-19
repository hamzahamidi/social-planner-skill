from dataclasses import dataclass, field
from datetime import date, timedelta

from .timeutil import local_date


@dataclass
class StoryWeek:
    platform: str
    iso_year: int
    iso_week: int
    live: int
    planned: int
    status: str
    manual: list = field(default_factory=list)


def _week(day: date):
    year, week, _ = day.isocalendar()
    return year, week


def story_weeks(manifest, readings, now) -> list:
    rules = manifest.rules.stories_per_week
    tz = manifest.timezone
    starts = [r.range_from for r in readings if r.range_from]
    ends = [r.range_to for r in readings if r.range_to]
    if starts and ends:
        start, end = min(starts), max(ends)
    else:
        start = local_date(now, tz)
        end = max([start] + [local_date(it.scheduled, tz) for it in manifest.items])
    weeks = []
    day = start - timedelta(days=start.weekday())
    while day <= end:
        weeks.append(_week(day))
        day += timedelta(days=7)
    result = []
    platforms = rules.get("platforms", [])
    if readings:
        read = {r.platform for r in readings}
        platforms = [p for p in platforms if p in read]
    for platform in platforms:
        for year, week in weeks:
            planned = [it for it in manifest.items if it.platform == platform and it.is_story
                       and _week(local_date(it.scheduled, tz)) == (year, week)]
            live = [o for r in readings if r.platform == platform for o in r.items
                    if o.live and o.kind == "story" and o.scheduled and _week(local_date(o.scheduled, tz)) == (year, week)]
            count = max(len(planned), len(live))
            status = "ok"
            if count < rules.get("min", 0):
                status = "below"
            elif rules.get("max") is not None and count > rules["max"]:
                status = "above"
            result.append(StoryWeek(platform, year, week, len(live), len(planned), status,
                                    [it.id for it in planned if it.link]))
    return result
