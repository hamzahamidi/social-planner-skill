import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from social_planner import inventory
from social_planner.cli import main
from social_planner.media import MediaError, Probe
from tests.helpers import FakeClock, isolate_home, item, write_json, write_manifest


def probe(path):
    if Path(path).suffix != ".mp4":
        raise MediaError("not a video")
    return Probe(duration_s=12.5, size_bytes=1, video_codec="h264", width=1, height=1)


class InventoryTests(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        files = {"renders/a.mp4": b"A", "renders/b.mp4": b"BB", "renders/sub/c.mp4": b"CCC",
                 "renders/copy.mp4": b"A", "captions/used.txt": b"used", "captions/spare.txt": b"spare",
                 "notes/ignored.md": b"x"}
        for name, body in files.items():
            path = self.dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
            os.utime(path, (1765000000, 1765000000))
        self.manifest = write_manifest(self.dir, [item("a", render="renders/a.mp4", caption_file="captions/used.txt")])
        other = self.dir / "other"
        other.mkdir()
        write_manifest(other, [item("c", render="../renders/sub/c.mp4")])
        self.other = other / "manifest.json"
        write_json(self.dir, "brand.json", {"inventory": ["renders/**/*.mp4", "captions/*.txt"]})

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--manifest", str(self.manifest), *args], clock=FakeClock(), probe=probe)
        return code, out.getvalue(), err.getvalue()

    def test_lists_assets_not_in_any_manifest(self):
        code, out, _ = self.run_cli("--json", "inventory", "scan", "--also", str(self.other))
        self.assertEqual(code, 0)
        rows = json.loads(out)["unlisted"]
        self.assertEqual([r["path"] for r in rows], ["captions/spare.txt", "renders/b.mp4", "renders/copy.mp4"])
        b = rows[1]
        self.assertEqual(b, {"path": "renders/b.mp4", "size_bytes": 2, "sha256": hashlib.sha256(b"BB").hexdigest(),
                             "duration_s": 12.5, "modified": "2025-12-06T05:46:40+00:00", "same_as": None})
        self.assertIsNone(rows[0]["duration_s"])
        self.assertEqual(rows[2]["same_as"], "renders/a.mp4")

    def test_without_the_other_manifest_its_render_is_unlisted(self):
        _, out, _ = self.run_cli("--json", "inventory", "scan")
        data = json.loads(out)
        self.assertIn("renders/sub/c.mp4", [r["path"] for r in data["unlisted"]])
        self.assertEqual(data["scanned"], 6)

    def test_no_probe_leaves_duration_empty(self):
        _, out, _ = self.run_cli("--json", "--no-probe", "inventory", "scan")
        self.assertTrue(all(r["duration_s"] is None for r in json.loads(out)["unlisted"]))

    def test_text_output(self):
        _, out, _ = self.run_cli("inventory", "scan", "--also", str(self.other))
        self.assertIn("3 of 6 files matched by brand.json inventory are in no manifest", out)
        self.assertIn("renders/copy.mp4", out)
        self.assertIn("same bytes as renders/a.mp4", out)

    def test_scan_is_read_only(self):
        before = sorted((p, p.stat().st_mtime) for p in self.dir.rglob("*"))
        self.run_cli("inventory", "scan", "--apply")
        self.assertEqual(sorted((p, p.stat().st_mtime) for p in self.dir.rglob("*")), before)

    def test_without_globs_it_refuses(self):
        (self.dir / "brand.json").unlink()
        code, out, _ = self.run_cli("inventory", "scan")
        self.assertEqual(code, 1)
        self.assertIn("inventory", out)

    def test_unreadable_other_manifest_is_an_input_error(self):
        code, _, err = self.run_cli("inventory", "scan", "--also", str(self.dir / "missing.json"))
        self.assertEqual(code, 2)
        self.assertIn("missing.json", err)

    def test_referenced_paths_reads_render_and_caption_file(self):
        found = inventory.referenced(self.manifest)
        self.assertEqual(sorted(p.name for p in found), ["a.mp4", "used.txt"])


if __name__ == "__main__":
    unittest.main()
