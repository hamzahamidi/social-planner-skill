import tempfile
import unittest
from pathlib import Path

from social_planner.manifest import load_manifest
from social_planner.match import match
from social_planner.observed import ObservedError, load_reading
from social_planner.state import State, replay
from tests.helpers import item, reading, seen, write_json, write_manifest

EN = "Tides rise twice a day."
FR = "La marée monte deux fois par jour."


class MatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.manifest = load_manifest(write_manifest(self.dir, [
            item("tide-en-ig", caption=EN, language="en"),
            item("tide-fr-ig", caption=FR, language="fr"),
        ]))
        self.durations = {"tide-en-ig": 16.5, "tide-fr-ig": 21.0}

    def tearDown(self):
        self.tmp.cleanup()

    def run_match(self, observed_items, state=None, durations=None, **range_kw):
        path = write_json(self.dir, "ig.json", reading("instagram", observed_items, **range_kw))
        r = load_reading(path, self.manifest.timezone)
        return match(self.manifest, [r], state or State(), self.durations if durations is None else durations)

    def by_item(self, matches):
        return {m.item.id: m for m in matches if m.item is not None}

    def test_match_by_recorded_platform_id(self):
        state = replay([{"cmd": "record", "ts": "2026-12-13T10:00:00+01:00", "item": "tide-fr-ig",
                         "platform": "instagram", "result": "uploaded", "matched": True, "platform_id": "IG9"}])
        matches = self.run_match([seen(caption="", platform_id="IG9", scheduled="2026-12-15T19:00")], state=state)
        m = self.by_item(matches)["tide-fr-ig"]
        self.assertEqual(m.how, "id")
        self.assertIs(m.caption_ok, False)

    def test_match_by_slot_and_caption_picks_right_language(self):
        matches = self.run_match([seen(caption=FR), seen(caption=EN)])
        by = self.by_item(matches)
        self.assertEqual(by["tide-fr-ig"].observed.caption, FR)
        self.assertEqual(by["tide-en-ig"].observed.caption, EN)
        self.assertTrue(all(m.how == "caption" and m.caption_ok for m in by.values()))

    def test_duration_fallback_when_caption_empty(self):
        matches = self.run_match([seen(caption=EN), seen(caption="", duration_s=21.0)])
        m = self.by_item(matches)["tide-fr-ig"]
        self.assertEqual(m.how, "duration")
        self.assertIs(m.caption_ok, False)

    def test_two_captionless_in_slot_without_durations_is_ambiguous(self):
        matches = self.run_match([seen(caption=""), seen(caption="")], durations={})
        hows = sorted(m.how for m in matches)
        self.assertEqual(hows, ["ambiguous"] * 4)
        self.assertFalse(any(m.item is not None and m.observed is not None for m in matches))

    def test_single_leftover_in_slot_matches_by_slot(self):
        matches = self.run_match([seen(caption=EN), seen(caption="")], durations={})
        m = self.by_item(matches)["tide-fr-ig"]
        self.assertEqual(m.how, "slot")
        self.assertIs(m.caption_ok, False)

    def test_truncated_caption_gives_caption_ok_none(self):
        matches = self.run_match([seen(caption=EN), seen(caption="La marée monte… more", duration_s=21.0)])
        self.assertIsNone(self.by_item(matches)["tide-fr-ig"].caption_ok)
        matches = self.run_match([seen(caption=EN), seen(caption="La mar\u00e9e monte", caption_complete=False, duration_s=21.0)])
        self.assertIsNone(self.by_item(matches)["tide-fr-ig"].caption_ok)

    def test_unmatched_live_is_unplanned_and_unmatched_item_is_missing(self):
        matches = self.run_match([seen(caption=EN), seen(caption="Other", scheduled="2026-12-16T19:00")])
        hows = {(m.item.id if m.item else None, m.how) for m in matches}
        self.assertIn(("tide-fr-ig", "missing"), hows)
        self.assertIn((None, "unplanned"), hows)

    def test_items_outside_range_or_platform_are_not_reported(self):
        matches = self.run_match([], range_from="2026-12-20", range_to="2026-12-31")
        self.assertEqual(matches, [])

    def test_drafts_and_failed_rows_are_not_matched(self):
        matches = self.run_match([seen(caption=EN, status="failed"), seen(caption=FR, status="draft")])
        self.assertEqual(sorted(m.how for m in matches), ["missing", "missing"])

    def test_bad_reading_lists_problems(self):
        path = write_json(self.dir, "bad.json", reading("tiktok", [seen(status="gone")]))
        with self.assertRaises(ObservedError) as ctx:
            load_reading(path, self.manifest.timezone)
        text = "\n".join(ctx.exception.problems)
        self.assertIn("tiktok", text)
        self.assertIn("gone", text)


if __name__ == "__main__":
    unittest.main()
