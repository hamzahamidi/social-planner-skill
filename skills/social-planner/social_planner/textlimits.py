import re

URL = re.compile(r"https?://\S+", re.IGNORECASE)
HASHTAG = re.compile(r"(?<![\w#])#\w+")
MENTION = re.compile(r"(?<![\w@])@[\w.]+")
LIGHT = ((0x0000, 0x10FF), (0x2000, 0x200D), (0x2010, 0x201F), (0x2032, 0x2037))
URL_WEIGHT = 23
ZWJ = 0x200D


def hashtags(text: str) -> int:
    return len(HASHTAG.findall(text))


def mentions(text: str) -> int:
    return len(MENTION.findall(text))


def _weight(code: int) -> int:
    if 0xFE00 <= code <= 0xFE0F or 0x1F3FB <= code <= 0x1F3FF:
        return 0
    return 1 if any(lo <= code <= hi for lo, hi in LIGHT) else 2


def x_weighted_length(text: str) -> int:
    total, joined = 0, False
    for part in URL.split(text):
        for ch in part:
            code = ord(ch)
            if code == ZWJ:
                joined = True
                continue
            if joined:
                joined = False
                continue
            total += _weight(code)
    return total + URL_WEIGHT * len(URL.findall(text))
