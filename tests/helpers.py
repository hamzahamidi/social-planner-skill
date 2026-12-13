import json
from datetime import datetime, timedelta, timezone
from pathlib import Path


def write_manifest(tmpdir, items, timezone_name="Europe/Paris", **rules):
    path = Path(tmpdir) / "manifest.json"
    data = {"version": 1, "timezone": timezone_name, "rules": rules, "items": items}
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def item(id, platform="instagram", scheduled="2026-12-15T19:00", caption="Hello", **extra):
    base = {"id": id, "platform": platform, "kind": "reel", "caption": caption, "scheduled": scheduled}
    if platform == "youtube":
        base["kind"] = "short"
    elif platform == "x":
        base["kind"] = "video"
    base.update(extra)
    return base


class FakeClock:
    def __init__(self, start="2026-12-14T10:00:00+01:00"):
        self.current = datetime.fromisoformat(start)

    def now(self):
        return self.current

    def advance(self, seconds):
        self.current = self.current + timedelta(seconds=seconds)
        return self.current


UTC = timezone.utc
