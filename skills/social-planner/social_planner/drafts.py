from dataclasses import dataclass
from typing import Optional

from .captions import compare


@dataclass
class DraftLine:
    draft: object
    replacement: Optional[object]
    replacement_platform_id: Optional[str]
    delete: bool
    reason: str


def _owner(manifest, state, draft):
    if draft.platform_id:
        for item_id, ids in state.platform_ids.items():
            if draft.platform_id in ids:
                try:
                    return manifest.by_id(item_id)
                except KeyError:
                    return None
    if draft.caption.strip():
        for it in manifest.items:
            if (it.platform, it.account) == (draft.platform, draft.account) and compare(it.caption, draft.caption, it.platform):
                return it
    return None


def run_drafts(manifest, readings, state, report) -> list:
    live = report.verified_live()
    deleted = {d["platform_id"] for d in state.deleted_drafts if d.get("platform_id")}
    lines = []
    for r in readings:
        for draft in r.items:
            if draft.status != "draft" or (draft.platform_id and draft.platform_id in deleted):
                continue
            owner = _owner(manifest, state, draft)
            if owner is None:
                lines.append(DraftLine(draft, None, None, False, "no planned post matches this draft"))
                continue
            replacement = next((it for it in manifest.items if it.replaces == owner.id), owner)
            verified = state.verified.get(replacement.id)
            if not verified:
                lines.append(DraftLine(draft, replacement, None, False, "replacement not verified"))
                continue
            if draft.platform_id and draft.platform_id == verified.get("platform_id"):
                lines.append(DraftLine(draft, replacement, verified.get("platform_id"), False,
                                       "this draft is the verified upload itself"))
                continue
            if replacement.id not in live:
                lines.append(DraftLine(draft, replacement, verified.get("platform_id"), False, "replacement not live"))
                continue
            lines.append(DraftLine(draft, replacement, live[replacement.id] or verified.get("platform_id"), True,
                                   "replacement verified and live"))
    return lines
