import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from . import pacing
from .lifecycle import DONE, item_state
from .model import META_PLATFORMS

TASK_KINDS = {"story": ("story",), "post": ("post", "reel"), "ad": ()}
FILL_ORDER = [("instagram", "story"), ("facebook", "story"), ("instagram", "post"), ("facebook", "post")]
BLOCKING = ("restriction", "unknown", "auth")
STEP = timedelta(minutes=1)


@dataclass(frozen=True)
class Task:
    platform: str
    kind: str
    target: int
    done: int


@dataclass(frozen=True)
class WeeklyPlan:
    read_at: datetime
    ends_at: datetime
    tasks: list


@dataclass
class TaskResult:
    task: Task
    scheduled: int = 0
    gap: int = 0
    fits: int = 0
    status: str = "done"


def _time(raw, field):
    try:
        value = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be an ISO date and time with an offset")
    if value.tzinfo is None:
        raise ValueError(f"{field} needs a time zone offset")
    return value


def load(path) -> WeeklyPlan:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read {path}: {exc}")
    if not isinstance(raw, dict):
        raise ValueError("the weekly file must be a JSON object")
    for field in ("read_at", "ends_at", "tasks"):
        if field not in raw:
            raise ValueError(f"missing {field}")
    tasks = []
    for n, task in enumerate(raw["tasks"] if isinstance(raw["tasks"], list) else [None]):
        if not isinstance(task, dict):
            raise ValueError(f"tasks[{n}] must be an object")
        if task.get("platform") not in META_PLATFORMS:
            raise ValueError(f"tasks[{n}].platform must be one of {', '.join(META_PLATFORMS)}")
        if task.get("kind") not in TASK_KINDS:
            raise ValueError(f"tasks[{n}].kind must be one of {', '.join(TASK_KINDS)}")
        for key in ("target", "done"):
            value = task.get(key)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"tasks[{n}].{key} must be a whole number")
        tasks.append(Task(task["platform"], task["kind"], task["target"], task["done"]))
    return WeeklyPlan(_time(raw["read_at"], "read_at"), _time(raw["ends_at"], "ends_at"), tasks)


def slots(state, rules, tz, now, ends_at, wanted):
    if any(b["kind"] in BLOCKING for b in state.blocks):
        return []
    wanted = list(wanted)
    history = [(u["ts"], u.get("platform")) for u in state.meta_uploads]
    in_session = len(state.session_meta_uploads()) if state.session else rules.meta_uploads_per_session
    last = max((ts for ts, _ in history), default=None)
    free = pacing.gap_end(state, rules)
    taken = []
    t = now.replace(second=0, microsecond=0) + (STEP if now.second or now.microsecond else timedelta(0))
    while t < ends_at and wanted:
        if pacing.in_quiet_hours(rules, tz, t) or (free and t < free):
            t += STEP
            continue
        if pacing.hour_end([ts for ts, _ in history], rules, t):
            t += STEP
            continue
        if not rules.meta_uploads_per_hour and in_session >= rules.meta_uploads_per_session:
            if last and t < last + timedelta(minutes=rules.meta_session_break_minutes):
                t += STEP
                continue
            in_session = 0
        recent = [p for ts, p in history if ts > t - timedelta(hours=24)]
        if len(recent) >= pacing.ramp(state, rules, t).cap:
            t += STEP
            continue
        pick = next((p for p in wanted if recent.count(p) < rules.meta_uploads_per_platform_24h), None)
        if pick is None:
            t += STEP
            continue
        wanted.remove(pick)
        history.append((t, pick))
        taken.append((t, pick))
        in_session += 1
        last = t
        free = t + pacing.longest_pause(rules)
        t += STEP
    return taken


def capacity(state, rules, tz, now, ends_at) -> dict:
    demand = [p for _ in range(rules.meta_uploads_ceiling_24h * 8) for p in META_PLATFORMS]
    taken = [p for _, p in slots(state, rules, tz, now, ends_at, demand)]
    return {p: taken.count(p) for p in META_PLATFORMS}


def next_allowed(state, rules, tz, now):
    first = slots(state, rules, tz, now, now + timedelta(days=8), [META_PLATFORMS[0]])
    other = slots(state, rules, tz, now, now + timedelta(days=8), [META_PLATFORMS[1]])
    times = [t for t, _ in first + other]
    return min(times) if times else None


def _already_scheduled(task, manifest, state, now, ends_at):
    return sum(1 for it in manifest.items
               if it.platform == task.platform and it.kind in TASK_KINDS[task.kind]
               and now < it.scheduled <= ends_at and item_state(state, it.id) in DONE)


def fit(plan, manifest, state, now) -> list:
    results = []
    for task in plan.tasks:
        result = TaskResult(task)
        if task.kind == "ad":
            result.status = "skipped"
        else:
            result.scheduled = _already_scheduled(task, manifest, state, now, plan.ends_at)
            result.gap = max(0, task.target - task.done - result.scheduled)
        results.append(result)
    order = {key: n for n, key in enumerate(FILL_ORDER)}
    open_tasks = sorted((r for r in results if r.gap), key=lambda r: order[(r.task.platform, r.task.kind)])
    wanted = [r.task.platform for r in open_tasks for _ in range(r.gap)]
    taken = [p for _, p in slots(state, manifest.rules, manifest.timezone, now, plan.ends_at, wanted)]
    free = {p: taken.count(p) for p in META_PLATFORMS}
    for r in open_tasks:
        r.fits = min(r.gap, free[r.task.platform])
        free[r.task.platform] -= r.fits
        r.status = "reachable" if r.fits == r.gap else "partly" if r.fits else "unreachable"
    return results
