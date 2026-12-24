import json

from . import audience
from .gate import Refusal
from .log import append, read_log, stamp

EFFECTS = {"audience": "write"}


def add_parsers(sub, common):
    p = sub.add_parser("audience", parents=[common], help="invites and replies due today, and how often to check them")
    acts = p.add_subparsers(dest="action")
    a = acts.add_parser("status", parents=[common], help="what is due, done, held and off (the default)")
    a.add_argument("--platform", choices=sorted({t.platform for t in audience.registry().values()}))
    a = acts.add_parser("set", parents=[common], help="change how often a task is due and its daily limit")
    a.add_argument("target", help="a task, a platform, or all")
    a.add_argument("--every", help="daily, weekly, off, or a number of days")
    a.add_argument("--max", type=int, dest="maximum", help="most invites or replies a day")
    a = acts.add_parser("done", parents=[common], help="record one check: counts only, never names")
    a.add_argument("target", help="the task")
    a.add_argument("--account", help="needed when the manifest has several accounts on that platform")
    a.add_argument("--waiting", type=int, required=True, help="people or comments waiting before anything was sent")
    a.add_argument("--sent", type=int, default=0)
    a.add_argument("--approved-by", help="who approved the exact list; required with --sent")
    a.add_argument("--followers", type=int, help="the follower count shown now")
    a.add_argument("--stopped", metavar="MESSAGE", help="the warning the platform showed; holds the platform")
    a = acts.add_parser("resume", parents=[common], help="lift a hold, on the owner's word")
    a.add_argument("target", help="a platform")
    a.add_argument("--reason", required=True, help="the owner's words")
    a = acts.add_parser("report", parents=[common], help="checks, sent and follower change over the last days")
    a.add_argument("--days", type=int, default=30)


def _write(ctx, entry, text):
    if ctx.args.apply:
        entry = append(audience.path_for(ctx.manifest), entry, ctx.clock.now())
    else:
        entry = stamp(entry, ctx.clock.now())
        text = f"DRY RUN: would write {json.dumps(entry, ensure_ascii=False)}\n{text}"
    ctx.emit(text, {"dry_run": not ctx.args.apply, "entry": entry})
    return 0


def _status(ctx, entries):
    rows = audience.status(ctx.manifest, ctx.state, entries, ctx.clock.now(), getattr(ctx.args, "platform", None))
    ctx.emit(audience.status_text(rows, audience.path_for(ctx.manifest)), {"tasks": rows})
    return 0


def _set(ctx, entries):
    a = ctx.args
    if a.every is None and a.maximum is None:
        raise Refusal("give --every or --max")
    if a.maximum is not None and a.maximum < 1:
        raise Refusal("--max must be at least 1; use --every off to stop a task")
    names = [t.id for t in audience.targets(a.target)]
    entry, said = {"cmd": "audience-set", "tasks": names}, []
    if a.every is not None:
        entry["every"] = audience.parse_every(a.every)
        said.append(audience.every_text(entry["every"]))
    if a.maximum is not None:
        entry["max_per_day"] = a.maximum
        said.append(f"at most {a.maximum} a day")
    return _write(ctx, entry, f"{', '.join(names)}: {', '.join(said)}")


def _account(ctx, task):
    known = audience.accounts(ctx.manifest, task.platform)
    if ctx.args.account is None:
        if len(known) > 1:
            raise Refusal(f"name the account with --account: {', '.join(known)}")
        return known[0]
    if ctx.args.account not in known:
        raise Refusal(f"no account {ctx.args.account} on {task.platform}; known: {', '.join(known)}")
    return ctx.args.account


def _done(ctx, entries):
    a = ctx.args
    task = audience.registry().get(a.target)
    if task is None:
        raise Refusal(f"unknown task {a.target}; known: {', '.join(sorted(audience.registry()))}")
    if min(a.waiting, a.sent, a.followers or 0) < 0:
        raise Refusal("a count cannot be negative")
    if a.sent > a.waiting:
        raise Refusal(f"{a.sent} sent is more than were waiting ({a.waiting})")
    approver = (a.approved_by or "").strip()
    if a.sent and not approver:
        raise Refusal("--sent needs --approved-by with the name of who approved the exact list")
    entry = {"cmd": "audience-done", "task": task.id, "account": _account(ctx, task), "waiting": a.waiting,
             "sent": a.sent}
    if approver:
        entry["approved_by"] = approver
    if a.followers is not None:
        entry["followers"] = a.followers
    text = [f"{task.id}: {a.waiting} waiting, {a.sent} sent"]
    if a.stopped is not None:
        if not a.stopped.strip():
            raise Refusal("--stopped needs the message the platform showed")
        entry["stopped"] = a.stopped.strip()
        both = "Facebook and Instagram" if task.platform in audience.META else task.platform
        text.append(f"Every audience task on {both} is held. Tell the owner what the platform said. "
                    "Only they can lift it, with audience resume.")
    before = next(r for r in audience.status(ctx.manifest, ctx.state, entries, ctx.clock.now(), task.platform)
                  if (r["task"], r["account"]) == (task.id, entry["account"]))
    if a.sent > before["left_today"]:
        text.append(f"WARNING: over the daily limit of {before['max_per_day']}. Send no more today.")
    if a.sent and before["hold"]:
        text.append(f"WARNING: sent while on hold ({before['hold']}). Tell the owner.")
    return _write(ctx, entry, "\n".join(text))


def _resume(ctx, entries):
    if not ctx.args.reason.strip():
        raise Refusal("--reason needs the owner's words")
    platforms = {audience.group(t.platform) for t in audience.targets(ctx.args.target)}
    if len(platforms) > 1:
        raise Refusal("name one platform to resume")
    held = platforms.pop()
    if held not in audience.stops(entries):
        raise Refusal(f"nothing is held on {ctx.args.target} by a platform warning")
    return _write(ctx, {"cmd": "audience-resume", "group": held, "reason": ctx.args.reason.strip()},
                  f"Resumed the audience tasks on {'Facebook and Instagram' if held == 'meta' else held}")


def _report(ctx, entries):
    if ctx.args.days < 1:
        raise Refusal("--days must be at least 1")
    result = audience.report(entries, ctx.clock.now(), ctx.args.days, ctx.manifest.timezone)
    ctx.emit(audience.report_text(result), result)
    return 0


ACTIONS = {None: _status, "status": _status, "set": _set, "done": _done, "resume": _resume, "report": _report}


def run(ctx):
    try:
        return ACTIONS[ctx.args.action](ctx, read_log(audience.path_for(ctx.manifest)))
    except ValueError as exc:
        raise Refusal(str(exc))


COMMANDS = {"audience": run}
