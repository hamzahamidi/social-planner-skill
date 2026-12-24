import json
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Optional

from .requirements import RegistryError
from .timeutil import local_date

FOLDER = Path(__file__).resolve().parent / "data" / "audience"
FILE_NAME = "audience.jsonl"
SENDERS = ("agent", "owner")
NAMED = {"daily": 1, "weekly": 7, "off": 0}
LONGEST = 90
META = ("facebook", "instagram")
HOLDING_BLOCKS = ("restriction", "unknown", "auth")


@dataclass(frozen=True)
class Task:
    id: str
    platform: str
    task: str
    where: str
    send: str
    sender: str
    every: int
    max_per_day: int
    source: str
    verified: str
    note: Optional[str] = None


def _whole(value, low) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= low


def _task(raw, where) -> Task:
    known = Task.__dataclass_fields__
    missing = [k for k in known if k != "note" and raw.get(k) in (None, "")]
    extra = sorted(set(raw) - set(known))
    if missing or extra:
        raise RegistryError(f"{where}: " + "; ".join(
            ([f"missing {', '.join(missing)}"] if missing else []) + ([f"unknown fields {', '.join(extra)}"] if extra else [])))
    if raw["sender"] not in SENDERS:
        raise RegistryError(f"{where}: sender must be one of {', '.join(SENDERS)}")
    if not raw["source"].startswith(("https://", "field report")):
        raise RegistryError(f"{where}: source must be a link or a field report")
    if not _whole(raw["every"], 0) or not _whole(raw["max_per_day"], 1):
        raise RegistryError(f"{where}: every must be 0 or more days, and max_per_day at least 1")
    try:
        date.fromisoformat(raw["verified"])
    except (TypeError, ValueError):
        raise RegistryError(f"{where}: verified must be a YYYY-MM-DD date")
    return Task(**raw)


def load(folder: Path = FOLDER) -> dict:
    out = {}
    for path in sorted(Path(folder).glob("*.json")):
        for n, raw in enumerate(json.loads(path.read_text(encoding="utf-8"))["entries"]):
            task = _task(raw, f"{path.name} entry {n}")
            if task.id in out or task.platform != path.stem:
                raise RegistryError(f"{path.name}: {task.id} is a duplicate or belongs to another platform")
            out[task.id] = task
    if not out:
        raise RegistryError(f"no audience registry in {folder}; reinstall the skill with its data folder")
    return out


@lru_cache(maxsize=1)
def registry() -> dict:
    return load()


def path_for(manifest) -> Path:
    return Path(manifest.path).parent / FILE_NAME


def parse_every(text) -> int:
    if text in NAMED:
        return NAMED[text]
    if text.isdigit() and 1 <= int(text) <= LONGEST:
        return int(text)
    raise ValueError(f"--every takes daily, weekly, off or a number of days from 1 to {LONGEST}, not {text!r}")


def every_text(days) -> str:
    return {0: "off", 1: "every day", 7: "every week"}.get(days, f"every {days} days")


def targets(name) -> list:
    known = registry()
    found = [t for t in known.values() if name in ("all", t.platform, t.id)]
    if not found:
        platforms = sorted({t.platform for t in known.values()})
        raise ValueError(f"unknown task {name}; use all, a platform ({', '.join(platforms)}) or one of "
                         + ", ".join(sorted(known)))
    return found


def accounts(manifest, platform) -> list:
    return sorted({it.account for it in manifest.items if it.platform == platform}) or ["main"]


def settings(entries) -> dict:
    out = {name: {"every": t.every, "max_per_day": t.max_per_day} for name, t in registry().items()}
    for e in entries:
        if e["cmd"] == "audience-set":
            for name in e["tasks"]:
                if name in out:
                    out[name].update({k: e[k] for k in ("every", "max_per_day") if k in e})
    return out


def group(platform) -> str:
    return "meta" if platform in META else platform


def stops(entries) -> dict:
    out = {}
    for e in entries:
        if e["cmd"] == "audience-done" and e.get("stopped") and e["task"] in registry():
            out[group(registry()[e["task"]].platform)] = e
        elif e["cmd"] == "audience-resume":
            out.pop(e["group"], None)
    return out


def _hold(platform, state, stopped) -> Optional[str]:
    if state.paused:
        return f"the planner is paused: {state.paused['reason']}"
    if platform in META:
        block = next((b for b in state.blocks if b["kind"] in HOLDING_BLOCKS), None)
        if block:
            return f"the Meta login has a {block['kind']} block: see status"
    stop = stopped.get(group(platform))
    if stop:
        return f"{stop['task']} was stopped on {stop['ts'][:10]}: {stop['stopped']}"
    return None


def _day(entry, tz) -> date:
    return local_date(datetime.fromisoformat(entry["ts"]), tz)


def status(manifest, state, entries, now, platform=None) -> list:
    tz, today = manifest.timezone, local_date(now, manifest.timezone)
    wanted = {platform} if platform else {it.platform for it in manifest.items}
    chosen, stopped, out = settings(entries), stops(entries), []
    for name, task in registry().items():
        if task.platform not in wanted:
            continue
        every, limit = chosen[name]["every"], chosen[name]["max_per_day"]
        hold = _hold(task.platform, state, stopped)
        for account in accounts(manifest, task.platform):
            checks = [e for e in entries if e["cmd"] == "audience-done" and (e["task"], e["account"]) == (name, account)]
            last = _day(checks[-1], tz) if checks else None
            following = max(today, last + timedelta(days=every)) if every and last else today if every else None
            sent = sum(e["sent"] for e in checks if _day(e, tz) == today)
            row = asdict(task)
            row.update(task=name, what=task.task, account=account, every=every, max_per_day=limit,
                       state="off" if not every else "held" if hold else "due" if following == today else "done",
                       hold=hold, last=str(last) if last else None, next=str(following) if following else None,
                       waiting=checks[-1]["waiting"] if checks else None, sent_today=sent,
                       left_today=max(0, limit - sent))
            del row["id"]
            out.append(row)
    return out


def status_text(rows, file) -> str:
    lines = []
    for state, title in (("due", "DUE"), ("held", "HELD: read if you like, send nothing"), ("done", "DONE"),
                         ("off", "OFF")):
        found = [r for r in rows if r["state"] == state]
        if not found:
            continue
        lines.append(title)
        for r in found:
            name = r["task"] + (f" ({r['account']})" if r["account"] != "main" else "")
            lines.append(f"  {name}: {r['what']}")
            if state == "off":
                continue
            seen = f"last checked {r['last']}, {r['waiting']} waiting" if r["last"] else "never checked"
            lines.append(f"    {every_text(r['every'])}, {seen}"
                         + (f", next on {r['next']}" if state == "done" else ""))
            if r["hold"]:
                lines.append(f"    Held: {r['hold']}")
            if state == "due":
                lines += [f"    Where: {r['where']}",
                          f"    Send: {r['send']} ({'the owner sends' if r['sender'] == 'owner' else 'after approval'}, "
                          f"at most {r['left_today']} more today)"]
                if r["note"]:
                    lines.append(f"    Note: {r['note']}")
        lines.append("")
    if not rows:
        lines += ["No task: the manifest has no items. Name a platform with audience status --platform.", ""]
    lines += ["Nothing is sent without the owner's yes: to the exact replies, and to the exact "
              "people unless they gave a standing yes for invites. The daily limits are this "
              "project's own, not the platforms'.",
              f"Change them with: audience set TASK|PLATFORM|all --every daily|weekly|off|N --max N --apply ({file})"]
    return "\n".join(lines)


def report(entries, now, days, tz) -> dict:
    first = local_date(now, tz) - timedelta(days=days - 1)
    checks = [e for e in entries if e["cmd"] == "audience-done" and e["task"] in registry() and _day(e, tz) >= first]
    tasks, followers = {}, {}
    for e in checks:
        row = tasks.setdefault((e["task"], e["account"]), {"task": e["task"], "account": e["account"], "checks": 0,
                                                           "sent": 0, "waiting_last": None})
        row["checks"] += 1
        row["sent"] += e["sent"]
        row["waiting_last"] = e["waiting"]
        if "followers" in e:
            followers.setdefault((registry()[e["task"]].platform, e["account"]), []).append(e["followers"])
    return {"days": days, "from": str(first), "tasks": [tasks[k] for k in sorted(tasks)],
            "followers": [{"platform": p, "account": a, "first": v[0], "last": v[-1], "change": v[-1] - v[0],
                           "readings": len(v)} for (p, a), v in sorted(followers.items())]}


def report_text(result) -> str:
    lines = [f"Since {result['from']} ({result['days']} days)"]
    lines += [f"  {r['task']} ({r['account']}): {r['checks']} checks, {r['sent']} sent, {r['waiting_last']} waiting at "
              "the last one" for r in result["tasks"]] or ["  no checks recorded"]
    lines += [f"  {f['platform']} ({f['account']}) followers: {f['first']} to {f['last']} ({f['change']:+d}), "
              f"{f['readings']} readings" for f in result["followers"]]
    lines.append("Followers also come from the posts themselves: this shows what happened together, not what caused it.")
    return "\n".join(lines)
