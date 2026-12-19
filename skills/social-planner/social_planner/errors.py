import json
import re
from pathlib import Path

ORDER = ("transient", "composer-refused", "rate-limit", "auth", "content-rejected", "unknown", "restriction")
LOGIN_BLOCK = {"restriction": "restriction", "unknown": "unknown", "auth": "auth"}
NO_SLOT = {"transient", "composer-refused"}
NO_RAMP_RESET = {"transient", "composer-refused", "auth"}
OUTCOMES = ("none", "unknown")

_DATA = json.loads((Path(__file__).parent / "data" / "errors.json").read_text(encoding="utf-8"))


def classify(platform, code, message, restriction_codes=()) -> str:
    return match(platform, code, message, restriction_codes) or "unknown"


def match(platform, code, message, restriction_codes=()):
    if code is not None and str(code) in restriction_codes:
        return "restriction"
    for row in _DATA["codes"]:
        if code is not None and str(code) == row["code"]:
            return row["class"]
    text = (message or "").lower()
    for row in _DATA["patterns"]:
        if platform in row.get("platforms", [platform]) and re.search(row["pattern"], text):
            return row["class"]
    return None


def resolve(platform, code, message, restriction_codes=(), claimed=None) -> str:
    shipped = classify(platform, code, message, restriction_codes)
    if claimed is None:
        return shipped
    return max(shipped, claimed, key=ORDER.index)


def counts_as_upload(error_class: str, outcome: str) -> bool:
    return not (error_class in NO_SLOT and outcome == "none")


def resets_ramp(error_class: str) -> bool:
    return error_class not in NO_RAMP_RESET
