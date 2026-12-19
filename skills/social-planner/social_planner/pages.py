from datetime import date, timedelta
from html import escape

from . import variety
from .lifecycle import ATTENTION, DONE, NEXT_STEP, fingerprint, item_state
from .timeutil import local_date

STYLE = """
body { font: 14px/1.4 system-ui, sans-serif; margin: 24px; color: #1d2433; background: #fff; }
h1 { font-size: 20px; margin: 0 0 4px; }
h2 { font-size: 16px; margin: 24px 0 8px; }
p.meta { color: #5b6475; margin: 0 0 16px; }
table { border-collapse: collapse; width: 100%; margin-bottom: 16px; }
th, td { border: 1px solid #d5d9e0; padding: 6px; vertical-align: top; text-align: left; }
th { background: #f2f4f7; }
td.day { width: 14.28%; height: 96px; }
td.gap { background: #fff4e5; }
td.out { color: #9aa1ad; }
.date { font-weight: 600; }
.post { margin: 4px 0; padding: 2px 4px; border-left: 3px solid #8a94a6; }
.post.done { border-color: #2e7d32; }
.post.attention { border-color: #c62828; background: #fdecea; }
.note { color: #b25e00; font-size: 12px; }
.state { font-size: 12px; color: #5b6475; }
""".strip()

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _page(title, generated, body):
    return "\n".join([
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">",
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{escape(title)}</title>",
        f"<style>\n{STYLE}\n</style>",
        "</head>",
        "<body>",
        f"<h1>{escape(title)}</h1>",
        f'<p class="meta">Generated {escape(generated)} by social-planner. Read only: nothing here changes the plan.</p>',
        *body,
        "</body>",
        "</html>",
        "",
    ])


def _states(manifest, state):
    return {it.id: item_state(state, it.id, fingerprint(it)) for it in manifest.items}


def _css(st):
    return "done" if st in DONE else "attention" if st in ATTENTION else "open"


def _by_day(manifest):
    days = {}
    for it in sorted(manifest.items, key=lambda i: (i.scheduled, i.id)):
        days.setdefault(local_date(it.scheduled, manifest.timezone), []).append(it)
    return days


def _gaps(manifest, items):
    found = []
    for platform, minimum in sorted(manifest.rules.min_posts_per_day.items()):
        count = sum(1 for it in items if it.platform == platform and not it.is_story)
        if count < minimum:
            found.append(f"{platform} {count} of {minimum}")
    return found


def _monday(day):
    return day - timedelta(days=day.weekday())


def default_range(manifest, now):
    days = [local_date(it.scheduled, manifest.timezone) for it in manifest.items]
    first = _monday(min(days)) if days else _monday(local_date(now, manifest.timezone))
    last = max(days) if days else first
    return first, (last - first).days // 7 + 1


def _generated(now, tz):
    return now.astimezone(tz).strftime("%Y-%m-%d %H:%M")


def calendar(manifest, state, now, start: date, weeks: int) -> str:
    tz = manifest.timezone
    start = _monday(start)
    states = _states(manifest, state)
    by_day = _by_day(manifest)
    end = start + timedelta(days=7 * weeks - 1)
    body = [f'<p class="meta">{start.isoformat()} to {end.isoformat()}, {manifest.timezone.key}. '
            'Highlighted days have fewer posts than min_posts_per_day.</p>']
    for n in range(weeks):
        monday = start + timedelta(days=7 * n)
        year, week, _ = monday.isocalendar()
        body.append(f"<h2>{year}-W{week:02d}</h2>")
        body.append("<table>")
        body.append("<tr>" + "".join(f"<th>{d}</th>" for d in DAYS) + "</tr>")
        cells = []
        for offset in range(7):
            day = monday + timedelta(days=offset)
            items = by_day.get(day, [])
            gaps = _gaps(manifest, items)
            parts = [f'<div class="date">{day.isoformat()}</div>']
            if gaps:
                parts.append(f'<div class="note">below minimum: {escape(", ".join(gaps))}</div>')
            for it in items:
                st = states[it.id]
                topic = f" ({escape(it.topic)})" if it.topic else ""
                parts.append(f'<div class="post {_css(st)}">{it.scheduled.astimezone(tz):%H:%M} {escape(it.platform)} '
                             f'{escape(it.kind)} {escape(it.id)}{topic} <span class="state">{escape(st)}</span></div>')
            css = "day gap" if gaps else "day"
            cells.append(f'<td class="{css}">{"".join(parts)}</td>')
        body.append("<tr>" + "".join(cells) + "</tr>")
        body.append("</table>")
    return _page(f"Calendar for {manifest.path.name}", _generated(now, tz), body)


def _caption_start(text, width=60):
    text = " ".join((text or "").split())
    if not text:
        return "(no caption)"
    return text if len(text) <= width else text[: width - 3] + "..."


def _table(headers, rows):
    out = ["<table>", "<tr>" + "".join(f"<th>{escape(h)}</th>" for h in headers) + "</tr>"]
    for row in rows:
        out.append("<tr>" + "".join(f"<td>{escape(str(v))}</td>" for v in row) + "</tr>")
    out.append("</table>")
    return out


def weekly_report(manifest, state, now, monday: date) -> str:
    tz = manifest.timezone
    monday = _monday(monday)
    sunday = monday + timedelta(days=6)
    year, week, _ = monday.isocalendar()
    label = f"{year}-W{week:02d}"
    items = [it for it in sorted(manifest.items, key=lambda i: (i.scheduled, i.id))
             if monday <= local_date(it.scheduled, tz) <= sunday]
    states = _states(manifest, state)
    body = [f'<p class="meta">{monday.isoformat()} to {sunday.isoformat()}, {tz.key}. '
            f"{len(items)} items planned.</p>"]

    counts = {}
    for it in items:
        row = counts.setdefault(it.platform, [0, 0, 0, 0])
        st = states[it.id]
        row[0] += 1
        row[1 if st in DONE else 2 if st in ATTENTION else 3] += 1
    body.append("<h2>By platform</h2>")
    body += _table(("Platform", "Planned", "Done", "Needs attention", "Not done yet"),
                   [(p, *row) for p, row in sorted(counts.items())]) if counts else ["<p>No items this week.</p>"]

    by_day = _by_day(manifest)
    gaps = [(day.isoformat(), g) for n in range(7)
            for day in [monday + timedelta(days=n)] for g in _gaps(manifest, by_day.get(day, []))]
    body.append("<h2>Days below the minimum</h2>")
    body += _table(("Day", "Posts planned"), gaps) if gaps else ["<p>None.</p>"]

    attention = [(it.id, it.platform, states[it.id], NEXT_STEP[states[it.id]]) for it in items
                 if states[it.id] in ATTENTION]
    body.append("<h2>Needs attention</h2>")
    body += _table(("Item", "Platform", "State", "Next step"), attention) if attention else ["<p>None.</p>"]

    posts = [p for p in variety.planned_posts(manifest) if monday <= local_date(p.when, tz) <= sunday]
    mix = [(r["platform"], r["account"], ", ".join(f"{t} {n}" for t, n in r["topics"].items()))
           for r in variety.weekly_mix(posts, tz)]
    body.append("<h2>Topic mix</h2>")
    body += _table(("Platform", "Account", "Posts per topic"), mix) if mix else ["<p>No posts.</p>"]

    broken = [v.message for v in variety.check(variety.planned_posts(manifest), manifest.rules, tz)
              if v.start <= sunday and v.end >= monday]
    body.append("<h2>Variety rules broken</h2>")
    body += [f"<p>{escape(m)}</p>" for m in broken] or ["<p>None.</p>"]

    rows = [(f"{it.scheduled.astimezone(tz):%a %Y-%m-%d %H:%M}", it.platform, it.kind, it.id, it.topic or "",
             states[it.id], _caption_start(it.caption)) for it in items]
    body.append("<h2>Items</h2>")
    body += _table(("When", "Platform", "Kind", "Item", "Topic", "State", "Caption"), rows) if rows else ["<p>None.</p>"]
    return _page(f"Week {label} for {manifest.path.name}", _generated(now, tz), body)
