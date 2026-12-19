import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path

from social_planner import export
from social_planner.cli import main
from social_planner.manifest import load_manifest
from tests.helpers import FakeClock, isolate_home, item, write_manifest

NOW = datetime.fromisoformat("2026-12-14T10:00:00+01:00")
LONG = ("Marée haute, marée basse; the Moon pulls, the Sun helps, and the coast decides. " * 3).strip()


def items():
    return [
        item("ig-1", caption=f"Line one, with a comma\nLine two; \"quoted\" \\ back\n\n{LONG}",
             topic="tides", language="fr", link="https://example.com/a", render="r.mp4", group="g1"),
        item("yt-1", platform="youtube", title="Why, tides?", caption="Plain", scheduled="2026-12-16T08:30",
             expires="2026-12-20T00:00", account="second"),
        item("st-1", caption="", story=True, scheduled="2026-03-29T12:00"),
    ]


def unfold(text):
    return text.replace("\r\n ", "")


class CsvTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.manifest = load_manifest(write_manifest(self.dir, items(), link_quota={"facebook": 8}))

    def tearDown(self):
        self.tmp.cleanup()

    def test_csv_round_trip_gives_the_same_items(self):
        text = export.to_csv(self.manifest)
        rows = export.from_csv(text)
        other = self.dir / "copy"
        other.mkdir()
        (other / "r.mp4").write_bytes(b"")
        back = load_manifest(write_manifest(other, rows, link_quota={"facebook": 8}))
        for a, b in zip(self.manifest.items, back.items):
            self.assertEqual(a.render.name if a.render else None, b.render.name if b.render else None)
            self.assertEqual(a.__class__(**dict(vars(a), render=None)), b.__class__(**dict(vars(b), render=None)))
        self.assertEqual(len(back.items), 3)

    def test_csv_header_and_line_endings(self):
        text = export.to_csv(self.manifest)
        self.assertTrue(text.startswith(",".join(export.COLUMNS) + "\r\n"))
        self.assertIn("2026-12-15T19:00:00+01:00", text)
        self.assertIn("2026-03-29T12:00:00+02:00", text)

    def test_csv_from_text_ignores_unknown_columns_and_rejects_missing_ones(self):
        rows = export.from_csv("id,platform,kind,scheduled,caption,extra\r\na,x,video,2026-12-15T19:00,Hi,zzz\r\n")
        self.assertEqual(rows, [{"id": "a", "platform": "x", "kind": "video", "scheduled": "2026-12-15T19:00",
                                 "caption": "Hi"}])
        with self.assertRaises(ValueError):
            export.from_csv("id,platform\r\na,x\r\n")


class IcsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.manifest = load_manifest(write_manifest(self.dir, items()))
        self.data = export.to_ics(self.manifest, NOW)
        self.text = self.data.decode("utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_every_line_ends_in_crlf(self):
        self.assertTrue(self.text.endswith("\r\n"))
        self.assertNotIn("\n", self.text.replace("\r\n", ""))
        self.assertNotIn("\r", self.text.replace("\r\n", ""))

    def test_lines_fold_at_75_octets_without_splitting_characters(self):
        lines = self.data.split(b"\r\n")
        self.assertTrue(any(len(line) > 70 for line in lines))
        for line in lines:
            self.assertLessEqual(len(line), 75)
            line.decode("utf-8")
        self.assertTrue(any(line.startswith(b" ") for line in lines))

    def test_calendar_and_event_basics(self):
        lines = unfold(self.text).split("\r\n")
        self.assertEqual(lines[0], "BEGIN:VCALENDAR")
        self.assertIn("VERSION:2.0", lines)
        self.assertTrue(any(l.startswith("PRODID:") for l in lines))
        self.assertEqual(lines[-2], "END:VCALENDAR")
        self.assertEqual(lines.count("BEGIN:VEVENT"), 3)
        self.assertEqual(lines.count("END:VEVENT"), 3)
        uids = [l for l in lines if l.startswith("UID:")]
        self.assertEqual(len(set(uids)), 3)
        self.assertIn("UID:ig-1@manifest.social-planner", uids)
        self.assertEqual([l for l in lines if l.startswith("DTSTAMP:")], ["DTSTAMP:20261214T090000Z"] * 3)
        starts = [l for l in lines if l.startswith("DTSTART")]
        self.assertEqual(starts, ["DTSTART:20261215T180000Z", "DTSTART:20261216T073000Z", "DTSTART:20260329T100000Z"])

    def test_text_is_escaped(self):
        body = unfold(self.text)
        self.assertIn("Line one\\, with a comma\\nLine two\\; \"quoted\" \\\\ back\\n\\n", body)
        self.assertIn("SUMMARY:youtube short: Why\\, tides?", body)
        self.assertNotIn("comma\nLine", body)

    def test_same_inputs_give_the_same_bytes(self):
        self.assertEqual(export.to_ics(self.manifest, NOW), self.data)

    def test_fold_counts_octets(self):
        folded = export.fold("DESCRIPTION:" + "é" * 80)
        parts = folded.encode("utf-8").split(b"\r\n")
        self.assertEqual([len(p) for p in parts], [74, 75, 25])
        self.assertEqual(unfold(folded), "DESCRIPTION:" + "é" * 80)


class ExportCliTests(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.manifest = write_manifest(self.dir, items())

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--manifest", str(self.manifest), *args], clock=FakeClock())
        return code, out.getvalue(), err.getvalue()

    def test_export_csv_to_stdout(self):
        code, out, _ = self.run_cli("export", "csv")
        self.assertEqual(code, 0)
        self.assertEqual(len(export.from_csv(out)), 3)

    def test_export_ics_to_a_file(self):
        target = self.dir / "plan.ics"
        code, out, _ = self.run_cli("export", "ics", "--output", str(target))
        self.assertEqual(code, 0)
        self.assertIn("3 items", out)
        self.assertTrue(target.read_bytes().startswith(b"BEGIN:VCALENDAR\r\n"))

    def test_export_refuses_to_overwrite_planner_files(self):
        before = self.manifest.read_bytes()
        for target in (self.manifest, self.dir / "planner-log.jsonl", self.dir / "brand.json"):
            code, out, _ = self.run_cli("export", "csv", "--output", str(target))
            self.assertEqual(code, 1)
            self.assertIn("REFUSED", out)
        self.assertEqual(self.manifest.read_bytes(), before)
        self.assertFalse((self.dir / "planner-log.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
