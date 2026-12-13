from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from .model import META_PLATFORMS


@dataclass
class State:
    session: Optional[dict] = None
    last_session_meta_upload: Optional[datetime] = None
    pending: Optional[dict] = None
    meta_uploads: list = field(default_factory=list)
    verified: dict = field(default_factory=dict)
    platform_ids: dict = field(default_factory=dict)
    blocks: list = field(default_factory=list)
    deleted_drafts: list = field(default_factory=list)
    last_audit: Optional[dict] = None

    def session_meta_uploads(self) -> list:
        if not self.session:
            return []
        return [u for u in self.meta_uploads if u["session"] == self.session["id"]]


def _ts(entry) -> datetime:
    return datetime.fromisoformat(entry["ts"])


def _apply_record(state: State, entry: dict) -> None:
    item = entry["item"]
    result = entry["result"]
    if state.pending and state.pending["item"] == item:
        state.pending = None
    if entry.get("platform_id"):
        state.platform_ids.setdefault(item, [])
        if entry["platform_id"] not in state.platform_ids[item]:
            state.platform_ids[item].append(entry["platform_id"])
    if result in ("uploaded", "error") and entry.get("platform") in META_PLATFORMS:
        state.meta_uploads.append({
            "ts": _ts(entry),
            "session": state.session["id"] if state.session else None,
            "item": item,
        })
    if result in ("uploaded", "caption-fixed") and entry.get("matched"):
        state.verified[item] = {"platform_id": entry.get("platform_id"), "ts": entry["ts"]}
        state.blocks = [b for b in state.blocks if not (b["kind"] == "caption-mismatch" and b.get("item") == item)]
    if result == "draft-deleted":
        state.deleted_drafts.append({"item": item, "platform_id": entry.get("platform_id"), "ts": entry["ts"]})
    if entry.get("block"):
        block = dict(entry["block"])
        block["ts"] = entry["ts"]
        state.blocks.append(block)


def replay(entries: list) -> State:
    state = State()
    for entry in entries:
        cmd = entry["cmd"]
        if cmd == "session-start":
            state.session = {"id": entry["id"], "started": _ts(entry)}
        elif cmd == "session-end":
            if state.session:
                own = state.session_meta_uploads()
                if own:
                    state.last_session_meta_upload = own[-1]["ts"]
            state.session = None
        elif cmd == "next":
            state.pending = {"item": entry["item"], "platform": entry["platform"], "issued": _ts(entry)}
        elif cmd == "record":
            _apply_record(state, entry)
        elif cmd == "unblock":
            kind = entry.get("kind")
            state.blocks = [b for b in state.blocks if kind and b["kind"] != kind]
        elif cmd == "audit":
            state.last_audit = entry
    return state
