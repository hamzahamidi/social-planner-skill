import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from social_planner.cli import main
from social_planner.manifest import ManifestError, load_manifest
from tests.helpers import FakeClock, isolate_home, item, reading, seen, write_json, write_manifest


def tide(id, day, topic="tides", **extra):
    if topic is not None:
        extra["topic"] = topic
    return item(id, scheduled=f"2026-12-{day:02d}T19:00", caption=f"Caption {id}", render="r.mp4", **extra)


class VarietyTests(unittest.TestCase):
    def setUp(self):
        self.home = isolate_home(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.clock = FakeClock()

    def tearDown(self):
        self.tmp.cleanup()

    def plan(self, items, **rules):
        for it in items:
            it["render"] = f"{it['id']}.mp4"
            (self.dir / it["render"]).write_bytes(it["id"].encode())
        self.manifest = write_manifest(self.dir, items, **rules)

    def observe(self, *rows, **kw):
        return str(write_json(self.dir, "ig.json", reading("instagram", list(rows), **kw)))

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--manifest", str(self.manifest), "--no-probe", *args], clock=self.clock)
        return code, out.getvalue() + err.getvalue()

    def run_json(self, *args):
        code, out = self.run_cli(*args, "--json")
        return code, json.loads(out)

    def test_run_of_one_topic_fails_validate_with_dates_and_ids(self):
        self.plan([tide("a", 15), tide("b", 16), tide("c", 17)], max_consecutive_per_topic=2)
        code, out = self.run_cli("validate")
        self.assertEqual(code, 1)
        self.assertIn("instagram main: 3 tides posts in a row from 2026-12-15 to 2026-12-17, maximum 2 (a, b, c)", out)

    def test_run_at_the_limit_passes(self):
        self.plan([tide("a", 15), tide("b", 16), tide("c", 17, "birds"), tide("d", 18)], max_consecutive_per_topic=2,
                  approval="hash")
        self.assertEqual(self.run_cli("validate"), (0, "OK: no problems found.\n"))

    def test_runs_are_counted_per_platform_and_account(self):
        self.plan([tide("a", 15), tide("b", 16, account="second"), tide("c", 17, platform="facebook")],
                  max_consecutive_per_topic=1)
        self.assertEqual(self.run_cli("validate")[0], 0)

    def test_stories_do_not_count_or_break_a_run(self):
        self.plan([tide("a", 15), tide("s", 16, "birds", story=True), tide("b", 17)], max_consecutive_per_topic=1)
        code, out = self.run_cli("validate")
        self.assertEqual(code, 1)
        self.assertIn("(a, b)", out)

    def test_too_many_posts_in_one_local_day_fails_validate(self):
        late = tide("b", 15, "birds")
        late["scheduled"] = "2026-12-15T22:30:00+00:00"
        self.plan([tide("a", 15), late, tide("c", 16)], max_posts_per_day={"instagram": 1})
        code, out = self.run_cli("validate")
        self.assertEqual(code, 1)
        self.assertIn("instagram main: 2 posts on 2026-12-15, maximum 1 (a, b)", out)

    def test_topic_over_its_share_of_a_window_reports_the_worst_window_once(self):
        self.plan([tide("a", 15), tide("b", 16), tide("c", 17), tide("d", 18, "birds")],
                  max_topic_share={"share": 0.5, "days": 7, "min_posts": 4})
        code, out = self.run_cli("validate")
        self.assertEqual(code, 1)
        self.assertEqual(out.count("ERROR"), 1)
        self.assertIn("instagram main: tides is 3 of 4 posts from 2026-12-15 to 2026-12-21, maximum 50% (a, b, c)", out)

    def test_share_ignores_windows_with_too_few_posts_and_posts_outside_the_window(self):
        self.plan([tide("a", 15), tide("b", 16), tide("c", 25), tide("d", 26)],
                  max_topic_share={"share": 0.5, "days": 7, "min_posts": 3})
        self.assertEqual(self.run_cli("validate")[0], 0)

    def test_missing_topic_warns_only_when_a_topic_rule_is_set(self):
        self.plan([tide("a", 15, None), tide("b", 16)], max_consecutive_per_topic=1)
        code, out = self.run_cli("validate")
        self.assertEqual(code, 0)
        self.assertIn("WARNING a: no topic, so the variety rules cannot count it", out)
        self.plan([tide("a", 15, None), tide("b", 16, None)], max_posts_per_day={"instagram": 1}, approval="hash")
        self.assertEqual(self.run_cli("validate"), (0, "OK: no problems found.\n"))

    def test_bad_rule_values_are_manifest_problems(self):
        self.plan([tide("a", 15, 7)], max_consecutive_per_topic=0, max_posts_per_day={"instagram": "2"},
                  max_topic_share={"share": 50})
        with self.assertRaises(ManifestError) as caught:
            load_manifest(self.manifest)
        text = "\n".join(caught.exception.problems)
        for part in ("max_consecutive_per_topic", "max_posts_per_day", "max_topic_share", "item a: topic"):
            self.assertIn(part, text)

    def test_audit_counts_live_posts_that_are_not_in_the_manifest(self):
        self.plan([tide("a", 16)], max_consecutive_per_topic=1)
        self.assertEqual(self.run_cli("validate")[0], 0)
        seen_file = self.observe(seen("2026-12-15T19:00", "Old one", topic="tides", kind="reel"),
                                 seen("2026-12-16T19:00", "Caption a", kind="reel"))
        code, data = self.run_json("audit", seen_file)
        self.assertEqual(code, 1)
        self.assertEqual(data["summary"]["variety"], 1)
        self.assertEqual(data["variety"][0]["posts"], ["live 2026-12-15T19:00 \"Old one\"", "a"])
        self.assertIn("Variety rules broken (1)", self.run_cli("audit", seen_file)[1])

    def test_audit_uses_the_live_date_and_still_counts_items_not_uploaded_yet(self):
        self.plan([tide("a", 15), tide("b", 16, "birds"), tide("c", 17), tide("late", 28)], max_consecutive_per_topic=1)
        seen_file = self.observe(seen("2026-12-15T19:00", "Caption a"), seen("2026-12-16T19:00", "Caption b"),
                                 range_to="2026-12-18")
        data = self.run_json("audit", seen_file)[1]
        self.assertEqual([v["posts"] for v in data["variety"]], [["c", "late"]])

    def test_audit_lists_posts_without_a_topic_when_a_topic_rule_is_set(self):
        self.plan([tide("a", 16)], max_consecutive_per_topic=1)
        seen_file = self.observe(seen("2026-12-15T19:00", "Old one"), seen("2026-12-16T19:00", "Caption a"))
        self.assertEqual(self.run_json("audit", seen_file)[1]["no_topic"], ["live 2026-12-15T19:00 \"Old one\""])
        self.assertIn("No topic, so the variety rules cannot count them (1)", self.run_cli("audit", seen_file)[1])
        self.plan([tide("a", 16)])
        self.assertEqual(self.run_json("audit", seen_file)[1]["no_topic"], [])

    def test_failed_and_draft_rows_do_not_count(self):
        self.plan([tide("a", 16)], max_consecutive_per_topic=1)
        seen_file = self.observe(seen("2026-12-15T19:00", "x", status="failed", topic="tides"),
                                 seen("2026-12-15T20:00", "y", status="draft", topic="tides"))
        self.assertEqual(self.run_json("audit", seen_file)[1]["variety"], [])

    def test_next_warns_when_the_item_breaks_a_rule_and_still_issues_it(self):
        self.plan([tide("a", 15), tide("b", 16), tide("c", 17, "birds")], max_consecutive_per_topic=1)
        self.run_cli("session", "start", "--apply", "--new-log")
        self.assertIn("WARNING: instagram main: 2 tides posts in a row", self.run_cli("next", "--item", "b")[1])
        code, out = self.run_cli("next", "--item", "b", "--apply")
        self.assertEqual(code, 0)
        self.assertIn("NEXT b on instagram", out)
        self.assertIn("WARNING: instagram main: 2 tides posts in a row", out)

    def test_next_does_not_warn_about_other_items(self):
        self.plan([tide("a", 15), tide("b", 16), tide("c", 17, "birds")], max_consecutive_per_topic=1)
        self.run_cli("session", "start", "--apply", "--new-log")
        self.assertNotIn("WARNING", self.run_cli("next", "--item", "c", "--apply")[1])

    def test_next_remembers_live_posts_from_the_last_applied_audit(self):
        self.plan([tide("a", 16)], max_consecutive_per_topic=1)
        self.run_cli("session", "start", "--apply", "--new-log")
        self.run_cli("audit", self.observe(seen("2026-12-15T19:00", "Old one", topic="tides")), "--apply")
        code, data = self.run_json("next", "--item", "a", "--apply")
        self.assertEqual(code, 0)
        self.assertEqual(len(data["warnings"]), 1)

    def test_mix_counts_topics_per_week_without_any_rule(self):
        self.plan([tide("a", 15), tide("b", 16), tide("c", 17, "birds"), tide("d", 22, None),
                   tide("s", 15, "birds", story=True)])
        code, out = self.run_cli("mix")
        self.assertEqual(code, 0)
        self.assertIn("instagram main 2026-W51: tides 2, birds 1", out)
        self.assertIn("instagram main 2026-W52: (no topic) 1", out)

    def test_mix_includes_live_posts_when_given_readings(self):
        self.plan([tide("a", 16)])
        data = self.run_json("mix", self.observe(seen("2026-12-15T19:00", "Old one", topic="birds")))[1]
        self.assertEqual(data["mix"], [{"platform": "instagram", "account": "main", "week": "2026-W51",
                                        "topics": {"birds": 1, "tides": 1}}])


if __name__ == "__main__":
    unittest.main()
