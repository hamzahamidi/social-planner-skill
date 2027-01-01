import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

DAY = timedelta(days=1)
HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class Ramp:
    cap: int
    clean_days: int
    baseline: Optional[datetime]
    next_step: Optional[datetime]


def baseline(state) -> Optional[datetime]:
    if state.meta_errors:
        return max(state.meta_errors)
    return min((u["ts"] for u in state.meta_uploads), default=None)


def ramp(state, rules, now) -> Ramp:
    start = baseline(state)
    if start is None:
        return Ramp(rules.meta_uploads_per_24h, 0, None, None)
    elapsed = max(0, (now - start) // DAY)
    clean = len({(u["ts"] - start) // DAY for u in state.meta_uploads
                 if (start < u["ts"] if state.meta_errors else start <= u["ts"]) and (u["ts"] - start) // DAY < elapsed})
    steps = clean // rules.meta_ramp_days
    cap = min(rules.meta_uploads_ceiling_24h, rules.meta_uploads_per_24h + rules.meta_ramp_step * steps)
    if state.meta_errors and rules.meta_uploads_after_error_24h and not steps:
        cap = min(cap, rules.meta_uploads_after_error_24h)
    needed = (steps + 1) * rules.meta_ramp_days - clean
    due = None if cap >= rules.meta_uploads_ceiling_24h else start + (elapsed + needed) * DAY
    return Ramp(cap, clean, start, due)


def pause_after(upload, rules) -> timedelta:
    """The gap plus a random extra after a saved upload.

    The extra comes from the upload itself, so every command and every agent sees the same pause and asking again
    cannot shorten it.
    """
    gap = timedelta(seconds=rules.meta_gap_seconds)
    if not rules.meta_gap_random_seconds or not upload.get("ok"):
        return gap
    digest = hashlib.sha256(f"{upload['item']} {upload['ts'].timestamp()}".encode("utf-8")).digest()
    return gap + timedelta(seconds=int.from_bytes(digest[:8], "big") % (rules.meta_gap_random_seconds + 1))


def longest_pause(rules) -> timedelta:
    return timedelta(seconds=rules.meta_gap_seconds + rules.meta_gap_random_seconds)


def gap_end(state, rules) -> Optional[datetime]:
    if not state.meta_uploads:
        return None
    last = max(state.meta_uploads, key=lambda u: u["ts"])
    return last["ts"] + pause_after(last, rules)


def hour_end(times, rules, now) -> Optional[datetime]:
    """When the hourly limit next allows an upload, or None when it does now."""
    limit = rules.meta_uploads_per_hour
    recent = sorted(t for t in times if t > now - HOUR)
    return recent[-limit] + HOUR if limit and len(recent) >= limit else None


def _minutes(text):
    return int(text[:2]) * 60 + int(text[3:])


def quiet_until(rules, tz, now) -> Optional[str]:
    quiet = rules.quiet_hours
    if not quiet:
        return None
    local = now.astimezone(tz)
    minute = local.hour * 60 + local.minute
    start, end = _minutes(quiet["start"]), _minutes(quiet["end"])
    inside = start <= minute < end if start <= end else (minute >= start or minute < end)
    return quiet["end"] if inside else None


def in_quiet_hours(rules, tz, now) -> bool:
    return quiet_until(rules, tz, now) is not None
