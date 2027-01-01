import hashlib
import json
from datetime import timezone
from typing import Optional

from .audit import _failed_item
from .lifecycle import fingerprint, issuable
from .media import sha256
from .timeutil import local_date

MODES = ("none", "hash")


def render_hash(item) -> Optional[str]:
    if item.render is None or not item.render.exists():
        return None
    return sha256(item.render)[:16]


def approved_fingerprint(item) -> str:
    """Kept apart from fingerprint, which old logs hold: adding a field there marks recorded uploads as changed."""
    extra = {"link": item.link, "expires": item.expires.astimezone(timezone.utc).isoformat() if item.expires else None}
    extra = {k: v for k, v in extra.items() if v}
    if not extra:
        return fingerprint(item)
    return hashlib.sha256(json.dumps([fingerprint(item), extra], sort_keys=True).encode("utf-8")).hexdigest()[:16]


def upcoming(manifest, state, now) -> list:
    return [it for it in sorted(manifest.items, key=lambda i: (i.scheduled, i.id))
            if issuable(state, it.id) and it.scheduled > now and not (it.expires and it.expires <= now)]


def plan(manifest, state, now) -> dict:
    items = upcoming(manifest, state, now)
    rows = [{"item": it.id, "platform": it.platform, "kind": it.kind, "scheduled": it.scheduled.isoformat(),
             "expires": it.expires.isoformat() if it.expires else None, "link": it.link,
             "fp": approved_fingerprint(it), "render": render_hash(it)} for it in items]
    signed = sorted((r["item"], r["fp"], r["render"]) for r in rows)
    digest = hashlib.sha256(json.dumps(signed).encode("utf-8")).hexdigest()[:16]
    rules = manifest.rules
    per = rules.meta_uploads_per_hour or rules.meta_uploads_per_session
    meta = [r["item"] for r in rows if r["platform"] in ("facebook", "instagram")]
    expired = [it.id for it in sorted(manifest.items, key=lambda i: (i.scheduled, i.id))
               if issuable(state, it.id) and it.expires and it.expires <= now]
    return {
        "hash": digest,
        "items": rows,
        "expired": expired,
        "meta_sessions": [meta[n:n + per] for n in range(0, len(meta), per)],
        "rules": {"meta_uploads_per_session": rules.meta_uploads_per_session,
                  "meta_uploads_per_hour": rules.meta_uploads_per_hour,
                  "meta_uploads_after_error_24h": rules.meta_uploads_after_error_24h,
                  "meta_gap_seconds": rules.meta_gap_seconds,
                  "meta_gap_random_seconds": rules.meta_gap_random_seconds,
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
    if approved["fp"] != approved_fingerprint(item) or approved["render"] != render_hash(item):
        return (f"{item.id} changed since approval by {approved['by']}; show the owner plan again and run "
                "approve with their name")
    return None


CATEGORIES = ("create", "live", "moved", "changed", "unreadable", "failed", "missing", "ambiguous", "unread", "unplanned")


def diff(manifest, state, readings, matches, now) -> dict:
    read = {(r.platform, r.account) for r in readings}
    found = {m.item.id: m for m in matches if m.item is not None and m.observed is not None and m.how != "ambiguous"}
    unsure = {m.item.id for m in matches if m.item is not None and m.how == "ambiguous"}
    waiting = {it.id for it in upcoming(manifest, state, now)}
    failed = {}
    for r in readings:
        for row in r.items:
            if row.status == "failed":
                it = _failed_item(manifest, state, row, failed)
                if it is not None:
                    failed[it.id] = row
    out = {c: [] for c in CATEGORIES}
    for it in sorted(manifest.items, key=lambda i: (i.scheduled, i.id)):
        if (it.platform, it.account) not in read:
            continue
        m = found.get(it.id)
        covered = any((r.platform, r.account) == (it.platform, it.account)
                      and r.covers(local_date(it.scheduled, manifest.timezone)) for r in readings)
        if it.id in unsure:
            out["ambiguous"].append(it.id)
        elif m is None and it.id not in failed and not covered:
            out["unread"].append(it.id)
        elif it.id in failed or (m is not None and m.observed.status == "failed"):
            out["failed"].append(it.id)
        elif m is not None:
            if m.moved:
                out["moved"].append(it.id)
            if m.caption_ok is not True:
                out["changed" if m.caption_ok is False else "unreadable"].append(it.id)
            elif not m.moved:
                out["live"].append(it.id)
        elif it.id in waiting:
            out["create"].append(it.id)
        else:
            out["missing"].append(it.id)
    for m in matches:
        if m.how == "unplanned" and m.observed is not None:
            o = m.observed
            out["unplanned"].append(f"{o.platform} {o.status} {o.scheduled.isoformat() if o.scheduled else 'unscheduled'}"
                                    f" {o.caption[:40]!r}")
    return out
