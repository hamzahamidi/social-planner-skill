import itertools
import statistics

from .metrics import WINDOWS, _fmt, label, comparable, definition, in_window, rows, window_bounds

REQUIRED = ("id", "hypothesis", "metric", "window", "platform", "kind", "arms")


def problems(spec, manifest) -> list:
    found = [f"missing {key}" for key in REQUIRED if key not in spec]
    if found:
        return found
    if spec["window"] not in WINDOWS:
        found.append(f"window must be one of {', '.join(WINDOWS)}")
    arms = spec["arms"]
    if not isinstance(arms, dict) or len(arms) < 2:
        return found + ["arms needs at least two named lists of item ids"]
    seen = {}
    for arm, items in arms.items():
        if not isinstance(items, list) or not items:
            found.append(f"arm {arm} has no items")
            continue
        for item_id in items:
            if item_id in seen:
                found.append(f"{item_id} is in arms {seen[item_id]} and {arm}")
            seen[item_id] = arm
            try:
                it = manifest.by_id(item_id)
            except KeyError:
                found.append(f"{item_id} is not in the manifest")
                continue
            if it.platform != spec["platform"] or it.kind != spec["kind"]:
                found.append(f"{item_id} is {it.platform} {it.kind}, not {spec['platform']} {spec['kind']}: "
                             "an experiment compares one platform and one kind")
    if not isinstance(spec.get("min_per_arm", 5), int) or spec.get("min_per_arm", 5) < 1:
        found.append("min_per_arm must be a whole number of at least 1")
    return found


def already_seen(spec, metric_entries) -> list:
    low, _ = window_bounds(spec["window"])
    listed = {i for items in spec["arms"].values() for i in items}
    return sorted({r["item"] for r in rows(metric_entries) if r.get("item") in listed
                   and r["metric"] == spec["metric"] and r.get("age_h") is not None and r["age_h"] >= low})


def load(entries) -> dict:
    return {e["id"]: e for e in entries if e.get("cmd") == "experiment"}


def report(spec, metric_entries) -> dict:
    wanted = definition(spec["platform"], spec["metric"])
    usable = [r for r in rows(metric_entries) if comparable(r) and r["metric"] == spec["metric"]
              and r["definition"] == wanted]
    per_item = {}
    for r in usable:
        per_item.setdefault(r.get("item"), []).append(r)
    arms = {}
    for arm, items in spec["arms"].items():
        values = {}
        for item_id in items:
            chosen = in_window(per_item.get(item_id, []), spec["window"])
            if chosen is not None:
                values[item_id] = chosen["value"]
        arms[arm] = values
    minimum = spec.get("min_per_arm", 5)
    result = {"id": spec["id"], "hypothesis": spec["hypothesis"], "metric": spec["metric"],
              "window": spec["window"], "min_per_arm": minimum, "arms": arms,
              "decision_rule": spec.get("decision_rule"), "definition": wanted}
    counts = {arm: len(v) for arm, v in arms.items()}
    if any(n < minimum for n in counts.values()):
        result["verdict"] = "not enough posts to tell"
        result["text"] = (f"Not enough posts to tell: {', '.join(f'{a} n = {n}' for a, n in counts.items())}, "
                          f"at least {minimum} each. Raw values are shown; no comparison is made.")
        return result
    medians = {arm: statistics.median(v.values()) for arm, v in arms.items()}
    result["medians"] = medians
    result["ranges"] = {arm: [min(v.values()), max(v.values())] for arm, v in arms.items()}
    if len(arms) == 2:
        (a, va), (b, vb) = arms.items()
        pairs = list(itertools.product(va.values(), vb.values()))
        result["pairs_won"] = {a: sum(1 for x, y in pairs if x > y) / len(pairs),
                               b: sum(1 for x, y in pairs if y > x) / len(pairs)}
    top = sorted(medians.items(), key=lambda kv: (-kv[1], kv[0]))
    if len(top) > 1 and top[0][1] == top[1][1]:
        lead = f"posts in arms {top[0][0]} and {top[1][0]} had the same median {spec['metric']}"
    else:
        lead = f"posts in arm {top[0][0]} had higher median {spec['metric']}"
    ns = " and ".join(str(counts[a]) for a, _ in top)
    result["verdict"] = "observational"
    result["text"] = (f"{lead[0].upper()}{lead[1:]} at {label(spec['window'])} "
                      f"(n = {ns}). Observational: other things changed too.")
    return result


def report_text(result) -> str:
    lines = [f"Experiment {result['id']}: {result['hypothesis']}",
             f"{result['metric']} at {result['window']}, at least {result['min_per_arm']} posts per arm"]
    for arm, values in result["arms"].items():
        shown = ", ".join(f"{i} {_fmt(v)}" for i, v in sorted(values.items())) or "no observation in the window"
        extra = ""
        if "medians" in result:
            lo, hi = result["ranges"][arm]
            extra = f" (median {_fmt(result['medians'][arm])}, range {_fmt(lo)} to {_fmt(hi)})"
        lines.append(f"  {arm}: {shown}{extra}")
    if "pairs_won" in result:
        lines.append("  pairs won: " + ", ".join(f"{a} {share:.0%}" for a, share in result["pairs_won"].items()))
    lines.append(result["text"])
    if result.get("decision_rule"):
        lines.append(f"Decision rule written first: {result['decision_rule']}. The owner applies it.")
    return "\n".join(lines)
