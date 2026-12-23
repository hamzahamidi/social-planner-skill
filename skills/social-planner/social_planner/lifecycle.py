import hashlib
import json

ISSUABLE = ("planned", "ready")
SUBMITTED = ("submitted", "submitted_ok", "caption_mismatch", "scheduled_seen", "published_seen")
DONE = ("submitted_ok", "scheduled_seen", "published_seen")
ATTENTION = ("submitted", "unknown", "caption_mismatch", "failed", "gone", "absent", "refused", "rejected", "changed")

NEXT_STEP = {
    "reserved": "record it with the op next printed",
    "unknown": "read the platform and run reconcile",
    "submitted": "read the provider's post list and run record --evidence with it, or read the platform and run audit",
    "submitted_ok": "nothing: it is done",
    "caption_mismatch": "fix the caption on the platform, then record caption-fixed or audit again",
    "scheduled_seen": "nothing: a reading shows it scheduled",
    "published_seen": "nothing: a reading shows it published",
    "failed": "tell the owner; retry needs their reason",
    "gone": "tell the owner; retry needs their reason",
    "absent": "tell the owner; retry needs their reason",
    "refused": "fix the content, then the owner can retry it",
    "rejected": "tell the owner; the platform removed or rejected it",
    "changed": "tell the owner: the manifest changed after it was submitted",
}


def error_state(entry: dict) -> str:
    if "outcome" not in entry:
        return "ready"
    if entry["outcome"] == "unknown":
        return "unknown"
    return {"composer-refused": "refused", "content-rejected": "rejected"}.get(entry.get("class"), "ready")


def fingerprint(item) -> str:
    parts = [item.platform, item.account, item.kind, item.caption, item.title, item.scheduled.isoformat(),
             item.render.name if item.render else None]
    if item.next_video:
        parts.append(item.next_video)
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def item_state(state, item_id: str, fp: str = None) -> str:
    row = state.items.get(item_id, {})
    current = row.get("state", "planned")
    if current in SUBMITTED and fp and row.get("fp") and row["fp"] != fp:
        return "changed"
    return current


def issuable(state, item_id: str) -> bool:
    return item_state(state, item_id) in ISSUABLE
