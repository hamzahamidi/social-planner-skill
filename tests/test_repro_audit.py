"""Reproductions for docs/roadmap/REPOSITORY_AUDIT.md.

Each test pins the current behaviour behind one confirmed finding (ids such as A1 match the audit),
and passes today. The fix for a finding must change the assertion it names, so the change is visible here.
"""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from social_planner import gate
from social_planner.cli import COMMANDS, Context, build_parser, main
from social_planner.gate import Refusal
from social_planner.log import read_log, stamp
from social_planner.manifest import load_manifest
from social_planner.media import Probe
from social_planner.state import replay
from tests.helpers import FakeClock, item, reading, seen, write_json, write_manifest


def probe(path):
    return Probe(duration_s=20.0, size_bytes=100, video_codec="h264", width=1080, height=1920)


class CliRepro(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        items = [item(f"ig{n}", scheduled=f"2026-12-{15 + n}T19:00", caption=f"Caption {n}") for n in range(4)]
        self.manifest = write_manifest(self.dir, items)
        self.clock = FakeClock()
        self.log = self.dir / "planner-log.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args, manifest=None):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--manifest", str(manifest or self.manifest), *args], clock=self.clock, probe=probe)
        return code, out.getvalue(), err.getvalue()

    def context(self, *args):
        args = build_parser().parse_args(["--manifest", str(self.manifest), *args])
        args.observed = []
        return Context(args, self.clock, probe)

    def test_A1_two_agents_both_get_an_item_and_the_first_cannot_record(self):
        """Expected after the fix: the second next refuses because an item is pending."""
        self.run_cli("session", "start", "--apply", "--new-log")
        first, second = self.context("next", "--apply"), self.context("next", "--apply")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(COMMANDS["next"](first), 0)
            self.assertEqual(COMMANDS["next"](second), 0)
        issued = [e["item"] for e in read_log(self.log) if e["cmd"] == "next"]
        self.assertEqual(issued, ["ig0", "ig0"])
        self.assertEqual(sum(1 for e in read_log(self.log) if e["cmd"] == "next"), 2)

    def test_A1_a_second_agent_leaves_the_first_upload_unrecordable(self):
        """Expected after the fix: the second next refuses, so the first upload is recorded and counted."""
        self.manifest = write_manifest(self.dir, [item(f"ig{n}", scheduled=f"2026-12-2{n}T19:00",
                                                       caption=f"C{n}") for n in range(4)],
                                       meta_uploads_per_24h=1)
        self.run_cli("session", "start", "--apply", "--new-log")
        a, b = self.context("next", "--apply", "--item", "ig0"), self.context("next", "--apply", "--item", "ig1")
        with redirect_stdout(io.StringIO()):
            COMMANDS["next"](a)
            COMMANDS["next"](b)
        self.assertEqual(self.run_cli("record", "ig0", "--result", "uploaded", "--caption-readback", "C0",
                                      "--apply")[0], 1)
        self.assertEqual(self.run_cli("record", "ig1", "--result", "uploaded", "--caption-readback", "C1",
                                      "--apply")[0], 0)

    def test_A2_a_torn_last_line_warns_on_reads_and_stops_writes(self):
        self.run_cli("session", "start", "--apply", "--new-log")
        with self.log.open("a", encoding="utf-8") as fh:
            fh.write('{"ts": "2026-12-14T10:00:05+01:00", "cmd": "ne')
        code, out, err = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertIn("incomplete write", err)
        self.assertIn("Session: s", out)
        code, _, err = self.run_cli("next", "--apply")
        self.assertEqual(code, 2)
        self.assertIn("incomplete write", err)

    def test_A2_append_after_a_missing_newline_starts_a_new_line(self):
        self.run_cli("session", "start", "--apply", "--new-log")
        self.log.write_text(self.log.read_text(encoding="utf-8").rstrip("\n"), encoding="utf-8")
        self.clock.advance(5)
        self.run_cli("next", "--apply")
        self.assertEqual([e["cmd"] for e in read_log(self.log)], ["session-start", "next"])

    def test_A3_a_second_manifest_folder_gets_a_fresh_meta_budget(self):
        """Expected after the fix: the 24 h count is per Meta login, whatever the manifest."""
        self.manifest = write_manifest(self.dir, [item("a", caption="A")], meta_uploads_per_24h=1)
        self.run_cli("session", "start", "--apply", "--new-log")
        self.run_cli("next", "--apply")
        self.run_cli("record", "a", "--result", "uploaded", "--caption-readback", "A", "--apply")
        other_dir = self.dir / "other"
        other_dir.mkdir()
        other = write_manifest(other_dir, [item("b", caption="B")], meta_uploads_per_24h=1)
        self.clock.advance(3600 * 2)
        self.assertEqual(self.run_cli("session", "start", "--apply", "--new-log", manifest=other)[0], 0)
        code, out, _ = self.run_cli("next", "--apply", manifest=other)
        self.assertEqual(code, 0)
        self.assertIn("NEXT b", out)

    def test_A10_log_entry_without_ts_exits_2_with_the_line(self):
        self.log.write_text('{"cmd": "record", "item": "ig0", "platform": "instagram", "result": "error"}\n',
                            encoding="utf-8")
        code, _, err = self.run_cli("status")
        self.assertEqual(code, 2)
        self.assertIn("line 1 has no valid ts", err)


class GateRepro(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        items = [item(f"ig{n}", scheduled=f"2026-12-{15 + n}T19:00", caption=f"Caption {n}") for n in range(4)]
        self.manifest_path = write_manifest(self.dir, items)
        self.manifest = load_manifest(self.manifest_path)
        self.clock = FakeClock()
        self.entries = []

    def tearDown(self):
        self.tmp.cleanup()

    @property
    def state(self):
        return replay(self.entries)

    def apply(self, entry):
        self.entries.append(stamp(entry, self.clock.now()))
        return entry

    def next(self, **kw):
        return self.apply(gate.next_item(self.manifest, self.state, self.clock.now(), **kw))

    def record(self, item_id, result, readback=None, **kw):
        return self.apply(gate.record(self.manifest, self.state, item_id, result, self.clock.now(),
                                      readback=readback, **kw))

    def test_A4_an_uncoded_temporarily_blocked_error_sets_no_block(self):
        """Expected after the fix: any Meta error that is not classified as safe blocks Meta uploads."""
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        issued = self.next()
        entry = self.record(issued["item"], "error", code=None, message="You're temporarily blocked")
        self.assertNotIn("block", entry)
        self.clock.advance(120)
        self.assertEqual(self.next()["cmd"], "next")

    def test_A5_an_error_record_reissues_the_same_item(self):
        """Expected after the fix: an error with an unknown outcome needs reconcile before a retry."""
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        first = self.next()
        self.record(first["item"], "error", code="timeout")
        self.clock.advance(120)
        self.assertEqual(self.next()["item"], first["item"])

    def test_A6_an_uploaded_item_is_never_issued_again(self):
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        first = self.next()
        entry = self.record(first["item"], "uploaded", readback="Something else")
        self.assertEqual(entry["block"]["kind"], "caption-mismatch")
        self.apply(gate.unblock(self.state, "owner said go on"))
        self.clock.advance(120)
        self.assertNotEqual(self.next()["item"], first["item"])
        with self.assertRaises(Refusal):
            gate.next_item(self.manifest, replay(self.entries[:-1]), self.clock.now(), item_id=first["item"])

    def test_A7_verified_stays_verified_after_the_caption_changes(self):
        """Expected after the fix: verified is bound to a content hash; an edited item shows as changed."""
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        first = self.next()
        self.record(first["item"], "uploaded", readback="Caption 0")
        items = [item(f"ig{n}", scheduled=f"2026-12-{15 + n}T19:00", caption=f"New {n}") for n in range(4)]
        edited = load_manifest(write_manifest(self.dir, items))
        self.assertIn("ig0", self.state.verified)
        self.clock.advance(120)
        self.assertNotEqual(gate.next_item(edited, self.state, self.clock.now())["item"], "ig0")

    def test_A7_record_compares_with_the_manifest_of_today_not_the_one_issued(self):
        """Expected after the fix: next stores a caption hash and record compares against that snapshot."""
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        self.next()
        items = [item(f"ig{n}", scheduled=f"2026-12-{15 + n}T19:00", caption=f"New {n}") for n in range(4)]
        edited = load_manifest(write_manifest(self.dir, items))
        entry = gate.record(edited, self.state, "ig0", "uploaded", self.clock.now(), readback="New 0")
        self.assertTrue(entry["matched"])

    def test_A8_a_pending_item_found_live_by_an_audit_still_blocks_next(self):
        """Expected after the fix: reconcile can settle a pending item from evidence."""
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        self.next()
        self.apply({"cmd": "audit", "caption_ok_items": ["ig0"], "live_matches": {"ig0": "123"}})
        with self.assertRaises(Refusal) as ctx:
            self.next()
        self.assertIn("still pending", ctx.exception.reason)

    def test_A9_a_verified_item_later_failed_stays_verified(self):
        """Expected after the fix: a failed or missing reading moves the item out of verified."""
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        first = self.next()
        self.record(first["item"], "uploaded", readback="Caption 0", platform_id="111")
        self.apply({"cmd": "audit", "caption_ok_items": [], "live_matches": {}, "summary": {"missing": 1}})
        self.assertIn("ig0", self.state.verified)

    def test_A14_unblock_must_name_a_restriction(self):
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        first = self.next()
        self.record(first["item"], "error", code="1390008")
        self.apply({"cmd": "record", "item": "ig1", "platform": "instagram", "result": "uploaded", "matched": False,
                    "block": {"kind": "caption-mismatch", "item": "ig1"}})
        self.assertEqual({b["kind"] for b in self.state.blocks}, {"restriction", "caption-mismatch"})
        with self.assertRaises(Refusal):
            gate.unblock(self.state, "owner fixed the caption")
        self.apply(gate.unblock(self.state, "owner fixed the caption", "caption-mismatch"))
        self.assertEqual([b["kind"] for b in self.state.blocks], ["restriction"])

    def test_A15_an_error_that_uploaded_nothing_takes_a_24h_slot(self):
        """Expected after the fix: a refusal by the composer (such as the Facebook link limit) is not an upload."""
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        first = self.next()
        self.record(first["item"], "error", code="fb-link-limit")
        self.assertEqual(len(self.state.meta_uploads), 1)


class ObservationRepro(CliRepro):
    def upload(self, item_id, caption, platform_id=None):
        self.run_cli("next", "--apply", "--item", item_id)
        extra = ("--platform-id", platform_id) if platform_id else ()
        self.run_cli("record", item_id, "--result", "uploaded", "--caption-readback", caption, *extra, "--apply")
        self.clock.advance(120)

    def test_A11_a_recorded_id_that_no_reading_shows_is_not_reported(self):
        """Expected after the fix: audit reports a recorded platform id absent from a covering reading."""
        self.run_cli("session", "start", "--apply", "--new-log")
        self.upload("ig0", "Caption 0", platform_id="thumbnail_7781")
        observed = write_json(self.dir, "ig.json", reading("instagram", [
            seen("2026-12-15T19:00", "Caption 0", platform_id="1652663586002373")]))
        _, out, _ = self.run_cli("audit", str(observed))
        self.assertNotIn("thumbnail_7781", out)
        report = json.loads(self.run_cli("audit", str(observed), "--json")[1])
        self.assertEqual((report["summary"]["matched"], report["summary"]["caption_problems"]), (1, 0))

    def test_A12_a_two_month_old_reading_audits_without_a_warning(self):
        """Expected after the fix: audit warns or refuses when read_at is older than the freshness limit."""
        old = reading("instagram", [seen(f"2026-12-{15 + n}T19:00", f"Caption {n}") for n in range(4)])
        old["read_at"] = "2026-10-01T09:00:00+02:00"
        path = str(write_json(self.dir, "old.json", old))
        _, out, _ = self.run_cli("audit", path)
        self.assertNotIn("2026-10-01", out)
        report = json.loads(self.run_cli("audit", path, "--json")[1])
        self.assertEqual((report["summary"]["matched"], report["summary"]["missing"]), (4, 0))

    def test_A12_a_narrower_audit_keeps_live_items_of_other_platforms(self):
        self.run_cli("session", "start", "--apply", "--new-log")
        full = write_json(self.dir, "ig.json", reading("instagram", [
            seen(f"2026-12-{15 + n}T19:00", f"Caption {n}") for n in range(4)]))
        self.run_cli("audit", str(full), "--apply")
        self.assertEqual(self.run_cli("next")[0], 1)
        other = write_json(self.dir, "yt.json", reading("youtube", []))
        self.run_cli("audit", str(other), "--apply")
        code, out, _ = self.run_cli("next", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("nothing left", out)

    def test_A12_an_audit_that_no_longer_sees_an_item_reopens_it(self):
        """Still open until M2: a reading that misses a live post makes next reissue it. Expected after M2:
        a post seen live stays live until a fresh reading of the full channel shows it gone."""
        self.run_cli("session", "start", "--apply", "--new-log")
        full = write_json(self.dir, "ig.json", reading("instagram", [
            seen(f"2026-12-{15 + n}T19:00", f"Caption {n}") for n in range(4)]))
        self.run_cli("audit", str(full), "--apply")
        fewer = write_json(self.dir, "ig2.json", reading("instagram", [
            seen(f"2026-12-{15 + n}T19:00", f"Caption {n}") for n in range(1, 4)]))
        self.run_cli("audit", str(fewer), "--apply")
        code, out, _ = self.run_cli("next", "--apply")
        self.assertIn("NEXT ig0", out)

    def test_A13_validate_rejects_nonexistent_and_repeated_local_times(self):
        def check(scheduled):
            self.manifest = write_manifest(self.dir, [{"id": "dst", "platform": "instagram", "kind": "post",
                                                       "caption": "Hi", "scheduled": scheduled}])
            return self.run_cli("validate", "--no-probe")
        code, out, _ = check("2027-03-28T02:30")
        self.assertEqual(code, 1)
        self.assertIn("does not exist", out)
        code, out, _ = check("2027-10-31T02:30")
        self.assertEqual(code, 1)
        self.assertIn("occurs twice", out)
        self.assertEqual(check("2027-10-31T02:30+01:00")[0], 0)

if __name__ == "__main__":
    unittest.main()
