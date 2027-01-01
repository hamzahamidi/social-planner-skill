import math
from datetime import timedelta

from . import approval, errors, pacing, requirements
from .captions import compare, looks_truncated
from .lifecycle import NEXT_STEP, fingerprint, issuable, item_state
from .state import last_upload
from .timeutil import iso
from .youtube import video_id

RESULTS = ("uploaded", "error", "caption-fixed", "draft-deleted")


class Refusal(Exception):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def expected_text(item) -> str:
    if item.platform == "youtube" and item.title:
        return f"{item.title}\n\n{item.caption}"
    return item.caption


def session_start(state, rules, now) -> dict:
    if state.session:
        raise Refusal(f"session {state.session['id']} is already open")
    if state.unknown_safety:
        raise Refusal(f"the log holds a {state.unknown_safety[0]['cmd']} entry this version does not know; "
                      "upgrade the planner before uploading")
    if state.meta_uploads and not rules.meta_uploads_per_hour:
        allowed = last_upload(state) + timedelta(minutes=rules.meta_session_break_minutes)
        if now < allowed:
            raise Refusal(f"next session allowed at {iso(allowed)}")
    return {"cmd": "session-start", "id": now.strftime("s%Y%m%dT%H%M%S")}


def session_end(state, now) -> dict:
    if not state.session:
        raise Refusal("no open session")
    if state.pending:
        raise Refusal(f"item {state.pending['item']} is still pending; record it before ending the session")
    return {"cmd": "session-end", "id": state.session["id"]}


def _block(state, kind):
    return next((b for b in state.blocks if b["kind"] == kind), None)


def _check_meta(state, rules, now, platform=None, tz=None):
    if state.unknown_safety:
        raise Refusal(f"the log holds a {state.unknown_safety[0]['cmd']} entry this version does not know; "
                      "upgrade the planner before uploading")
    if not state.session:
        raise Refusal("no open session")
    restriction = _block(state, "restriction")
    if restriction:
        raise Refusal(f"blocked: restriction on {restriction.get('item')}; only the owner can lift it with "
                      "unblock --kind restriction")
    unknown = _block(state, "unknown")
    if unknown:
        raise Refusal(f"blocked: the error on {unknown.get('item')} may have saved a post; run reconcile with a fresh "
                      "reading of the platform, or the owner can lift it with unblock --kind unknown")
    auth = _block(state, "auth")
    if auth:
        raise Refusal(f"blocked: sign-in problem on {auth.get('item')}; once the owner has signed in, "
                      "unblock --kind auth")
    free = pacing.hour_end([u["ts"] for u in state.meta_uploads], rules, now)
    if free:
        raise Refusal(f"hourly limit of {rules.meta_uploads_per_hour} Meta uploads reached; next upload allowed at "
                      f"{iso(free)}")
    if not rules.meta_uploads_per_hour and len(state.session_meta_uploads()) >= rules.meta_uploads_per_session:
        raise Refusal(f"session cap of {rules.meta_uploads_per_session} Meta uploads reached")
    if state.meta_uploads:
        wait = (pacing.gap_end(state, rules) - now).total_seconds()
        if wait > 0:
            raise Refusal(f"wait {math.ceil(wait)} s after the last Meta upload")
    recent = [u for u in state.meta_uploads if u["ts"] > now - timedelta(hours=24)]
    cap = pacing.ramp(state, rules, now).cap
    if len(recent) >= cap:
        raise Refusal(f"24 h cap of {cap} Meta uploads reached")
    if platform and sum(1 for u in recent if u.get("platform") == platform) >= rules.meta_uploads_per_platform_24h:
        raise Refusal(f"{platform} cap of {rules.meta_uploads_per_platform_24h} uploads in 24 h reached")
    until = pacing.quiet_until(rules, tz, now) if tz else None
    if until:
        raise Refusal(f"quiet hours until {until}: no Meta uploads at night")


def _check_link_quota(manifest, state, item, now):
    quota = (manifest.rules.link_quota or {}).get(item.platform)
    if not item.counts_as_link_post or quota is None:
        return
    month = now.astimezone(manifest.timezone).strftime("%Y-%m")
    used = sum(1 for u in state.meta_uploads if u.get("link") and u.get("platform") == item.platform
               and u["ts"].astimezone(manifest.timezone).strftime("%Y-%m") == month)
    if used >= quota:
        entry = requirements.find("link_quota", item.platform)
        cite = f" ({entry.cite()})" if entry else ""
        raise Refusal(f"{item.platform} link quota of {quota} for {month} reached{cite}; plan this post without "
                      "a link or wait for next month")


def next_item(manifest, state, now, platform=None, item_id=None) -> dict:
    if state.paused:
        raise Refusal(f"paused at {state.paused['ts']}: {state.paused['reason']}; only the owner can lift it with "
                      "resume --reason")
    if state.pending:
        raise Refusal(f"item {state.pending['item']} is still pending; record it first")
    mismatch = _block(state, "caption-mismatch")
    if mismatch:
        raise Refusal(f"blocked: caption-mismatch on {mismatch.get('item')}; fix the caption and record caption-fixed")
    if item_id is not None:
        chosen = _named_item(manifest, state, now, platform, item_id)
    else:
        candidates = [
            it for it in sorted(manifest.items, key=lambda i: i.scheduled)
            if issuable(state, it.id) and it.scheduled > now and (platform is None or it.platform == platform)
            and not (it.expires and it.expires <= now)
        ]
        if not candidates:
            raise Refusal("nothing left to upload")
        chosen = candidates[0]
    if chosen.is_meta:
        if state.login_pending:
            other = state.login_pending
            raise Refusal(f"the Meta login is reserved for {other['item']} from {other.get('manifest')}; "
                          "that upload must be recorded first")
        _check_meta(state, manifest.rules, now, chosen.platform, manifest.timezone)
        _check_link_quota(manifest, state, chosen, now)
    if manifest.rules.require_next_video and chosen.lacks_next_video:
        raise Refusal(f"{chosen.id} has no next_video and rules.require_next_video is on; set the video it leads to, "
                      "or false if the owner wants none")
    refusal = approval.check(manifest, state, chosen)
    if refusal:
        raise Refusal(refusal)
    return {"cmd": "next", "item": chosen.id, "platform": chosen.platform, "fp": fingerprint(chosen)}


def _named_item(manifest, state, now, platform, item_id):
    chosen = next((it for it in manifest.items if it.id == item_id), None)
    if chosen is None:
        raise Refusal(f"unknown item {item_id}")
    current = item_state(state, chosen.id, fingerprint(chosen))
    if not issuable(state, chosen.id):
        reason = f"{item_id} is {current}; next step: {NEXT_STEP.get(current, 'tell the owner')}"
        if chosen.id in state.uploaded:
            ids = ", ".join(sorted(state.uploaded[chosen.id]))
            reason += (f". It was uploaded as {ids}: never upload it again. Once the owner has deleted that post, "
                       "record draft-deleted with its platform id and --owner-approved")
        raise Refusal(reason)
    if platform is not None and chosen.platform != platform:
        raise Refusal(f"{item_id} is on {chosen.platform}, not {platform}")
    if chosen.scheduled <= now:
        raise Refusal(f"{item_id} was scheduled for a time that has passed")
    if chosen.expires and chosen.expires <= now:
        raise Refusal(f"{item_id} expired at {chosen.expires.isoformat()}; tell the owner")
    return chosen


def next_video_step(item) -> str:
    link = f"https://youtu.be/{item.next_video}"
    if item.kind == "short":
        return f"Set Related video to {link} in the Short's details, then save."
    return (f"Add an end screen with {link} and a Subscribe button, clear of anything on screen in the last "
            "5 to 20 seconds, then save.")


def instructions(item, op=None) -> list:
    tag = f" --op {op}" if op else ""
    steps = [
        f"Upload {item.render} to {item.platform} ({item.account}) as a {item.kind}, scheduled {iso(item.scheduled)}.",
        "Post to this one platform only; do not cross-post from the same composer.",
        "Paste the caption exactly as given.",
        "After saving, open the saved post and read the full caption back from the platform.",
        f"Then run: record {item.id} --result uploaded --caption-readback <text> --platform-id <id>{tag} --apply",
        f"On any error, run: record {item.id} --result error --error-code CODE{tag} --apply, then stop.",
    ]
    if item.platform == "youtube" and item.title:
        steps.insert(3, "Read back the title too and pass it with --title-readback.")
    if item.next_video:
        steps[-2:-2] = [next_video_step(item),
                        "Reload, read the linked video back, and pass its id or link with --next-video-readback."]
    return steps


def record(manifest, state, item_id, result, now, readback=None, platform_id=None, code=None,
           message=None, owner_approved=False, op=None, error_class=None, outcome="unknown",
           next_video_readback=None) -> dict:
    if result not in RESULTS:
        raise Refusal(f"result must be one of {', '.join(RESULTS)}")
    try:
        item = manifest.by_id(item_id)
    except KeyError:
        raise Refusal(f"unknown item {item_id}")
    entry = {"cmd": "record", "item": item.id, "platform": item.platform, "result": result, "fp": fingerprint(item)}
    if item.counts_as_link_post:
        entry["link"] = True
    if platform_id:
        entry["platform_id"] = platform_id
    if result in ("uploaded", "error") and (not state.pending or state.pending["item"] != item.id):
        raise Refusal(f"item {item.id} was not issued by next; run next first")
    if result in ("uploaded", "error") and state.pending.get("op"):
        if op != state.pending["op"]:
            raise Refusal(f"pass --op {state.pending['op']}: the reservation next printed for {item.id}"
                          if op is None else f"op {op} does not match the reservation for {item.id}")
        entry["op"] = op
    if result == "uploaded" and state.pending and state.pending.get("fp") and state.pending["fp"] != entry["fp"]:
        entry["changed_since_next"] = True
    if result == "caption-fixed" and item_state(state, item.id) != "caption_mismatch" and not any(
        b["kind"] == "caption-mismatch" and b.get("item") == item.id for b in state.blocks
    ):
        raise Refusal(f"no caption-mismatch block on {item.id}; caption-fixed only clears a recorded mismatch")
    if result in ("uploaded", "caption-fixed"):
        if readback is None:
            raise Refusal("a caption readback is required: read the saved caption back from the platform")
        if result == "uploaded" and item.next_video:
            seen = video_id(next_video_readback)
            if seen is None:
                raise Refusal(f"pass --next-video-readback with the video {item.id} links to, as saved on YouTube")
            if seen != item.next_video:
                raise Refusal(f"{item.id} leads to {seen}, not {item.next_video}; fix it on YouTube and read it back")
            entry["next_video"] = seen
        entry["matched"] = compare(expected_text(item), readback, item.platform)
        if not entry["matched"] and looks_truncated(readback):
            raise Refusal("the readback looks truncated; open the post and read the full caption")
        if not entry["matched"] and result == "uploaded":
            entry["block"] = {"kind": "caption-mismatch", "item": item.id}
    if result == "error":
        if outcome not in errors.OUTCOMES:
            raise Refusal(f"--outcome must be one of {', '.join(errors.OUTCOMES)}")
        if outcome == "none" and not (message or "").strip():
            raise Refusal("--outcome none needs --message with what shows nothing was saved, such as the composer "
                          "still open with Schedule disabled")
        if error_class is not None and error_class not in errors.ORDER:
            raise Refusal(f"--class must be one of {', '.join(errors.ORDER)}")
        entry["code"] = str(code) if code is not None else None
        if message:
            entry["message"] = message
        entry["class"] = errors.resolve(item.platform, entry["code"], message, manifest.rules.restriction_codes,
                                        error_class)
        entry["outcome"] = outcome
        entry["counts"] = errors.counts_as_upload(entry["class"], outcome)
        kind = errors.LOGIN_BLOCK.get(entry["class"]) if item.is_meta else None
        if kind:
            entry["block"] = {"kind": kind, "item": item.id, "code": entry["code"]}
    if result == "draft-deleted":
        if not owner_approved:
            raise Refusal("draft-deleted needs --owner-approved: delete only after the owner's explicit yes")
        entry["owner_approved"] = True
    return entry


RETRYABLE = ("absent", "failed", "gone", "refused", "rejected")


def retry(manifest, state, item_id, reason) -> dict:
    try:
        item = manifest.by_id(item_id)
    except KeyError:
        raise Refusal(f"unknown item {item_id}")
    if not reason or not reason.strip():
        raise Refusal("a reason is required: quote the owner's instruction")
    current = item_state(state, item.id, fingerprint(item))
    if current not in RETRYABLE:
        raise Refusal(f"{item.id} is {current}; retry only works on {', '.join(RETRYABLE)}. "
                      f"Next step: {NEXT_STEP.get(current, 'next will issue it')}")
    return {"cmd": "retry", "item": item.id, "from": current, "reason": reason.strip()}


def unblock(state, reason, kind=None) -> dict:
    if not state.blocks:
        raise Refusal("no active block")
    if not reason or not reason.strip():
        raise Refusal("a reason is required: quote the owner's instruction")
    kinds = sorted({b["kind"] for b in state.blocks})
    if kind is None and (set(kinds) - {"caption-mismatch"} or len(kinds) > 1):
        raise Refusal(f"name the block to lift with --kind: active blocks are {', '.join(kinds)}")
    if kind is not None and kind not in kinds:
        raise Refusal(f"no {kind} block is active; active blocks are {', '.join(kinds)}")
    entry = {"cmd": "unblock", "reason": reason.strip()}
    if kind:
        entry["kind"] = kind
    return entry
