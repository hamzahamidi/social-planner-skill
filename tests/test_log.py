import tempfile
import unittest
from pathlib import Path

from social_planner.log import LogError, append, read_log
from social_planner.state import replay
from tests.helpers import FakeClock


def rec(ts, **fields):
    entry = {"cmd": "record", "ts": ts}
    entry.update(fields)
    return entry


T0 = "2026-12-14T10:00:00+01:00"


class LogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "planner-log.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def test_append_then_read_roundtrip(self):
        clock = FakeClock()
        written = append(self.path, {"cmd": "session-start", "id": "s1"}, clock.now())
        self.assertIn("ts", written)
        self.assertIn("version", written)
        self.assertEqual(read_log(self.path), [written])
        self.assertEqual(read_log(Path(self.tmp.name) / "none.jsonl"), [])

    def test_bad_line_reports_line_number(self):
        clock = FakeClock()
        append(self.path, {"cmd": "session-start", "id": "s1"}, clock.now())
        append(self.path, {"cmd": "session-end"}, clock.now())
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write("{oops\n")
        with self.assertRaises(LogError) as ctx:
            read_log(self.path)
        self.assertIn("line 3", str(ctx.exception))

    def test_replay_verified_and_block(self):
        state = replay([
            rec(T0, item="a", platform="instagram", result="uploaded", matched=True, platform_id="p1"),
            rec(T0, item="b", platform="instagram", result="error", code="1390008",
                block={"kind": "restriction", "item": "b", "code": "1390008"}),
        ])
        self.assertEqual(state.verified["a"]["platform_id"], "p1")
        self.assertEqual(state.platform_ids["a"], ["p1"])
        self.assertEqual([b["kind"] for b in state.blocks], ["restriction"])
        self.assertEqual(len(state.meta_uploads), 2)

    def test_unblock_clears_all_blocks_of_kind_given_or_all(self):
        entries = [
            rec(T0, item="a", platform="instagram", result="uploaded", matched=False,
                block={"kind": "caption-mismatch", "item": "a"}),
            rec(T0, item="b", platform="instagram", result="error", code="368",
                block={"kind": "restriction", "item": "b", "code": "368"}),
        ]
        state = replay(entries + [{"cmd": "unblock", "ts": T0, "reason": "owner", "kind": "restriction"}])
        self.assertEqual([b["kind"] for b in state.blocks], ["caption-mismatch"])
        state = replay(entries + [{"cmd": "unblock", "ts": T0, "reason": "owner"}])
        self.assertEqual(state.blocks, [])

    def test_caption_fixed_record_verifies_and_clears_mismatch(self):
        state = replay([
            rec(T0, item="a", platform="facebook", result="uploaded", matched=False,
                block={"kind": "caption-mismatch", "item": "a"}),
            rec(T0, item="a", platform="facebook", result="caption-fixed", matched=True),
        ])
        self.assertIn("a", state.verified)
        self.assertEqual(state.blocks, [])
        self.assertEqual(len(state.meta_uploads), 1)

    def test_session_and_pending(self):
        state = replay([
            {"cmd": "session-start", "ts": T0, "id": "s1"},
            {"cmd": "next", "ts": T0, "item": "a", "platform": "instagram"},
        ])
        self.assertEqual(state.session["id"], "s1")
        self.assertEqual(state.pending["item"], "a")
        state = replay([
            {"cmd": "session-start", "ts": T0, "id": "s1"},
            {"cmd": "next", "ts": T0, "item": "a", "platform": "instagram"},
            rec("2026-12-14T10:05:00+01:00", item="a", platform="instagram", result="uploaded", matched=True),
            {"cmd": "session-end", "ts": "2026-12-14T10:06:00+01:00"},
        ])
        self.assertIsNone(state.session)
        self.assertIsNone(state.pending)
        self.assertEqual(state.last_session_meta_upload.isoformat(), "2026-12-14T10:05:00+01:00")


if __name__ == "__main__":
    unittest.main()
