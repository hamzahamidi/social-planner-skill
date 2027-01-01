import argparse
import contextlib
import json
import sys
import uuid
from datetime import datetime, timedelta, timezone

from . import __version__, analytics_cli, approval, audience_cli, content_commands, gate, pacing, providers, render, requirements, store, variety, weekly
from .audit import _failed_item, evidence, run_audit
from .drafts import run_drafts
from .log import SCHEMA, LogError, TornTail, append, log_path, read_log, stamp
from .manifest import ManifestError, load_manifest
from .match import match
from .media import UNPROBED, MediaError, Probe, ffprobe
from .observed import ObservedError, load_reading, reading_problems
from .lifecycle import ATTENTION, DONE, NEXT_STEP, fingerprint, item_state
from .state import replay
from .stories import story_weeks
from .timeutil import iso, local_date
from .validate import validate


AUDIT_MAX_AGE_HOURS = 24
RECONCILE_MAX_AGE_HOURS = 1
ABSENT_AFTER = timedelta(minutes=15)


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


EFFECTS = {
    "validate": "read", "audit": "write", "drafts": "write", "stories": "read", "mix": "read",
    "session": "write", "next": "write", "record": "write", "unblock": "write", "status": "read", "log": "read",
    "doctor": "destructive", "reconcile": "write", "retry": "write", "requirements": "read", "weekly": "read",
    "pause": "write", "resume": "write", "commands": "read", "plan": "read", "approve": "write", "diff": "read",
    "place": "read", "inventory": "read", "export": "read", "calendar": "read", "report": "read",
    "providers": "read", "evidence": "read", "record-external": "write",
}
EFFECTS.update(analytics_cli.EFFECTS)
EFFECTS.update(audience_cli.EFFECTS)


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
    p = sub.add_parser("weekly", parents=[common], help="which Meta Weekly plan targets fit under the rules")
    p.add_argument("weekly_file", help="observed weekly plan JSON")
    sub.add_parser("commands", parents=[common], help="list every command with its effect")
    sub.add_parser("plan", parents=[common], help="the items next would issue, in order, with the plan hash")
    p = sub.add_parser("diff", parents=[common], help="the plan against what the platform shows")
    p.add_argument("observed", nargs="+", help="observed JSON files, one per platform screen")
    p = sub.add_parser("approve", parents=[common], help="record that the owner approved the plan they were shown")
    p.add_argument("--hash", required=True, dest="plan_hash", help="the hash plan printed")
    p.add_argument("--by", required=True, help="the owner's name")
    for name, text in (("pause", "stop next for every manifest in the planner home"),
                       ("resume", "lift a pause, on the owner's word")):
        p = sub.add_parser(name, parents=[common], help=text)
        p.add_argument("--reason", required=True)
    p = sub.add_parser("requirements", parents=[common], help="list the platform requirements registry")
    p.add_argument("--markdown", action="store_true", help="print the registry as a Markdown table")
    p = sub.add_parser("retry", parents=[common], help="put an absent, failed or gone item back, on the owner's word")
    p.add_argument("item")
    p.add_argument("--reason", required=True)
    p = sub.add_parser("reconcile", parents=[common], help="settle reserved or unknown items from fresh readings")
    p.add_argument("observed", nargs="+", help="observed JSON files read after the upload")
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
    p.add_argument("--result", choices=list(gate.RESULTS))
    p.add_argument("--caption-readback")
    p.add_argument("--caption-readback-file", help="file holding the readback, or - for stdin")
    p.add_argument("--title-readback")
    p.add_argument("--next-video-readback", help="YouTube: the end screen or Related video, as saved")
    p.add_argument("--platform-id")
    p.add_argument("--error-code")
    p.add_argument("--message")
    p.add_argument("--owner-approved", action="store_true")
    p.add_argument("--op", help="the reservation id that next printed")
    p.add_argument("--outcome", choices=["none", "unknown"], default="unknown",
                   help="none only when you can see nothing was saved; anything else is unknown")
    p.add_argument("--class", dest="error_class", help="a stricter class than the code implies, never a looser one")
    p = sub.add_parser("unblock", parents=[common], help="lift a block, only on the owner's instruction")
    p.add_argument("--reason", required=True)
    p.add_argument("--kind", choices=["restriction", "unknown", "auth", "caption-mismatch"])
    sub.add_parser("status", parents=[common], help="session, blocks, pending item and counts")
    p = sub.add_parser("doctor", parents=[common], help="check the planner home, login ledger, lock and log")
    p.add_argument("--migrate", action="store_true", help="copy Meta history from this manifest's log into the ledger")
    p.add_argument("--repair", action="store_true", help="move an incomplete last line to quarantine")
    p.add_argument("--break-lock", action="store_true", help="remove a lock left by a process that no longer exists")
    p.add_argument("--reason", help="the owner's words, required with --break-lock")
    p = sub.add_parser("log", parents=[common], help="print log entries")
    p.add_argument("--tail", type=int, default=20)
    content_commands.register(sub, common)
    providers.add_arguments(sub, common)
    analytics_cli.add_parsers(sub, common)
    audience_cli.add_parsers(sub, common)
    for name, command in sub.choices.items():
        command.description = f"Effect: {EFFECTS[name]}. {command.description or ''}".strip()
    return parser


def _restricted_before(entries, unblock):
    before = replay(entries[:next(i for i, e in enumerate(entries) if e is unblock)])
    return any(b["kind"] == "restriction" for b in before.blocks)


def _merge(state, login, manifest_path):
    own = state.pending
    if login.pending and not own and login.pending.get("manifest") == str(manifest_path):
        state.pending = own = login.pending
    state.session = login.session
    state.meta_uploads = login.meta_uploads
    state.meta_errors = login.meta_errors
    state.blocks = ([b for b in state.blocks if b["kind"] not in store.LOGIN_BLOCKS]
                    + [b for b in login.blocks if b["kind"] in store.LOGIN_BLOCKS])
    if login.pending and not (own and own["item"] == login.pending["item"] and own.get("op") == login.pending.get("op")):
        state.login_pending = login.pending
    state.unknown_safety = state.unknown_safety + login.unknown_safety


class Context:
    def __init__(self, args, clock, probe):
        self.args = args
        self.clock = clock
        self.manifest = load_manifest(args.manifest)
        self.log = log_path(self.manifest)
        self.torn = None
        self.entries = self._read(self.log)
        self.home = store.home()
        self.ledger = store.ledger_path(self.home, self.manifest.meta_login)
        self.ledger_entries = self._read(self.ledger)
        self.unmigrated = (len(store.legacy_meta_entries(self.entries))
                           - store.migrated_count(self.ledger_entries, self.log))
        self.login_state = replay(sorted(self.ledger_entries + self.migration_copies(),
                                         key=lambda e: datetime.fromisoformat(e["ts"])))
        self.state = replay(self.entries)
        _merge(self.state, self.login_state, self.manifest.path)
        self.state.paused = store.paused(self.home)
        self.newer = max(store.newest_schema(self.entries), store.newest_schema(self.ledger_entries))
        self.probe = probe

    def migration_copies(self) -> list:
        legacy = store.legacy_meta_entries(self.entries)
        todo = legacy[store.migrated_count(self.ledger_entries, self.log):]
        pending = replay(self.entries).pending
        last_next = next((e for e in reversed(todo) if e["cmd"] == "next"), None)
        copies = []
        for entry in todo:
            if entry["cmd"] == "next" and not (entry is last_next and pending and pending["item"] == entry["item"]):
                continue
            if entry["cmd"] == "unblock" and not entry.get("kind") and not _restricted_before(self.entries, entry):
                continue
            copy = dict(entry)
            copy["migrated_from"] = str(self.log)
            copy["manifest"] = str(self.manifest.path)
            if copy["cmd"] == "record":
                copy["session"] = None
            if copy["cmd"] == "unblock":
                copy["kind"] = "restriction"
            copies.append(copy)
        return copies

    def _read(self, path):
        try:
            return read_log(path)
        except TornTail as torn:
            self.torn = self.torn or torn
            return torn.entries

    def emit(self, text, data):
        print(json.dumps(data, ensure_ascii=False, indent=2) if self.args.json else text)

    def write(self, entry):
        if not self.args.apply:
            preview = stamp(entry, self.clock.now())
            self.emit("DRY RUN: would write " + json.dumps(preview, ensure_ascii=False), {"dry_run": True, "entry": preview})
            return preview
        now = self.clock.now()
        if store.ledger_copy(entry):
            copy = dict(entry)
            copy["manifest"] = str(self.manifest.path)
            if entry["cmd"] in ("record", "reconcile") and "session" not in entry:
                copy["session"] = self.state.session["id"] if self.state.session else None
            store.ensure_home(self.home)
            append(self.ledger, copy, now)
        return append(self.log, entry, now)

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
    return Probe(duration_s=1.0, size_bytes=1, video_codec=UNPROBED, width=None, height=None)


def _validate(ctx):
    probe = _unprobed if ctx.args.no_probe else ctx.probe
    findings = validate(ctx.manifest, ctx.state, ctx.clock.now(), probe)
    ctx.emit(render.findings_text(findings), render.findings_json(findings))
    return 1 if any(f.level == "error" for f in findings) else 0


def _audit(ctx):
    readings = ctx.readings()
    report = run_audit(ctx.manifest, readings, ctx.state, ctx.durations(), ctx.clock.now())
    report.reading_warnings = [p for r in readings
                               for p in reading_problems(ctx.manifest, r, ctx.clock.now(), AUDIT_MAX_AGE_HOURS)]
    if ctx.args.apply and report.reading_warnings:
        raise gate.Refusal("these readings cannot be applied: " + "; ".join(report.reading_warnings))
    ctx.emit(render.audit_text(report), render.audit_json(report))
    if ctx.args.apply:
        entry = {"cmd": "audit", "files": list(ctx.args.observed), "summary": report.summary(),
                 "live_matches": report.live_matches(), "caption_ok_items": report.caption_ok_items(),
                 "covered_items": sorted({m.item.id for m in report.matches if m.item is not None}),
                 "channels_read": sorted({(r.platform, r.account) for r in readings})}
        entry["observations"], entry["absent"] = evidence(ctx.manifest, readings, ctx.state, report)
        if report.other_posts:
            entry["other_posts"] = variety.to_log(report.other_posts)
        append(ctx.log, entry, ctx.clock.now())
    s = report.summary()
    return 1 if any(s[k] for k in ("missing", "caption_problems", "ambiguous", "thin_days", "story_weeks_off",
                               "variety", "reading_warnings", "id_problems", "moved")) else 0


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
    now = ctx.clock.now()
    entry = gate.next_item(ctx.manifest, ctx.state, now, ctx.args.platform, ctx.args.item)
    entry["op"] = uuid.uuid4().hex[:12]
    entry["lease_until"] = iso(now + timedelta(minutes=30))
    item = ctx.manifest.by_id(entry["item"])
    operation = providers.next_operation(ctx, entry, item)
    steps = operation["steps"] if operation else gate.instructions(item, entry["op"])
    warnings = variety.warnings_for(item, ctx.manifest, ctx.state)
    warning_lines = [f"WARNING: {w}" for w in warnings]
    if not ctx.args.apply:
        ctx.write(entry)
        if warnings and not ctx.args.json:
            print("\n".join(warning_lines))
        return 0
    written = ctx.write(entry)
    via = [f"Provider: {operation['provider']} ({operation['verification']})"] if operation else []
    text = "\n".join([f"NEXT {item.id} on {item.platform}", f"Reservation: --op {entry['op']}", *via, *warning_lines, "Caption:", item.caption, "", "Steps:"]
                     + [f"  {n}. {s}" for n, s in enumerate(steps, 1)])
    data = {"entry": written, "item": {"id": item.id, "platform": item.platform, "account": item.account,
                                       "kind": item.kind, "render": str(item.render) if item.render else None,
                                       "caption": item.caption, "title": item.title,
                                       "scheduled": iso(item.scheduled), "link": item.link,
                                       "next_video": item.next_video},
            "instructions": steps, "warnings": warnings}
    if operation:
        data["operation"] = operation
    ctx.emit(text, data)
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
    if a.evidence:
        return providers.cli_record_evidence(ctx, a.caption_readback or a.caption_readback_file)
    if a.provider:
        raise gate.Refusal("--provider goes with --evidence")
    entry = gate.record(ctx.manifest, ctx.state, a.item, a.result, ctx.clock.now(), readback=_readback(a),
                        platform_id=a.platform_id, code=a.error_code, message=a.message, owner_approved=a.owner_approved,
                        op=a.op, error_class=a.error_class, outcome=a.outcome,
                        next_video_readback=a.next_video_readback)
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
    lease = s.pending.get("lease_until") if s.pending else None
    current = pacing.ramp(s, ctx.manifest.rules, now)
    other = s.login_pending
    data = {
        "login": ctx.manifest.meta_login,
        "ledger": str(ctx.ledger),
        "op": s.pending.get("op") if s.pending else None,
        "lease_until": lease,
        "lease_expired": bool(lease and datetime.fromisoformat(lease) < now),
        "login_reserved_by": {"item": other["item"], "manifest": other.get("manifest")} if other else None,
        "session": s.session["id"] if s.session else None,
        "session_meta_uploads": len(s.session_meta_uploads()),
        "meta_uploads_24h": sum(1 for u in s.meta_uploads if (now - u["ts"]).total_seconds() < 86400),
        "meta_cap_24h": current.cap,
        "meta_uploads_1h": sum(1 for u in s.meta_uploads if u["ts"] > now - pacing.HOUR),
        "meta_cap_1h": ctx.manifest.rules.meta_uploads_per_hour,
        "clean_days": current.clean_days,
        "next_step": iso(current.next_step) if current.next_step else None,
        "pending": s.pending["item"] if s.pending else None,
        "blocks": [{k: v for k, v in b.items()} for b in s.blocks],
        "planned": len(ctx.manifest.items),
        "paused": s.paused,
        "states": {it.id: item_state(s, it.id, fingerprint(it)) for it in ctx.manifest.items},
        "next_meta_upload": _next_meta_time(ctx, now),
    }
    data["verified"] = sorted(i for i, st in data["states"].items() if st in DONE)
    counts = {}
    for st in data["states"].values():
        counts[st] = counts.get(st, 0) + 1
    attention = [(i, st) for i, st in data["states"].items() if st in ATTENTION]
    data["counts"] = counts
    data["attention"] = [{"item": i, "state": st, "next_step": NEXT_STEP[st]} for i, st in attention]
    text = "\n".join([
        *([f"PAUSED at {s.paused['ts']}: {s.paused['reason']}"] if s.paused else []),
        f"Session: {data['session'] or 'none'} ({data['session_meta_uploads']} Meta uploads in it)",
        f"Meta uploads in the last 24 h: {data['meta_uploads_24h']} of {current.cap} ("
        + (f"{current.clean_days} clean days with uploads, " if current.baseline else "")
        + ("at the ceiling)" if current.cap >= ctx.manifest.rules.meta_uploads_ceiling_24h else
           f"next step at the earliest {current.next_step.astimezone(ctx.manifest.timezone):%Y-%m-%d})" if current.next_step else
           "the ramp starts with the first Meta upload)"),
        *([f"Meta uploads in the last 60 min: {data['meta_uploads_1h']} of {data['meta_cap_1h']}"]
          if data["meta_cap_1h"] else []),
        f"Login: {data['login']} (ledger {data['ledger']})",
        f"Pending: {data['pending'] or 'none'}" + (f" (--op {data['op']}, reserved until {lease})" if data["op"] else ""),
        *(["Reservation expired: look at the platform before recording; it still counts until recorded."]
          if data["lease_expired"] else []),
        *([f"Meta login reserved by {other['item']} from {other.get('manifest')}"] if other else []),
        "Blocks: " + (", ".join(f"{b['kind']} on {b.get('item')}" for b in s.blocks) or "none"),
        f"Verified: {len(data['verified'])} of {data['planned']} planned posts",
        "States: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())),
        *([f"Next Meta upload allowed at {data['next_meta_upload']}"] if data["next_meta_upload"] else []),
        *(["Needs attention:"] + [f"  {i}: {st}; {NEXT_STEP[st]}" for i, st in attention] if attention else []),
    ])
    ctx.emit(text, data)
    return 1 if s.blocks or attention or s.paused else 0


def _next_meta_time(ctx, now):
    if not ctx.state.meta_uploads and not ctx.state.blocks:
        return None
    allowed = weekly.next_allowed(ctx.state, ctx.manifest.rules, ctx.manifest.timezone, now)
    if allowed is None:
        return "not within 8 days: a block or the rules leave no slot"
    return iso(allowed) if allowed > now else None


def _doctor(ctx):
    a = ctx.args
    now = ctx.clock.now()
    if a.break_lock:
        return _break_lock(ctx, now)
    if a.repair:
        return _repair(ctx, now)
    if a.migrate:
        return _migrate(ctx, now)
    holder = store.read_holder(store.lock_path(ctx.home)) if store.lock_path(ctx.home).exists() else None
    problems = []
    if holder or store.lock_path(ctx.home).exists():
        problems.append(f"Lock: held by {store.describe_holder(holder)}")
    if ctx.unmigrated > 0:
        problems.append(f"Migration: {ctx.unmigrated} Facebook and Instagram entries in {ctx.log} are not in the "
                        "ledger; run doctor --migrate --apply")
    if ctx.torn:
        problems.append(f"Incomplete last line in {ctx.torn.path}; run doctor --repair --apply after the owner agrees")
    if ctx.newer > SCHEMA:
        problems.append(f"Schema: entries from a newer planner (schema {ctx.newer}); upgrade before writing")
    if not ctx.manifest.login_declared and any(it.is_meta for it in ctx.manifest.items):
        problems.append(f"Login: no accounts.<name>.login declared, so this manifest shares {ctx.manifest.meta_login}")
    data = {"home": str(ctx.home), "login": ctx.manifest.meta_login, "ledger": str(ctx.ledger),
            "ledger_entries": len(ctx.ledger_entries), "problems": problems}
    lines = [f"Home: {ctx.home}", f"Login: {ctx.manifest.meta_login}",
             f"Ledger: {ctx.ledger} ({len(ctx.ledger_entries)} entries)", *problems]
    ctx.emit("\n".join(lines if problems else lines + ["No problems found."]), data)
    return 1 if problems else 0


def _break_lock(ctx, now):
    if not (ctx.args.reason or "").strip():
        raise gate.Refusal("--break-lock needs --reason with the owner's words")
    path = store.lock_path(ctx.home)
    holder = store.read_holder(path)
    if not path.exists():
        raise gate.Refusal("no lock to break")
    if not ctx.args.apply:
        ctx.emit(f"DRY RUN: would remove the lock held by {store.describe_holder(holder)}", {"dry_run": True})
        return 0
    path.unlink()
    note = {"cmd": "lock-broken", "reason": ctx.args.reason.strip(), "holder": holder}
    try:
        store.ensure_home(ctx.home)
        append(ctx.ledger, note, now)
        written = True
    except LogError:
        written = False
    text = f"Lock removed: it was held by {store.describe_holder(holder)}"
    if not written:
        text += f". The ledger {ctx.ledger} ends with an incomplete line, so this was not logged: run doctor --repair --apply"
    ctx.emit(text, {"holder": holder, "logged": written})
    return 0


def _repair(ctx, now):
    torn = ctx.torn
    if not torn:
        raise gate.Refusal("nothing to repair: every log ends with a complete line")
    if not ctx.args.apply:
        ctx.emit(f"DRY RUN: would move {torn.fragment!r} from {torn.path} to quarantine", {"dry_run": True})
        return 0
    raw = torn.path.read_bytes()
    keep = raw.rfind(b"\n") + 1
    quarantine = store.ensure_home(ctx.home) / "quarantine"
    quarantine.mkdir(exist_ok=True, mode=0o700)
    target = quarantine / f"{torn.path.name}.{now.strftime('%Y%m%dT%H%M%S')}.txt"
    target.write_bytes(raw[keep:])
    with torn.path.open("r+b") as fh:
        fh.truncate(keep)
    append(torn.path, {"cmd": "repaired", "moved_to": str(target)}, now)
    ctx.emit(f"Moved the incomplete line to {target}", {"moved_to": str(target)})
    return 0


def _migrate(ctx, now):
    if ctx.torn:
        raise gate.Refusal(f"{ctx.torn.path} ends with an incomplete line; run doctor --repair --apply first")
    legacy = store.legacy_meta_entries(ctx.entries)
    if ctx.unmigrated <= 0:
        ctx.emit("Nothing to migrate.", {"imported": 0})
        return 0
    if replay(sorted(ctx.ledger_entries, key=lambda e: datetime.fromisoformat(e["ts"]))).pending:
        raise gate.Refusal("the ledger has an open reservation; record that upload before migrating")
    copies = ctx.migration_copies()
    if not ctx.args.apply:
        ctx.emit(f"DRY RUN: would copy {len(copies)} entries from {ctx.log} into {ctx.ledger}", {"dry_run": True})
        return 0
    store.ensure_home(ctx.home)
    for copy in copies:
        append(ctx.ledger, copy, now)
    append(ctx.ledger, {"cmd": "migrated", "log": str(ctx.log), "count": len(legacy), "imported": len(copies)}, now)
    ctx.emit(f"Copied {len(copies)} entries from {ctx.log} into {ctx.ledger}", {"imported": len(copies)})
    return 0


def _weekly(ctx):
    try:
        plan = weekly.load(ctx.args.weekly_file)
    except ValueError as exc:
        raise gate.Refusal(f"{ctx.args.weekly_file}: {exc}")
    results = weekly.fit(plan, ctx.manifest, ctx.state, ctx.clock.now())
    lines = [f"Weekly plan ends {plan.ends_at.astimezone(ctx.manifest.timezone):%Y-%m-%d %H:%M}"]
    for r in results:
        t = r.task
        if r.status == "skipped":
            lines.append(f"{t.platform} {t.kind}: skipped, it costs money")
        else:
            lines.append(f"{t.platform} {t.kind}: {t.done} of {t.target} done, {r.scheduled} scheduled, gap {r.gap}, "
                         f"fits {r.fits} ({r.status})")
    data = {"ends_at": iso(plan.ends_at), "tasks": [
        {"platform": r.task.platform, "kind": r.task.kind, "target": r.task.target, "done": r.task.done,
         "scheduled": r.scheduled, "gap": r.gap, "fits": r.fits, "status": r.status} for r in results]}
    ctx.emit("\n".join(lines), data)
    return 0 if all(r.status in ("done", "reachable", "skipped") for r in results) else 1


def _plan(ctx):
    shown = approval.plan(ctx.manifest, ctx.state, ctx.clock.now())
    tz = ctx.manifest.timezone
    lines = [f"Plan {shown['hash']}: {len(shown['items'])} items to upload (approval: {ctx.manifest.rules.approval})"]
    for row in shown["items"]:
        it = ctx.manifest.by_id(row["item"])
        extra = (f", expires {it.expires.astimezone(tz):%Y-%m-%d %H:%M}" if it.expires else "") + (
            f", link {it.link}" if it.link else "")
        lines.append(f"  {it.id}: {it.platform} {it.kind} for {it.scheduled.astimezone(tz):%Y-%m-%d %H:%M}{extra}")
        lines.append(f"    caption: {it.caption[:120]}{'...' if len(it.caption) > 120 else ''}")
    if shown["expired"]:
        lines.append(f"Expired, never issued: {', '.join(shown['expired'])}")
    for n, session in enumerate(shown["meta_sessions"], 1):
        lines.append(f"Meta {'hour' if shown['rules']['meta_uploads_per_hour'] else 'session'} {n}: {', '.join(session)}")
    r = shown["rules"]
    extra = f" plus up to {r['meta_gap_random_seconds']} s at random" if r["meta_gap_random_seconds"] else ""
    hourly = r["meta_uploads_per_hour"]
    size = f"{hourly} in any 60 min" if hourly else f"{r['meta_uploads_per_session']} per session"
    rest = "" if hourly else f", {r['meta_session_break_minutes']} min between sessions"
    after = (f", {r['meta_uploads_after_error_24h']} per 24 h after a Meta error"
             if r["meta_uploads_after_error_24h"] else "")
    lines.append(f"Meta pacing: {size}, {r['meta_gap_seconds']} s apart{extra}, "
                 f"{r['meta_uploads_per_24h']} per 24 h{rest}{after}")
    lines.append(f"To approve exactly this plan, the owner runs: approve --hash {shown['hash']} --by <name> --apply")
    ctx.emit("\n".join(lines), shown)
    return 0


DIFF_TEXT = {"create": "to upload", "live": "live as planned", "moved": "on the platform at a different time",
             "changed": "live with a different caption",
             "unreadable": "caption cut off or incomplete; read the full caption again",
             "failed": "failed on the platform", "missing": "recorded but not seen",
             "ambiguous": "more than one row could be this post; read again with ids or full captions",
             "unread": "outside the days the readings cover", "unplanned": "on the platform, not in the manifest"}


def _diff(ctx):
    readings = ctx.readings()
    found = match(ctx.manifest, readings, ctx.state, ctx.durations())
    result = approval.diff(ctx.manifest, ctx.state, readings, found, ctx.clock.now())
    result["reading_warnings"] = [p for r in readings
                                  for p in reading_problems(ctx.manifest, r, ctx.clock.now(), AUDIT_MAX_AGE_HOURS)]
    lines = [f"WARNING: {p}" for p in result["reading_warnings"]]
    moved = {m.item.id: render.moved_text(m) for m in found if m.moved}
    for category in approval.CATEGORIES:
        names = [moved[n] for n in result[category]] if category == "moved" else result[category]
        lines.append(f"{category} ({DIFF_TEXT[category]}): {len(names)}")
        lines += [f"  {n}" for n in names]
    ctx.emit("\n".join(lines), result)
    return 1 if any(result[c] for c in ("moved", "changed", "unreadable", "failed", "missing", "ambiguous",
                                           "reading_warnings")) else 0


def _approve(ctx):
    if not ctx.args.by.strip():
        raise gate.Refusal("--by needs the owner's name")
    shown = approval.plan(ctx.manifest, ctx.state, ctx.clock.now())
    if ctx.args.plan_hash != shown["hash"]:
        raise gate.Refusal(f"the plan is now {shown['hash']}, not {ctx.args.plan_hash}: something changed since it "
                           "was shown; run plan and show the owner again")
    entry = {"cmd": "approve", "by": ctx.args.by.strip(), "hash": shown["hash"],
             "items": {r["item"]: {"fp": r["fp"], "render": r["render"]} for r in shown["items"]}}
    written = ctx.write(entry)
    if ctx.args.apply:
        ctx.emit(f"Approved plan {shown['hash']} ({len(shown['items'])} items) by {entry['by']}", written)
    return 0


def _requirements(ctx):
    entries = requirements.registry()
    if ctx.args.markdown:
        print(requirements.markdown(entries))
        return 0
    ctx.emit("\n".join(f"{e.id}: {e.rule} ({e.label}, {e.path} path, read {e.verified})" for e in entries),
             [dict(vars(e), verified=str(e.verified)) for e in entries])
    return 0


def _retry(ctx):
    entry = gate.retry(ctx.manifest, ctx.state, ctx.args.item, ctx.args.reason)
    written = ctx.write(entry)
    if ctx.args.apply:
        ctx.emit(f"{written['item']} is ready again ({written['from']}): {written['reason']}", written)
    return 0


def _reconcile(ctx):
    now = ctx.clock.now()
    readings = ctx.readings()
    problems = [p for r in readings for p in reading_problems(ctx.manifest, r, now, RECONCILE_MAX_AGE_HOURS)]
    if problems:
        raise gate.Refusal("reconcile needs fresh readings: " + "; ".join(problems))
    targets = [it for it in ctx.manifest.items if item_state(ctx.state, it.id) in ("reserved", "unknown")]
    if not targets:
        held = [b.get("item") for b in ctx.state.blocks if b["kind"] == "unknown"]
        if held:
            raise gate.Refusal(f"nothing to reconcile: the unknown block on {', '.join(map(str, held))} came with "
                               "--outcome none, so no upload is in doubt; tell the owner the error and run "
                               "unblock --kind unknown with their reason")
        raise gate.Refusal("nothing to reconcile: no item is reserved or unknown")
    found = match(ctx.manifest, readings, ctx.state, ctx.durations())
    matches = {m.item.id: m for m in found if m.item is not None and m.observed is not None and m.how != "ambiguous"}
    unsure = {m.item.id for m in found if m.item is not None and m.how == "ambiguous"}
    failed = {}
    for r in readings:
        for row in r.items:
            if row.status == "failed":
                it = _failed_item(ctx.manifest, ctx.state, row, failed)
                if it is not None:
                    failed[it.id] = row
    entries, lines = [], []
    for it in targets:
        since = datetime.fromisoformat(ctx.state.items[it.id]["since"])
        fresh = [r for r in readings if (r.platform, r.account) == (it.platform, it.account)
                 and r.read_at and r.read_at >= since]
        outcome, seen = None, None
        if it.id in matches and fresh:
            seen = matches[it.id].observed
            ok = matches[it.id].caption_ok
            outcome = "found_ok" if ok else "found_mismatch" if ok is False else None
        elif it.id in failed and fresh:
            seen, outcome = failed[it.id], "failed"
        elif it.id not in unsure and any(r.complete and r.read_at >= since + ABSENT_AFTER
                 and r.covers(local_date(it.scheduled, ctx.manifest.timezone)) for r in fresh):
            outcome = "absent"
        if outcome is None:
            lines.append(f"{it.id}: not settled; read the platform again with every status shown")
            continue
        entry = {"cmd": "reconcile", "item": it.id, "platform": it.platform, "outcome": outcome, "link": it.counts_as_link_post,
                 "counts": ctx.state.items[it.id]["state"] == "reserved",
                 "read_at": iso(max(r.read_at for r in fresh)), "fp": fingerprint(it)}
        if seen is not None and seen.platform_id:
            entry["platform_id"] = seen.platform_id
        if ctx.state.pending and ctx.state.pending["item"] == it.id and ctx.state.pending.get("op"):
            entry["op"] = ctx.state.pending["op"]
        if outcome == "found_mismatch":
            entry["block"] = {"kind": "caption-mismatch", "item": it.id}
        entries.append(entry)
        lines.append(f"{it.id}: {outcome}")
    for entry in entries:
        ctx.write(entry)
    ctx.emit("\n".join(lines), {"settled": entries, "dry_run": not ctx.args.apply})
    return 0 if len(entries) == len(targets) else 1


def _log(ctx):
    tail = ctx.entries[-ctx.args.tail:] if ctx.args.tail else ctx.entries
    ctx.emit("\n".join(json.dumps(e, ensure_ascii=False) for e in tail) or "Log is empty.", {"entries": tail})
    return 0


COMMANDS = {
    "validate": _validate, "audit": _audit, "drafts": _drafts, "stories": _stories, "mix": _mix, "session": _session,
    "next": _next, "record": _record, "unblock": _unblock, "status": _status, "log": _log, "doctor": _doctor,
    "reconcile": _reconcile, "retry": _retry, "weekly": _weekly, "plan": _plan, "approve": _approve,
    "diff": _diff, "requirements": _requirements, "evidence": providers.cli_evidence,
    "record-external": lambda ctx: providers.cli_record_external(ctx, _readback(ctx.args)),
}
COMMANDS.update(content_commands.COMMANDS)
COMMANDS.update(analytics_cli.COMMANDS)
COMMANDS.update(audience_cli.COMMANDS)
STATE_CHANGING = {"session", "next", "record", "unblock", "reconcile", "retry", "approve", "record-external"}
LOG_WRITING = STATE_CHANGING | {"audit", "drafts"}


def _needs_lock(args) -> bool:
    if not args.apply:
        return False
    if args.command == "doctor":
        return args.migrate or args.repair
    return args.command in LOG_WRITING or args.command == "resume"


def main(argv=None, clock=None, probe=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "record" and args.result is None and args.evidence is None:
        next(a for a in parser._actions if a.dest == "command").choices["record"].error(
            "the following arguments are required: --result")
    if not hasattr(args, "observed"):
        args.observed = []
    clock = clock or SystemClock()
    try:
        guard = store.Lock(store.home(), args.command) if _needs_lock(args) else contextlib.nullcontext()
        with guard:
            return _run(args, clock, probe)
    except (LogError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


def _control(args, clock) -> int:
    if not args.reason or not args.reason.strip():
        print("REFUSED: a reason is required: quote the owner's words")
        return 1
    current = store.paused(store.home())
    if args.command == "resume" and current is None:
        print("REFUSED: nothing is paused")
        return 1
    entry = {"cmd": args.command, "reason": args.reason.strip()}
    if not args.apply:
        print(f"DRY RUN: would {args.command} every manifest in {store.home()}. Add --apply.")
        return 0
    store.ensure_home(store.home())
    store.append_control(store.home(), stamp(entry, clock.now()))
    print(f"{'Paused' if args.command == 'pause' else 'Resumed'} every manifest in {store.home()}: {entry['reason']}")
    return 0


def _run(args, clock, probe) -> int:
    if args.command in ("pause", "resume"):
        return _control(args, clock)
    if args.command == "providers":
        return providers.cli_providers(args)
    if args.command == "commands":
        if args.json:
            print(json.dumps(EFFECTS, indent=2, sort_keys=True))
        else:
            print("\n".join(f"{name}: {effect}" for name, effect in sorted(EFFECTS.items())))
        return 0
    ctx = None
    try:
        ctx = Context(args, clock, probe or ffprobe)
        writing = args.apply and args.command in LOG_WRITING
        if ctx.torn:
            if writing:
                raise ctx.torn
            print(f"WARNING: {ctx.torn}", file=sys.stderr)
        if ctx.newer > SCHEMA:
            message = (f"the log or ledger was written by a newer planner (schema {ctx.newer}); "
                       "upgrade this copy before writing")
            if writing:
                raise LogError(message)
            print(f"WARNING: {message}", file=sys.stderr)
        if ctx.unmigrated > 0 and args.command != "doctor":
            message = (f"{ctx.unmigrated} Facebook and Instagram entries in {ctx.log} predate the login ledger "
                       f"{ctx.ledger}; run: doctor --migrate --apply")
            if writing:
                raise LogError(message)
            print(f"WARNING: {message}", file=sys.stderr)
        if writing and not ctx.log.exists() and not args.new_log:
            raise gate.Refusal(
                f"no log at {ctx.log}; uploads must be counted in the existing log. "
                "If this is a brand new setup, add --new-log to this first command."
            )
        return COMMANDS[args.command](ctx)
    except gate.Refusal as refusal:
        print(f"REFUSED: {refusal.reason}")
        if ctx and args.apply and args.command in STATE_CHANGING and ctx.log.exists():
            append(ctx.log, {"cmd": "refused", "command": args.command, "reason": refusal.reason,
                             "item": getattr(args, "item", None)}, clock.now())
        return 1
    except (ManifestError, ObservedError) as exc:
        print("\n".join(exc.problems), file=sys.stderr)
        return 2
    except (LogError, MediaError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
