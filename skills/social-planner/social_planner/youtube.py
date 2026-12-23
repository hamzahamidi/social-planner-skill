import re
from typing import Optional

VIDEO_ID = re.compile(r"(?:https?://)?(?:(?:www\.|m\.)?youtube\.com/(?:watch\?(?:[^#\s]*&)?v=|shorts/|live/)|youtu\.be/)?"
                      r"([A-Za-z0-9_-]{11})(?:[?&#/]\S*)?")


def video_id(text) -> Optional[str]:
    found = VIDEO_ID.fullmatch(text.strip()) if isinstance(text, str) else None
    return found.group(1) if found else None
