import json
import re
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

from . import errors, evidence, requirements, store
from .captions import compare, looks_truncated
from .gate import Refusal, expected_text, instructions, next_video_step
from .lifecycle import ISSUABLE, NEXT_STEP, fingerprint, item_state
from .state import STATUS_FROM
from .timeutil import iso, parse_local

FOLDER = Path(__file__).resolve().parent / "data" / "providers"
ROLES = ("default", "optional", "read-only", "manual")
CAPABILITIES = ("schedule", "delete", "read-list", "read-metrics")
VERIFICATIONS = ("platform-readback", "provider-status")
TARGETS = ("scheduled_seen", "published_seen", "submitted", "failed", "unknown", "unsettled")
REQUIRED = ("id", "name", "role", "about", "verification", "platforms", "capabilities", "operations", "id_field",
            "statuses", "errors", "rate_limits", "docs", "read")
EVIDENCE_MAX_AGE = timedelta(hours=24)
SCHEDULED = ("scheduled", "sending")
READBACK_PROVIDERS = ("browser", "manual")


class ProviderError(ValueError):
    pass


def check(raw, where="descriptor") -> dict:
    missing = [k for k in REQUIRED if k not in raw]
    if missing:
        raise ProviderError(f"{where}: missing {', '.join(missing)}")
    if raw["role"] not in ROLES:
        raise ProviderError(f"{where}: role must be one of {', '.join(ROLES)}")
    if raw["verification"] not in VERIFICATIONS:
        raise ProviderError(f"{where}: verification must be one of {', '.join(VERIFICATIONS)}")
    unknown = [c for c in raw["capabilities"] if c not in CAPABILITIES]
    if unknown:
        raise ProviderError(f"{where}: unknown capability {', '.join(unknown)}")
    if sorted(raw["operations"]) != sorted(raw["capabilities"]):
        raise ProviderError(f"{where}: operations must describe exactly the capabilities")
    kinds = evidence.CALLS + ("readback", "observed", "none")
    if any(op.get("evidence") not in kinds for op in raw["operations"].values()):
        raise ProviderError(f"{where}: every operation names its evidence: one of {', '.join(kinds)}")
    bad = [k for k, v in raw["statuses"].items() if v not in TARGETS]
    if bad:
        raise ProviderError(f"{where}: status {', '.join(bad)} must map to one of {', '.join(TARGETS)}")
    for row in raw["errors"]:
        if row.get("class") not in errors.ORDER or row.get("outcome") not in errors.OUTCOMES or not row.get("source"):
            raise ProviderError(f"{where}: every error row needs a class, an outcome and a source")
        if not any(k in row for k in ("http", "code", "typename", "mcp", "pattern")):
            raise ProviderError(f"{where}: an error row needs http, code, typename, mcp or pattern")
    known = {r.id for r in requirements.registry()}
    for row in raw["rate_limits"]:
        if not row.get("source") or not row.get("read"):
            raise ProviderError(f"{where}: every rate limit needs a source and the date it was read")
        if row.get("requirement") and row["requirement"] not in known:
            raise ProviderError(f"{where}: rate limit {row['requirement']} is not in the requirements registry")
    if raw["role"] != "read-only" and "schedule" not in raw["capabilities"]:
        raise ProviderError(f"{where}: a provider that is not read-only must schedule")
    if raw["role"] == "read-only" and set(raw["capabilities"]) - {"read-list", "read-metrics"}:
        raise ProviderError(f"{where}: a read-only provider can only read")
    return raw


@lru_cache(maxsize=None)
def _all() -> dict:
    found = {}
    for path in sorted(FOLDER.glob("*.json")):
        raw = check(json.loads(path.read_text(encoding="utf-8")), path.name)
        if raw["id"] != path.stem:
            raise ProviderError(f"{path.name}: id must be {path.stem}")
        found[raw["id"]] = raw
    return found


def names() -> list:
    return sorted(_all())


def get(name) -> dict:
    try:
        return _all()[name]
    except KeyError:
        raise Refusal(f"unknown provider {name}; known providers: {', '.join(names())}")


def _require(desc, capability, platform=None):
    if capability not in desc["capabilities"]:
        raise Refusal(f"{desc['name']} cannot {capability}: it offers {', '.join(desc['capabilities'])}")
    if platform is not None and platform not in desc["platforms"]:
        raise Refusal(f"{desc['name']} does not post to {platform}")


def _same_login(manifest, item, block_item):
    if item.is_meta:
        return True
    other = next((it for it in manifest.items if it.id == block_item), None)
    return other is not None and (other.platform, other.account) == (item.platform, item.account)


def _rate_limited(desc, entries, now):
    for entry in reversed(entries):
        if entry.get("cmd") == "record" and entry.get("provider") == desc["id"] and entry.get("result") == "error":
            if entry.get("class") == "rate-limit" and entry.get("retry_after"):
                until = datetime.fromisoformat(entry["ts"]) + timedelta(seconds=int(entry["retry_after"]))
                if now < until:
                    return until
            return None
    return None


def check_next(desc, manifest, state, item, entries, now):
    _require(desc, "schedule", item.platform)
    for block in state.blocks:
        if block["kind"] in store.LOGIN_BLOCKS and _same_login(manifest, item, block.get("item")):
            raise Refusal(f"blocked: {block['kind']} on {block.get('item')}. A block covers every provider on the "
                          "login; switching provider never lifts it")
    until = _rate_limited(desc, entries, now)
    if until:
        raise Refusal(f"{desc['name']} said to wait: rate limit until {iso(until)}")


def payload(item) -> dict:
    return {"platform": item.platform, "account": item.account, "kind": item.kind,
            "render": str(item.render) if item.render else None, "caption": item.caption, "title": item.title,
            "scheduled": iso(item.scheduled), "link": item.link}


def operation(desc, item, entry) -> dict:
    op = desc["operations"]["schedule"]
    result = {"provider": desc["id"], "capability": "schedule", "item": item.id, "fp": entry["fp"], "op": entry["op"],
              "verification": desc["verification"], "payload": payload(item), "call": op,
              "network": desc["platforms"][item.platform]}
    if desc["id"] in READBACK_PROVIDERS:
        result["steps"] = instructions(item, entry["op"])
        if desc["id"] == "manual":
            result["steps"] = ["Ask the owner to do this by hand:"] + result["steps"]
        return result
    read = desc["operations"].get("read-list", {})
    result["steps"] = [
        f"Call {op.get('mcp_tool')} (MCP) or {op.get('api')} (API) once, with the payload above, for "
        f"{', '.join(desc['platforms'][item.platform])} only.",
        "Never call it again for this item, even after an error or a timeout.",
        "Save what came back in an evidence file: " + evidence.FORMAT.replace("NAME", f'"{desc["id"]}"')
        .replace('"create"|"list"|"metrics"', '"create"'),
        f"Then run: record {item.id} --evidence FILE --op {entry['op']} --apply",
        f"Later, call {read.get('mcp_tool')} or {read.get('api')} for that day, save it with \"call\": \"list\", "
        f"and run: record {item.id} --evidence FILE --apply",
    ]
    if item.next_video:
        result["steps"].append("In YouTube Studio: " + next_video_step(item) + " No provider sets it, and the evidence "
                               "file does not prove it, so reload and check it.")
    return result


def _reserved(state, item, op, provider):
    if not state.pending or state.pending["item"] != item.id:
        return False
    if state.pending.get("provider") != provider:
        raise Refusal(f"next reserved {item.id} for {state.pending.get('provider') or 'the browser'}, not {provider}")
    if state.pending.get("op") and op != state.pending["op"]:
        raise Refusal(f"pass --op {state.pending['op']}: the reservation next printed for {item.id}"
                      if op is None else f"op {op} does not match the reservation for {item.id}")
    return True


def _base(item, desc, env):
    entry = {"cmd": "record", "item": item.id, "platform": item.platform, "fp": fingerprint(item),
             "provider": desc["id"], "evidence": str(env.path), "read_at": iso(env.read_at),
             "scheduled": iso(item.scheduled)}
    if item.counts_as_link_post:
        entry["link"] = True
    return entry


def _platform_class(item, message, rules):
    return errors.match(item.platform, None, message, rules.restriction_codes)


def _pattern_class(desc, message):
    text = (message or "").lower()
    return next((r["class"] for r in desc["errors"] if "pattern" in r and re.search(r["pattern"], text)), None)


def _stricter(*classes):
    found = [c for c in classes if c]
    return max(found, key=errors.ORDER.index) if found else None


def _off_schedule(entry, item, when):
    if when is None or abs((when - item.scheduled).total_seconds()) < 60:
        return False
    entry["matched"] = False
    entry["mismatch"] = f"scheduled for {iso(when)}, the manifest says {iso(item.scheduled)}"
    entry["block"] = {"kind": "caption-mismatch", "item": item.id}
    return True


def _check_time(env, state, item, now, since_key="since"):
    if env.read_at > now + timedelta(minutes=5):
        raise Refusal(f"read_at {iso(env.read_at)} is in the future; write the time the response was saved")
    if now - env.read_at > EVIDENCE_MAX_AGE:
        raise Refusal(f"the evidence was saved at {iso(env.read_at)}, more than 24 h ago; call the provider again")
    since = state.items.get(item.id, {}).get(since_key)
    if since and env.read_at < datetime.fromisoformat(since):
        raise Refusal(f"the evidence was saved at {iso(env.read_at)}, before {item.id} reached its current state")


def record_create(desc, manifest, state, item, env, now, op) -> dict:
    if env.call != "create":
        raise Refusal(f"{item.id} is reserved: bring the {desc['name']} create response first (call create)")
    _reserved(state, item, op, desc["id"])
    _check_time(env, state, item, now)
    result = evidence.parse_create(desc, env)
    entry = _base(item, desc, env)
    if state.pending.get("op"):
        entry["op"] = state.pending["op"]
    if state.pending.get("fp") and state.pending["fp"] != entry["fp"]:
        entry["changed_since_next"] = True
    if not result.ok:
        found = _stricter(result.error_class, _pattern_class(desc, result.message),
                          _platform_class(item, result.message, manifest.rules))
        entry.update({"result": "error", "code": result.code, "message": result.message, "class": found,
                      "outcome": result.outcome if found == result.error_class else "unknown"})
        entry["counts"] = errors.counts_as_upload(found, entry["outcome"])
        if result.retry_after:
            entry["retry_after"] = result.retry_after
        kind = errors.LOGIN_BLOCK.get(found) if item.is_meta else None
        if kind:
            entry["block"] = {"kind": kind, "item": item.id, "code": result.code}
        return entry
    entry.update({"result": "uploaded", "provider_post_id": result.post_id, "status": result.status})
    if result.status is not None and result.status not in SCHEDULED:
        entry["not_scheduled"] = result.status
        return entry
    if _off_schedule(entry, item, result.when):
        return entry
    if result.text is not None:
        entry["matched"] = compare(expected_text(item), result.text, item.platform)
        if not entry["matched"]:
            entry["block"] = {"kind": "caption-mismatch", "item": item.id}
    return entry


def _find(desc, posts, item, row):
    networks = desc["platforms"][item.platform]
    known = row.get("provider_post_id") if row.get("provider") == desc["id"] else None
    if known:
        found = [p for p in posts if p.post_id == known]
        if found and found[0].network is not None and found[0].network not in networks:
            raise Refusal(f"post {known} is on {found[0].network}, but {item.id} is on {item.platform}")
    else:
        found = [p for p in posts if p.network in networks and p.when is not None
                 and abs((p.when - item.scheduled).total_seconds()) < 60
                 and p.text is not None and compare(expected_text(item), p.text, item.platform)]
    if not found:
        where = f"post {known}" if known else "a post with this caption at this time"
        raise Refusal(f"{item.id}: {where} is not in this list; nothing is recorded. Read a list that covers "
                      f"{item.scheduled.date().isoformat()}, or read the platform and run audit")
    if len(found) > 1:
        raise Refusal(f"{item.id}: {len(found)} posts in this list could be it; nothing is recorded")
    return found[0]


def record_status(desc, manifest, state, item, env, now) -> dict:
    if env.call != "list":
        raise Refusal(f"{item.id} is not reserved: bring a {desc['name']} post list (call list)")
    _require(desc, "read-list")
    current = item_state(state, item.id)
    if current not in STATUS_FROM:
        raise Refusal(f"{item.id} is {current}; a provider list only follows up a submitted item. "
                      f"Next step: {NEXT_STEP.get(current, 'next will issue it')}")
    _check_time(env, state, item, now)
    post = _find(desc, evidence.parse_list(desc, env, manifest.timezone), item, state.items.get(item.id, {}))
    target = desc["statuses"].get(post.status)
    if target is None:
        raise evidence.EvidenceError([f"{env.path.name}: {desc['name']} status {post.status} has no lifecycle "
                                      "mapping in the provider descriptor"])
    if target == "unsettled":
        raise Refusal(f"{item.id} is {post.status} at {desc['name']}: not scheduled; nothing is recorded")
    entry = _base(item, desc, env)
    entry.update({"result": "status", "provider_post_id": post.post_id, "status": post.status, "to": target})
    if post.public_url:
        entry["public_url"] = post.public_url
    if target == "failed":
        found = _stricter(_pattern_class(desc, post.message), _platform_class(item, post.message, manifest.rules))
        entry["message"] = post.message
        entry["class"] = found or "unknown"
        kind = {"restriction": "restriction", "auth": "auth"}.get(found) if item.is_meta else None
        if kind:
            entry["block"] = {"kind": kind, "item": item.id, "code": None}
        return entry
    if target == "unknown":
        return entry
    if post.media == 0 and item.render:
        raise Refusal(f"{item.id}: {desc['name']} shows the post without media; tell the owner. Nothing is recorded")
    if _off_schedule(entry, item, post.when):
        entry["to"] = "caption_mismatch"
        return entry
    if post.text is not None:
        entry["matched"] = compare(expected_text(item), post.text, item.platform)
        if not entry["matched"]:
            entry["to"] = "caption_mismatch"
            entry["block"] = {"kind": "caption-mismatch", "item": item.id}
    if current == "published_seen" and entry["to"] in STATUS_FROM:
        raise Refusal(f"{item.id} is already {current}; this list shows {post.status} ({entry['to']}). "
                      "A provider status never moves an item back; nothing is recorded")
    return entry


def record_evidence(manifest, state, item_id, path, now, op=None, provider=None) -> dict:
    try:
        item = manifest.by_id(item_id)
    except KeyError:
        raise Refusal(f"unknown item {item_id}")
    env = evidence.load(path, manifest.timezone, names())
    if provider is not None and provider != env.provider:
        raise Refusal(f"--provider {provider} does not match the evidence file, which is from {env.provider}")
    desc = get(env.provider)
    if desc["id"] in READBACK_PROVIDERS:
        raise Refusal(f"the {desc['name']} provider brings back a caption readback: use --caption-readback, or "
                      "audit and reconcile with an observed file")
    if item.platform not in desc["platforms"]:
        raise Refusal(f"{desc['name']} does not post to {item.platform}")
    if state.pending and state.pending["item"] == item.id:
        return record_create(desc, manifest, state, item, env, now, op)
    return record_status(desc, manifest, state, item, env, now)


def record_external(manifest, state, item_id, readback, now, reason, platform_id=None, uploaded_at=None) -> dict:
    try:
        item = manifest.by_id(item_id)
    except KeyError:
        raise Refusal(f"unknown item {item_id}")
    if not reason or not reason.strip():
        raise Refusal("a reason is required: quote the owner's words about the upload")
    if state.pending and state.pending["item"] == item.id:
        raise Refusal(f"{item.id} is reserved by next; record it with record --op {state.pending.get('op')}")
    current = item_state(state, item.id, fingerprint(item))
    if current not in ISSUABLE:
        raise Refusal(f"{item.id} is {current}; record-external only records an item nothing has uploaded yet. "
                      f"Next step: {NEXT_STEP.get(current, 'tell the owner')}")
    if readback is None:
        raise Refusal("a caption readback is required: read the saved caption back from the platform")
    entry = {"cmd": "record", "item": item.id, "platform": item.platform, "result": "uploaded", "fp": fingerprint(item),
             "provider": "manual", "external": True, "reason": reason.strip(), "session": None}
    if item.counts_as_link_post:
        entry["link"] = True
    if platform_id:
        entry["platform_id"] = platform_id
    if uploaded_at is not None:
        try:
            when = parse_local(uploaded_at, manifest.timezone)
        except ValueError:
            raise Refusal(f"--uploaded-at {uploaded_at!r} is not an ISO date and time")
        if when > now + timedelta(minutes=5):
            raise Refusal(f"--uploaded-at {iso(when)} is in the future")
        entry["uploaded_at"] = iso(when)
    entry["counts"] = uploaded_at is not None
    entry["matched"] = compare(expected_text(item), readback, item.platform)
    if not entry["matched"] and looks_truncated(readback):
        raise Refusal("the readback looks truncated; open the post and read the full caption")
    if not entry["matched"]:
        entry["block"] = {"kind": "caption-mismatch", "item": item.id}
    return entry


def add_arguments(sub, common):
    sub.choices["next"].add_argument("--provider", choices=names(),
                                     help="the provider that will post it; prints the operation to perform")
    record = sub.choices["record"]
    record.add_argument("--evidence", help="a saved provider response; see the providers command")
    record.add_argument("--provider", choices=names(), help="check that the evidence comes from this provider")
    sub.add_parser("providers", parents=[common], help="list the providers, their capabilities and limits")
    p = sub.add_parser("evidence", parents=[common], help="parse a saved provider response and print what it shows")
    p.add_argument("file")
    p = sub.add_parser("record-external", parents=[common],
                       help="record an upload the owner made by hand, outside next")
    p.add_argument("item")
    p.add_argument("--reason", required=True, help="the owner's words about the upload")
    p.add_argument("--caption-readback")
    p.add_argument("--caption-readback-file", help="file holding the readback, or - for stdin")
    p.add_argument("--title-readback")
    p.add_argument("--platform-id")
    p.add_argument("--uploaded-at", help="when the owner uploaded it, if known; without it the upload is not counted")


def cli_providers(args):
    rows = [_all()[n] for n in names()]
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    for d in rows:
        print(f"{d['id']}: {d['name']} ({d['role']}, {d['verification']}); can {', '.join(d['capabilities'])}; "
              f"posts to {', '.join(sorted(d['platforms']))}")
        for limit in d["rate_limits"]:
            print(f"  limit {limit.get('requirement') or limit.get('note')} (read {limit['read']}: {limit['source']})")
    return 0


def next_operation(ctx, entry, item):
    name = ctx.args.provider
    if not name:
        return None
    desc = get(name)
    check_next(desc, ctx.manifest, ctx.state, item, ctx.entries, ctx.clock.now())
    entry["provider"] = name
    return operation(desc, item, entry)


def cli_record_evidence(ctx, readback):
    a = ctx.args
    if a.result is not None or readback is not None:
        raise Refusal("--evidence replaces --result and the readback: the file says what happened")
    entry = record_evidence(ctx.manifest, ctx.state, a.item, a.evidence, ctx.clock.now(), a.op, a.provider)
    written = ctx.write(entry)
    if not a.apply:
        return 0
    lines = [f"RECORDED {a.item}: {entry['result']} ({entry['provider']}"
             + (f", now {entry['to']}" if entry["result"] == "status" else "") + ")"]
    if entry.get("not_scheduled"):
        lines.append(f"Saved by {entry['provider']} but not scheduled yet ({entry['not_scheduled']}): tell the owner, "
                     "then bring the post list.")
    elif entry["result"] == "uploaded" and "matched" not in entry:
        lines.append(f"Saved by {entry['provider']}, caption not checked yet: bring the post list next.")
    if entry.get("mismatch"):
        lines.append(f"SCHEDULE MISMATCH: {entry['mismatch']}. Stop and tell the owner.")
    elif entry.get("matched") is False:
        lines.append("CAPTION MISMATCH: stop and tell the owner.")
    if entry.get("block"):
        lines.append(f"BLOCKED: {entry['block']['kind']}. Stop all uploads it covers and report to the owner. "
                     "Do not retry and do not switch provider.")
    if entry.get("retry_after"):
        lines.append(f"Rate limited: {entry['provider']} said to wait {entry['retry_after']} s.")
    ctx.emit("\n".join(lines), written)
    return 1 if entry.get("block") or entry.get("result") == "error" or entry.get("to") in ("failed", "unknown") else 0


def cli_record_external(ctx, readback):
    a = ctx.args
    entry = record_external(ctx.manifest, ctx.state, a.item, readback, ctx.clock.now(), a.reason, a.platform_id,
                            a.uploaded_at)
    written = ctx.write(entry)
    if not a.apply:
        return 0
    lines = [f"RECORDED {a.item}: uploaded by hand"]
    if not entry["counts"]:
        lines.append("No upload time given, so this upload is not in the pacing counts; ask the owner for the "
                     "time if it was in the last 24 h.")
    lines.append("Caption verified." if entry["matched"] else "CAPTION MISMATCH: stop and tell the owner.")
    ctx.emit("\n".join(lines), written)
    return 0 if entry["matched"] else 1


def cli_evidence(ctx):
    env = evidence.load(ctx.args.file, ctx.manifest.timezone, names())
    desc = get(env.provider)
    if env.call == "create":
        result = evidence.parse_create(desc, env)
        data = {"provider": desc["id"], "call": "create", "result": vars(result)}
        text = (f"{desc['name']} saved post {result.post_id}" if result.ok
                else f"{desc['name']} create failed: {result.error_class}, outcome {result.outcome}: {result.message}")
    elif env.call == "list":
        _require(desc, "read-list")
        posts = evidence.parse_list(desc, env, ctx.manifest.timezone)
        rows = [{"post_id": p.post_id, "network": p.network, "when": iso(p.when) if p.when else None,
                 "status": p.status, "lifecycle": desc["statuses"].get(p.status), "message": p.message,
                 "public_url": p.public_url, "media": p.media} for p in posts]
        data = {"provider": desc["id"], "call": "list", "posts": rows}
        text = "\n".join(f"{r['post_id']} {r['network']} {r['when']}: {r['status']} -> {r['lifecycle']}"
                         for r in rows) or "No posts."
    else:
        _require(desc, "read-metrics")
        rows = evidence.parse_metrics(desc, env, ctx.manifest.timezone)
        data = {"provider": desc["id"], "call": "metrics", "metrics": rows}
        text = "\n".join(f"{r['post_id']} {r['metric']}: " + (str(r["value"]) if r["value"] is not None
                                                             else f"null ({r['reason']})") for r in rows) or "No metrics."
    ctx.emit(text, data)
    return 0
