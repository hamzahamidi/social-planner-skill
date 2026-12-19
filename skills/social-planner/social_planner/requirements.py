import json
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

FOLDER = Path(__file__).resolve().parent / "data" / "requirements"
LABELS = ("official", "provider", "observed", "policy", "unverified")
SEVERITIES = ("error", "warning")
PATHS = ("api", "web", "app", "any")
STALE_AFTER = timedelta(days=180)
REQUIRED = ("id", "platform", "path", "rule", "label", "source", "verified", "severity", "configurable")


class RegistryError(ValueError):
    pass


@dataclass(frozen=True)
class Requirement:
    id: str
    platform: str
    kind: Optional[str]
    path: str
    rule: str
    value: Any
    unit: Optional[str]
    label: str
    source: str
    verified: date
    severity: str
    configurable: bool
    check: Optional[str] = None
    conditions: Optional[str] = None
    note: Optional[str] = None
    fallback: bool = False

    def cite(self) -> str:
        return f"{self.id}, {self.label}, {self.path} path"

    @property
    def blocks_web(self) -> bool:
        return self.severity == "error" and self.path in ("web", "any")


def _entry(raw, where, providers):
    missing = [k for k in REQUIRED if k not in raw]
    if missing:
        raise RegistryError(f"{where}: missing {', '.join(missing)}")
    if raw["label"] not in LABELS:
        raise RegistryError(f"{where}: label must be one of {', '.join(LABELS)}")
    if raw["severity"] not in SEVERITIES:
        raise RegistryError(f"{where}: severity must be error or warning")
    if raw["path"] not in PATHS and not providers:
        raise RegistryError(f"{where}: path must be one of {', '.join(PATHS)}")
    if raw["label"] == "unverified" and raw["severity"] == "error":
        raise RegistryError(f"{where}: an unverified entry can only warn")
    if not str(raw["source"]).strip():
        raise RegistryError(f"{where}: source is empty")
    try:
        verified = date.fromisoformat(raw["verified"])
    except (TypeError, ValueError):
        raise RegistryError(f"{where}: verified must be a YYYY-MM-DD date")
    known = set(Requirement.__dataclass_fields__)
    extra = set(raw) - known
    if extra:
        raise RegistryError(f"{where}: unknown fields {', '.join(sorted(extra))}")
    return Requirement(**dict(raw, verified=verified, kind=raw.get("kind"), value=raw.get("value"), unit=raw.get("unit")))


def load(folder: Path = FOLDER) -> list:
    entries, seen = [], set()
    for path in sorted(Path(folder).glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RegistryError(f"{path.name}: {exc}")
        for n, item in enumerate(raw.get("entries", [])):
            entry = _entry(item, f"{path.name} entry {n}", providers=path.stem == "providers")
            if entry.id in seen:
                raise RegistryError(f"{path.name}: duplicate id {entry.id}")
            seen.add(entry.id)
            entries.append(entry)
    return entries


@lru_cache(maxsize=1)
def registry() -> tuple:
    return tuple(load())


def by_check(check: str) -> list:
    return [e for e in registry() if e.check == check]


def find(check: str, platform: str, kind: Optional[str] = None) -> Optional[Requirement]:
    for entry in by_check(check):
        if entry.platform in (platform, "meta" if platform in ("facebook", "instagram") else None) and (
                entry.kind is None or entry.kind == kind):
            return entry
    return None


def duration_defaults() -> dict:
    limits = {}
    for entry in by_check("duration_limit"):
        limits.setdefault(entry.platform, {})[entry.kind] = entry.value
        if entry.fallback:
            limits.setdefault("*", {})[entry.kind] = entry.value
    return limits


def duration_entry(platform: str, kind: str, value) -> Optional[Requirement]:
    for entry in by_check("duration_limit"):
        if entry.kind == kind and entry.value == value and (entry.platform == platform or entry.fallback):
            return entry
    return None


def stale(today: date, entries=None) -> list:
    return [e for e in (entries if entries is not None else registry()) if today - e.verified > STALE_AFTER]
