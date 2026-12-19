import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from social_planner import weekly
from social_planner.cli import main
from social_planner.manifest import load_manifest
from social_planner.model import Rules
from social_planner.state import State, replay
from tests.helpers import FakeClock, isolate_home, item, write_json, write_manifest

PARIS = ZoneInfo("Europe/Paris")


def plan_file(directory, tasks, ends_at="2026-12-20T08:11:00+01:00"):
    return write_json(directory, "weekly.json", {"read_at": "2026-12-14T09:00:00+01:00", "ends_at": ends_at,
                                                  "tasks": tasks})


def task(platform, kind, target, done=0):
    return {"platform": platform, "kind": kind, "target": target, "done": done}


class WeeklyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.now = datetime(2026, 12, 14, 10, 0, tzinfo=PARIS)

    def manifest(self, items=(), **rules):
        return load_manifest(write_manifest(self.dir, list(items) or [item("ig0", caption="C")], **rules))

    def fit(self, tasks, manifest=None, state=None, ends_at="2026-12-20T08:11:00+01:00"):
        plan = weekly.load(plan_file(self.dir, tasks, ends_at))
        return weekly.fit(plan, manifest or self.manifest(), state or State(), self.now)

    def test_ad_skipped(self):
        self.assertEqual(self.fit([task("facebook", "ad", 1)])[0].status, "skipped")

    def test_kind_post_counts_reels(self):
        manifest = self.manifest([item("fb0", platform="facebook", kind="reel", scheduled="2026-12-16T19:00",
                                       caption="C")])
        state = replay([
            {"ts": "2026-12-14T09:00:00+01:00", "cmd": "session-start", "id": "s1"},
            {"ts": "2026-12-14T09:00:00+01:00", "cmd": "next", "item": "fb0", "platform": "facebook"},
            {"ts": "2026-12-14T09:01:00+01:00", "cmd": "record", "item": "fb0", "platform": "facebook",
             "result": "uploaded", "matched": True, "platform_id": "1"}])
        result = self.fit([task("facebook", "post", 10, done=8)], manifest, state)[0]
        self.assertEqual((result.scheduled, result.gap, result.status), (1, 1, "reachable"))

    def test_order_instagram_stories_first(self):
        tasks = [task("facebook", "post", 1), task("facebook", "story", 2), task("instagram", "story", 2)]
        ends_at = "2026-12-14T10:05:00+01:00"
        fb_post, fb_story, ig_story = self.fit(tasks, ends_at=ends_at)
        self.assertEqual((ig_story.status, fb_story.status, fb_story.fits, fb_post.status),
                         ("reachable", "partly", 1, "unreachable"))

    def test_ends_at_past(self):
        results = self.fit([task("instagram", "story", 3), task("facebook", "post", 2, done=2)],
                           ends_at="2026-12-14T09:00:00+01:00")
        self.assertEqual([r.status for r in results], ["unreachable", "done"])
        self.assertEqual(weekly.capacity(State(), Rules(), PARIS, self.now,
                                         datetime(2026, 12, 14, 9, 0, tzinfo=PARIS)), {"facebook": 0, "instagram": 0})

    def test_capacity_respects_quiet_hours(self):
        ends = datetime(2026, 12, 15, 8, 0, tzinfo=PARIS)
        after_midnight = datetime(2026, 12, 15, 0, 30, tzinfo=PARIS)
        self.assertEqual(sum(weekly.capacity(State(), Rules(), PARIS, after_midnight, ends).values()), 3)
        before_midnight = datetime(2026, 12, 14, 23, 0, tzinfo=PARIS)
        self.assertEqual(sum(weekly.capacity(State(), Rules(), PARIS, before_midnight, ends).values()), 6)

    def test_capacity_over_a_day_respects_the_caps(self):
        start = datetime(2026, 12, 14, 7, 0, tzinfo=PARIS)
        ends = datetime(2026, 12, 15, 7, 0, tzinfo=PARIS)
        self.assertEqual(weekly.capacity(State(), Rules(), PARIS, start, ends), {"facebook": 5, "instagram": 5})

    def test_a_block_leaves_no_capacity(self):
        state = State()
        state.blocks = [{"kind": "restriction", "item": "x"}]
        self.assertEqual(sum(weekly.capacity(state, Rules(), PARIS, self.now, datetime(2026, 12, 20, tzinfo=PARIS))
                             .values()), 0)

    def test_bad_file(self):
        path = write_json(self.dir, "bad.json", {"read_at": "2026-12-14T09:00:00+01:00", "tasks": []})
        with self.assertRaises(ValueError) as caught:
            weekly.load(path)
        self.assertIn("ends_at", str(caught.exception))


class WeeklyCliTests(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.manifest = write_manifest(self.dir, [item("ig0", caption="C")])

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--manifest", str(self.manifest), *args], clock=FakeClock(), probe=None)
        return code, out.getvalue()

    def test_weekly_reports_one_line_per_task_and_writes_nothing(self):
        path = plan_file(self.dir, [task("instagram", "story", 11, done=4), task("facebook", "ad", 1)])
        code, out = self.run_cli("weekly", str(path))
        self.assertEqual(code, 0, out)
        self.assertIn("instagram story: 4 of 11 done, 0 scheduled, gap 7, fits 7 (reachable)", out)
        self.assertIn("facebook ad: skipped", out)
        self.assertFalse((self.dir / "planner-log.jsonl").exists())

    def test_weekly_exits_1_when_a_target_does_not_fit(self):
        path = plan_file(self.dir, [task("instagram", "story", 40)], ends_at="2026-12-15T10:00:00+01:00")
        code, out = self.run_cli("weekly", str(path))
        self.assertEqual(code, 1)
        self.assertIn("(partly)", out)


if __name__ == "__main__":
    unittest.main()
