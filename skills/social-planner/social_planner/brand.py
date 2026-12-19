import fnmatch
import json
import re
from pathlib import Path

from . import requirements, textlimits

FILE = "brand.json"
KEYS = {"name", "languages", "voice", "banned_words", "required_credits", "hashtags", "link_policy", "handles",
        "inventory"}
POLICIES = ("allow", "no-url", "no-url-after-quota")
SELECTORS = ("platforms", "kinds", "topics", "ids")


def path_for(manifest_path) -> Path:
    return Path(manifest_path).resolve().parent / FILE


def _is_count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _texts(value):
    return isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value)


def _check(raw, problems):
    for key in sorted(set(raw) - KEYS):
        problems.append(f"unknown key {key}")
    for key in ("languages", "banned_words"):
        if key in raw and not _texts(raw[key]):
            problems.append(f"{key} must be a list of {'words' if key == 'banned_words' else 'language codes'}")
            raw.pop(key)
    if "inventory" in raw and not _texts(raw["inventory"]):
        problems.append("inventory must be a list of glob patterns, such as renders/**/*.mp4")
        raw.pop("inventory")
    credits = raw.get("required_credits", [])
    if not isinstance(credits, list) or not all(
            isinstance(c, dict) and isinstance(c.get("pattern"), str) and c["pattern"].strip()
            and all(_texts(c.get(s, ["x"])) for s in SELECTORS) for c in credits):
        problems.append("required_credits must be a list of objects with a pattern and optional "
                        "platforms, kinds, topics and ids lists")
        raw.pop("required_credits", None)
    tags = raw.get("hashtags", {})
    if not isinstance(tags, dict):
        problems.append("hashtags must be an object with max and required")
        raw.pop("hashtags")
    else:
        if "max" in tags and not _is_count(tags["max"]):
            problems.append("hashtags.max must be a whole number")
            tags.pop("max")
        if "required" in tags and not _texts(tags["required"]):
            problems.append("hashtags.required must be a list of hashtags")
            tags.pop("required")
    policy = raw.get("link_policy", {})
    if not isinstance(policy, dict):
        problems.append("link_policy must map a platform to a policy")
        raw.pop("link_policy")
    else:
        for platform in sorted(policy):
            if policy[platform] not in POLICIES:
                problems.append(f'link_policy.{platform} must be "allow", "no-url" or "no-url-after-quota"')
                policy.pop(platform)
    return raw


def load(manifest_path):
    """Return (profile or None, problems). Problems are warnings: a broken brand file never stops a command."""
    path = path_for(manifest_path)
    if not path.exists():
        return None, []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        return None, [f"cannot read it ({exc.strerror})"]
    except json.JSONDecodeError as exc:
        return None, [f"invalid JSON at line {exc.lineno}: {exc.msg}"]
    if not isinstance(raw, dict):
        return None, ["it must be a JSON object"]
    problems = []
    return _check(raw, problems), problems


def _word(text, word):
    return re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", text, re.IGNORECASE) is not None


def _applies(credit, it):
    values = {"platforms": it.platform, "kinds": it.kind, "topics": it.topic, "ids": it.id}
    for selector, value in values.items():
        wanted = credit.get(selector)
        if wanted is not None and not any(value is not None and fnmatch.fnmatchcase(value, w) for w in wanted):
            return False
    return True


def _plural(count, word):
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _link_limit(manifest, platform):
    entry = requirements.find("link_quota", platform)
    return manifest.rules.link_quota.get(platform, entry.value if entry else None)


def _policy_findings(manifest, policy):
    found = []
    tz = manifest.timezone
    used = {}
    for it in sorted(manifest.items, key=lambda i: (i.scheduled, i.id)):
        rule = policy.get(it.platform, "allow")
        has_url = bool(textlimits.URL.search(it.caption))
        if rule == "no-url" and has_url:
            found.append((it.id, f"caption has a URL, and the {it.platform} link policy is no-url"))
        if rule != "no-url-after-quota" or it.is_story:
            continue
        limit = _link_limit(manifest, it.platform)
        month = it.scheduled.astimezone(tz).strftime("%Y-%m")
        count = used.get((it.platform, month), 0)
        if limit is not None and has_url and count >= limit:
            found.append((it.id, f"caption has a URL after the {limit} {it.platform} link posts allowed in {month} "
                                 "(link policy no-url-after-quota)"))
        if it.counts_as_link_post:
            used[(it.platform, month)] = count + 1
    return found


def check(manifest, profile) -> list:
    found = []
    banned = profile.get("banned_words", [])
    credits = profile.get("required_credits", [])
    tags = profile.get("hashtags", {})
    languages = profile.get("languages")
    for it in manifest.items:
        for field_name in ("caption", "title"):
            text = getattr(it, field_name) or ""
            for word in banned:
                if _word(text, word):
                    found.append((it.id, f'{field_name} uses the banned word "{word}"'))
        for credit in credits:
            if it.is_story or not _applies(credit, it) or credit["pattern"] in it.caption:
                continue
            why = f" ({credit['when']})" if isinstance(credit.get("when"), str) and credit["when"].strip() else ""
            found.append((it.id, f'caption lacks the credit "{credit["pattern"]}"{why}'))
        if "max" in tags:
            count = textlimits.hashtags(it.caption)
            if count > tags["max"]:
                found.append((it.id, f"caption has {_plural(count, 'hashtag')}, the brand maximum is {tags['max']}"))
        present = {t.lower() for t in textlimits.HASHTAG.findall(it.caption)}
        for tag in tags.get("required", []):
            if not it.is_story and tag.lower() not in present:
                found.append((it.id, f"caption lacks the hashtag {tag}"))
        if languages and it.language and it.language not in languages:
            found.append((it.id, f"language {it.language} is not one of {', '.join(languages)}"))
    order = {it.id: n for n, it in enumerate(manifest.items)}
    found.extend(sorted(_policy_findings(manifest, profile.get("link_policy", {})), key=lambda f: order[f[0]]))
    return found


def findings(manifest) -> list:
    """Return (item id or None, message) pairs for validate, every one a warning."""
    profile, problems = load(manifest.path)
    out = [(None, f"{FILE}: {p}") for p in problems]
    if profile is not None:
        out.extend((item_id, f"{FILE}: {message}") for item_id, message in check(manifest, profile))
    return out
