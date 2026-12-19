import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from social_planner.cli import main
from social_planner.media import Probe
from tests.helpers import FakeClock, isolate_home, item, op_of, reading, seen, write_json, write_manifest


def probe(path):
    return Probe(duration_s=20.0, size_bytes=100, video_codec="h264", width=1080, height=1920)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.home = isolate_home(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        items = [item(f"ig{n}", scheduled=f"2026-12-{15 + n}T19:00", caption=f"Caption {n}") for n in range(3)]
        self.manifest = write_manifest(self.dir, items)
        self.clock = FakeClock()
        self.run_cli("session", "start", "--apply", "--new-log")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--manifest", str(self.manifest), *args], clock=self.clock, probe=probe)
        return code, out.getvalue(), err.getvalue()

    def upload(self, item_id, caption, platform_id):
        op = op_of(self.run_cli("next", "--apply", "--item", item_id)[1])
        self.run_cli("record", item_id, "--result", "uploaded", "--caption-readback", caption,
                     "--platform-id", platform_id, "--op", op, "--apply")
        self.clock.advance(120)

    def audit(self, rows, complete=False):
        data = reading("instagram", rows)
        data["read_at"] = self.clock.now().isoformat()
        data["complete"] = complete
        path = write_json(self.dir, "ig.json", data)
        return self.run_cli("audit", str(path), "--apply")

    def states(self):
        return json.loads(self.run_cli("status", "--json")[1])["states"]

    def test_a_failed_row_moves_a_submitted_item_to_failed(self):
        self.upload("ig0", "Caption 0", "111")
        self.audit([seen("2026-12-15T19:00", "Caption 0", status="failed", platform_id="111")])
        self.assertEqual(self.states()["ig0"], "failed")

    def test_a_complete_reading_without_a_submitted_item_marks_it_gone(self):
        self.upload("ig0", "Caption 0", "111")
        self.audit([seen("2026-12-16T19:00", "Caption 1")], complete=True)
        self.assertEqual(self.states()["ig0"], "gone")

    def test_an_incomplete_reading_never_marks_anything_gone(self):
        self.upload("ig0", "Caption 0", "111")
        self.audit([seen("2026-12-16T19:00", "Caption 1")], complete=False)
        self.assertEqual(self.states()["ig0"], "submitted_ok")

    def test_a_planned_item_found_live_with_another_caption_is_not_issued(self):
        self.audit([seen("2026-12-15T19:00", "Caption 0 with a typo", platform_id="555")])
        self.assertEqual(self.states()["ig0"], "caption_mismatch")
        self.assertIn("NEXT ig1", self.run_cli("next", "--apply")[1])

    def test_a_published_row_moves_the_item_to_published_seen(self):
        self.upload("ig0", "Caption 0", "111")
        self.audit([seen("2026-12-15T19:00", "Caption 0", status="published", platform_id="111")])
        self.assertEqual(self.states()["ig0"], "published_seen")


if __name__ == "__main__":
    unittest.main()
