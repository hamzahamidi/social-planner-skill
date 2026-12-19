import sys
from datetime import date, timedelta
from pathlib import Path

from . import brand, export, gate, inventory, pages, placement
from .log import log_path
from .timeutil import local_date


def _day(text):
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise gate.Refusal(f"--from {text!r} is not a date such as 2026-12-20")


def register(sub, common):
    p = sub.add_parser("place", parents=[common],
                       help="propose times for candidate items under the rules; never writes the manifest")
    p.add_argument("candidates", help="JSON file with slots and items that have no scheduled time")
    p.add_argument("--from", dest="start", help="first day to fill (default: tomorrow)")
    p.add_argument("--days", type=int, default=14, help="number of days to fill (default 14)")
    p = sub.add_parser("inventory", parents=[common],
                       help="list files matched by the brand.json inventory globs that no manifest uses")
    p.add_argument("action", choices=["scan"])
    p.add_argument("--also", action="append", default=[], metavar="MANIFEST",
                   help="another manifest whose renders and caption files count as used; repeat for more")
    p = sub.add_parser("export", parents=[common], help="the manifest as CSV or as an iCalendar (.ics) file")
    p.add_argument("format", choices=["csv", "ics"])
    p.add_argument("--output", help="file to write (default: standard output)")
    p = sub.add_parser("calendar", parents=[common], help="the plan as one self-contained HTML calendar page")
    p.add_argument("--from", dest="start", help="first week to show, any day in it (default: the week of the first item)")
    p.add_argument("--weeks", type=int, help="number of weeks to show (default: up to the last item)")
    p.add_argument("--output", help="file to write (default: standard output)")
    p = sub.add_parser("report", parents=[common], help="one week as a self-contained HTML report")
    p.add_argument("--week", help="ISO week such as 2026-W51 (default: this week)")
    p.add_argument("--output", help="file to write (default: standard output)")


def _place(ctx):
    if ctx.args.days < 1:
        raise gate.Refusal("--days must be at least 1")
    now = ctx.clock.now()
    start = _day(ctx.args.start) if ctx.args.start else local_date(now, ctx.manifest.timezone) + timedelta(days=1)
    cands = placement.load_candidates(ctx.args.candidates, ctx.manifest)
    result = placement.place(ctx.manifest, ctx.state, cands, start, ctx.args.days, now)
    ctx.emit(placement.text(result), result)
    return 1 if result["unplaced"] else 0


def _inventory(ctx):
    profile, problems = brand.load(ctx.manifest.path)
    patterns = (profile or {}).get("inventory")
    if not patterns:
        detail = f" ({'; '.join(problems)})" if problems else ""
        raise gate.Refusal(f"no inventory globs in {brand.path_for(ctx.manifest.path)}{detail}; add "
                           '"inventory": ["renders/**/*.mp4"]')
    probe = None if ctx.args.no_probe else ctx.probe
    result = inventory.scan(ctx.manifest.path, patterns, ctx.args.also, probe)
    ctx.emit(inventory.text(result), result)
    return 0


def _protected(ctx):
    return {ctx.manifest.path.resolve(), log_path(ctx.manifest).resolve(), brand.path_for(ctx.manifest.path)}


def write_output(ctx, data: bytes, what: str):
    target = ctx.args.output
    if target is None:
        if hasattr(sys.stdout, "buffer"):
            sys.stdout.flush()
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        else:
            sys.stdout.write(data.decode("utf-8"))
        return
    path = Path(target).resolve()
    if path in _protected(ctx):
        raise gate.Refusal(f"{path} is a planner file; give another --output")
    path.write_bytes(data)
    print(f"Wrote {what} to {path}")


def _export(ctx):
    if ctx.args.format == "csv":
        data = export.to_csv(ctx.manifest).encode("utf-8")
    else:
        data = export.to_ics(ctx.manifest, ctx.clock.now())
    write_output(ctx, data, f"{len(ctx.manifest.items)} items as {ctx.args.format}")
    return 0


def _calendar(ctx):
    first, weeks = pages.default_range(ctx.manifest, ctx.clock.now())
    start = _day(ctx.args.start) if ctx.args.start else first
    weeks = ctx.args.weeks if ctx.args.weeks is not None else (weeks if not ctx.args.start else 4)
    if weeks < 1:
        raise gate.Refusal("--weeks must be at least 1")
    html = pages.calendar(ctx.manifest, ctx.state, ctx.clock.now(), start, weeks)
    write_output(ctx, html.encode("utf-8"), f"the calendar, {weeks} weeks,")
    return 0


def _week(text):
    try:
        year, week = text.upper().split("-W")
        return date.fromisocalendar(int(year), int(week), 1)
    except ValueError:
        raise gate.Refusal(f"--week {text!r} is not an ISO week such as 2026-W51")


def _report(ctx):
    now = ctx.clock.now()
    monday = _week(ctx.args.week) if ctx.args.week else local_date(now, ctx.manifest.timezone)
    html = pages.weekly_report(ctx.manifest, ctx.state, now, monday)
    write_output(ctx, html.encode("utf-8"), "the weekly report")
    return 0


COMMANDS = {"place": _place, "inventory": _inventory, "export": _export, "calendar": _calendar, "report": _report}
