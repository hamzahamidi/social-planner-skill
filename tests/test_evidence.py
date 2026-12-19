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
        code, out, _ = self.run_cli("record", "ig0", "--result", "caption-fixed", "--caption-readback", "Caption 0",
                                    "--apply")
        self.assertEqual(code, 0, out)

    def test_deleting_a_render_after_upload_changes_nothing(self):
        data = json.loads(self.manifest.read_text(encoding="utf-8"))
        render = self.dir / "ig0.mp4"
        render.write_bytes(b"x" * 10)
        data["items"][0]["render"] = str(render)
        self.manifest.write_text(json.dumps(data), encoding="utf-8")
        self.upload("ig0", "Caption 0", "111")
        render.unlink()
        self.assertEqual(self.states()["ig0"], "submitted_ok")

    def test_status_waits_for_the_session_break_after_a_full_session(self):
        for n in range(3):
            self.upload(f"ig{n}", f"Caption {n}", str(n))
        self.run_cli("session", "end", "--apply")
        status = json.loads(self.run_cli("status", "--json")[1])
        self.assertEqual(status["next_meta_upload"], "2026-12-14T11:04:00+01:00")

    def test_status_shows_ramp(self):
        self.upload("ig0", "Caption 0", "111")
        self.clock.advance(8 * 86400)
        status = json.loads(self.run_cli("status", "--json")[1])
        self.assertEqual((status["meta_cap_24h"], status["clean_days"]), (10, 1))
        self.assertIn("of 10 (1 clean days with uploads, next step at the earliest 2026-12-28)",
                      self.run_cli("status")[1])

    def test_a_published_row_moves_the_item_to_published_seen(self):
        self.upload("ig0", "Caption 0", "111")
        self.audit([seen("2026-12-15T19:00", "Caption 0", status="published", platform_id="111")])
        self.assertEqual(self.states()["ig0"], "published_seen")


    def test_a_reading_taken_before_the_upload_is_not_evidence_about_it(self):
        data = reading("instagram", [seen("2026-12-16T19:00", "Caption 1")])
        data["read_at"] = self.clock.now().isoformat()
        data["complete"] = True
        early = str(write_json(self.dir, "early.json", data))
        self.clock.advance(60)
        self.upload("ig0", "Caption 0", "111")
        self.run_cli("audit", early, "--apply")
        self.assertEqual(self.states()["ig0"], "submitted_ok")

    def test_verified_counts_only_items_still_done(self):
        self.upload("ig0", "Caption 0", "111")
        self.assertIn("Verified: 1 of 3", self.run_cli("status")[1])
        self.audit([seen("2026-12-15T19:00", "Caption 0", status="failed", platform_id="111")])
        self.assertIn("Verified: 0 of 3", self.run_cli("status")[1])

    def test_a_reading_dated_in_the_future_is_refused(self):
        data = reading("instagram", [seen("2026-12-15T19:00", "Caption 0")])
        data["read_at"] = "2026-12-15T10:00:00+01:00"
        code, out, _ = self.run_cli("audit", str(write_json(self.dir, "future.json", data)), "--apply")
        self.assertEqual(code, 1)
        self.assertIn("in the future", out)


class ReconcileTests(EvidenceTests):
    def reading_now(self, rows, complete=True, minutes_after=20):
        self.clock.advance(minutes_after * 60)
        data = reading("instagram", rows)
        data["read_at"] = self.clock.now().isoformat()
        data["complete"] = complete
        return str(write_json(self.dir, "now.json", data))

    def status(self):
        return json.loads(self.run_cli("status", "--json")[1])

    def test_a_reserved_item_found_live_is_settled_and_counted(self):
        self.run_cli("next", "--apply")
        path = self.reading_now([seen("2026-12-15T19:00", "Caption 0", platform_id="777")])
        code, out, _ = self.run_cli("reconcile", path, "--apply")
        self.assertEqual(code, 0, out)
        status = self.status()
        self.assertEqual((status["states"]["ig0"], status["pending"], status["meta_uploads_24h"]),
                         ("submitted_ok", None, 1))
        self.clock.advance(120)
        self.assertIn("NEXT ig1", self.run_cli("next", "--apply")[1])

    def test_an_unknown_error_found_live_lifts_the_unknown_block(self):
        op = op_of(self.run_cli("next", "--apply")[1])
        self.run_cli("record", "ig0", "--result", "error", "--message", "spinner never stopped", "--op", op, "--apply")
        self.assertIn("unknown", [b["kind"] for b in self.status()["blocks"]])
        path = self.reading_now([seen("2026-12-15T19:00", "Caption 0")])
        self.assertEqual(self.run_cli("reconcile", path, "--apply")[0], 0)
        status = self.status()
        self.assertEqual((status["states"]["ig0"], status["blocks"], status["meta_uploads_24h"]),
                         ("submitted_ok", [], 1))

    def test_an_item_absent_from_a_complete_reading_becomes_absent_and_is_not_reissued(self):
        op = op_of(self.run_cli("next", "--apply")[1])
        self.run_cli("record", "ig0", "--result", "error", "--message", "tab closed", "--op", op, "--apply")
        path = self.reading_now([seen("2026-12-16T19:00", "Caption 1")])
        self.assertEqual(self.run_cli("reconcile", path, "--apply")[0], 0)
        self.assertEqual(self.status()["states"]["ig0"], "absent")
        self.assertIn("NEXT ig1", self.run_cli("next", "--apply")[1])

    def test_an_incomplete_or_early_reading_settles_nothing(self):
        self.run_cli("next", "--apply")
        path = self.reading_now([seen("2026-12-16T19:00", "Caption 1")], complete=True, minutes_after=5)
        self.assertEqual(self.run_cli("reconcile", path, "--apply")[0], 1)
        path = self.reading_now([seen("2026-12-16T19:00", "Caption 1")], complete=False)
        self.assertEqual(self.run_cli("reconcile", path, "--apply")[0], 1)
        self.assertEqual(self.status()["states"]["ig0"], "reserved")

    def test_a_reserved_item_with_two_candidate_rows_stays_unsettled(self):
        self.run_cli("next", "--apply")
        path = self.reading_now([seen("2026-12-15T19:00", "", duration_s=None),
                                 seen("2026-12-15T19:00", "", duration_s=None)])
        self.assertEqual(self.run_cli("reconcile", path, "--apply")[0], 1)
        self.assertEqual(self.status()["states"]["ig0"], "reserved")

    def test_an_unknown_block_without_doubt_points_to_unblock(self):
        op = op_of(self.run_cli("next", "--apply")[1])
        self.run_cli("record", "ig0", "--result", "error", "--message", "odd banner", "--outcome", "none",
                     "--op", op, "--apply")
        path = self.reading_now([seen("2026-12-16T19:00", "Caption 1")])
        code, out, _ = self.run_cli("reconcile", path, "--apply")
        self.assertEqual(code, 1)
        self.assertIn("unblock --kind unknown", out)

    def test_a_stale_reading_is_refused(self):
        self.run_cli("next", "--apply")
        path = self.reading_now([seen("2026-12-15T19:00", "Caption 0")])
        self.clock.advance(2 * 3600)
        code, out, _ = self.run_cli("reconcile", path, "--apply")
        self.assertEqual(code, 1)
        self.assertIn("fresh readings", out)


    def test_retry_needs_the_owner_and_a_settled_state(self):
        op = op_of(self.run_cli("next", "--apply")[1])
        self.run_cli("record", "ig0", "--result", "error", "--message", "tab closed", "--op", op, "--apply")
        code, out, _ = self.run_cli("retry", "ig0", "--reason", "owner: try again", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("reconcile", out)
        path = self.reading_now([seen("2026-12-16T19:00", "Caption 1")])
        self.run_cli("reconcile", path, "--apply")
        self.assertEqual(self.run_cli("retry", "ig0", "--reason", " ", "--apply")[0], 1)
        self.assertEqual(self.run_cli("retry", "ig0", "--reason", "owner: post it again", "--apply")[0], 0)
        self.assertIn("NEXT ig0", self.run_cli("next", "--apply")[1])

    def test_an_upload_recorded_without_an_id_can_be_released_by_the_owner(self):
        op = op_of(self.run_cli("next", "--apply")[1])
        self.run_cli("record", "ig0", "--result", "uploaded", "--caption-readback", "Wrong", "--op", op, "--apply")
        self.run_cli("record", "ig0", "--result", "draft-deleted", "--owner-approved", "--apply")
        self.run_cli("unblock", "--kind", "caption-mismatch", "--reason", "owner deleted it", "--apply")
        self.clock.advance(120)
        self.assertIn("NEXT ig0", self.run_cli("next", "--apply")[1])


    def test_status_lists_items_needing_attention_with_the_command(self):
        op = op_of(self.run_cli("next", "--apply")[1])
        self.run_cli("record", "ig0", "--result", "error", "--message", "tab closed", "--op", op, "--apply")
        code, out, _ = self.run_cli("status")
        self.assertEqual(code, 1)
        self.assertIn("ig0: unknown; read the platform and run reconcile", out)
        self.assertIn("States: planned 2, unknown 1", out)
        self.assertIn("Next Meta upload allowed at", out)


if __name__ == "__main__":
    unittest.main()
