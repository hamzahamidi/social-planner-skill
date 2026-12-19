import json
import os
from datetime import datetime
from pathlib import Path

from . import __version__
from .timeutil import iso

LOG_NAME = "planner-log.jsonl"
SCHEMA = 3


class LogError(Exception):
    pass


def log_path(manifest) -> Path:
    return Path(manifest.path).parent / LOG_NAME


class TornTail(LogError):
    def __init__(self, path, entries, fragment):
        self.path = Path(path)
        self.entries = entries
        self.fragment = fragment
        super().__init__(
            f"{path}: the last line is an incomplete write ({fragment[:80]!r}). "
            "Read-only commands still work. Ask the owner before moving that fragment out of the log."
        )


def read_log(path: Path) -> list:
    path = Path(path)
    if not path.exists():
        return []
    entries = []
    text = path.read_text(encoding="utf-8")
    lines = text.split("\n")
    last = len(lines)
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            if number == last:
                raise TornTail(path, entries, line)
            raise LogError(f"{path}: line {number} is not valid JSON ({exc.msg}); fix or move that line, never delete the log")
        if not isinstance(entry, dict) or "cmd" not in entry:
            raise LogError(f"{path}: line {number} is not a planner entry")
        try:
            datetime.fromisoformat(entry["ts"])
        except (KeyError, TypeError, ValueError):
            raise LogError(f"{path}: line {number} has no valid ts; fix or move that line, never delete the log")
        entries.append(entry)
    return entries


def _ends_with_newline(path: Path) -> bool:
    raw = path.read_bytes()
    if not raw or raw.endswith(b"\n"):
        return True
    tail = raw[raw.rfind(b"\n") + 1:]
    try:
        json.loads(tail.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise LogError(f"{path}: the last line is an incomplete write; nothing was appended. "
                       "Run doctor --repair --apply once the owner agrees.")
    return False


def stamp(entry: dict, now: datetime) -> dict:
    stamped = {"ts": iso(now), "version": __version__, "schema": SCHEMA}
    stamped.update(entry)
    return stamped


def append(path: Path, entry: dict, now: datetime) -> dict:
    stamped = stamp(entry, now)
    path = Path(path)
    lead = "" if not path.exists() or _ends_with_newline(path) else "\n"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(lead + json.dumps(stamped, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    return stamped
