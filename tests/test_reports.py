import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from social_planner.audit import run_audit
from social_planner.drafts import run_drafts
from social_planner.manifest import load_manifest
from social_planner.observed import load_reading
from social_planner.state import State, replay
from social_planner.stories import story_weeks
from tests.helpers import item, reading, seen, write_json, write_manifest

NOW = datetime.fromisoformat("2026-12-14T10:00:00+01:00")


def uploaded(item_id, platform_id, platform="instagram"):
    return {"cmd": "record", "ts": "2026-12-13T10:00:00+01:00", "item": item_id, "platform": platform,
            "result": "uploaded", "matched": True, "platform_id": platform_id}


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def setup(self, items, observed, rules=None, range_from="2026-12-15", range_to="2026-12-18"):
        self.manifest = load_manifest(write_manifest(self.dir, items, **(rules or {})))
        path = write_json(self.dir, "ig.json", reading("instagram", observed, range_from=range_from, range_to=range_to))
        self.readings = [load_reading(path, self.manifest.timezone)]

    def test_thin_day_counts_live_only(self):
        self.setup(
            [item("d15", scheduled="2026-12-15T19:00", caption="One"),
             item("d18", scheduled="2026-12-18T19:00", caption="Four")],
            [seen("2026-12-15T19:00", "One"), seen("2026-12-16T19:00", "Two"), seen("2026-12-17T19:00", "Three"),
             seen("2026-12-18T19:00", "Four", status="failed")],
            rules={"min_posts_per_day": {"instagram": 1}},
        )
        report = run_audit(self.manifest, self.readings, State(), {}, NOW)
        self.assertEqual(report.thin_days, [("instagram", date(2026, 12, 18), 0, 1)])
        self.assertEqual(len(report.ghosts), 1)
        self.assertEqual([m.item.id for m in report.missing], ["d18"])
        self.assertEqual(len(report.unplanned), 2)

    def test_caption_problems_listed(self):
        self.setup([item("a", scheduled="2026-12-15T19:00", caption="Right")],
                   [seen("2026-12-15T19:00", "")])
        report = run_audit(self.manifest, self.readings, State(), {}, NOW)
        self.assertEqual([m.item.id for m in report.caption_problems], ["a"])
        self.assertEqual(report.summary()["caption_problems"], 1)

    def test_draft_deleted_only_when_replacement_verified_and_live(self):
        items = [item("good", scheduled="2026-12-15T19:00", caption="Good"),
                 item("notlive", scheduled="2026-12-16T19:00", caption="Not live"),
                 item("unverified", scheduled="2026-12-17T19:00", caption="Unverified")]
        observed = [
            seen("2026-12-15T19:00", "Good", platform_id="NEW1"),
            seen("2026-12-17T19:00", "Unverified"),
            seen(None, "Good", status="draft", platform_id="OLD1"),
            seen(None, "Not live", status="draft", platform_id="OLD2"),
            seen(None, "Unverified", status="draft", platform_id="OLD3"),
        ]
        self.setup(items, observed)
        state = replay([uploaded("good", "NEW1"), uploaded("notlive", "NEW2")])
        report = run_audit(self.manifest, self.readings, state, {}, NOW)
        lines = {line.draft.platform_id: line for line in run_drafts(self.manifest, self.readings, state, report)}
        self.assertTrue(lines["OLD1"].delete)
        self.assertEqual(lines["OLD1"].replacement.id, "good")
        self.assertEqual(lines["OLD1"].replacement_platform_id, "NEW1")
        self.assertFalse(lines["OLD2"].delete)
        self.assertEqual(lines["OLD2"].reason, "replacement not live")
        self.assertFalse(lines["OLD3"].delete)
        self.assertEqual(lines["OLD3"].reason, "replacement not verified")

    def test_draft_matched_by_old_platform_id_via_replaces(self):
        items = [item("old", scheduled="2026-12-15T19:00", caption="Old text"),
                 item("new", scheduled="2026-12-15T19:00", caption="New text", replaces="old")]
        observed = [seen("2026-12-15T19:00", "New text", platform_id="NEW"),
                    seen(None, "", status="draft", platform_id="OLDID")]
        self.setup(items, observed)
        state = replay([uploaded("old", "OLDID"), uploaded("new", "NEW")])
        report = run_audit(self.manifest, self.readings, state, {}, NOW)
        (line,) = run_drafts(self.manifest, self.readings, state, report)
        self.assertTrue(line.delete)
        self.assertEqual(line.replacement.id, "new")

    def test_draft_not_deleted_against_slot_match_with_wrong_caption(self):
        self.setup([item("en", scheduled="2026-12-15T19:00", caption="Tide EN")],
                   [seen("2026-12-15T19:00", "", platform_id="P_FR"),
                    seen(None, "Tide EN", status="draft")])
        state = replay([uploaded("en", "P_EN")])
        report = run_audit(self.manifest, self.readings, state, {}, NOW)
        (line,) = run_drafts(self.manifest, self.readings, state, report)
        self.assertFalse(line.delete)
        self.assertEqual(line.reason, "replacement not live")

    def test_story_platform_without_reading_is_skipped_when_readings_given(self):
        self.setup([item("st1", scheduled="2026-12-15T12:00", caption="", story=True)], [],
                   range_from="2026-12-14", range_to="2026-12-20")
        weeks = [(w.platform, w.status) for w in story_weeks(self.manifest, self.readings, NOW)]
        self.assertEqual(weeks, [("instagram", "ok")])

    def test_verified_upload_seen_as_draft_is_kept(self):
        self.setup([item("a", scheduled="2026-12-15T19:00", caption="A")],
                   [seen(None, "A", status="draft", platform_id="P1")])
        state = replay([uploaded("a", "P1")])
        report = run_audit(self.manifest, self.readings, state, {}, NOW)
        (line,) = run_drafts(self.manifest, self.readings, state, report)
        self.assertFalse(line.delete)

    def test_story_weeks_below_and_manual_link(self):
        self.setup(
            [item("st1", scheduled="2026-12-15T12:00", caption="", story=True, link="https://example.com"),
             item("reel", scheduled="2026-12-22T19:00", caption="Reel")],
            [seen("2026-12-16T12:00", "", kind="story")],
            range_from="2026-12-14", range_to="2026-12-27",
        )
        weeks = {(w.platform, w.iso_week): w for w in story_weeks(self.manifest, self.readings, NOW)}
        self.assertEqual(weeks[("instagram", 51)].status, "ok")
        self.assertEqual(weeks[("instagram", 51)].manual, ["st1"])
        self.assertEqual(weeks[("instagram", 52)].status, "below")
        self.assertNotIn(("facebook", 52), weeks)

    def test_story_weeks_follow_reading_range_not_clock(self):
        self.setup([item("st1", scheduled="2026-12-15T12:00", caption="", story=True)], [],
                   range_from="2026-12-14", range_to="2026-12-20")
        later = datetime.fromisoformat("2027-03-01T10:00:00+01:00")
        weeks = [(w.platform, w.iso_week, w.status) for w in story_weeks(self.manifest, self.readings, later)]
        self.assertEqual(weeks, [("instagram", 51, "ok")])


if __name__ == "__main__":
    unittest.main()
