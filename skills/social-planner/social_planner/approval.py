import hashlib
import json
from typing import Optional

from .lifecycle import fingerprint, issuable
from .media import sha256

MODES = ("none", "hash")


def render_hash(item) -> Optional[str]:
    if item.render is None or not item.render.exists():
        return None
    return sha256(item.render)[:16]


def upcoming(manifest, state, now) -> list:
    return [it for it in sorted(manifest.items, key=lambda i: (i.scheduled, i.id))
            if issuable(state, it.id) and it.scheduled > now and not (it.expires and it.expires <= now)]


def plan(manifest, state, now) -> dict:
    items = upcoming(manifest, state, now)
    rows = [{"item": it.id, "platform": it.platform, "kind": it.kind, "scheduled": it.scheduled.isoformat(),
             "expires": it.expires.isoformat() if it.expires else None, "link": it.link,
             "fp": fingerprint(it), "render": render_hash(it)} for it in items]
    signed = sorted((r["item"], r["fp"], r["render"]) for r in rows)
    digest = hashlib.sha256(json.dumps(signed).encode("utf-8")).hexdigest()[:16]
    rules = manifest.rules
    per = rules.meta_uploads_per_session
    meta = [r["item"] for r in rows if r["platform"] in ("facebook", "instagram")]
    return {
        "hash": digest,
        "items": rows,
        "meta_sessions": [meta[n:n + per] for n in range(0, len(meta), per)],
        "rules": {"meta_uploads_per_session": per, "meta_gap_seconds": rules.meta_gap_seconds,
                  "meta_uploads_per_24h": rules.meta_uploads_per_24h,
                  "meta_session_break_minutes": rules.meta_session_break_minutes,
                  "link_quota": rules.link_quota, "approval": rules.approval},
    }


def check(manifest, state, item) -> Optional[str]:
    if manifest.rules.approval != "hash":
        return None
    approved = state.approved.get(item.id)
    if approved is None:
        return f"{item.id} is not in an approved plan; show the owner plan and run approve with their name"
    if approved["fp"] != fingerprint(item) or approved["render"] != render_hash(item):
        return (f"{item.id} changed since approval by {approved['by']}; show the owner plan again and run "
                "approve with their name")
    return None
