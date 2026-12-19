import io
import os
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime
from pathlib import Path

from social_planner import pages
from social_planner.cli import build_parser, main
from social_planner.manifest import load_manifest
from social_planner.state import replay
from tests.helpers import FakeClock, isolate_home, item, write_manifest

NOW = datetime.fromisoformat("2026-12-16T10:00:00+01:00")
SNAPSHOTS = Path(__file__).resolve().parent / "snapshots"
BANNED = ("ensure", "leverage", "comprehensive", "robust", "seamless", "optimize", "overall", "ultimately",
          "additionally", "furthermore", "moreover")


def fixture_items():
    return [
        item("tide-1", scheduled="2026-12-14T19:00", topic="tides", caption="Spring tides <b>explained</b> & more"),
        item("tide-2", scheduled="2026-12-15T19:00", topic="tides", caption="Neap tides"),
        item("moon-1", scheduled="2026-12-17T12:00", topic="moon", caption="Why the Moon \"pulls\""),
        item("yt-1", platform="youtube", scheduled="2026-12-18T18:00", topic="moon", caption="Short one"),
        item("st-1", caption="", story=True, scheduled="2026-12-19T12:00"),
        item("next-week", scheduled="2026-12-22T19:00", topic="tides", caption="Later"),
    ]


def fixture_state():
    return replay([
        {"ts": "2026-12-14T09:00:00+01:00", "cmd": "record", "item": "tide-1", "result": "uploaded", "matched": True,
         "platform": "instagram", "session": None},
        {"ts": "2026-12-15T09:00:00+01:00", "cmd": "record", "item": "tide-2", "result": "error",
         "platform": "instagram", "outcome": "unknown", "session": None},
    ])


def scrub(html):
    return html.replace("\r\n", "\n")


class PagesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        path = write_manifest(self.dir, fixture_items(), min_posts_per_day={"instagram": 1},
                              max_consecutive_per_topic=1)
        self.manifest = load_manifest(path)
        self.state = fixture_state()
        self.calendar = pages.calendar(self.manifest, self.state, NOW, date(2026, 12, 14), 2)
        self.report = pages.weekly_report(self.manifest, self.state, NOW, date(2026, 12, 14))

    def tearDown(self):
        self.tmp.cleanup()

    def check_snapshot(self, name, html):
        path = SNAPSHOTS / name
        if os.environ.get("UPDATE_SNAPSHOTS") == "1":
            path.parent.mkdir(exist_ok=True)
            path.write_text(html, encoding="utf-8", newline="\n")
        self.assertEqual(scrub(html), scrub(path.read_text(encoding="utf-8")))

    def test_calendar_matches_snapshot(self):
        self.check_snapshot("calendar.html", self.calendar)

    def test_weekly_report_matches_snapshot(self):
        self.check_snapshot("weekly-report.html", self.report)

    def test_pages_are_self_contained(self):
        for html in (self.calendar, self.report):
            self.assertTrue(html.startswith("<!DOCTYPE html>"))
            self.assertNotIn("<script", html.lower())
            self.assertNotIn("<link", html.lower())
            self.assertNotIn("@import", html)
            self.assertNotIn("url(", html)
            self.assertNotRegex(html, r"(src|href)=")
            self.assertIn("default-src 'none'", html)
            self.assertNotIn(str(self.dir), html)

    def test_text_is_escaped(self):
        for html in (self.calendar, self.report):
            self.assertNotIn("<b>explained</b>", html)
        self.assertIn("&lt;b&gt;explained&lt;/b&gt; &amp; more", self.report)
        self.assertIn("&quot;pulls&quot;", self.report)

    def test_ids_are_escaped(self):
        path = write_manifest(self.dir, [item("<i>x</i>", scheduled="2026-12-15T19:00", topic="<t>")])
        m = load_manifest(path)
        for html in (pages.calendar(m, replay([]), NOW, date(2026, 12, 14), 1),
                     pages.weekly_report(m, replay([]), NOW, date(2026, 12, 14))):
            self.assertNotIn("<i>x</i>", html)
            self.assertNotIn("<t>", html)

    def test_calendar_shows_states_and_gaps(self):
        self.assertIn("submitted_ok", self.calendar)
        self.assertIn("unknown", self.calendar)
        self.assertIn("instagram 0 of 1", self.calendar)
        self.assertIn("2026-12-22", self.calendar)

    def test_report_counts_the_week_only(self):
        self.assertNotIn("next-week", self.report)
        self.assertIn("2026-W51", self.report)
        self.assertIn("read the platform and run reconcile", self.report)

    def test_generated_text_follows_the_writing_rules(self):
        parser = build_parser()
        commands = next(a for a in parser._actions if a.dest == "command").choices
        helps = "\n".join(commands[name].format_help() for name in ("place", "inventory", "export", "calendar", "report"))
        for text in (self.calendar, self.report, helps):
            self.assertNotIn("\u2013", text)
            self.assertNotIn("\u2014", text)
            for word in BANNED:
                self.assertIsNone(re.search(rf"\b{word}\b", text, re.IGNORECASE), word)


class PagesCliTests(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.manifest = write_manifest(self.dir, fixture_items())

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--manifest", str(self.manifest), *args], clock=FakeClock("2026-12-16T10:00:00+01:00"))
        return code, out.getvalue(), err.getvalue()

    def test_calendar_to_a_file(self):
        target = self.dir / "calendar.html"
        code, out, _ = self.run_cli("calendar", "--output", str(target))
        self.assertEqual(code, 0)
        html = target.read_text(encoding="utf-8")
        self.assertIn("tide-1", html)
        self.assertIn("next-week", html)

    def test_report_defaults_to_this_week(self):
        code, out, _ = self.run_cli("report")
        self.assertEqual(code, 0)
        self.assertIn("2026-W51", out)
        self.assertNotIn("next-week", out)

    def test_report_takes_a_week(self):
        code, out, _ = self.run_cli("report", "--week", "2026-W52")
        self.assertEqual(code, 0)
        self.assertIn("next-week", out)
        code, out, _ = self.run_cli("report", "--week", "52")
        self.assertEqual(code, 1)
        self.assertIn("REFUSED", out)

    def test_calendar_refuses_to_overwrite_the_manifest(self):
        code, out, _ = self.run_cli("calendar", "--output", str(self.manifest))
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
