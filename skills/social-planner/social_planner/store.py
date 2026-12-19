import json
import os
import socket
import sys
import time
import uuid
from typing import Optional
from datetime import datetime
from pathlib import Path

from .log import LogError
from .manifest import LOGIN_PATTERN
from .model import META_PLATFORMS

LOCK_WAIT_SECONDS = 10.0
LOGIN_BLOCKS = ("restriction", "unknown", "auth")


class LockBusy(LogError):
    pass


def home() -> Path:
    configured = os.environ.get("SOCIAL_PLANNER_HOME")
    if configured:
        return Path(configured)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "social-planner"
    return Path.home() / ".local" / "state" / "social-planner"


def ensure_home(path: Path) -> Path:
    (path / "ledgers").mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def valid_login(login: str) -> bool:
    return bool(LOGIN_PATTERN.match(login or ""))


def ledger_path(home_dir: Path, login: str) -> Path:
    if not valid_login(login):
        raise LogError(f"login {login!r} must be lower case letters, digits, dots, dashes or underscores")
    return home_dir / "ledgers" / f"{login}.jsonl"


def lock_path(home_dir: Path) -> Path:
    return home_dir / "lock"


def read_holder(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def describe_holder(holder) -> str:
    if not holder:
        return "a planner command (details unreadable)"
    return (f"pid {holder.get('pid')} on {holder.get('host')}, running {holder.get('command')} "
            f"since {holder.get('started')}")


class Lock:
    def __init__(self, home_dir: Path, command: str, wait: float = None):
        self.path = lock_path(home_dir)
        self.home = home_dir
        self.command = command
        self.wait = LOCK_WAIT_SECONDS if wait is None else wait
        self.held = False
        self.token = uuid.uuid4().hex

    def __enter__(self):
        ensure_home(self.home)
        deadline = time.monotonic() + self.wait
        record = json.dumps({"token": self.token, "pid": os.getpid(), "host": socket.gethostname(),
                             "command": self.command,
                             "started": datetime.now().astimezone().isoformat(timespec="seconds")})
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise LockBusy(
                        f"another planner command holds {self.path}: {describe_holder(read_holder(self.path))}. "
                        "Wait for it to finish. If that process no longer exists, the owner can run: "
                        "doctor --break-lock --reason <their words> --apply")
                time.sleep(0.05)
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(record)
            self.held = True
            return self

    def __exit__(self, *exc):
        if self.held:
            holder = read_holder(self.path)
            if holder and holder.get("token") == self.token:
                try:
                    self.path.unlink()
                except FileNotFoundError:
                    pass
            self.held = False
        return False


def ledger_copy(entry: dict) -> bool:
    cmd = entry.get("cmd")
    if cmd in ("session-start", "session-end"):
        return True
    if cmd == "next":
        return entry.get("platform") in META_PLATFORMS
    if cmd == "record":
        return entry.get("platform") in META_PLATFORMS and (
            entry.get("result") in ("uploaded", "error") or (entry.get("block") or {}).get("kind") in LOGIN_BLOCKS)
    if cmd == "reconcile":
        return entry.get("platform") in META_PLATFORMS
    if cmd == "unblock":
        return entry.get("kind") in LOGIN_BLOCKS
    return False


def legacy_meta_entries(entries: list) -> list:
    return [e for e in entries if "schema" not in e and e.get("cmd") not in ("session-start", "session-end")
            and (ledger_copy(e) or (e.get("cmd") == "unblock" and not e.get("kind")))]


def migrated_count(ledger_entries: list, log: Path) -> int:
    return max((e.get("count", 0) for e in ledger_entries
                if e.get("cmd") == "migrated" and e.get("log") == str(log)), default=0)


def newest_schema(entries: list) -> int:
    return max((e.get("schema", 1) for e in entries if isinstance(e.get("schema", 1), int)), default=1)


def control_path(root: Path) -> Path:
    return Path(root) / "control.jsonl"


def append_control(root: Path, entry: dict) -> None:
    path = control_path(root)
    data = path.read_bytes() if path.exists() else b""
    lead = "\n" if data and not data.endswith(b"\n") else ""
    with path.open("a", encoding="utf-8") as fh:
        fh.write(lead + json.dumps(entry, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def paused(root: Path) -> Optional[dict]:
    path = control_path(root)
    if not path.exists():
        return None
    current = None
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            current = {"ts": "unknown", "reason": f"line {number} of {path} cannot be read, so the planner treats it "
                                                  "as a pause; the owner can check the file and resume"}
            continue
        if entry.get("cmd") == "pause":
            current = entry
        elif entry.get("cmd") == "resume":
            current = None
    return current
