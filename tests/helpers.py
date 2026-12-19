import json
import re
import os
import tempfile
from unittest import mock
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


def write_json(tmpdir, name, data):
    path = Path(tmpdir) / name
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def reading(platform, items, account="main", range_from="2026-12-14", range_to="2026-12-31"):
    return {
        "platform": platform,
        "account": account,
        "read_at": "2026-12-13T20:45:00+01:00",
        "source": "test",
        "range": {"from": range_from, "to": range_to},
        "items": items,
    }


def seen(scheduled="2026-12-15T19:00", caption="Hello", status="scheduled", **extra):
    base = {"status": status, "scheduled": scheduled, "caption": caption}
    base.update(extra)
    return base


def isolate_home(testcase) -> Path:
    home = tempfile.TemporaryDirectory(prefix="social-planner-home-")
    testcase.addCleanup(home.cleanup)
    patch = mock.patch.dict(os.environ, {"SOCIAL_PLANNER_HOME": home.name})
    patch.start()
    testcase.addCleanup(patch.stop)
    return Path(home.name)


def op_of(output: str) -> str:
    found = re.search(r"--op ([0-9a-f]{12})", output)
    if not found:
        raise AssertionError(f"no reservation op in: {output}")
    return found.group(1)
