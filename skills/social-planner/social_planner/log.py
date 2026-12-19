import json
import os
from datetime import datetime
from pathlib import Path

from . import __version__
from .timeutil import iso

LOG_NAME = "planner-log.jsonl"


class LogError(Exception):
    pass


def log_path(manifest) -> Path:
    return Path(manifest.path).parent / LOG_NAME


def read_log(path: Path) -> list:
    path = Path(path)
    if not path.exists():
        return []
    entries = []
    with path.open(encoding="utf-8") as fh:
        for number, line in enumerate(fh, start=1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError as exc:
                raise LogError(f"{path}: line {number} is not valid JSON ({exc.msg}); fix or move that line, never delete the log")
            if not isinstance(entry, dict) or "cmd" not in entry:
                raise LogError(f"{path}: line {number} is not a planner entry")
            try:
                datetime.fromisoformat(entry["ts"])
            except (KeyError, TypeError, ValueError):
                raise LogError(f"{path}: line {number} has no valid ts; fix or move that line, never delete the log")
            entries.append(entry)
    return entries


def stamp(entry: dict, now: datetime) -> dict:
    stamped = {"ts": iso(now), "version": __version__}
    stamped.update(entry)
    return stamped


def append(path: Path, entry: dict, now: datetime) -> dict:
    stamped = stamp(entry, now)
    with Path(path).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(stamped, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    return stamped
