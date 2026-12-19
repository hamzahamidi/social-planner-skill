import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from social_planner.cli import main
from social_planner.media import Probe
from tests.helpers import FakeClock, isolate_home, item, reading, seen, write_json, write_manifest


def probe(path):
    return Probe(duration_s=20.0, size_bytes=100, video_codec="h264", width=1080, height=1920)


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        (self.dir / "a.mp4").write_bytes(b"A")
        self.items = [item(f"ig{n}", scheduled=f"2026-12-{15 + n}T19:00", caption=f"Caption {n}", render="a.mp4")
                      for n in range(3)]
        self.clock = FakeClock()
        self.write(self.items)
        self.run_cli("session", "start", "--apply", "--new-log")

    def write(self, items, approval="hash"):
        self.manifest = write_manifest(self.dir, items, approval=approval)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--manifest", str(self.manifest), *args], clock=self.clock, probe=probe)
        return code, out.getvalue()

    def plan_hash(self):
        return json.loads(self.run_cli("plan", "--json")[1])["hash"]

    def approve(self):
        return self.run_cli("approve", "--hash", self.plan_hash(), "--by", "Owner", "--apply")

    def test_next_refuses_an_item_that_was_never_approved(self):
        code, out = self.run_cli("next", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("not in an approved plan", out)
        self.assertEqual(self.approve()[0], 0)
        self.assertIn("NEXT ig0", self.run_cli("next", "--apply")[1])

    def test_an_edited_caption_is_refused_as_changed_since_approval(self):
        self.approve()
        self.items[0]["caption"] = "Caption 0, edited after approval"
        self.write(self.items)
        code, out = self.run_cli("next", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("ig0 changed since approval by Owner", out)

    def test_a_replaced_render_is_refused(self):
        self.approve()
        (self.dir / "a.mp4").write_bytes(b"B")
        self.assertIn("changed since approval", self.run_cli("next", "--apply")[1])

    def test_removing_an_item_keeps_the_others_approved(self):
        self.approve()
        self.write(self.items[1:])
        self.assertIn("NEXT ig1", self.run_cli("next", "--apply")[1])

    def test_approve_refuses_a_hash_the_plan_no_longer_has(self):
        old = self.plan_hash()
        self.items[2]["caption"] = "changed"
        self.write(self.items)
        code, out = self.run_cli("approve", "--hash", old, "--by", "Owner", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("something changed since it was shown", out)

    def test_the_same_inputs_give_the_same_plan(self):
        self.assertEqual(self.run_cli("plan", "--json")[1], self.run_cli("plan", "--json")[1])

    def test_approval_none_keeps_todays_behaviour(self):
        self.write(self.items, approval="none")
        self.assertIn("NEXT ig0", self.run_cli("next", "--apply")[1])


    def test_validate_warns_while_approval_is_off(self):
        self.write(self.items, approval="none")
        self.assertIn('rules.approval is "none"', self.run_cli("validate")[1])
        self.write(self.items, approval="hash")
        self.assertNotIn("rules.approval", self.run_cli("validate")[1])


    def test_diff_puts_each_item_in_one_category(self):
        self.write(self.items + [item("yt", platform="youtube", scheduled="2026-12-20T19:00", caption="Y", title="T")])
        rows = [seen("2026-12-15T19:00", "Caption 0"), seen("2026-12-16T19:00", "Caption 1 with a typo"),
                seen("2026-12-19T19:00", "Something else")]
        path = write_json(self.dir, "ig.json", reading("instagram", rows))
        code, out = self.run_cli("diff", str(path), "--json")
        result = json.loads(out)
        self.assertEqual((result["live"], result["changed"], result["create"]), (["ig0"], ["ig1"], ["ig2"]))
        self.assertEqual(len(result["unplanned"]), 1)
        self.assertEqual(code, 1)

    def test_diff_reports_a_failed_row(self):
        rows = [seen("2026-12-15T19:00", "Caption 0", status="failed")]
        result = json.loads(self.run_cli("diff", str(write_json(self.dir, "ig.json", reading("instagram", rows))),
                                         "--json")[1])
        self.assertEqual(result["failed"], ["ig0"])


    def test_diff_never_calls_a_possibly_live_post_to_upload(self):
        rows = [seen("2026-12-15T19:00", "", duration_s=None), seen("2026-12-15T19:00", "", duration_s=None)]
        result = json.loads(self.run_cli("diff", str(write_json(self.dir, "ig.json", reading("instagram", rows))),
                                         "--json")[1])
        self.assertIn("ig0", result["ambiguous"])
        self.assertNotIn("ig0", result["create"])

    def test_diff_leaves_days_outside_the_reading_unread(self):
        data = reading("instagram", [seen("2026-12-15T19:00", "Caption 0")])
        data["range"] = {"from": "2026-12-15", "to": "2026-12-15"}
        result = json.loads(self.run_cli("diff", str(write_json(self.dir, "ig.json", data)), "--json")[1])
        self.assertEqual((result["live"], result["unread"]), (["ig0"], ["ig1", "ig2"]))

    def test_diff_warns_about_an_old_reading(self):
        data = reading("instagram", [seen("2026-12-15T19:00", "Caption 0")])
        data["read_at"] = "2026-10-01T09:00:00+02:00"
        code, out = self.run_cli("diff", str(write_json(self.dir, "ig.json", data)))
        self.assertEqual(code, 1)
        self.assertIn("WARNING: instagram main: read at 2026-10-01", out)


    def test_plan_lists_expired_items_outside_the_hash(self):
        before = self.plan_hash()
        self.items.append(item("late", scheduled="2026-12-20T19:00", caption="L", expires="2026-12-14T09:00"))
        self.write(self.items)
        shown = json.loads(self.run_cli("plan", "--json")[1])
        self.assertEqual((shown["expired"], shown["hash"]), (["late"], before))
        self.assertIn("expired at", self.run_cli("validate")[1])


if __name__ == "__main__":
    unittest.main()
