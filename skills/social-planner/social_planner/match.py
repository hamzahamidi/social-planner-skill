from dataclasses import dataclass
from typing import Optional

from .captions import compare, looks_truncated
from .timeutil import local_date

DURATION_TOLERANCE_S = 0.5


@dataclass
class Match:
    item: Optional[object]
    observed: Optional[object]
    how: str
    caption_ok: Optional[bool] = None


def _slot(dt):
    return dt.replace(second=0, microsecond=0) if dt else None


def caption_status(item, observed) -> Optional[bool]:
    if not observed.caption_complete or looks_truncated(observed.caption):
        return None
    expected = item.caption
    if item.platform == "youtube" and item.title:
        return compare(item.caption, observed.caption, item.platform) or compare(
            f"{item.title}\n\n{item.caption}", observed.caption, item.platform
        )
    return compare(expected, observed.caption, item.platform) and bool(observed.caption.strip()) == bool(expected.strip())


def _covered_items(manifest, readings):
    keyed = {(r.platform, r.account): [] for r in readings}
    for r in readings:
        keyed[(r.platform, r.account)].append(r)
    covered = []
    for it in manifest.items:
        rs = keyed.get((it.platform, it.account))
        if rs and any(r.covers(local_date(it.scheduled, manifest.timezone)) for r in rs):
            covered.append(it)
    return covered


def match(manifest, readings, state, durations) -> list:
    items = _covered_items(manifest, readings)
    observed = [o for r in readings for o in r.items if o.live]
    results = []

    def pair(it, ob, how):
        items.remove(it)
        observed.remove(ob)
        results.append(Match(it, ob, how, caption_status(it, ob)))

    for it in list(items):
        ids = state.platform_ids.get(it.id, [])
        for ob in observed:
            if ob.platform_id and ob.platform_id in ids and (ob.platform, ob.account) == (it.platform, it.account):
                pair(it, ob, "id")
                break

    for it in list(items):
        for ob in observed:
            if (ob.platform, ob.account) != (it.platform, it.account) or _slot(ob.scheduled) != _slot(it.scheduled):
                continue
            if ob.caption.strip() and caption_status(it, ob):
                pair(it, ob, "caption")
                break

    slots = {}
    for ob in observed:
        if ob.scheduled:
            slots.setdefault((ob.platform, ob.account, _slot(ob.scheduled)), []).append(ob)
    for key, obs in slots.items():
        cands = [it for it in items if (it.platform, it.account, _slot(it.scheduled)) == key]
        if not cands:
            continue
        for ob in list(obs):
            if ob.duration_s is None:
                continue
            close = [it for it in cands if it.id in durations and abs(durations[it.id] - ob.duration_s) <= DURATION_TOLERANCE_S]
            if len(close) == 1:
                pair(close[0], ob, "duration")
                cands.remove(close[0])
                obs.remove(ob)
        if len(cands) == 1 and len(obs) == 1:
            pair(cands[0], obs[0], "slot")
        elif cands and obs:
            for it in cands:
                items.remove(it)
                results.append(Match(it, None, "ambiguous"))
            for ob in obs:
                observed.remove(ob)
                results.append(Match(None, ob, "ambiguous"))

    results.extend(Match(it, None, "missing") for it in items)
    results.extend(Match(None, ob, "unplanned") for ob in observed)
    return results
