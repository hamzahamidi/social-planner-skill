import json
import statistics
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Optional

from . import metrics
from .lifecycle import SUBMITTED, item_state
from .requirements import RegistryError, _cell, _link
from .timeutil import iso

FOLDER = Path(__file__).resolve().parent / "data" / "strategy"
LABELS = ("official", "source-code", "study")
STALE_AFTER = timedelta(days=90)
PER = 1000


@dataclass(frozen=True)
class Signal:
    id: str
    platform: str
    signal: str
    do: str
    label: str
    source: str
    verified: date
    kinds: Optional[tuple] = None
    test: Optional[str] = None
    metric: Optional[str] = None
    per: Optional[str] = None

    def applies(self, kind) -> bool:
        return kind != "story" and (self.kinds is None or kind in self.kinds)

    @property
    def measure(self) -> str:
        return f"{self.metric} per {PER:,} {self.per}" if self.per else self.metric


@dataclass(frozen=True)
class Platform:
    name: str
    read_from: str
    signals: tuple


def _signal(raw, where) -> Signal:
    fields = Signal.__dataclass_fields__
    missing = [k for k in ("id", "platform", "signal", "do", "label", "source", "verified") if not raw.get(k)]
    extra = sorted(set(raw) - set(fields))
    if missing or extra:
        raise RegistryError(f"{where}: " + "; ".join(
            ([f"missing {', '.join(missing)}"] if missing else []) + ([f"unknown fields {', '.join(extra)}"] if extra else [])))
    if raw["label"] not in LABELS:
        raise RegistryError(f"{where}: label must be one of {', '.join(LABELS)}")
    if not raw["source"].startswith("https://"):
        raise RegistryError(f"{where}: source must be a link")
    known = metrics.dictionary()["metrics"]
    for name in (raw.get("metric"), raw.get("per")):
        if name and name not in known:
            raise RegistryError(f"{where}: unknown metric {name}")
    try:
        verified = date.fromisoformat(raw["verified"])
    except (TypeError, ValueError):
        raise RegistryError(f"{where}: verified must be a YYYY-MM-DD date")
    return Signal(**dict(raw, verified=verified, kinds=tuple(raw["kinds"]) if raw.get("kinds") else None))


def load(folder: Path = FOLDER) -> dict:
    out, seen = {}, set()
    files = sorted(Path(folder).glob("*.json"))
    if not files:
        raise RegistryError(f"no strategy registry in {folder}; reinstall the skill with its data folder")
    for path in files:
        raw = json.loads(path.read_text(encoding="utf-8"))
        signals = tuple(_signal(entry, f"{path.name} entry {n}") for n, entry in enumerate(raw["entries"]))
        for s in signals:
            if s.id in seen or s.platform != path.stem:
                raise RegistryError(f"{path.name}: {s.id} is a duplicate or belongs to another platform")
            seen.add(s.id)
        out[path.stem] = Platform(path.stem, raw["read_from"], signals)
    return out


@lru_cache(maxsize=1)
def registry() -> dict:
    return load()


def _values(tables, metric, platform, kind) -> dict:
    for table in tables(metric)["tables"]:
        if (table["platform"], table["kind"], table["definition"]) == (
                platform, kind, metrics.definition(platform, metric)):
            return {c["item"]: c["value"] for c in table["cells"]}
    return {}


def _own(signal, tables, platform, kind, views, minimum) -> dict:
    values = _values(tables, signal.metric, platform, kind)
    if signal.per:
        base = _values(tables, signal.per, platform, kind)
        values = {k: v * PER / base[k] for k, v in values.items() if base.get(k)}
    out = {"measure": signal.measure, "n": len(values),
           "median": statistics.median(values.values()) if values else None, "top": None, "bottom": None}
    ranked = sorted((k for k in values if k in views), key=lambda k: (views[k], k))
    half = len(ranked) // 2
    if half >= minimum:
        out["bottom"] = statistics.median(values[k] for k in ranked[:half])
        out["top"] = statistics.median(values[k] for k in ranked[-half:])
    return out


def _next(signals, views, minimum, windows, window) -> dict:
    measured = [s for s in signals if s["own"]]
    if len(views) < minimum:
        fuller = max((w for w in windows if w != window), key=lambda w: windows[w], default=None)
        hint = (f" {windows[fuller]} posts have a {metrics.label(fuller)} reading: try --window {fuller}."
                if fuller and windows[fuller] >= minimum else "")
        return {"step": "read", "signal": None,
                "text": f"Read results for more posts: {len(views)} of the {minimum} needed.{hint}"}
    unread = [s for s in measured if s["own"]["n"] < minimum]
    if unread:
        return {"step": "read", "signal": unread[0]["id"],
                "text": f"Read {unread[0]['own']['measure']} for more posts: {unread[0]['own']['n']} of the "
                        f"{minimum} needed."}
    split = [s for s in measured if s["own"]["top"] is not None and s["own"]["top"] > s["own"]["bottom"] and s["test"]]
    if split:
        best = max(split, key=lambda s: (s["own"]["top"] - s["own"]["bottom"]) / s["own"]["top"])
        return {"step": "test", "signal": best["id"],
                "text": f"Your most viewed half also has more {best['own']['measure']}. Test it: {best['test']}."}
    first = next((s for s in signals if s["test"]), None)
    if first is None:
        return {"step": "none", "signal": None, "text": "No test is listed for this kind of post."}
    return {"step": "test", "signal": first["id"],
            "text": f"No signal separates your best posts yet. Start with the first one listed: {first['test']}."}


def build(manifest, state, entries, now, platform=None, window="7d", minimum=5) -> list:
    known = registry()
    cache = {}

    def tables(metric, at=window):
        if (metric, at) not in cache:
            cache[metric, at] = metrics.report(manifest, state, entries, at, now, metric=metric)
        return cache[metric, at]

    names = [platform] if platform else sorted(
        {it.platform for it in manifest.items} | {r["platform"] for r in metrics.rows(entries)})
    compared = metrics.suggest(manifest, state, entries, now, window=window, minimum=minimum)
    out = []
    for name in names:
        if name not in known:
            continue
        info = known[name]
        kinds = {t["kind"] for t in tables("views")["tables"] if t["platform"] == name}
        kinds |= {it.kind for it in manifest.items if it.platform == name}
        formats, blocks = {}, []
        for kind in sorted(kinds - {"story"}):
            views = _values(tables, "views", name, kind)
            if views:
                formats[kind] = metrics._summary(views.values())
            signals = []
            for s in info.signals:
                if s.applies(kind):
                    signals.append({"id": s.id, "test": s.test,
                                    "own": _own(s, tables, name, kind, views, minimum) if s.metric else None})
            windows = {w: len(_values(lambda m, at=w: tables(m, at), "views", name, kind)) for w in metrics.WINDOWS}
            blocks.append({"kind": kind, "views": formats.get(kind), "signals": signals,
                           "next": _next(signals, views, minimum, windows, window)})
        out.append({"platform": name, "read_from": info.read_from, "window": window, "formats": formats,
                    "kinds": blocks,
                    "signals": [dict(vars(s), verified=str(s.verified), measure=s.measure,
                                     stale=now.date() - s.verified > STALE_AFTER) for s in info.signals
                                if not blocks or any(s.applies(b["kind"]) for b in blocks)],
                    "due": _due(manifest, state, tables, name, window, now),
                    "comparisons": [c["text"] for c in compared
                                    if c["platform"] == name and c["kind"] == "comparison"]})
    return out


def _due(manifest, state, tables, platform, window, now) -> list:
    low, high = metrics.window_bounds(window)
    read = {c["item"] for t in tables("views")["tables"] if t["platform"] == platform for c in t["cells"]}
    out = []
    for it in manifest.items:
        if it.platform != platform or it.is_story or it.id in read or item_state(state, it.id) not in SUBMITTED:
            continue
        opens, closes = it.scheduled + timedelta(hours=low), it.scheduled + timedelta(hours=high)
        if closes > now:
            out.append({"item": it.id, "from": iso(opens), "to": iso(closes), "now": opens <= now})
    return sorted(out, key=lambda d: (d["to"], d["item"]))


def _yours(kind, own) -> str:
    if not own["n"]:
        return f"{kind} not read yet"
    halves = ("" if own["top"] is None else f", most viewed half {metrics._fmt(own['top'])}, least viewed half "
              f"{metrics._fmt(own['bottom'])}")
    return f"{kind} median {metrics._fmt(own['median'])} (n = {own['n']}{halves})"


def text(result, minimum) -> str:
    lines = []
    for p in result:
        at = metrics.label(p["window"])
        lines += [p["platform"].upper()]
        for block in p["kinds"]:
            v = block["views"]
            lines.append(f"  {block['kind']}: " + (
                f"{at} views median {metrics._fmt(v['median'])}, range {metrics._fmt(v['min'])} to "
                f"{metrics._fmt(v['max'])}, n = {v['n']}" if v else f"no {at} views read yet"))
            lines.append(f"    Next: {block['next']['text']}")
        lines += [f"  {c}" for c in p["comparisons"]]
        ready = [d for d in p["due"] if d["now"]]
        later = [d for d in p["due"] if not d["now"]]
        if ready:
            lines.append(f"  Read now for {at}: " + ", ".join(f"{d['item']} (until {d['to'][:16]})" for d in ready))
        if later:
            lines.append(f"  Next {at} readings: " + ", ".join(
                f"{d['item']} ({d['from'][:16]} to {d['to'][:16]})" for d in later[:3])
                + (f", and {len(later) - 3} more" if len(later) > 3 else ""))
        lines += [f"  Read from: {p['read_from']}", "  What counts:"]
        for s in p["signals"]:
            old = ", old: check the source again" if s["stale"] else ""
            only = f"{', '.join(s['kinds'])}: " if s["kinds"] else ""
            lines += [f"  - {only}{s['signal']} [{s['label']}, read {s['verified']}{old}]", f"    Do: {s['do']}"]
            own = [_yours(b["kind"], x["own"]) for b in p["kinds"] for x in b["signals"]
                   if x["id"] == s["id"] and x["own"]]
            if own:
                lines.append(f"    Yours, {s['measure']}: " + "; ".join(own))
        lines.append("")
    if not result:
        lines += ["No platform to report: the manifest has no items and no metrics are stored. "
                  "Name one with --platform.", ""]
    lines.append(f"Halves are compared from {2 * minimum} posts. They show what happened together, not what caused it. "
                 "Labels and sources cover what counts; each \"Do\" and test is advice. The owner decides the strategy.")
    return "\n".join(lines)


def markdown(platforms=None) -> str:
    lines = ["# What each platform ranks on", "",
             "Generated by `planner.py strategy --markdown` from `social_planner/data/strategy/`. "
             "Edit the JSON, not this file.", "",
             "`official` is the platform's own page, `source-code` is code the platform published, and `study` is a "
             "third party's analysis of many accounts, which shows what happened together and not what caused it. The label and the source cover the What counts column only. What to do is this project's advice.", ""]
    for name, info in sorted((platforms or registry()).items()):
        lines += [f"## {name}", "", f"Read results from: {info.read_from}.", "",
                  "| Id | Posts | What counts | What to do | Metric | Label | Read | Source |",
                  "|---|---|---|---|---|---|---|---|"]
        for s in info.signals:
            lines.append(f"| `{s.id}` | {', '.join(s.kinds) if s.kinds else 'all'} | {_cell(s.signal)} | {_cell(s.do)} "
                         f"| {s.measure or 'none shown'} | {s.label} | {s.verified} | {_link(s.source)} |")
        lines.append("")
    return "\n".join(lines)
