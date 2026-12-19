import csv
import io
from datetime import timezone
from pathlib import Path

from . import __version__
from .timeutil import iso

COLUMNS = ["id", "group", "platform", "account", "kind", "scheduled", "expires", "topic", "language", "title", "link",
           "replaces", "render", "caption"]
REQUIRED = ("id", "platform", "kind", "scheduled", "caption")
LIMIT = 75


def _render(it, base):
    if it.render is None:
        return ""
    try:
        return Path(it.render).relative_to(base).as_posix()
    except ValueError:
        return Path(it.render).as_posix()


def to_csv(manifest) -> str:
    tz = manifest.timezone
    base = manifest.path.parent
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    for it in manifest.items:
        values = {
            "id": it.id, "group": it.group, "platform": it.platform, "account": it.account, "kind": it.kind,
            "scheduled": iso(it.scheduled.astimezone(tz)), "expires": iso(it.expires.astimezone(tz)) if it.expires else "",
            "topic": it.topic, "language": it.language, "title": it.title, "link": it.link, "replaces": it.replaces,
            "render": _render(it, base), "caption": it.caption,
        }
        writer.writerow(["" if values[c] is None else values[c] for c in COLUMNS])
    return out.getvalue()


def from_csv(text: str) -> list:
    """Manifest items from exported CSV. An empty cell means the key is absent, except caption."""
    reader = csv.DictReader(io.StringIO(text, newline=""))
    missing = [c for c in REQUIRED if c not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"CSV lacks the columns {', '.join(missing)}")
    rows = []
    for record in reader:
        row = {c: record[c] for c in COLUMNS if c in record and (record[c] or c == "caption")}
        rows.append(row)
    return rows


def escape(text: str) -> str:
    text = text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return text.replace("\r\n", "\\n").replace("\r", "\\n").replace("\n", "\\n")


def fold(line: str) -> str:
    """RFC 5545 section 3.1: at most 75 octets per line, continuation lines start with one space."""
    parts, current, size = [], [], 0
    for ch in line:
        width = len(ch.encode("utf-8"))
        room = LIMIT if not parts else LIMIT - 1
        if size + width > room:
            parts.append("".join(current))
            current, size = [], 0
        current.append(ch)
        size += width
    parts.append("".join(current))
    return "\r\n ".join(parts)


def _utc(dt) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def to_ics(manifest, now) -> bytes:
    stem = manifest.path.stem
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:-//social-planner//social-planner {__version__}//EN",
             "CALSCALE:GREGORIAN", "METHOD:PUBLISH"]
    for it in manifest.items:
        details = [f"Item {it.id} on {it.platform} {it.account}"]
        if it.topic:
            details.append(f"Topic: {it.topic}")
        if it.link:
            details.append(f"Link: {it.link}")
        description = (it.caption + "\n\n" if it.caption else "") + "\n".join(details)
        lines += ["BEGIN:VEVENT", f"UID:{escape(it.id)}@{escape(stem)}.social-planner", f"DTSTAMP:{_utc(now)}",
                  f"DTSTART:{_utc(it.scheduled)}", f"SUMMARY:{escape(f'{it.platform} {it.kind}: {it.title or it.id}')}",
                  f"DESCRIPTION:{escape(description)}"]
        if it.topic:
            lines.append(f"CATEGORIES:{escape(it.topic)}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "".join(fold(line) + "\r\n" for line in lines).encode("utf-8")
