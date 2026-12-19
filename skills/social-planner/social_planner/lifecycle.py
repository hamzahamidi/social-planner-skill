ISSUABLE = ("planned", "ready")

NEXT_STEP = {
    "reserved": "record it with the op next printed",
    "unknown": "read the platform and run reconcile",
    "submitted_ok": "nothing: it is done",
    "caption_mismatch": "fix the caption on the platform and record caption-fixed",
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


def item_state(state, item_id: str) -> str:
    return state.items.get(item_id, {}).get("state", "planned")


def issuable(state, item_id: str) -> bool:
    return item_state(state, item_id) in ISSUABLE
