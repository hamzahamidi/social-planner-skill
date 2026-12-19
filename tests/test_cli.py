import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from social_planner.cli import EFFECTS, build_parser, main
from social_planner.log import read_log
from social_planner.media import Probe
from tests.helpers import FakeClock, isolate_home, item, op_of, reading, seen, write_json, write_manifest


def probe(path):
    return Probe(duration_s=20.0, size_bytes=100, video_codec="h264", width=1080, height=1920)


class EffectTests(unittest.TestCase):
    def test_every_command_declares_its_effect(self):
        parser = build_parser()
        commands = next(a for a in parser._actions if a.dest == "command").choices
        self.assertEqual(set(commands), set(EFFECTS))
        for name, command in commands.items():
            self.assertIn(f"Effect: {EFFECTS[name]}.", command.format_help())
        self.assertTrue(set(EFFECTS.values()) <= {"read", "write", "destructive"})

    def test_commands_json_lists_the_effects(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["commands", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue())["doctor"], "destructive")


class CliTests(unittest.TestCase):
    def setUp(self):
        self.home = isolate_home(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        for n in range(4):
            (self.dir / f"r{n}.mp4").write_bytes(bytes([n]))
        self.items = [item(f"ig{n}", render=f"r{n}.mp4", scheduled=f"2026-12-{15 + n}T19:00", caption=f"Caption {n}")
                      for n in range(4)]
        self.manifest = write_manifest(self.dir, self.items, min_posts_per_day={"instagram": 1})
        self.clock = FakeClock()
        self.log = self.dir / "planner-log.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        if not self.log.exists() and "--apply" in args and ("session", "start") == args[-2:]:
            args = (*args, "--new-log")
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--manifest", str(self.manifest), *args], clock=self.clock, probe=probe)
        return code, out.getvalue(), err.getvalue()

    def test_validate_exit_codes(self):
        self.assertEqual(self.run_cli("validate")[0], 0)
        bad = write_manifest(self.dir, [item("x", render="missing.mp4")])
        self.manifest = bad
        code, out, _ = self.run_cli("validate")
        self.assertEqual(code, 1)
        self.assertIn("render not found", out)
        (self.dir / "manifest.json").write_text("{", encoding="utf-8")
        self.assertEqual(self.run_cli("validate")[0], 2)

    def test_dry_run_writes_nothing_apply_writes_one_line(self):
        code, out, _ = self.run_cli("session", "start")
        self.assertEqual(code, 0)
        self.assertIn("DRY RUN: would write", out)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.run_cli("session", "start", "--apply", "--new-log")[0], 0)
        self.assertEqual(len(read_log(self.log)), 1)

    def test_next_item_issues_the_named_item(self):
        self.run_cli("--apply", "session", "start")
        code, out, _ = self.run_cli("--apply", "next", "--item", "ig2")
        self.assertEqual(code, 0, out)
        self.assertIn("ig2", out)
        self.assertEqual(read_log(self.log)[-1]["item"], "ig2")

    def test_full_upload_loop(self):
        self.run_cli("--apply", "session", "start")
        for n in range(3):
            code, out, _ = self.run_cli("--apply", "next")
            self.assertEqual(code, 0, out)
            self.assertIn(f"ig{n}", out)
            code, out, _ = self.run_cli("--apply", "record", f"ig{n}", "--result", "uploaded", "--op", op_of(out),
                                        "--caption-readback", f"Caption {n}", "--platform-id", f"P{n}")
            self.assertEqual(code, 0, out)
            self.clock.advance(120)
        code, out, _ = self.run_cli("--apply", "next")
        self.assertEqual(code, 1)
        self.assertIn("REFUSED: session cap of 3", out)
        self.assertEqual(read_log(self.log)[-1]["cmd"], "refused")
        code, out, _ = self.run_cli("status", "--json")
        status = json.loads(out)
        self.assertEqual(status["session_meta_uploads"], 3)
        self.assertEqual(sorted(status["verified"]), ["ig0", "ig1", "ig2"])

    def test_missing_log_needs_new_log_flag(self):
        code, out, _ = self.run_cli("--apply", "session", "start")
        self.assertEqual(code, 0)
        self.log.unlink()
        self.manifest = self.manifest
        code, out, _ = self.run_cli("--apply", "next")
        self.assertEqual(code, 1)
        self.assertIn("no log at", out)
        self.assertFalse(self.log.exists())

    def test_audit_apply_cannot_create_the_log(self):
        obs = write_json(self.dir, "ig.json", reading("instagram", [], range_from="2026-12-15", range_to="2026-12-15"))
        code, out, _ = self.run_cli("--apply", "audit", str(obs))
        self.assertEqual(code, 1)
        self.assertIn("no log at", out)
        self.assertFalse(self.log.exists())

    def test_readback_from_file(self):
        self.run_cli("--apply", "session", "start")
        op = op_of(self.run_cli("--apply", "next")[1])
        cap = self.dir / "readback.txt"
        cap.write_text("Caption 0\n", encoding="utf-8")
        code, out, _ = self.run_cli("--apply", "record", "ig0", "--result", "uploaded", "--op", op,
                                    "--caption-readback-file", str(cap))
        self.assertEqual(code, 0, out)

    def test_audit_json_output_has_summary_keys(self):
        obs = write_json(self.dir, "ig.json", reading("instagram", [seen("2026-12-15T19:00", "Caption 0")],
                                                       range_from="2026-12-15", range_to="2026-12-16"))
        code, out, _ = self.run_cli("--json", "audit", str(obs))
        self.assertEqual(code, 1)
        data = json.loads(out)
        for key in ("summary", "missing", "thin_days", "caption_problems", "ambiguous", "ghosts", "unplanned", "story_weeks"):
            self.assertIn(key, data)
        self.assertEqual(data["missing"], ["ig1"])
        self.assertEqual(data["thin_days"], [{"platform": "instagram", "day": "2026-12-16", "live": 0, "minimum": 1}])
        self.run_cli("--apply", "--new-log", "audit", str(obs))
        self.assertEqual(read_log(self.log)[-1]["caption_ok_items"], ["ig0"])

    def test_drafts_text_lists_replacement(self):
        self.run_cli("--apply", "session", "start")
        op = op_of(self.run_cli("--apply", "next")[1])
        self.run_cli("--apply", "record", "ig0", "--result", "uploaded", "--op", op, "--caption-readback", "Caption 0",
                     "--platform-id", "NEW")
        obs = write_json(self.dir, "ig.json", reading("instagram", [
            seen("2026-12-15T19:00", "Caption 0", platform_id="NEW"),
            seen(None, "Caption 0", status="draft", platform_id="OLD"),
        ], range_from="2026-12-15", range_to="2026-12-15"))
        code, out, _ = self.run_cli("drafts", str(obs))
        self.assertIn("DELETE", out)
        self.assertIn("replaced by ig0", out)
        self.assertIn("owner", out)


if __name__ == "__main__":
    unittest.main()
