import re
import unicodedata

_SPACES = re.compile(r"[ \t    ]+")
_BLANK_RUNS = re.compile(r"\n{3,}")
_URL = re.compile(r"https?://\S+")
_TRUNCATION = re.compile(r"(…|\.\.\.)\s*(more|plus)?$|(see more|voir plus|show more)$", re.IGNORECASE)


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [_SPACES.sub(" ", line).strip() for line in text.split("\n")]
    return _BLANK_RUNS.sub("\n\n", "\n".join(lines)).strip()


def _for_platform(text: str, platform: str) -> str:
    text = normalise(text)
    if platform == "x":
        text = _URL.sub("<url>", text)
    return text


def compare(expected: str, observed: str, platform: str) -> bool:
    return _for_platform(expected, platform) == _for_platform(observed, platform)


def looks_truncated(text: str) -> bool:
    return bool(_TRUNCATION.search(normalise(text)))
