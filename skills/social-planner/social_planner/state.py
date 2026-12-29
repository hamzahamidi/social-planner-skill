from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from . import errors
from .lifecycle import error_state
from .model import META_PLATFORMS


@dataclass
class State:
    session: Optional[dict] = None
    pending: Optional[dict] = None
    meta_uploads: list = field(default_factory=list)
    meta_errors: list = field(default_factory=list)
    paused: Optional[dict] = None
    approved: dict = field(default_factory=dict)
    verified: dict = field(default_factory=dict)
    uploaded: dict = field(default_factory=dict)
    platform_ids: dict = field(default_factory=dict)
    blocks: list = field(default_factory=list)
    deleted_drafts: list = field(default_factory=list)
    last_audit: Optional[dict] = None
    live_ok: dict = field(default_factory=dict)
    other_posts: dict = field(default_factory=dict)
    login_pending: Optional[dict] = None
    items: dict = field(default_factory=dict)
    unknown_safety: list = field(default_factory=list)

    def session_meta_uploads(self) -> list:
        if not self.session:
            return []
        return [u for u in self.meta_uploads if u["session"] == self.session["id"]]


def _ts(entry) -> datetime:
    return datetime.fromisoformat(entry["ts"])


def _move(state: State, item: str, to: str, entry: dict, **extra) -> None:
    row = state.items.setdefault(item, {})
    row.update(extra)
    row["state"] = to
    row["since"] = entry["ts"]


def _apply_record(state: State, entry: dict) -> None:
    item = entry["item"]
    result = entry["result"]
    if state.pending and state.pending["item"] == item and (
            not state.pending.get("op") or not entry.get("op") or entry["op"] == state.pending["op"]):
        state.pending = None
    if entry.get("platform_id"):
        state.platform_ids.setdefault(item, [])
        if entry["platform_id"] not in state.platform_ids[item]:
            state.platform_ids[item].append(entry["platform_id"])
    if result == "error" and entry.get("platform") in META_PLATFORMS and errors.resets_ramp(
            entry.get("class") or errors.classify(entry["platform"], entry.get("code"), entry.get("message"))):
        state.meta_errors.append(_ts(entry))
    if result in ("uploaded", "error") and entry.get("platform") in META_PLATFORMS and entry.get("counts", True):
        state.meta_uploads.append({
            "ts": datetime.fromisoformat(entry["uploaded_at"]) if entry.get("uploaded_at") else _ts(entry),
            "session": entry["session"] if "session" in entry else (state.session["id"] if state.session else None),
            "item": item,
            "platform": entry.get("platform"),
            "link": bool(entry.get("link")),
            "ok": result == "uploaded",
        })
    if result == "uploaded":
        state.uploaded.setdefault(item, set()).add(entry.get("platform_id") or "?")
        if entry.get("provider") and "matched" not in entry:
            _move(state, item, "submitted", entry, fp=entry.get("fp"))
        else:
            _move(state, item, "submitted_ok" if entry.get("matched") else "caption_mismatch", entry, fp=entry.get("fp"))
        if entry.get("changed_since_next"):
            _move(state, item, "changed", entry)
    if result == "caption-fixed" and entry.get("matched"):
        _move(state, item, "submitted_ok", entry, fp=entry.get("fp"))
    if result == "error":
        _move(state, item, error_state(entry), entry)
    current = state.items.get(item, {}).get("state", "planned")
    if result == "status" and current in STATUS_FROM and not _older_than_state(state, item, entry.get("read_at")) and not (
            current == "published_seen" and entry["to"] in STATUS_FROM):
        _move(state, item, entry["to"], entry)
    if entry.get("provider_post_id") and result in ("uploaded", "status"):
        row = state.items.setdefault(item, {})
        row.update(provider=entry["provider"], provider_post_id=entry["provider_post_id"])
        if entry.get("scheduled"):
            row["held_until"] = entry["scheduled"]
    if result in ("uploaded", "caption-fixed") and entry.get("matched"):
        state.verified[item] = {"platform_id": entry.get("platform_id"), "ts": entry["ts"]}
        state.blocks = [b for b in state.blocks if not (b["kind"] == "caption-mismatch" and b.get("item") == item)]
    if result == "draft-deleted" and item in state.uploaded:
        state.uploaded[item].discard(entry.get("platform_id") or "?")
        if not state.uploaded[item]:
            del state.uploaded[item]
            _move(state, item, "planned", entry)
    if result == "draft-deleted":
        state.deleted_drafts.append({"item": item, "platform_id": entry.get("platform_id"), "ts": entry["ts"]})
    if entry.get("block"):
        block = dict(entry["block"])
        block["ts"] = entry["ts"]
        state.blocks.append(block)


def _apply_audit(state: State, entry: dict) -> None:
    ok = set(entry.get("caption_ok_items", []))
    if "covered_items" in entry:
        for item in entry["covered_items"]:
            if item in ok:
                state.live_ok[item] = entry["ts"]
            else:
                state.live_ok.pop(item, None)
    else:
        for item in ok:
            state.live_ok[item] = entry["ts"]
    if "observations" in entry:
        _apply_observations(state, entry)
        return
    for item in ok:
        if state.items.get(item, {}).get("state", "planned") in ("planned", "ready", "submitted_ok"):
            _move(state, item, "scheduled_seen", entry)


STATUS_FROM = ("submitted", "submitted_ok", "scheduled_seen", "published_seen")
HELD_GRACE = timedelta(hours=1)
SEEN_FROM = ("planned", "ready", "submitted", "submitted_ok", "scheduled_seen", "published_seen", "caption_mismatch")
LIVE_STATES = ("submitted_ok", "scheduled_seen", "published_seen", "caption_mismatch")


def _older_than_state(state: State, item: str, read_at) -> bool:
    since = state.items.get(item, {}).get("since")
    return bool(read_at and since and datetime.fromisoformat(read_at) < datetime.fromisoformat(since))


def _apply_observations(state: State, entry: dict) -> None:
    for item, ob in entry["observations"].items():
        current = state.items.get(item, {}).get("state", "planned")
        if current not in SEEN_FROM + ("failed", "gone") or _older_than_state(state, item, ob.get("read_at")):
            continue
        if ob["platform_id"]:
            state.platform_ids.setdefault(item, [])
            if ob["platform_id"] not in state.platform_ids[item]:
                state.platform_ids[item].append(ob["platform_id"])
        if ob["status"] == "failed":
            _move(state, item, "failed", entry)
        elif ob["caption_ok"] is False:
            _move(state, item, "caption_mismatch", entry)
        else:
            _move(state, item, "published_seen" if ob["status"] == "published" else "scheduled_seen", entry)
    absent = entry.get("absent", {})
    if isinstance(absent, list):
        absent = dict.fromkeys(absent)
    for item, read_at in absent.items():
        row = state.items.get(item, {})
        if row.get("provider_post_id") and row.get("state") != "published_seen" and not (
                read_at and row.get("held_until")
                and datetime.fromisoformat(read_at) >= datetime.fromisoformat(row["held_until"]) + HELD_GRACE):
            continue
        if row.get("state") in LIVE_STATES and not _older_than_state(state, item, read_at):
            _move(state, item, "gone", entry)
    posts = entry.get("other_posts", [])
    if "channels_read" in entry:
        for platform, account in entry["channels_read"]:
            state.other_posts[(platform, account)] = [
                p for p in posts if (p["platform"], p["account"]) == (platform, account)]
    else:
        state.other_posts = {}
        for p in posts:
            state.other_posts.setdefault((p["platform"], p["account"]), []).append(p)


KNOWN = {"session-start", "session-end", "next", "record", "unblock", "audit", "refused", "drafts", "migrated",
         "lock-broken", "repaired", "reconcile", "retry", "approve"}

RECONCILED = {"found_ok": "submitted_ok", "found_mismatch": "caption_mismatch", "failed": "failed",
              "absent": "absent"}


def _apply_reconcile(state: State, entry: dict) -> None:
    item = entry["item"]
    if state.pending and state.pending["item"] == item and (
            not state.pending.get("op") or not entry.get("op") or entry["op"] == state.pending["op"]):
        state.pending = None
    if entry.get("counts") and entry.get("platform") in META_PLATFORMS:
        state.meta_uploads.append({"ts": _ts(entry), "session": entry.get("session"), "item": item,
                                   "platform": entry.get("platform"), "link": bool(entry.get("link")),
                                   "ok": entry["outcome"] in ("found_ok", "found_mismatch")})
    if entry.get("platform_id"):
        state.platform_ids.setdefault(item, [])
        if entry["platform_id"] not in state.platform_ids[item]:
            state.platform_ids[item].append(entry["platform_id"])
    if entry["outcome"] in ("found_ok", "found_mismatch"):
        state.uploaded.setdefault(item, set()).add(entry.get("platform_id") or "?")
    state.blocks = [b for b in state.blocks if not (b["kind"] == "unknown" and b.get("item") == item)]
    if entry.get("block"):
        block = dict(entry["block"])
        block["ts"] = entry["ts"]
        state.blocks.append(block)
    _move(state, item, RECONCILED[entry["outcome"]], entry, fp=entry.get("fp"))


def last_upload(state: State):
    return max((u["ts"] for u in state.meta_uploads), default=None)


def replay(entries: list) -> State:
    state = State()
    for entry in entries:
        cmd = entry["cmd"]
        if cmd == "session-start":
            state.session = {"id": entry["id"], "started": _ts(entry)}
        elif cmd == "session-end":
            state.session = None
        elif cmd == "next":
            _move(state, entry["item"], "reserved", entry, fp=entry.get("fp"))
            state.pending = {"item": entry["item"], "platform": entry["platform"], "issued": _ts(entry),
                             "op": entry.get("op"), "lease_until": entry.get("lease_until"),
                             "manifest": entry.get("manifest"), "fp": entry.get("fp")}
            if entry.get("provider"):
                state.pending["provider"] = entry["provider"]
        elif cmd == "record":
            _apply_record(state, entry)
        elif cmd == "approve":
            for item, signed in entry["items"].items():
                state.approved[item] = dict(signed, by=entry["by"], hash=entry["hash"])
        elif cmd == "reconcile":
            _apply_reconcile(state, entry)
        elif cmd == "retry":
            _move(state, entry["item"], "ready", entry)
        elif cmd == "unblock":
            kind = entry.get("kind")
            state.blocks = [b for b in state.blocks if kind and b["kind"] != kind]
        elif cmd == "audit":
            state.last_audit = entry
            _apply_audit(state, entry)
        elif cmd not in KNOWN and entry.get("safety"):
            state.unknown_safety.append(entry)
    return state
