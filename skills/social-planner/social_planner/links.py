import difflib
import re
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from .lifecycle import item_state

PLAY_REFERRER_MAX = 512
APP_STORE_HOSTS = ("apps.apple.com", "itunes.apple.com")
PLAY_HOSTS = ("play.google.com",)


def utm(item, campaign) -> dict:
    return {"utm_source": item.platform, "utm_medium": "social", "utm_campaign": campaign or item.group,
            "utm_content": item.id}


def tag(url: str, item, campaign=None):
    parts = urlsplit(url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    names = {k for k, _ in query}
    notes = []
    host = parts.netloc.lower()
    if host in APP_STORE_HOSTS:
        if "ct" not in names:
            query.append(("ct", item.id))
        if "mt" not in names:
            query.append(("mt", "8"))
        if "pt" not in names:
            notes.append("no pt= provider token: copy it from a campaign link made in App Store Connect")
    elif host in PLAY_HOSTS:
        if "referrer" not in names:
            referrer = urlencode(utm(item, campaign))
            if len(quote(referrer, safe="")) > PLAY_REFERRER_MAX:
                notes.append(f"referrer longer than {PLAY_REFERRER_MAX} characters once encoded; left out")
            else:
                query.append(("referrer", referrer))
    else:
        query += [(k, v) for k, v in utm(item, campaign).items() if k not in names]
    return urlunsplit(parts._replace(query=urlencode(query, quote_via=quote))), notes


def proposals(manifest, state, campaign=None) -> list:
    out = []
    for it in manifest.items:
        if not it.link:
            continue
        tagged, notes = tag(it.link, it, campaign)
        row = {"item": it.id, "link": it.link, "tagged": tagged, "notes": notes, "caption_file": None,
               "diff": "", "action": "none"}
        current = item_state(state, it.id)
        reserved = state.pending and state.pending.get("item") == it.id
        if tagged == it.link or tagged in it.caption:
            row["action"] = "already tagged"
        elif reserved:
            row["action"] = "skipped: next has issued this item and its upload is not recorded yet"
        elif current not in ("planned", "ready"):
            row["action"] = f"skipped: the item is {current}, so its caption is already uploaded"
        elif not whole_link(it.link).search(it.caption):
            row["action"] = "link not in the caption as a whole URL; nothing to rewrite"
        elif it.caption_file is None:
            row["action"] = "inline caption: edit the manifest by hand"
            row["diff"] = _diff(it.caption, replace_link(it.caption, it.link, tagged), it.id)
        else:
            row["action"] = "rewrite"
            row["caption_file"] = str(it.caption_file)
            row["diff"] = _diff(it.caption, replace_link(it.caption, it.link, tagged), str(it.caption_file))
        out.append(row)
    users = {}
    for it in manifest.items:
        if it.caption_file is not None:
            users.setdefault(str(it.caption_file), []).append(it.id)
    for row in out:
        shared = users.get(row["caption_file"] or "", [])
        if row["action"] == "rewrite" and len(shared) > 1:
            row["action"] = f"caption file shared by {', '.join(shared)}: one tag cannot fit each; split the file"
    return out


def whole_link(link):
    return re.compile(re.escape(link) + r"(?![\w/?&=#%~+-]|\.\w)")


def replace_link(text, link, tagged) -> str:
    return whole_link(link).sub(lambda _: tagged, text)


def _diff(old, new, name) -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), f"a/{name}", f"b/{name}"))


def apply(manifest, rows) -> list:
    written = []
    for row in rows:
        if row["action"] != "rewrite":
            continue
        it = manifest.by_id(row["item"])
        text = it.caption_file.read_text(encoding="utf-8")
        it.caption_file.with_name(it.caption_file.name + ".pre-links").write_text(text, encoding="utf-8")
        it.caption_file.write_text(replace_link(text, it.link, row["tagged"]), encoding="utf-8")
        written.append(row["caption_file"])
    return written
