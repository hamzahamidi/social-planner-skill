import argparse
import json
import sys
from datetime import datetime, timezone

from . import __version__, gate, render, variety
from .audit import run_audit
from .drafts import run_drafts
from .log import LogError, TornTail, append, log_path, read_log, stamp
from .manifest import ManifestError, load_manifest
from .match import match
from .media import MediaError, Probe, ffprobe
from .observed import ObservedError, load_reading
from .state import replay
from .stories import story_weeks
from .timeutil import iso
from .validate import validate


class SystemClock:
    def now(self):
        return datetime.now(timezone.utc).astimezone()


def _common(parser, suppress):
    default = argparse.SUPPRESS if suppress else None
    parser.add_argument("--manifest", default=default if suppress else "manifest.json",
                        help="path to the manifest (default ./manifest.json)")
    parser.add_argument("--json", action="store_true", default=default if suppress else False,
                        help="print JSON instead of text")
    parser.add_argument("--apply", action="store_true", default=default if suppress else False,
                        help="write to the log; without it, state changes are a dry run")
    parser.add_argument("--no-probe", action="store_true", default=default if suppress else False,
                        help="do not run ffprobe on renders")
    parser.add_argument("--new-log", action="store_true", default=default if suppress else False,
                        help="allow creating the log; use only when setting up a new manifest")


def build_parser():
    parser = argparse.ArgumentParser(prog="planner", description="Plan, audit and pace social posts.")
    parser.add_argument("--version", action="version", version=__version__)
    _common(parser, suppress=False)
    common = argparse.ArgumentParser(add_help=False)
    _common(common, suppress=True)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("validate", parents=[common], help="check the manifest and renders")
    for name, text in (("audit", "compare the manifest with observed platform files"),
                       ("drafts", "list drafts that can be deleted, with their replacement")):
        p = sub.add_parser(name, parents=[common], help=text)
        p.add_argument("observed", nargs="+", help="observed JSON files, one per platform screen")
    p = sub.add_parser("stories", parents=[common], help="Story coverage per week")
    p.add_argument("observed", nargs="*")
    p = sub.add_parser("mix", parents=[common], help="posts per topic per week")
    p.add_argument("observed", nargs="*")
    p = sub.add_parser("session", parents=[common], help="open or close an upload session")
    p.add_argument("action", choices=["start", "end"])
    p = sub.add_parser("next", parents=[common], help="issue the next item to upload, or refuse")
    p.add_argument("--platform", choices=["youtube", "facebook", "instagram", "x"])
    p.add_argument("--item", help="issue this item instead of the earliest pending one")
    p = sub.add_parser("record", parents=[common], help="record the result of an upload")
    p.add_argument("item")
    p.add_argument("--result", required=True, choices=list(gate.RESULTS))
    p.add_argument("--caption-readback")
    p.add_argument("--caption-readback-file", help="file holding the readback, or - for stdin")
    p.add_argument("--title-readback")
    p.add_argument("--platform-id")
    p.add_argument("--error-code")
    p.add_argument("--message")
    p.add_argument("--owner-approved", action="store_true")
    p = sub.add_parser("unblock", parents=[common], help="lift a block, only on the owner's instruction")
    p.add_argument("--reason", required=True)
    p.add_argument("--kind", choices=["restriction", "caption-mismatch"])
    sub.add_parser("status", parents=[common], help="session, blocks, pending item and counts")
    p = sub.add_parser("log", parents=[common], help="print log entries")
    p.add_argument("--tail", type=int, default=20)
    return parser


class Context:
    def __init__(self, args, clock, probe):
        self.args = args
        self.clock = clock
        self.manifest = load_manifest(args.manifest)
        self.log = log_path(self.manifest)
        self.torn = None
        try:
            self.entries = read_log(self.log)
        except TornTail as torn:
            self.torn = torn
            self.entries = torn.entries
        self.state = replay(self.entries)
        self.probe = probe

    def emit(self, text, data):
        print(json.dumps(data, ensure_ascii=False, indent=2) if self.args.json else text)

    def write(self, entry):
        if not self.args.apply:
            preview = stamp(entry, self.clock.now())
            self.emit("DRY RUN: would write " + json.dumps(preview, ensure_ascii=False), {"dry_run": True, "entry": preview})
            return preview
        written = append(self.log, entry, self.clock.now())
        return written

    def readings(self):
        return [load_reading(p, self.manifest.timezone) for p in self.args.observed]

    def durations(self):
        if self.args.no_probe:
            return {}
        result = {}
        for it in self.manifest.items:
            if it.render and it.render.exists():
                try:
                    result[it.id] = self.probe(it.render).duration_s
                except MediaError:
                    pass
        return result


def _unprobed(path):
    return Probe(duration_s=1.0, size_bytes=1, video_codec="unchecked", width=None, height=None)


def _validate(ctx):
    probe = _unprobed if ctx.args.no_probe else ctx.probe
    findings = validate(ctx.manifest, ctx.state, ctx.clock.now(), probe)
    ctx.emit(render.findings_text(findings), render.findings_json(findings))
    return 1 if any(f.level == "error" for f in findings) else 0


def _audit(ctx):
    readings = ctx.readings()
    report = run_audit(ctx.manifest, readings, ctx.state, ctx.durations(), ctx.clock.now())
    ctx.emit(render.audit_text(report), render.audit_json(report))
    if ctx.args.apply:
        entry = {"cmd": "audit", "files": list(ctx.args.observed), "summary": report.summary(),
                 "live_matches": report.live_matches(), "caption_ok_items": report.caption_ok_items(),
                 "covered_items": sorted({m.item.id for m in report.matches if m.item is not None}),
                 "channels_read": sorted({(r.platform, r.account) for r in readings})}
        if report.other_posts:
            entry["other_posts"] = variety.to_log(report.other_posts)
        append(ctx.log, entry, ctx.clock.now())
    s = report.summary()
    return 1 if any(s[k] for k in ("missing", "caption_problems", "ambiguous", "thin_days", "story_weeks_off",
                               "variety")) else 0


def _drafts(ctx):
    readings = ctx.readings()
    report = run_audit(ctx.manifest, readings, ctx.state, ctx.durations(), ctx.clock.now())
    lines = run_drafts(ctx.manifest, readings, ctx.state, report)
    ctx.emit(render.drafts_text(lines), render.drafts_json(lines))
    if ctx.args.apply:
        append(ctx.log, {"cmd": "drafts", "files": list(ctx.args.observed),
                         "summary": {"delete": sum(l.delete for l in lines), "keep": sum(not l.delete for l in lines)}},
               ctx.clock.now())
    return 0


def _stories(ctx):
    weeks = story_weeks(ctx.manifest, ctx.readings(), ctx.clock.now())
    ctx.emit(render.stories_text(weeks), {"story_weeks": [render.story_json(w) for w in weeks]})
    return 1 if any(w.status != "ok" for w in weeks) else 0


def _mix(ctx):
    matches = match(ctx.manifest, ctx.readings(), ctx.state, ctx.durations()) if ctx.args.observed else []
    rows = variety.weekly_mix(variety.combined_posts(ctx.manifest, matches), ctx.manifest.timezone)
    ctx.emit(render.mix_text(rows), {"mix": rows})
    return 0


def _session(ctx):
    if ctx.args.action == "start":
        entry = gate.session_start(ctx.state, ctx.manifest.rules, ctx.clock.now())
    else:
        entry = gate.session_end(ctx.state, ctx.clock.now())
    written = ctx.write(entry)
    if ctx.args.apply:
        verb = "started" if ctx.args.action == "start" else "ended"
        ctx.emit(f"Session {verb}: {written['id']}", written)
    return 0


def _next(ctx):
    entry = gate.next_item(ctx.manifest, ctx.state, ctx.clock.now(), ctx.args.platform, ctx.args.item)
    item = ctx.manifest.by_id(entry["item"])
    steps = gate.instructions(item)
    warnings = variety.warnings_for(item, ctx.manifest, ctx.state)
    warning_lines = [f"WARNING: {w}" for w in warnings]
    if not ctx.args.apply:
        ctx.write(entry)
        if warnings and not ctx.args.json:
            print("\n".join(warning_lines))
        return 0
    written = ctx.write(entry)
    text = "\n".join([f"NEXT {item.id} on {item.platform}", *warning_lines, "Caption:", item.caption, "", "Steps:"]
                     + [f"  {n}. {s}" for n, s in enumerate(steps, 1)])
    ctx.emit(text, {"entry": written, "item": {"id": item.id, "platform": item.platform, "account": item.account,
                                               "kind": item.kind, "render": str(item.render) if item.render else None,
                                               "caption": item.caption, "title": item.title,
                                               "scheduled": iso(item.scheduled), "link": item.link},
                    "instructions": steps, "warnings": warnings})
    return 0


def _readback(args):
    text = args.caption_readback
    if args.caption_readback_file:
        if args.caption_readback_file == "-":
            text = sys.stdin.read()
        else:
            with open(args.caption_readback_file, encoding="utf-8") as fh:
                text = fh.read()
    if text is not None and args.title_readback:
        text = f"{args.title_readback}\n\n{text}"
    return text


def _record(ctx):
    a = ctx.args
    entry = gate.record(ctx.manifest, ctx.state, a.item, a.result, ctx.clock.now(), readback=_readback(a),
                        platform_id=a.platform_id, code=a.error_code, message=a.message, owner_approved=a.owner_approved)
    written = ctx.write(entry)
    if not a.apply:
        return 0
    lines = [f"RECORDED {a.item}: {a.result}"]
    if "matched" in entry:
        lines.append("Caption verified." if entry["matched"] else "CAPTION MISMATCH: stop and tell the owner.")
    if entry.get("block"):
        lines.append(f"BLOCKED: {entry['block']['kind']}. Stop all uploads it covers and report to the owner. Do not retry.")
    ctx.emit("\n".join(lines), written)
    return 1 if entry.get("block") or entry.get("matched") is False else 0


def _unblock(ctx):
    entry = gate.unblock(ctx.state, ctx.args.reason, ctx.args.kind)
    written = ctx.write(entry)
    if ctx.args.apply:
        ctx.emit(f"Unblocked: {written['reason']}", written)
    return 0


def _status(ctx):
    s = ctx.state
    now = ctx.clock.now()
    data = {
        "session": s.session["id"] if s.session else None,
        "session_meta_uploads": len(s.session_meta_uploads()),
        "meta_uploads_24h": sum(1 for u in s.meta_uploads if (now - u["ts"]).total_seconds() < 86400),
        "pending": s.pending["item"] if s.pending else None,
        "blocks": [{k: v for k, v in b.items()} for b in s.blocks],
        "verified": sorted(s.verified),
        "planned": len(ctx.manifest.items),
    }
    text = "\n".join([
        f"Session: {data['session'] or 'none'} ({data['session_meta_uploads']} Meta uploads in it)",
        f"Meta uploads in the last 24 h: {data['meta_uploads_24h']} of {ctx.manifest.rules.meta_uploads_per_24h}",
        f"Pending: {data['pending'] or 'none'}",
        "Blocks: " + (", ".join(f"{b['kind']} on {b.get('item')}" for b in s.blocks) or "none"),
        f"Verified: {len(s.verified)} of {data['planned']} planned posts",
    ])
    ctx.emit(text, data)
    return 1 if s.blocks else 0


def _log(ctx):
    tail = ctx.entries[-ctx.args.tail:] if ctx.args.tail else ctx.entries
    ctx.emit("\n".join(json.dumps(e, ensure_ascii=False) for e in tail) or "Log is empty.", {"entries": tail})
    return 0


COMMANDS = {
    "validate": _validate, "audit": _audit, "drafts": _drafts, "stories": _stories, "mix": _mix, "session": _session,
    "next": _next, "record": _record, "unblock": _unblock, "status": _status, "log": _log,
}
STATE_CHANGING = {"session", "next", "record", "unblock"}
LOG_WRITING = STATE_CHANGING | {"audit", "drafts"}


def main(argv=None, clock=None, probe=None) -> int:
    args = build_parser().parse_args(argv)
    if not hasattr(args, "observed"):
        args.observed = []
    clock = clock or SystemClock()
    try:
        ctx = Context(args, clock, probe or ffprobe)
        if ctx.torn:
            if args.apply and args.command in LOG_WRITING:
                raise ctx.torn
            print(f"WARNING: {ctx.torn}", file=sys.stderr)
        if args.apply and args.command in LOG_WRITING and not ctx.log.exists() and not args.new_log:
            raise gate.Refusal(
                f"no log at {ctx.log}; uploads must be counted in the existing log. "
                "If this is a brand new setup, add --new-log to this first command."
            )
        return COMMANDS[args.command](ctx)
    except gate.Refusal as refusal:
        print(f"REFUSED: {refusal.reason}")
        if args.apply and args.command in STATE_CHANGING and ctx.log.exists():
            append(ctx.log, {"cmd": "refused", "command": args.command, "reason": refusal.reason,
                             "item": getattr(args, "item", None)}, clock.now())
        return 1
    except (ManifestError, ObservedError) as exc:
        print("\n".join(exc.problems), file=sys.stderr)
        return 2
    except (LogError, MediaError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
