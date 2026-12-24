from .timeutil import iso


def _caption_start(text, width=48):
    text = " ".join((text or "").split())
    if not text:
        return "(no caption)"
    return text if len(text) <= width else text[: width - 3] + "..."


def _when(dt):
    return iso(dt) if dt else "no date"


def findings_text(findings) -> str:
    if not findings:
        return "OK: no problems found."
    return "\n".join(f"{f.level.upper()} {f.item or '-'}: {f.message}" for f in findings)


def findings_json(findings) -> dict:
    return {"findings": [{"level": f.level, "item": f.item, "message": f.message} for f in findings]}


def _match_json(m):
    return {
        "item": m.item.id if m.item else None,
        "how": m.how,
        "caption_ok": m.caption_ok,
        "observed": _observed_json(m.observed) if m.observed else None,
    }


def _observed_json(o):
    return {
        "platform": o.platform, "account": o.account, "platform_id": o.platform_id, "status": o.status,
        "scheduled": _when(o.scheduled) if o.scheduled else None, "caption_start": _caption_start(o.caption),
    }


def story_json(w):
    return {"platform": w.platform, "week": f"{w.iso_year}-W{w.iso_week:02d}", "live": w.live,
            "planned": w.planned, "status": w.status, "manual": w.manual}


def _violation_json(v):
    return {"rule": v.rule, "platform": v.platform, "account": v.account, "from": v.start.isoformat(),
            "to": v.end.isoformat(), "topic": v.topic, "posts": list(v.posts), "message": v.message}


def mix_text(rows) -> str:
    return "\n".join(
        f"{r['platform']} {r['account']} {r['week']}: " + ", ".join(f"{t} {n}" for t, n in r["topics"].items())
        for r in rows) or "No posts."


def audit_json(report) -> dict:
    return {
        "summary": report.summary(),
        "missing": [m.item.id for m in report.missing],
        "thin_days": [{"platform": p, "day": d.isoformat(), "live": n, "minimum": k} for p, d, n, k in report.thin_days],
        "caption_problems": [_match_json(m) for m in report.caption_problems],
        "ambiguous": [_match_json(m) for m in report.ambiguous],
        "ghosts": [_observed_json(o) for o in report.ghosts],
        "unplanned": [_observed_json(o) for o in report.unplanned],
        "story_weeks": [story_json(w) for w in report.story_weeks],
        "variety": [_violation_json(v) for v in report.variety],
        "no_topic": report.no_topic,
        "reading_warnings": report.reading_warnings,
        "id_problems": report.id_problems,
        "moved": [{"item": m.item.id, "planned": _when(m.item.scheduled), "observed": _when(m.observed.scheduled),
                   "status": m.observed.status} for m in report.moved],
    }


def moved_text(m) -> str:
    planned = m.item.scheduled
    return f"{m.item.id}: planned {_when(planned)}, platform shows {_when(m.observed.scheduled.astimezone(planned.tzinfo))}"


def audit_text(report) -> str:
    lines = [f"Matched {len(report.live_matches())} planned posts."]

    def section(title, rows):
        if rows:
            lines.append("")
            lines.append(f"{title} ({len(rows)})")
            lines.extend(f"  {r}" for r in rows)

    section("Readings to redo", report.reading_warnings)
    section("Platform ids that do not match", report.id_problems)
    section("Missing on the platform", [f"{m.item.id}: {m.item.platform} {_when(m.item.scheduled)}" for m in report.missing])
    section("Moved to another time", [moved_text(m) for m in report.moved])
    section("Days below the minimum", [f"{p} {d.isoformat()}: {n} live, minimum {k}" for p, d, n, k in report.thin_days])
    section("Caption problems", [
        f"{m.item.id}: {'caption unreadable (truncated)' if m.caption_ok is None else 'caption differs'}, "
        f"platform shows \"{_caption_start(m.observed.caption)}\"" for m in report.caption_problems
    ])
    section("Ambiguous, check by hand", [
        f"{m.item.id} has no unique match" if m.item else
        f"{m.observed.platform} {_when(m.observed.scheduled)} \"{_caption_start(m.observed.caption)}\""
        for m in report.ambiguous
    ])
    section("Failed rows (ghosts, never fill a gap)", [
        f"{o.platform} {_when(o.scheduled)} \"{_caption_start(o.caption)}\"" for o in report.ghosts
    ])
    section("Live but not in the manifest", [
        f"{o.platform} {_when(o.scheduled)} \"{_caption_start(o.caption)}\"" for o in report.unplanned
    ])
    section("Story weeks off target", [
        f"{w.platform} {w.iso_year}-W{w.iso_week:02d}: {max(w.live, w.planned)} ({w.status})"
        for w in report.story_weeks if w.status != "ok"
    ])
    section("Variety rules broken", [v.message for v in report.variety])
    section("No topic, so the variety rules cannot count them", report.no_topic)
    return "\n".join(lines)


def drafts_json(lines) -> dict:
    return {"drafts": [{
        "delete": line.delete,
        "reason": line.reason,
        "draft": _observed_json(line.draft),
        "replacement": line.replacement.id if line.replacement else None,
        "replacement_platform_id": line.replacement_platform_id,
    } for line in lines]}


def drafts_text(lines) -> str:
    if not lines:
        return "No drafts found."
    delete = [l for l in lines if l.delete]
    keep = [l for l in lines if not l.delete]
    out = []
    if delete:
        out.append(f"Deletion list ({len(delete)}). Delete nothing until the owner says yes.")
        for l in delete:
            d = l.draft
            out.append(f"  DELETE {d.platform} draft {d.platform_id or '(no id)'} \"{_caption_start(d.caption)}\", "
                       f"replaced by {l.replacement.id} ({l.replacement_platform_id or 'id unknown'}, "
                       f"{_when(l.replacement.scheduled)})")
    if keep:
        out.append(f"Keep ({len(keep)})")
        for l in keep:
            d = l.draft
            out.append(f"  KEEP {d.platform} draft {d.platform_id or '(no id)'} \"{_caption_start(d.caption)}\": {l.reason}")
    return "\n".join(out)


def stories_text(weeks) -> str:
    rows = []
    for w in weeks:
        manual = f", manual with link sticker: {', '.join(w.manual)}" if w.manual else ""
        rows.append(f"{w.platform} {w.iso_year}-W{w.iso_week:02d}: planned {w.planned}, live {w.live}, {w.status}{manual}")
    return "\n".join(rows) or "No Story platforms configured."
