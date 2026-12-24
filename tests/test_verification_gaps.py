import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from social_planner.cli import main
from social_planner.lifecycle import fingerprint
from social_planner.manifest import load_manifest
from social_planner.media import Probe
from tests.helpers import FakeClock, isolate_home, item, op_of, reading, seen, write_json, write_manifest


def probe(path):
    return Probe(duration_s=20.0, size_bytes=100, video_codec="h264", width=1080, height=1920)


class Base(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "a.mp4").write_bytes(b"A")
        self.clock = FakeClock()
        self.items = [item("ig0", caption="Caption 0", render="a.mp4")]

    def write(self, **rules):
        self.manifest = write_manifest(self.dir, self.items, **rules)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--manifest", str(self.manifest), *args], clock=self.clock, probe=probe)
        return code, out.getvalue() + err.getvalue()


class MovedPostTests(Base):
    def setUp(self):
        super().setUp()
        self.write(stories_per_week={"min": 0, "max": 9, "platforms": []})
        self.run_cli("session", "start", "--apply", "--new-log")
        op = op_of(self.run_cli("next", "--apply")[1])
        self.run_cli("record", "ig0", "--result", "uploaded", "--caption-readback", "Caption 0",
                     "--platform-id", "P1", "--op", op, "--apply")

    def read(self, command, *rows, **range_kw):
        path = write_json(self.dir, "ig.json", reading("instagram", list(rows), **range_kw))
        code, out = self.run_cli(command, str(path), "--json")
        return code, json.loads(out), self.run_cli(command, str(path))[1]

    def test_a_post_moved_by_two_hours_is_not_live_as_planned(self):
        row = seen("2026-12-15T21:00", "Caption 0", platform_id="P1")
        code, result, text = self.read("diff", row)
        self.assertEqual((code, result["live"], result["moved"]), (1, [], ["ig0"]))
        self.assertIn("planned 2026-12-15T19:00:00+01:00, platform shows 2026-12-15T21:00:00+01:00", text)
        code, result, text = self.read("audit", row)
        self.assertEqual((code, result["summary"]["moved"]), (1, 1))
        self.assertEqual(result["moved"], [{"item": "ig0", "planned": "2026-12-15T19:00:00+01:00",
                                            "observed": "2026-12-15T21:00:00+01:00", "status": "scheduled"}])
        self.assertIn("Moved to another time (1)", text)

    def test_a_reading_in_another_time_zone_is_compared_and_shown_in_the_planned_one(self):
        same = seen("2026-12-15T18:00:00+00:00", "Caption 0", platform_id="P1")
        self.assertEqual(self.read("diff", same)[1]["live"], ["ig0"])
        later = seen("2026-12-15T20:00:00+00:00", "Caption 0", platform_id="P1")
        self.assertIn("platform shows 2026-12-15T21:00:00+01:00", self.read("diff", later)[2])

    def test_the_same_time_is_live(self):
        row = seen("2026-12-15T19:00", "Caption 0", platform_id="P1")
        code, result, _ = self.read("diff", row)
        self.assertEqual((code, result["live"], result["moved"]), (0, ["ig0"], []))
        self.assertEqual(self.read("audit", row)[0], 0)

    def test_a_scheduled_post_has_no_margin_and_a_published_one_has_fifteen_minutes(self):
        for status, minute, moved in (("scheduled", "19:01", True), ("published", "19:15", False),
                                      ("published", "19:16", True), ("published", "18:44", True)):
            with self.subTest(status=status, minute=minute):
                row = seen(f"2026-12-15T{minute}", "Caption 0", status=status, platform_id="P1")
                self.assertEqual(self.read("diff", row)[1]["moved"], ["ig0"] if moved else [])

    def test_a_post_without_a_visible_time_is_not_called_moved(self):
        row = seen(None, "Caption 0", platform_id="P1")
        self.assertEqual(self.read("diff", row)[1]["moved"], [])

    def test_a_moved_post_with_a_wrong_caption_is_reported_for_both(self):
        result = self.read("diff", seen("2026-12-15T21:00", "Other text", platform_id="P1"))[1]
        self.assertEqual((result["moved"], result["changed"], result["live"]), (["ig0"], ["ig0"], []))

    def test_a_post_moved_into_the_days_read_is_found_by_its_id(self):
        row = seen("2026-12-20T19:00", "Caption 0", platform_id="P1")
        result = self.read("diff", row, range_from="2026-12-19", range_to="2026-12-21")[1]
        self.assertEqual((result["moved"], result["unread"], result["unplanned"]), (["ig0"], [], []))

    def test_an_unreadable_caption_is_not_a_different_one(self):
        row = seen("2026-12-15T19:00", "Capt", platform_id="P1", caption_complete=False)
        code, result, text = self.read("diff", row)
        self.assertEqual((code, result["unreadable"], result["changed"], result["live"]), (1, ["ig0"], [], []))
        self.assertIn("read the full caption again", text)


class ApprovedFieldsTests(Base):
    def setUp(self):
        super().setUp()
        self.items[0].update(link="https://example.com/a", expires="2026-12-15T22:00")
        self.write(approval="hash")
        self.run_cli("session", "start", "--apply", "--new-log")
        self.hash = self.plan_hash()
        self.run_cli("approve", "--hash", self.hash, "--by", "Owner", "--apply")

    def plan_hash(self):
        return json.loads(self.run_cli("plan", "--json")[1])["hash"]

    def test_unchanged_is_issued(self):
        self.assertIn("NEXT ig0", self.run_cli("next", "--apply")[1])

    def test_a_link_or_expiry_changed_or_removed_after_approval_is_refused(self):
        original = dict(self.items[0])
        for change in ({"link": "https://example.com/b"}, {"link": None}, {"expires": "2026-12-15T23:00"},
                       {"expires": None}):
            with self.subTest(change=change):
                self.items[0] = {k: v for k, v in {**original, **change}.items() if v is not None}
                self.write(approval="hash")
                self.assertNotEqual(self.plan_hash(), self.hash)
                code, out = self.run_cli("next", "--apply")
                self.assertEqual(code, 1)
                self.assertIn("changed since approval by Owner", out)

    def test_the_same_moment_written_with_an_offset_keeps_the_approval(self):
        self.items[0]["expires"] = "2026-12-15T21:00+00:00"
        self.write(approval="hash")
        self.assertEqual(self.plan_hash(), self.hash)

    def test_plan_shows_the_link_the_owner_approves(self):
        self.assertIn("link https://example.com/a", self.run_cli("plan")[1])

    def test_a_link_leaves_the_fingerprint_of_recorded_uploads_alone(self):
        before = fingerprint(load_manifest(self.manifest).by_id("ig0"))
        self.items[0]["link"] = "https://example.com/b"
        self.write(approval="hash")
        self.assertEqual(fingerprint(load_manifest(self.manifest).by_id("ig0")), before)


if __name__ == "__main__":
    unittest.main()
