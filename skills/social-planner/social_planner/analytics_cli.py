import json
from pathlib import Path

from . import experiments, links, metrics, strategy
from .gate import Refusal
from .log import append, read_log, stamp
from .metrics import MetricsError
from .timeutil import iso, parse_local

EFFECTS = {"metrics": "write", "experiment": "write", "links": "write", "strategy": "read"}


def add_parsers(sub, common):
    p = sub.add_parser("metrics", parents=[common], help="import, check and compare post metrics at equal ages")
    acts = p.add_subparsers(dest="action", required=True)
    a = acts.add_parser("import", parents=[common], help="read a CSV export or an observed metrics file")
    a.add_argument("file")
    a.add_argument("--source", required=True, help="a source map name, such as youtube-studio-csv")
    a.add_argument("--observed-at", help="when the export was taken; required for CSV exports")
    a = acts.add_parser("add", parents=[common], help="enter one value by hand")
    a.add_argument("item")
    a.add_argument("--metric", required=True)
    a.add_argument("--value", help="the number; leave out with --reason when the platform shows none")
    a.add_argument("--reason", help="why there is no value")
    a.add_argument("--at", required=True, help="when the value was read")
    a.add_argument("--published-at", help="when the post went live, if not the manifest time")
    a = acts.add_parser("report", parents=[common], help="one table per platform and kind at one age")
    a.add_argument("--window", choices=list(metrics.WINDOWS), default="7d")
    a.add_argument("--by", help="topic, language, group or kind")
    a.add_argument("--platform")
    a.add_argument("--metric", default="views")
    a = acts.add_parser("check", parents=[common], help="data problems, or an import compared with its source")
    a.add_argument("--import", dest="import_id", help="re-read this import's file and compare a sample")
    a.add_argument("--sample", type=int, default=20)
    a = acts.add_parser("suggest", parents=[common], help="what the numbers suggest, with their samples")
    a.add_argument("--window", choices=list(metrics.WINDOWS), default="7d")
    a.add_argument("--metric", default="views")
    a.add_argument("--min", type=int, default=5, dest="minimum", help="posts needed in each group")
    a = acts.add_parser("exclude", parents=[common], help="leave a whole import out of every report")
    a.add_argument("import_id")
    a.add_argument("--reason", required=True)
    p = sub.add_parser("strategy", parents=[common],
                       help="what each platform ranks on, your own numbers for it, and what to test next")
    p.add_argument("--platform", choices=sorted(strategy.registry()))
    p.add_argument("--window", choices=list(metrics.WINDOWS), default="7d")
    p.add_argument("--min", type=int, default=5, dest="minimum", help="posts needed before a number is compared")
    p.add_argument("--markdown", action="store_true", help="print the registry as Markdown tables")
    p = sub.add_parser("experiment", parents=[common], help="write a hypothesis before its results exist")
    acts = p.add_subparsers(dest="action", required=True)
    a = acts.add_parser("add", parents=[common], help="record an experiment from a JSON file")
    a.add_argument("file")
    a = acts.add_parser("report", parents=[common], help="the arms at the experiment's window")
    a.add_argument("id")
    p = sub.add_parser("links", parents=[common], help="add UTM or store campaign tags to links in captions")
    p.add_argument("--campaign", help="utm_campaign; the item's group when left out")


def _write(ctx, path, entry):
    if not ctx.args.apply:
        preview = stamp(entry, ctx.clock.now())
        return preview, False
    return append(path, entry, ctx.clock.now()), True


def _write_many(ctx, path, entries):
    if not ctx.args.apply:
        return False
    for entry in entries:
        append(path, entry, ctx.clock.now())
    return True


def _tz(ctx):
    return ctx.manifest.timezone


def _guarded(run):
    def wrapper(ctx):
        try:
            return run(ctx)
        except MetricsError as exc:
            raise Refusal("; ".join(exc.problems))
        except ValueError as exc:
            raise Refusal(f"not a valid date, time or number: {exc}")
    return wrapper


def run_metrics(ctx):
    return ACTIONS[ctx.args.action](ctx)


def _import(ctx):
    args = ctx.args
    path = Path(args.file).resolve()
    if not path.is_file():
        raise Refusal(f"no file {path}")
    smap = metrics.source_map(args.source)
    entries = metrics.load(ctx.manifest)
    digest = metrics.sha256(path)
    earlier = next((e for e in entries if e.get("cmd") == "import" and e.get("sha256") == digest), None)
    if earlier:
        raise Refusal(f"{path} was already imported as {earlier['import']}")
    parsed, meta = metrics.parse_file(path, smap, _tz(ctx))
    if meta:
        observed = meta["observed_at"]
        source = meta["source"]
    else:
        if not args.observed_at:
            raise Refusal("a CSV export carries no time: add --observed-at with when it was downloaded")
        observed = parse_local(args.observed_at, _tz(ctx))
        source = smap["name"]
    if observed > ctx.clock.now():
        raise Refusal(f"observed at {iso(observed)} is in the future")
    import_id = metrics.import_id_for(ctx.clock.now(), entries)
    warnings = []
    rows = metrics.build_rows(ctx.manifest, ctx.state, parsed, observed, source, path, import_id, warnings)
    cover = metrics.coverage(path, smap)
    head = {"cmd": "import", "import": import_id, "file": str(path), "sha256": digest, "source": source,
            "source_map": args.source if args.source.endswith(".json") else smap["name"], "observed_at": iso(observed), "rows": len(rows),
            "posts": len(parsed), "matched": len({r["item"] for r in rows if r["item"]})}
    wrote = _write_many(ctx, metrics.metrics_path(ctx.manifest), [head] + rows)
    unmatched = sorted({r["platform_id"] or "?" for r in rows if r["item"] is None})
    text = [f"{'Imported' if wrote else 'DRY RUN: would import'} {len(parsed)} posts as {import_id}: "
            f"{len(rows)} values, {head['matched']} posts matched to the manifest"]
    if unmatched:
        text.append(f"Not in the manifest, kept with their platform id: {', '.join(unmatched)}")
    if cover["missing"]:
        text.append(f"Columns of the {smap['name']} map not in this file: {', '.join(cover['missing'])}")
    if cover["raw"]:
        text.append(f"Columns kept raw and never compared: {', '.join(cover['raw'])}")
    text += [f"WARNING: {w}" for w in warnings]
    nulls = sum(1 for r in rows if r["value"] is None)
    if nulls:
        text.append(f"{nulls} values the source did not show are stored as null, not 0")
    if not wrote:
        text.append("Add --apply to write them to " + str(metrics.metrics_path(ctx.manifest)))
    ctx.emit("\n".join(text), {"dry_run": not wrote, "import": head, "unmatched": unmatched, "null_values": nulls,
                               "columns_missing": cover["missing"], "columns_raw": cover["raw"],
                               "warnings": warnings})
    return 0


def _add(ctx):
    args = ctx.args
    try:
        it = ctx.manifest.by_id(args.item)
    except KeyError:
        raise Refusal(f"unknown item {args.item}")
    if args.value is None and not args.reason:
        raise Refusal("give --value, or --reason when the platform shows no number")
    value = None if args.value is None else metrics._number(args.value)
    observed = parse_local(args.at, _tz(ctx))
    published = parse_local(args.published_at, _tz(ctx)) if args.published_at else it.scheduled
    if published > observed:
        raise Refusal(f"{it.id} was not live at {iso(observed)}: it goes live at {iso(published)}")
    row = {"cmd": "metric", "item": it.id, "platform": it.platform,
           "platform_id": (ctx.state.platform_ids.get(it.id) or [None])[-1], "kind": it.kind,
           "metric": args.metric, "value": value, "observed_at": iso(observed), "published_at": iso(published),
           "published_from": "owner" if args.published_at else "manifest",
           "age_h": round((observed - published).total_seconds() / 3600, 1), "source": "manual",
           "source_file": None, "definition": metrics.definition(it.platform, args.metric), "import": "manual"}
    if value is None:
        row["reason"] = args.reason
    problems = metrics.row_problems(row)
    if problems:
        raise Refusal("; ".join(problems))
    written, wrote = _write(ctx, metrics.metrics_path(ctx.manifest), row)
    ctx.emit(("Recorded " if wrote else "DRY RUN: would record ") + json.dumps(written, ensure_ascii=False),
             {"dry_run": not wrote, "entry": written})
    return 0


def _report(ctx):
    a = ctx.args
    result = metrics.report(ctx.manifest, ctx.state, metrics.load(ctx.manifest), a.window, ctx.clock.now(),
                            by=a.by, platform=a.platform, metric=a.metric)
    ctx.emit(metrics.report_text(result), result)
    return 0


def _check(ctx):
    entries = metrics.load(ctx.manifest)
    if ctx.args.import_id:
        result = metrics.accuracy(ctx.manifest, ctx.state, entries, ctx.args.import_id, ctx.args.sample, _tz(ctx))
        lines = [f"{result['import']}: {result['matched']} of {result['sampled']} sampled values match the source"]
        lines += [f"  {r['platform_id']} {r['metric']}: stored {r['stored']}"
                  + (f", source cell {r['cell']!r}" if r["cell"] is not None else "") for r in result["rows"]]
        lines.append("Compare a few of these cells with the platform's own screen: this check proves the store "
                     "matches the file, not that the file matches the platform.")
        lines += [f"  MISMATCH {m}" for m in result["mismatches"]]
        ctx.emit("\n".join(lines), result)
        return 1 if result["mismatches"] else 0
    result = metrics.check(ctx.manifest, entries)
    lines = [f"{result['rows']} values in {metrics.metrics_path(ctx.manifest)}"]
    labels = (("no_published_at", "no publish time, so never in an equal-age table"),
              ("unmatched", "not matched to a manifest item"),
              ("raw_metrics", "columns kept raw, never compared"),
              ("conflicts", "two different values for one reading"),
              ("excluded_imports", "imports left out"))
    for key, label in labels:
        if result[key]:
            lines.append(f"{label}: {len(result[key])} ({', '.join(result[key])})")
    if result["null_values"]:
        lines.append(f"values the source did not show: {result['null_values']}")
    ctx.emit("\n".join(lines), result)
    return 1 if result["conflicts"] else 0


def _suggest(ctx):
    a = ctx.args
    found = metrics.suggest(ctx.manifest, ctx.state, metrics.load(ctx.manifest), ctx.clock.now(),
                            metric=a.metric, window=a.window, minimum=a.minimum)
    lines = [f["text"] for f in found] or ["Nothing to suggest yet: no group has enough observations."]
    lines.append("Suggestions never change the manifest.")
    ctx.emit("\n".join(lines), found)
    return 0


def _exclude(ctx):
    entries = metrics.load(ctx.manifest)
    if not any(e.get("cmd") == "import" and e["import"] == ctx.args.import_id for e in entries):
        raise Refusal(f"no import {ctx.args.import_id}")
    if not ctx.args.reason.strip():
        raise Refusal("--reason needs the owner's words")
    written, wrote = _write(ctx, metrics.metrics_path(ctx.manifest),
                            {"cmd": "exclude", "import": ctx.args.import_id, "reason": ctx.args.reason.strip()})
    ctx.emit(("Excluded " if wrote else "DRY RUN: would exclude ") + ctx.args.import_id,
             {"dry_run": not wrote, "entry": written})
    return 0


ACTIONS = {"import": _import, "add": _add, "report": _report, "check": _check, "suggest": _suggest,
           "exclude": _exclude}


def run_experiment(ctx):
    path = metrics.experiments_path(ctx.manifest)
    known = experiments.load(read_log(path) if path.exists() else [])
    if ctx.args.action == "report":
        if ctx.args.id not in known:
            raise Refusal(f"no experiment {ctx.args.id}; known: {', '.join(sorted(known)) or 'none'}")
        result = experiments.report(known[ctx.args.id], metrics.load(ctx.manifest))
        ctx.emit(experiments.report_text(result), result)
        return 0
    try:
        spec = json.loads(Path(ctx.args.file).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise Refusal(f"{ctx.args.file}: {exc}")
    problems = experiments.problems(spec, ctx.manifest)
    if spec.get("id") in known:
        problems.append(f"experiment {spec['id']} already exists")
    if problems:
        raise Refusal("; ".join(problems))
    seen = experiments.already_seen(spec, metrics.load(ctx.manifest))
    if seen:
        raise Refusal(f"results already exist for {', '.join(seen)}: write the hypothesis before the posts "
                      "reach the window")
    entry = {"cmd": "experiment", **spec, "min_per_arm": spec.get("min_per_arm", 5)}
    written, wrote = _write(ctx, path, entry)
    ctx.emit(("Recorded experiment " if wrote else "DRY RUN: would record experiment ") + spec["id"],
             {"dry_run": not wrote, "entry": written})
    return 0


def run_links(ctx):
    rows = links.proposals(ctx.manifest, ctx.state, ctx.args.campaign)
    lines = []
    for row in rows:
        lines.append(f"{row['item']}: {row['action']}")
        lines.append(f"  {row['link']} -> {row['tagged']}")
        lines += [f"  note: {n}" for n in row["notes"]]
        if row["diff"]:
            lines += ["  " + line for line in row["diff"].rstrip("\n").split("\n")]
    if not rows:
        lines.append("No item has a link.")
    written = []
    if ctx.args.apply:
        written = links.apply(ctx.manifest, rows)
        if written and ctx.log.exists():
            append(ctx.log, {"cmd": "links", "files": written,
                             "items": [r["item"] for r in rows if r["action"] == "rewrite"]}, ctx.clock.now())
        lines.append(f"Rewrote {len(written)} caption files; each old text is kept beside it as .pre-links. "
                     "Run plan again: the plan hash changes with the captions.")
    elif any(r["action"] == "rewrite" for r in rows):
        lines.append("DRY RUN: add --apply to rewrite the caption files shown above")
    ctx.emit("\n".join(lines), {"dry_run": not ctx.args.apply, "items": rows, "written": written})
    return 0


def run_strategy(ctx):
    a = ctx.args
    if a.markdown:
        print(strategy.markdown())
        return 0
    if a.minimum < 1:
        raise Refusal("--min must be at least 1")
    result = strategy.build(ctx.manifest, ctx.state, metrics.load(ctx.manifest), ctx.clock.now(),
                            platform=a.platform, window=a.window, minimum=a.minimum)
    ctx.emit(strategy.text(result, a.minimum), result)
    return 0


COMMANDS = {"strategy": _guarded(run_strategy), "metrics": _guarded(run_metrics), "experiment": _guarded(run_experiment), "links": _guarded(run_links)}
