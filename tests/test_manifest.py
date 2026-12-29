import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from social_planner.manifest import ManifestError, load_manifest
from social_planner.timeutil import local_date
from tests.helpers import item, write_manifest


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_time_zone_database_says_how_to_install_it(self):
        path = write_manifest(self.dir, [item("a")])
        with mock.patch("social_planner.manifest.ZoneInfo", side_effect=__import__("zoneinfo").ZoneInfoNotFoundError), \
                mock.patch("social_planner.manifest.available_timezones", return_value=set()):
            with self.assertRaises(ManifestError) as caught:
                load_manifest(path)
        self.assertIn("pip install tzdata", "\n".join(caught.exception.problems))

    def test_volume_rule_defaults(self):
        rules = load_manifest(write_manifest(self.dir, [item("a")])).rules
        self.assertEqual((rules.meta_uploads_per_24h, rules.meta_ramp_step, rules.meta_ramp_days,
                          rules.meta_uploads_ceiling_24h, rules.meta_uploads_per_platform_24h, rules.quiet_hours),
                         (10, 2, 7, 14, 7, {"start": "00:00", "end": "07:00"}))

    def test_ceiling_above_14_needs_reason(self):
        with self.assertRaises(ManifestError) as caught:
            load_manifest(write_manifest(self.dir, [item("a")], meta_uploads_ceiling_24h=16))
        self.assertIn("meta_ceiling_reason", "\n".join(caught.exception.problems))
        rules = {"meta_uploads_ceiling_24h": 16, "meta_ceiling_reason": "owner: try 16"}
        self.assertEqual(load_manifest(write_manifest(self.dir, [item("a")], **rules)).rules
                         .meta_uploads_ceiling_24h, 16)

    def test_ceiling_below_start_rejected(self):
        with self.assertRaises(ManifestError):
            load_manifest(write_manifest(self.dir, [item("a")], meta_uploads_ceiling_24h=8))

    def test_an_old_cap_above_14_says_which_keys_to_add(self):
        with self.assertRaises(ManifestError) as caught:
            load_manifest(write_manifest(self.dir, [item("a")], meta_uploads_per_24h=20))
        text = "\n".join(caught.exception.problems)
        self.assertIn("set meta_uploads_ceiling_24h to at least 20", text)
        self.assertIn("meta_ceiling_reason", text)

    def test_quiet_hours_format(self):
        with self.assertRaises(ManifestError):
            load_manifest(write_manifest(self.dir, [item("a")], quiet_hours={"start": "7am", "end": "07:00"}))
        self.assertIsNone(load_manifest(write_manifest(self.dir, [item("a")], quiet_hours=None))
                          .rules.quiet_hours)

    def test_loads_minimal_manifest(self):
        m = load_manifest(write_manifest(self.dir, [item("a")]))
        self.assertEqual(len(m.items), 1)
        self.assertEqual(m.items[0].account, "main")
        self.assertEqual(m.rules.meta_uploads_per_session, 3)
        self.assertEqual(m.rules.meta_gap_seconds, 120)
        self.assertEqual(m.rules.meta_gap_random_seconds, 0)
        self.assertEqual(m.rules.meta_uploads_per_24h, 10)
        self.assertEqual(m.rules.meta_session_break_minutes, 60)
        self.assertEqual(m.rules.restriction_codes, ["1390008", "368", "temporarily-blocked"])
        self.assertTrue(m.items[0].is_meta)
        self.assertIs(m.by_id("a"), m.items[0])

    def test_the_random_pause_must_be_a_whole_number(self):
        for bad in (-1, 1.5, True, "300"):
            with self.assertRaises(ManifestError):
                load_manifest(write_manifest(self.dir, [item("a")], meta_gap_random_seconds=bad))

    def test_caption_file_is_read(self):
        (self.dir / "cap.txt").write_text("From file\n", encoding="utf-8")
        entry = item("a", caption_file="cap.txt")
        del entry["caption"]
        m = load_manifest(write_manifest(self.dir, [entry]))
        self.assertEqual(m.items[0].caption, "From file\n")

    def test_story_flag_sets_kind(self):
        m = load_manifest(write_manifest(self.dir, [item("s", story=True, caption="")]))
        self.assertTrue(m.items[0].is_story)
        self.assertEqual(m.items[0].kind, "story")

    def test_rejects_unknown_platform_and_duplicate_ids(self):
        path = write_manifest(self.dir, [item("a", platform="tiktok"), item("b"), item("b")])
        with self.assertRaises(ManifestError) as ctx:
            load_manifest(path)
        text = "\n".join(ctx.exception.problems)
        self.assertIn("tiktok", text)
        self.assertIn("duplicate id b", text)

    def test_offset_kept_and_local_day(self):
        m = load_manifest(write_manifest(self.dir, [item("a", scheduled="2026-12-14T23:30+00:00")]))
        self.assertEqual(m.items[0].scheduled.utcoffset().total_seconds(), 0)
        self.assertEqual(local_date(m.items[0].scheduled, m.timezone), date(2026, 12, 15))

    def test_invalid_date_reported(self):
        with self.assertRaises(ManifestError) as ctx:
            load_manifest(write_manifest(self.dir, [item("bad", scheduled="2026-13-01T19:00")]))
        self.assertTrue(any("bad" in p and "scheduled" in p for p in ctx.exception.problems))

    def test_unknown_key_is_a_problem(self):
        with self.assertRaises(ManifestError) as ctx:
            load_manifest(write_manifest(self.dir, [item("a", colour="red")]))
        self.assertTrue(any("colour" in p for p in ctx.exception.problems))


if __name__ == "__main__":
    unittest.main()
