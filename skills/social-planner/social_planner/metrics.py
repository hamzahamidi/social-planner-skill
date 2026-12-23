import csv
import hashlib
import io
import json
import re
import statistics
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from .captions import normalise
from .lifecycle import SUBMITTED, item_state
from .log import read_log
from .timeutil import iso, parse_local

DATA = Path(__file__).parent / "data" / "metrics"
WINDOWS = {"24h": 24.0, "7d": 168.0, "30d": 720.0}
TOLERANCE = 0.10
BY = ("topic", "language", "group", "kind")
PUBLISH_GAP_H = 1.0
DATE_UNCERTAINTY_H = 24.0


class MetricsError(Exception):
    def __init__(self, problems):
        super().__init__("; ".join(problems))
        self.problems = list(problems)


def dictionary() -> dict:
    return json.loads((DATA / "definitions.json").read_text(encoding="utf-8"))


def source_map(name: str) -> dict:
    path = DATA / "sources" / f"{name}.json"
    if not path.is_file() and name.endswith(".json") and Path(name).is_file():
        path = Path(name)
    if not path.is_file():
        known = sorted(p.stem for p in (DATA / "sources").glob("*.json"))
        raise MetricsError([f"unknown source {name}; known sources: {', '.join(known)}, or a path to a map file"])
    smap = json.loads(path.read_text(encoding="utf-8"))
    smap.setdefault("name", path.stem)
    return smap


def definition(platform: str, metric: str) -> str:
    listed = dictionary()["definitions"].get(f"{platform}.{metric}")
    return listed["id"] if listed else f"{platform}.{metric}.v1"


def metrics_path(manifest) -> Path:
    return manifest.path.parent / "metrics.jsonl"


def experiments_path(manifest) -> Path:
    return manifest.path.parent / "experiments.jsonl"


def window_bounds(window: str):
    hours = WINDOWS[window]
    return hours * (1 - TOLERANCE), hours * (1 + TOLERANCE)


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(manifest) -> list:
    path = metrics_path(manifest)
    return read_log(path) if path.exists() else []


def excluded(entries) -> set:
    return {e["import"] for e in entries if e.get("cmd") == "exclude"}


def rows(entries, include_excluded=False) -> list:
    out = excluded(entries)
    return [e for e in entries if e.get("cmd") == "metric" and (include_excluded or e.get("import") not in out)]


_PLAIN = re.compile(r"^-?\d+(\.\d+)?$")
_GROUPED = re.compile(r"^-?\d{1,3}(,\d{3})+(\.\d+)?$")
_CLOCK = re.compile(r"^\d+(:\d{2}){1,2}$")


def _number(text, unit="count"):
    raw = (text or "").strip().replace("\u202f", "").replace("\u00a0", "")
    if raw in ("", "-", "--", "n/a", "N/A"):
        return None
    if _CLOCK.match(raw):
        seconds = 0.0
        for part in raw.split(":"):
            seconds = seconds * 60 + float(part)
        return seconds
    body = raw[:-1].strip() if raw.endswith("%") else raw
    if _GROUPED.match(body):
        body = body.replace(",", "")
    elif not _PLAIN.match(body):
        raise MetricsError([f"{raw!r} is not an exact number (expected 1234, 1,234 or 12.5); "
                            "export exact values, not rounded ones such as 1.2K"])
    value = float(body) if "." in body else int(body)
    if unit == "count" and isinstance(value, float):
        raise MetricsError([f"{raw!r} is a count with a fraction: the export may use another number format"])
    return value


def _unit(metric):
    return dictionary()["metrics"].get(metric, {}).get("unit", "count")


def _published(text, formats, tz):
    text = (text or "").strip()
    if not text:
        return None, None
    try:
        parsed = parse_local(text, tz)
        return parsed, "time" if (":" in text) else "date"
    except ValueError:
        pass
    for fmt in formats:
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        precision = "date" if not any(c in fmt for c in ("%H", "%I")) else "time"
        return parsed.replace(tzinfo=tz), precision
    raise MetricsError([f"publish time {text!r} matches none of {', '.join(formats)}"])


@dataclass
class Parsed:
    platform: str
    platform_id: Optional[str]
    caption: Optional[str]
    title: Optional[str]
    kind: Optional[str]
    published_at: Optional[datetime]
    precision: Optional[str]
    metrics: dict
    cells: Optional[dict] = None


def parse_file(path: Path, smap: dict, tz, platform: Optional[str] = None):
    path = Path(path)
    if smap["format"] == "csv":
        return _parse_csv(path, smap, tz), None
    return _parse_json(path, tz, platform)


def _parse_csv(path, smap, tz) -> list:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        text = fh.read()
    reader = csv.DictReader(io.StringIO(text, newline=""))
    headers = reader.fieldnames or []
    cols = smap["columns"]
    if cols["platform_id"] not in headers:
        raise MetricsError([f"{path}: no {cols['platform_id']!r} column; the {smap['name']} map expects "
                            f"{', '.join(list(cols.values()) + list(smap['metrics']))}"])
    if not any(h in headers for h in smap["metrics"]):
        raise MetricsError([f"{path}: none of the metric columns of the {smap['name']} map is in the file "
                            f"({', '.join(smap['metrics'])}); the file has {', '.join(headers)}"])
    known = set(cols.values()) | set(smap["metrics"])
    out = []
    for line in reader:
        if any(line.get(col) in values for col, values in smap.get("skip_rows", {}).items()):
            continue
        published, precision = _published(line.get(cols.get("published_at", "")), smap.get("time_formats", []), tz)
        kind_text = line.get(cols.get("kind", ""), "") or ""
        kind = smap.get("kinds", {}).get(kind_text.strip()) if kind_text else None
        values, cells = {}, {}
        for header, metric in smap["metrics"].items():
            if header in headers:
                values[metric] = _number(line.get(header), _unit(metric))
                cells[metric] = line.get(header)
        for header in headers:
            if header not in known and header:
                values[f"raw:{header}"] = line.get(header)
        parsed = Parsed(smap["platform"], (line.get(cols["platform_id"]) or "").strip() or None,
                        line.get(cols.get("caption", "")), line.get(cols.get("title", "")), kind,
                        published, precision, values)
        parsed.cells = cells
        out.append(parsed)
    return out


def coverage(path, smap) -> dict:
    if smap["format"] != "csv":
        return {"missing": [], "raw": []}
    with Path(path).open(encoding="utf-8-sig", newline="") as fh:
        headers = next(csv.reader(fh), [])
    wanted = list(smap["columns"].values()) + list(smap["metrics"])
    known = set(wanted)
    found = {metric for header, metric in smap["metrics"].items() if header in headers}
    return {"missing": [c for c in wanted if c not in headers and smap["metrics"].get(c) not in found], "raw": [h for h in headers if h and h not in known]}


def _parse_json(path, tz, platform):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise MetricsError([f"{path}: invalid JSON at line {exc.lineno}: {exc.msg}"])
    problems = [f"{path}: missing {k}" for k in ("platform", "observed_at", "rows") if k not in data]
    if problems:
        raise MetricsError(problems)
    zero_unknown = bool(data.get("zero_means_unknown"))
    out = []
    for n, row in enumerate(data["rows"], 1):
        if not isinstance(row.get("metrics"), dict):
            raise MetricsError([f"{path}: row {n} has no metrics object"])
        published = parse_local(row["published_at"], tz) if row.get("published_at") else None
        precision = None if published is None else ("time" if ":" in row["published_at"] else "date")
        values = {}
        for name, value in row["metrics"].items():
            values[name] = None if (zero_unknown and value == 0) else value
        out.append(Parsed(data["platform"], row.get("platform_id"), row.get("caption"), row.get("title"),
                          row.get("kind"), published, precision, values))
    meta = {"observed_at": parse_local(data["observed_at"], tz), "source": data.get("source", "observed-json"),
            "zero_means_unknown": zero_unknown}
    return out, meta


def match_item(manifest, state, parsed: Parsed):
    on_platform = [it for it in manifest.items if it.platform == parsed.platform]
    if parsed.platform_id:
        hits = [it for it in on_platform if parsed.platform_id in state.platform_ids.get(it.id, [])]
        if len(hits) == 1:
            return hits[0], "platform_id"
    for field, text in (("caption", parsed.caption), ("title", parsed.title)):
        if not text or not text.strip():
            continue
        wanted = normalise(text)
        hits = [it for it in on_platform if normalise((it.caption if field == "caption" else it.title) or "") == wanted]
        if len(hits) == 1:
            return hits[0], field
    return None, None


def build_rows(manifest, state, parsed_rows, observed_at, source, source_file, import_id, warnings=None) -> list:
    warnings = [] if warnings is None else warnings
    out = []
    for parsed in parsed_rows:
        item, how = match_item(manifest, state, parsed)
        published = parsed.published_at
        precision = parsed.precision
        if item is not None and published is not None and precision == "time":
            gap = abs((published - item.scheduled).total_seconds()) / 3600
            if gap > PUBLISH_GAP_H:
                warnings.append(f"{item.id}: the source says it went live {iso(published)}, the manifest says "
                                f"{iso(item.scheduled)}; check the export's date format and time zone")
        if item is not None and (published is None or precision == "date") and item.scheduled <= observed_at:
            published, precision = item.scheduled, "manifest"
        for metric, value in sorted(parsed.metrics.items()):
            row = {"cmd": "metric", "item": item.id if item else None, "platform": parsed.platform,
                   "platform_id": parsed.platform_id, "kind": item.kind if item else parsed.kind,
                   "metric": metric, "value": value, "observed_at": iso(observed_at),
                   "published_at": iso(published) if published else None,
                   "published_from": precision, "age_h": None, "source": source, "source_file": str(source_file),
                   "definition": None if metric.startswith("raw:") else definition(parsed.platform, metric),
                   "import": import_id, "matched_by": how}
            if published is not None:
                row["age_h"] = round((observed_at - published).total_seconds() / 3600, 1)
            if value is None:
                row["reason"] = "not shown in the source"
            if parsed.cells and metric in parsed.cells:
                row["cell"] = parsed.cells[metric]
            out.append(row)
    return out


def import_id_for(now, entries) -> str:
    stem = f"imp_{now:%Y%m%d}"
    taken = {e["import"] for e in entries if e.get("cmd") == "import"}
    n = 1
    while f"{stem}_{n}" in taken:
        n += 1
    return f"{stem}_{n}"


def row_problems(row) -> list:
    problems = []
    for key in ("platform", "metric", "observed_at", "source"):
        if not row.get(key):
            problems.append(f"missing {key}")
    if row.get("value") is None and not row.get("reason"):
        problems.append("a null value needs a reason")
    return problems


def comparable(row) -> bool:
    return (row.get("value") is not None and row.get("age_h") is not None and row.get("definition")
            and not row["metric"].startswith("raw:") and isinstance(row["value"], (int, float)))


def in_window(rows_for_item, window: str):
    low, high = window_bounds(window)
    target = WINDOWS[window]
    slack = target * TOLERANCE
    hits = [r for r in rows_for_item if low <= r["age_h"] <= high
            and (r.get("published_from") != "date" or DATE_UNCERTAINTY_H <= slack)]
    if not hits:
        return None
    return min(hits, key=lambda r: (abs(r["age_h"] - target), r["observed_at"]))


def _attribute(manifest, row, by):
    if by == "kind":
        return row.get("kind") or "unknown"
    if row.get("item") is None:
        return "unmatched"
    value = getattr(manifest.by_id(row["item"]), by, None)
    return value or "none"


def _summary(values) -> dict:
    values = sorted(values)
    return {"n": len(values), "median": statistics.median(values), "min": values[0], "max": values[-1]}


def report(manifest, state, entries, window, now, by=None, platform=None, metric="views") -> dict:
    if by == "platform":
        raise MetricsError(["platforms count differently; report them side by side with --platform, "
                            "never grouped into one number"])
    if by is not None and by not in BY:
        raise MetricsError([f"--by must be one of {', '.join(BY)}"])
    usable = [r for r in rows(entries) if comparable(r) and r["metric"] == metric
              and (platform is None or r["platform"] == platform)]
    keyed = {}
    for r in usable:
        keyed.setdefault((r["platform"], r.get("kind") or "unknown", r["definition"]), {}) \
             .setdefault(r.get("item") or f"id:{r.get('platform_id')}", []).append(r)
    for it in manifest.items:
        if (platform is None or it.platform == platform) and item_state(state, it.id) in SUBMITTED:
            keyed.setdefault((it.platform, it.kind, definition(it.platform, metric)), {})
    tables = []
    for (plat, kind, defn), per_item in sorted(keyed.items()):
        groups = {}
        cells = []
        for key, item_rows in sorted(per_item.items()):
            chosen = in_window(item_rows, window)
            if chosen is None:
                continue
            label = _attribute(manifest, chosen, by) if by else "all"
            groups.setdefault(label, []).append(chosen["value"])
            cells.append({"item": key, "value": chosen["value"], "age_h": chosen["age_h"], "group": label})
        missing = _missing(manifest, state, per_item, plat, kind, window, now)
        tables.append({"platform": plat, "kind": kind, "definition": defn, "metric": metric, "window": window,
                       "groups": {g: _summary(v) for g, v in sorted(groups.items())},
                       "cells": cells, "missing": missing})
    return {"window": window, "metric": metric, "by": by, "tables": tables}


def _missing(manifest, state, per_item, platform, kind, window, now) -> list:
    _, high = window_bounds(window)
    out = []
    for it in manifest.items:
        if it.platform != platform or it.kind != kind:
            continue
        if (now - it.scheduled).total_seconds() / 3600 < high:
            continue
        if it.id in per_item and in_window(per_item[it.id], window):
            continue
        if it.id in per_item or item_state(state, it.id) in SUBMITTED:
            out.append(it.id)
    for key, item_rows in per_item.items():
        if key.startswith("id:") and in_window(item_rows, window) is None:
            out.append(key)
    return sorted(out)


def report_text(result) -> str:
    lines = [f"{result['metric']} at {label(result['window'])} (observations within 10 % of the window; "
             "no value is estimated)"]
    if not result["tables"]:
        lines.append("No comparable observations. Import metrics with: metrics import FILE --source NAME --apply")
    for table in result["tables"]:
        lines.append(f"{table['platform']} {table['kind']} ({table['definition']}):")
        if not table["groups"]:
            lines.append("  no observation in this window")
        for group, s in table["groups"].items():
            lines.append(f"  {group}: median {_fmt(s['median'])}, range {_fmt(s['min'])} to {_fmt(s['max'])}, "
                         f"n = {s['n']}")
        if table["missing"]:
            lines.append(f"  not observed in this window: {len(table['missing'])} ({', '.join(table['missing'])})")
    return "\n".join(lines)


def label(window) -> str:
    return window.replace("d", " d").replace("h", " h")


def _fmt(value) -> str:
    if isinstance(value, float) and not value.is_integer():
        return f"{value:,.1f}"
    return f"{int(value):,}"


def check(manifest, entries) -> dict:
    live = rows(entries)
    seen = {}
    conflicts = []
    for r in live:
        key = (r["platform"], r.get("platform_id") or r.get("item"), r["metric"], r["observed_at"])
        if key in seen and seen[key] != r.get("value"):
            conflicts.append(f"{key[1]} {key[2]} at {key[3]}: {seen[key]} and {r.get('value')}")
        seen.setdefault(key, r.get("value"))
    return {
        "rows": len(live),
        "no_published_at": sorted({r.get("platform_id") or "?" for r in live if r.get("published_at") is None}),
        "unmatched": sorted({r.get("platform_id") or "?" for r in live if r.get("item") is None}),
        "raw_metrics": sorted({r["metric"] for r in live if r["metric"].startswith("raw:")}),
        "null_values": sum(1 for r in live if r.get("value") is None),
        "conflicts": conflicts,
        "excluded_imports": sorted(excluded(entries)),
    }


def sample_rows(candidates, size):
    return sorted(candidates, key=lambda r: hashlib.sha256(
        f"{r.get('platform_id')}|{r['metric']}".encode("utf-8")).hexdigest())[:size]


def accuracy(manifest, state, entries, import_id, size, tz) -> dict:
    imports = {e["import"]: e for e in entries if e.get("cmd") == "import"}
    if import_id not in imports:
        raise MetricsError([f"no import {import_id}; imports: {', '.join(sorted(imports)) or 'none'}"])
    imp = imports[import_id]
    path = Path(imp["file"])
    if not path.exists():
        raise MetricsError([f"{path} is gone; the import cannot be checked"])
    if sha256(path) != imp["sha256"]:
        raise MetricsError([f"{path} changed since {import_id}; it no longer is the source of that import"])
    smap = source_map(imp["source_map"])
    parsed, meta = parse_file(path, smap, tz, imp.get("platform"))
    observed = datetime.fromisoformat(imp["observed_at"])
    again = build_rows(manifest, state, parsed, observed, imp["source"], path, import_id)
    source_values = {(r.get("platform_id"), r["metric"]): r.get("value") for r in again}
    stored = [r for r in entries if r.get("cmd") == "metric" and r.get("import") == import_id
              and not r["metric"].startswith("raw:")]
    picked = sample_rows(stored, size)
    sampled = [{"platform_id": r.get("platform_id"), "metric": r["metric"], "stored": r.get("value"),
                "source": source_values.get((r.get("platform_id"), r["metric"])), "cell": r.get("cell")}
               for r in picked]
    mismatches = [f"{r.get('platform_id')} {r['metric']}: stored {r.get('value')}, source "
                  f"{source_values.get((r.get('platform_id'), r['metric']))}"
                  for r in picked if source_values.get((r.get("platform_id"), r["metric"]), object()) != r.get("value")]
    return {"import": import_id, "sampled": len(picked), "matched": len(picked) - len(mismatches),
            "mismatches": mismatches, "rows": sampled}


def suggest(manifest, state, entries, now, metric="views", window="7d", minimum=5) -> list:
    out = []
    for by in ("language", "topic"):
        result = report(manifest, state, entries, window, now, by=by, metric=metric)
        for table in result["tables"]:
            groups = {g: s for g, s in table["groups"].items() if g not in ("none", "unmatched")}
            enough = {g: s for g, s in groups.items() if s["n"] >= minimum}
            if len(enough) >= 2:
                ranked = sorted(enough.items(), key=lambda kv: (-kv[1]["median"], kv[0]))
                parts = [f"{g} had a {label(window)} median of {_fmt(s['median'])} {metric} over {s['n']} posts"
                         for g, s in ranked]
                out.append({"kind": "comparison", "platform": table["platform"], "by": by,
                            "text": f"{table['platform']} {table['kind']} by {by}: " + "; ".join(parts)
                                    + ". Observational: other things changed too. The owner decides the mix.",
                            "evidence": {g: [c["item"] for c in table["cells"] if c["group"] == g] for g in enough}})
            elif len(groups) >= 2:
                small = ", ".join(f"{g} n = {s['n']}" for g, s in sorted(groups.items()))
                out.append({"kind": "too_few", "platform": table["platform"], "by": by,
                            "text": f"{table['platform']} {table['kind']} by {by}: not enough posts to tell "
                                    f"({small}; at least {minimum} each)"})
    coverage = report(manifest, state, entries, window, now, metric=metric)
    for table in coverage["tables"]:
        seen = sum(s["n"] for s in table["groups"].values())
        if table["missing"]:
            total = seen + len(table["missing"])
            out.append({"kind": "coverage", "platform": table["platform"],
                        "text": f"No {label(window)} observation for {len(table['missing'])} of {total} "
                                f"{table['platform']} {table['kind']} posts. Read the platform's analytics for "
                                "those before comparing.", "items": table["missing"]})
    return out
