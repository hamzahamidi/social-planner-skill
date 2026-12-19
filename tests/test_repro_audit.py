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
from social_planner.cli import main
from social_planner.gate import Refusal
from social_planner.lifecycle import fingerprint, item_state
from social_planner.log import read_log, stamp
from social_planner.manifest import load_manifest
from social_planner.media import Probe
from social_planner.state import replay
from tests.helpers import FakeClock, isolate_home, item, op_of, reading, seen, write_json, write_manifest


def probe(path):
    return Probe(duration_s=20.0, size_bytes=100, video_codec="h264", width=1080, height=1920)


class CliRepro(unittest.TestCase):
    def setUp(self):
        self.home = isolate_home(self)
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

    def test_A1_a_second_agent_is_refused_while_an_item_is_reserved(self):
        self.run_cli("session", "start", "--apply", "--new-log")
        code, first, _ = self.run_cli("next", "--apply")
        self.assertEqual(code, 0)
        code, out, _ = self.run_cli("next", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("still pending", out)
        self.assertEqual([e["item"] for e in read_log(self.log) if e["cmd"] == "next"], ["ig0"])

    def test_A1_only_the_holder_of_the_reservation_can_record_it(self):
        self.run_cli("session", "start", "--apply", "--new-log")
        op = op_of(self.run_cli("next", "--apply")[1])
        record = ("record", "ig0", "--result", "uploaded", "--caption-readback", "Caption 0", "--apply")
        code, out, _ = self.run_cli(*record)
        self.assertIn(f"pass --op {op}", out)
        code, out, _ = self.run_cli(*record, "--op", "000000000000")
        self.assertIn("does not match", out)
        self.assertEqual(self.run_cli(*record, "--op", op)[0], 0)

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

    def test_A3_two_manifests_on_one_login_share_one_meta_budget(self):
        self.manifest = write_manifest(self.dir, [item("a", caption="A")], meta_uploads_per_24h=1)
        self.run_cli("session", "start", "--apply", "--new-log")
        op = op_of(self.run_cli("next", "--apply")[1])
        self.run_cli("record", "a", "--result", "uploaded", "--caption-readback", "A", "--op", op, "--apply")
        self.run_cli("session", "end", "--apply")
        other_dir = self.dir / "other"
        other_dir.mkdir()
        other = write_manifest(other_dir, [item("b", caption="B")], meta_uploads_per_24h=1)
        self.clock.advance(3600 * 2)
        self.assertEqual(self.run_cli("session", "start", "--apply", "--new-log", manifest=other)[0], 0)
        code, out, _ = self.run_cli("next", "--apply", manifest=other)
        self.assertEqual(code, 1)
        self.assertIn("24 h cap of 1", out)

    def test_A10_log_entry_without_ts_exits_2_with_the_line(self):
        self.log.write_text('{"cmd": "record", "item": "ig0", "platform": "instagram", "result": "error"}\n',
                            encoding="utf-8")
        code, _, err = self.run_cli("status")
        self.assertEqual(code, 2)
        self.assertIn("line 1 has no valid ts", err)


class GateRepro(unittest.TestCase):
    def setUp(self):
        self.home = isolate_home(self)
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

    def test_A4_an_uncoded_block_message_restricts_and_an_unknown_error_blocks(self):
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        issued = self.next()
        entry = self.record(issued["item"], "error", code=None, message="You're temporarily blocked")
        self.assertEqual(entry["block"]["kind"], "restriction")
        self.apply(gate.unblock(self.state, "owner: go on", "restriction"))
        self.clock.advance(120)
        entry = self.record(self.next()["item"], "error", code="500", message="Something went wrong")
        self.assertEqual((entry["class"], entry["block"]["kind"]), ("unknown", "unknown"))
        self.clock.advance(120)
        with self.assertRaises(Refusal) as caught:
            self.next()
        self.assertIn("reconcile", caught.exception.reason)

    def test_A5_an_error_with_an_unknown_outcome_is_never_reissued(self):
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        first = self.next()
        self.record(first["item"], "error", code="timeout")
        self.clock.advance(120)
        with self.assertRaises(Refusal):
            self.next()
        self.apply(gate.unblock(self.state, "owner checked the platform", "unknown"))
        self.assertNotEqual(self.next()["item"], first["item"])
        with self.assertRaises(Refusal) as caught:
            gate.next_item(self.manifest, replay(self.entries[:-1]), self.clock.now(), item_id=first["item"])
        self.assertIn("reconcile", caught.exception.reason)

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

    def test_A7_an_item_edited_after_it_was_submitted_shows_as_changed(self):
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        first = self.next()
        self.record(first["item"], "uploaded", readback="Caption 0")
        items = [item(f"ig{n}", scheduled=f"2026-12-{15 + n}T19:00", caption=f"New {n}") for n in range(4)]
        edited = load_manifest(write_manifest(self.dir, items))
        self.assertEqual(item_state(self.state, "ig0", fingerprint(edited.by_id("ig0"))), "changed")
        self.clock.advance(120)
        self.assertNotEqual(gate.next_item(edited, self.state, self.clock.now())["item"], "ig0")
        with self.assertRaises(Refusal) as caught:
            gate.next_item(edited, self.state, self.clock.now(), item_id="ig0")
        self.assertIn("ig0 is changed", caught.exception.reason)

    def test_A7_an_item_edited_between_next_and_record_is_recorded_and_flagged(self):
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        self.next()
        items = [item(f"ig{n}", scheduled=f"2026-12-{15 + n}T19:00", caption=f"New {n}") for n in range(4)]
        edited = load_manifest(write_manifest(self.dir, items))
        entry = self.apply(gate.record(edited, self.state, "ig0", "uploaded", self.clock.now(), readback="New 0"))
        self.assertTrue(entry["changed_since_next"])
        self.assertEqual(len(self.state.meta_uploads), 1)
        self.assertEqual(item_state(self.state, "ig0"), "changed")

    def test_A8_an_audit_never_settles_a_reservation(self):
        """reconcile settles it instead: see tests/test_evidence.py."""
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        self.next()
        self.apply({"cmd": "audit", "caption_ok_items": ["ig0"], "live_matches": {"ig0": "123"}})
        with self.assertRaises(Refusal) as ctx:
            self.next()
        self.assertIn("still pending", ctx.exception.reason)

    def test_A9_a_verified_item_later_seen_failed_or_gone_leaves_the_done_states(self):
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        first = self.next()
        self.record(first["item"], "uploaded", readback="Caption 0", platform_id="111")
        self.apply({"cmd": "audit", "observations": {"ig0": {"status": "failed", "platform_id": "111",
                                                              "caption_ok": True, "read_at": None}}})
        self.assertEqual(item_state(self.state, "ig0"), "failed")
        self.clock.advance(120)
        self.assertNotEqual(self.next()["item"], "ig0")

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

    def test_A15_a_composer_refusal_that_saved_nothing_takes_no_slot(self):
        self.manifest = load_manifest(write_manifest(self.dir, [item("fb0", platform="facebook", caption="C")]))
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        self.next()
        link_limit = "You've used all 8 of your Facebook links this month. Your limit resets January 1."
        entry = self.record("fb0", "error", message=link_limit, outcome="none")
        self.assertEqual((entry["class"], entry["counts"]), ("composer-refused", False))
        self.assertEqual(len(self.state.meta_uploads), 0)

    def test_A15_a_composer_refusal_leaves_no_gap_and_no_session_place(self):
        self.manifest = load_manifest(write_manifest(self.dir, [item("fb0", platform="facebook", caption="C"),
                                                                item("fb1", platform="facebook", caption="D")]))
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        self.next()
        self.record("fb0", "error", message="You've used all 8 of your Facebook links this month.", outcome="none")
        self.assertEqual(self.next()["item"], "fb1")
        self.assertEqual(len(self.state.session_meta_uploads()), 0)

    def test_A15_the_same_refusal_with_an_unknown_outcome_still_counts(self):
        self.manifest = load_manifest(write_manifest(self.dir, [item("fb0", platform="facebook", caption="C")]))
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        self.next()
        self.record("fb0", "error", message="You've used all 8 of your Facebook links this month.")
        self.assertEqual(len(self.state.meta_uploads), 1)

    def test_A15_an_agent_cannot_make_an_error_looser(self):
        self.apply(gate.session_start(self.state, self.manifest.rules, self.clock.now()))
        entry = self.record(self.next()["item"], "error", code="1390008", message="saved nothing",
                            outcome="none", error_class="transient")
        self.assertEqual((entry["class"], entry["counts"]), ("restriction", True))


class ObservationRepro(CliRepro):
    def upload(self, item_id, caption, platform_id=None):
        op = op_of(self.run_cli("next", "--apply", "--item", item_id)[1])
        extra = ("--platform-id", platform_id) if platform_id else ()
        code, out, _ = self.run_cli("record", item_id, "--result", "uploaded", "--op", op, "--caption-readback", caption,
                                    *extra, "--apply")
        self.assertEqual(code, 0, out)
        self.clock.advance(120)

    def test_A11_a_recorded_id_that_the_platform_contradicts_is_reported(self):
        self.run_cli("session", "start", "--apply", "--new-log")
        self.upload("ig0", "Caption 0", platform_id="thumbnail_7781")
        observed = write_json(self.dir, "ig.json", reading("instagram", [
            seen("2026-12-15T19:00", "Caption 0", platform_id="1652663586002373")]))
        _, out, _ = self.run_cli("audit", str(observed))
        self.assertIn("recorded as thumbnail_7781, but the platform shows 1652663586002373", out)
        report = json.loads(self.run_cli("audit", str(observed), "--json")[1])
        self.assertEqual(report["summary"]["id_problems"], 1)

    def test_A12_a_two_month_old_reading_is_flagged_and_cannot_be_applied(self):
        self.run_cli("session", "start", "--apply", "--new-log")
        old = reading("instagram", [seen(f"2026-12-{15 + n}T19:00", f"Caption {n}") for n in range(4)])
        old["read_at"] = "2026-10-01T09:00:00+02:00"
        path = str(write_json(self.dir, "old.json", old))
        _, out, _ = self.run_cli("audit", path)
        self.assertIn("Readings to redo", out)
        self.assertIn("2026-10-01", out)
        code, out, _ = self.run_cli("audit", path, "--apply")
        self.assertEqual(code, 1)
        self.assertIn("cannot be applied", out)

    def test_A12_a_reading_of_another_handle_cannot_be_applied(self):
        self.run_cli("session", "start", "--apply", "--new-log")
        data = json.loads(self.manifest.read_text(encoding="utf-8"))
        data["accounts"] = {"main": {"handle": "@nextvariable"}}
        self.manifest.write_text(json.dumps(data), encoding="utf-8")
        other = reading("instagram", [seen("2026-12-15T19:00", "Caption 0")])
        other["account_handle"] = "@someoneelse"
        code, out, _ = self.run_cli("audit", str(write_json(self.dir, "other.json", other)), "--apply")
        self.assertEqual(code, 1)
        self.assertIn("@someoneelse", out)

    def test_A12_a_reading_without_read_at_cannot_be_applied(self):
        self.run_cli("session", "start", "--apply", "--new-log")
        undated = reading("instagram", [seen("2026-12-15T19:00", "Caption 0")])
        del undated["read_at"]
        code, out, _ = self.run_cli("audit", str(write_json(self.dir, "undated.json", undated)), "--apply")
        self.assertIn("no read_at", out)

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

    def test_A12_an_audit_that_no_longer_sees_an_item_does_not_reopen_it(self):
        self.run_cli("session", "start", "--apply", "--new-log")
        full = write_json(self.dir, "ig.json", reading("instagram", [
            seen(f"2026-12-{15 + n}T19:00", f"Caption {n}") for n in range(4)]))
        self.run_cli("audit", str(full), "--apply")
        fewer = write_json(self.dir, "ig2.json", reading("instagram", [
            seen(f"2026-12-{15 + n}T19:00", f"Caption {n}") for n in range(1, 4)]))
        self.run_cli("audit", str(fewer), "--apply")
        code, out, _ = self.run_cli("next", "--apply")
        self.assertIn("nothing left", out)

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
