import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from social_planner.cli import main
from social_planner.log import LOG_NAME
from tests.helpers import FakeClock, isolate_home, item, write_json, write_manifest

YT_HEADER = "Content,Video title,Video publish time,Duration,Views,Watch time (hours),Average view duration,Likes\n"


class MetricsBase(unittest.TestCase):
    items = ()

    def setUp(self):
        isolate_home(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.manifest = write_manifest(self.dir, list(self.items) or self.default_items())
        self.clock = FakeClock("2026-12-20T12:00:00+01:00")

    def default_items(self):
        return [item(f"ig{n}", scheduled=f"2026-12-1{n}T19:00", caption=f"Caption {n}",
                     language="fr" if n % 2 else "en", topic="tides") for n in range(6)]

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--manifest", str(self.manifest), *args], clock=self.clock)
        return code, out.getvalue(), err.getvalue()

    def json_of(self, *args):
        code, out, err = self.run_cli(*args, "--json")
        self.assertEqual(code, 0, out + err)
        return json.loads(out)

    def stored(self):
        path = self.dir / "metrics.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def observed(self, name, platform, observed_at, rows, **extra):
        return write_json(self.dir, name, {"platform": platform, "account": "main", "observed_at": observed_at,
                                           "source": "business-suite-insights", "rows": rows, **extra})

    def add(self, item_id, value, at, metric="views"):
        code, out, err = self.run_cli("metrics", "add", item_id, "--metric", metric, "--value", str(value),
                                      "--at", at, "--apply")
        self.assertEqual(code, 0, out + err)


class StoreTests(MetricsBase):
    def test_add_stores_the_spec_fields(self):
        self.add("ig0", 4210, "2026-12-11T19:05")
        row = self.stored()[-1]
        for key in ("item", "platform", "metric", "value", "observed_at", "published_at", "age_h", "source",
                    "definition", "import"):
            self.assertIn(key, row)
        self.assertEqual((row["value"], row["age_h"], row["definition"]), (4210, 24.1, "instagram.views.2025"))

    def test_a_missing_value_needs_a_reason_and_stays_null(self):
        code, out, _ = self.run_cli("metrics", "add", "ig0", "--metric", "views", "--at", "2026-12-11T19:00",
                                    "--apply")
        self.assertEqual(code, 1)
        self.assertIn("--reason", out)
        self.run_cli("metrics", "add", "ig0", "--metric", "views", "--at", "2026-12-11T19:00",
                     "--reason", "not shown for Stories after 24 h", "--apply")
        row = self.stored()[-1]
        self.assertEqual((row["value"], row["reason"]), (None, "not shown for Stories after 24 h"))

    def test_without_apply_nothing_is_written(self):
        code, out, _ = self.run_cli("metrics", "add", "ig0", "--metric", "views", "--value", "5",
                                    "--at", "2026-12-11T19:00")
        self.assertEqual(code, 0)
        self.assertIn("DRY RUN", out)
        self.assertEqual(self.stored(), [])

    def test_a_reading_before_the_post_went_live_is_refused(self):
        code, out, _ = self.run_cli("metrics", "add", "ig5", "--metric", "views", "--value", "5",
                                    "--at", "2026-12-14T19:00", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("was not live", out)


class ImportTests(MetricsBase):
    items = [item("yt-a", platform="youtube", title="How tides work", caption="a", scheduled="2026-12-10T18:00"),
             item("yt-b", platform="youtube", title="Why rates rose", caption="b", scheduled="2026-12-12T18:00")]

    def youtube_csv(self, body):
        path = self.dir / "Table data.csv"
        path.write_text(YT_HEADER + body, encoding="utf-8")
        return path

    def test_youtube_studio_export_is_matched_by_title_and_kept_raw_where_unknown(self):
        path = self.youtube_csv("Total,,,,1500,10,0:00:30,40\n"
                                "abc123,How tides work,\"Dec 10, 2026\",61,\"1,200\",8.1,0:00:32,30\n"
                                "def456,Why rates rose,\"Dec 12, 2026\",58,300,1.9,0:00:21,10\n"
                                "zzz999,Not planned,\"Dec 1, 2026\",30,5,0.1,0:00:05,0\n")
        code, out, err = self.run_cli("metrics", "import", str(path), "--source", "youtube-studio-csv",
                                      "--observed-at", "2026-12-17T18:00", "--apply")
        self.assertEqual(code, 0, out + err)
        rows = [r for r in self.stored() if r["cmd"] == "metric"]
        views = {r["platform_id"]: r for r in rows if r["metric"] == "views"}
        self.assertEqual(set(views), {"abc123", "def456", "zzz999"})
        self.assertEqual((views["abc123"]["item"], views["abc123"]["value"]), ("yt-a", 1200))
        self.assertEqual((views["abc123"]["published_from"], views["abc123"]["age_h"]), ("manifest", 168.0))
        self.assertIsNone(views["zzz999"]["item"])
        duration = next(r for r in rows if r["platform_id"] == "abc123" and r["metric"] == "avg_view_duration_s")
        self.assertEqual(duration["value"], 32.0)
        self.assertTrue(any(r["metric"] == "raw:Watch time (hours)" and r["definition"] is None for r in rows))
        self.assertIn("Not in the manifest, kept with their platform id: zzz999", out)

    def test_a_csv_needs_the_time_it_was_downloaded(self):
        path = self.youtube_csv("abc123,How tides work,\"Dec 10, 2026\",61,1200,8.1,0:00:32,30\n")
        code, out, _ = self.run_cli("metrics", "import", str(path), "--source", "youtube-studio-csv", "--apply")
        self.assertEqual(code, 1)
        self.assertIn("--observed-at", out)

    def test_the_same_file_is_not_imported_twice(self):
        path = self.youtube_csv("abc123,How tides work,\"Dec 10, 2026\",61,1200,8.1,0:00:32,30\n")
        args = ("metrics", "import", str(path), "--source", "youtube-studio-csv", "--observed-at",
                "2026-12-17T18:00", "--apply")
        self.assertEqual(self.run_cli(*args)[0], 0)
        code, out, _ = self.run_cli(*args)
        self.assertEqual(code, 1)
        self.assertIn("already imported as imp_20261220_1", out)

    def test_an_unknown_source_lists_the_known_ones(self):
        path = self.youtube_csv("")
        code, out, _ = self.run_cli("metrics", "import", str(path), "--source", "tiktok", "--observed-at",
                                    "2026-12-17T18:00")
        self.assertEqual(code, 1)
        self.assertIn("youtube-studio-csv", out)

    def test_a_missing_id_column_names_the_expected_columns(self):
        path = self.dir / "wrong.csv"
        path.write_text("Title,Views\nx,1\n", encoding="utf-8")
        code, out, _ = self.run_cli("metrics", "import", str(path), "--source", "youtube-studio-csv",
                                    "--observed-at", "2026-12-17T18:00")
        self.assertEqual(code, 1)
        self.assertIn("'Content'", out)


class BusinessSuiteTests(MetricsBase):
    items = [item("ig-a", caption="How tides work?\n\n#tides", scheduled="2026-12-10T19:00")]

    def test_business_suite_export_matches_on_caption_and_keeps_dashes_as_null(self):
        path = self.dir / "ig.csv"
        path.write_text("Post ID,Description,Publish time,Post type,Views,Reach,Saves\n"
                        "1211,\"How tides work?\n\n#tides\",12/10/2026 19:00,Reel,4210,3000,--\n",
                        encoding="utf-8")
        code, out, err = self.run_cli("metrics", "import", str(path), "--source", "business-suite-instagram-csv",
                                      "--observed-at", "2026-12-11T19:06", "--apply")
        self.assertEqual(code, 0, out + err)
        rows = {r["metric"]: r for r in self.stored() if r["cmd"] == "metric"}
        self.assertEqual((rows["views"]["item"], rows["views"]["value"], rows["views"]["age_h"]), ("ig-a", 4210, 24.1))
        self.assertEqual((rows["saves"]["value"], rows["saves"]["reason"]), (None, "not shown in the source"))
        self.assertEqual(rows["views"]["kind"], "reel")


class ObservedJsonTests(MetricsBase):
    def test_zero_from_a_provider_that_reports_zero_for_unknown_is_null(self):
        path = self.observed("buffer.json", "instagram", "2026-12-12T19:00",
                             [{"platform_id": "9", "caption": "Caption 1", "published_at": "2026-12-11T19:00",
                               "metrics": {"views": 0, "likes": 3}}], zero_means_unknown=True)
        self.assertEqual(self.run_cli("metrics", "import", str(path), "--source", "observed-json", "--apply")[0], 0)
        rows = {r["metric"]: r for r in self.stored() if r["cmd"] == "metric"}
        self.assertEqual((rows["views"]["value"], rows["likes"]["value"], rows["views"]["item"]), (None, 3, "ig1"))


class ReportTests(MetricsBase):
    def test_window_edges_are_ten_percent(self):
        self.add("ig0", 100, "2026-12-11T16:36")
        self.add("ig1", 200, "2026-12-12T21:24")
        self.add("ig2", 300, "2026-12-13T16:30")
        cells = self.json_of("metrics", "report", "--window", "24h")["tables"][0]["cells"]
        self.assertEqual(sorted(c["item"] for c in cells), ["ig0", "ig1"])

    def test_the_closest_observation_to_the_window_wins(self):
        self.add("ig0", 100, "2026-12-11T17:00")
        self.add("ig0", 150, "2026-12-11T19:00")
        cells = self.json_of("metrics", "report", "--window", "24h")["tables"][0]["cells"]
        self.assertEqual(cells[0]["value"], 150)

    def test_platforms_are_never_grouped_together(self):
        code, out, _ = self.run_cli("metrics", "report", "--by", "platform")
        self.assertEqual(code, 1)
        self.assertIn("side by side", out)

    def test_stories_and_reels_get_separate_tables(self):
        self.manifest = write_manifest(self.dir, [item("r", caption="r", scheduled="2026-12-10T19:00"),
                                                  item("s", caption="s", kind="story", render="s.mp4",
                                                       scheduled="2026-12-10T19:00")])
        self.add("r", 10, "2026-12-11T19:00")
        self.add("s", 99, "2026-12-11T19:00")
        tables = self.json_of("metrics", "report", "--window", "24h")["tables"]
        self.assertEqual([(t["kind"], t["groups"]["all"]["n"]) for t in tables], [("reel", 1), ("story", 1)])

    def test_two_definitions_of_one_metric_are_not_compared(self):
        self.add("ig0", 100, "2026-12-11T19:00")
        self.add("ig1", 200, "2026-12-12T19:00")
        path = self.dir / "metrics.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines()
        first = json.loads(lines[0])
        first["definition"] = "instagram.views.2024"
        path.write_text("\n".join([json.dumps(first)] + lines[1:]) + "\n", encoding="utf-8")
        tables = self.json_of("metrics", "report", "--window", "24h")["tables"]
        self.assertEqual(len(tables), 2)

    def test_posts_past_the_window_without_an_observation_are_counted_missing(self):
        self.add("ig0", 100, "2026-12-11T19:00")
        self.add("ig1", 100, "2026-12-14T19:00")
        table = self.json_of("metrics", "report", "--window", "24h")["tables"][0]
        self.assertEqual(table["missing"], ["ig1"])
        self.assertIn("not observed in this window: 1 (ig1)", self.run_cli("metrics", "report", "--window", "24h")[1])

    def test_groups_by_language(self):
        for n in range(4):
            self.add(f"ig{n}", 100 * (n + 1), f"2026-12-1{n + 1}T19:00")
        groups = self.json_of("metrics", "report", "--window", "24h", "--by", "language")["tables"][0]["groups"]
        self.assertEqual({g: (s["n"], s["median"]) for g, s in groups.items()}, {"en": (2, 200), "fr": (2, 300)})


class CheckTests(MetricsBase):
    def import_rows(self, n):
        rows = [{"platform_id": f"p{i}", "caption": f"Caption {i % 6}", "published_at": "2026-12-10T19:00",
                 "metrics": {"views": 10 * i, "likes": i}} for i in range(n)]
        path = self.observed("read.json", "instagram", "2026-12-17T19:00", rows)
        self.assertEqual(self.run_cli("metrics", "import", str(path), "--source", "observed-json", "--apply")[0], 0)
        return path

    def test_an_import_matches_its_source_on_a_sample_of_20(self):
        self.import_rows(15)
        result = self.json_of("metrics", "check", "--import", "imp_20261220_1")
        self.assertEqual((result["sampled"], result["matched"], result["mismatches"]), (20, 20, []))

    def test_a_stored_value_that_differs_from_the_source_is_a_mismatch(self):
        self.import_rows(3)
        path = self.dir / "metrics.jsonl"
        text = path.read_text(encoding="utf-8").replace('"value": 20,', '"value": 21,')
        path.write_text(text, encoding="utf-8")
        code, out, _ = self.run_cli("metrics", "check", "--import", "imp_20261220_1")
        self.assertEqual(code, 1)
        self.assertIn("MISMATCH p2 views: stored 21, source 20", out)

    def test_a_changed_source_file_is_refused(self):
        path = self.import_rows(2)
        path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")
        code, out, _ = self.run_cli("metrics", "check", "--import", "imp_20261220_1")
        self.assertEqual(code, 1)
        self.assertIn("changed since imp_20261220_1", out)

    def test_check_lists_data_problems(self):
        path = self.observed("x.json", "instagram", "2026-12-17T19:00",
                             [{"platform_id": "q", "caption": "nobody", "metrics": {"views": 4}}])
        self.run_cli("metrics", "import", str(path), "--source", "observed-json", "--apply")
        result = self.json_of("metrics", "check")
        self.assertEqual((result["unmatched"], result["no_published_at"]), (["q"], ["q"]))

    def test_an_excluded_import_leaves_every_report(self):
        self.import_rows(2)
        self.run_cli("metrics", "exclude", "imp_20261220_1", "--reason", "owner: wrong account", "--apply")
        self.assertEqual(self.json_of("metrics", "report")["tables"], [])


class SuggestTests(MetricsBase):
    def default_items(self):
        return [item(f"p{n}", scheduled="2026-12-01T19:00", caption=f"C{n}", language="fr" if n < 5 else "en")
                for n in range(10)]

    def test_small_groups_are_called_too_few(self):
        for n in (0, 1, 5):
            self.add(f"p{n}", 100, "2026-12-08T19:00")
        found = self.json_of("metrics", "suggest")
        self.assertIn("not enough posts to tell (en n = 1, fr n = 2; at least 5 each)", found[0]["text"])

    def test_enough_posts_give_medians_with_samples_and_no_manifest_change(self):
        before = self.manifest.read_text(encoding="utf-8")
        for n in range(10):
            self.add(f"p{n}", 1000 + n if n < 5 else 300 + n, "2026-12-08T19:00")
        found = self.json_of("metrics", "suggest")
        comparison = next(f for f in found if f["kind"] == "comparison")
        self.assertEqual(comparison["text"], "instagram reel by language: fr had a 7 d median of 1,002 views over 5 "
                                             "posts; en had a 7 d median of 307 views over 5 posts. Observational: "
                                             "other things changed too. The owner decides the mix.")
        self.assertEqual(self.manifest.read_text(encoding="utf-8"), before)


class ExperimentTests(MetricsBase):
    def default_items(self):
        return [item(f"e{n}", scheduled="2026-12-01T19:00", caption=f"C{n}") for n in range(4)]

    def spec(self, **extra):
        data = {"id": "exp-hook", "hypothesis": "Question hooks get more 7 d views than number hooks",
                "metric": "views", "window": "7d", "platform": "instagram", "kind": "reel",
                "arms": {"question": ["e0", "e1"], "number": ["e2", "e3"]}, "min_per_arm": 2,
                "decision_rule": "adopt if every question post beats the number median"}
        data.update(extra)
        return write_json(self.dir, "exp.json", data)

    def test_an_experiment_is_refused_once_results_exist(self):
        self.add("e0", 50, "2026-12-08T19:00")
        code, out, _ = self.run_cli("experiment", "add", str(self.spec()), "--apply")
        self.assertEqual(code, 1)
        self.assertIn("results already exist for e0", out)

    def test_an_arm_mixing_platforms_or_kinds_is_refused(self):
        self.manifest = write_manifest(self.dir, self.default_items() + [item("y", platform="youtube", caption="y")])
        code, out, _ = self.run_cli("experiment", "add", str(self.spec(arms={"a": ["e0"], "b": ["y"]})), "--apply")
        self.assertEqual(code, 1)
        self.assertIn("y is youtube short", out)

    def test_small_samples_say_not_enough(self):
        self.run_cli("experiment", "add", str(self.spec(min_per_arm=3)), "--apply")
        for n, v in enumerate((90, 80, 10, 20)):
            self.add(f"e{n}", v, "2026-12-08T19:00")
        result = self.json_of("experiment", "report", "exp-hook")
        self.assertEqual(result["verdict"], "not enough posts to tell")
        self.assertNotIn("medians", result)

    def test_the_wording_is_observational_with_both_samples(self):
        self.run_cli("experiment", "add", str(self.spec()), "--apply")
        for n, v in enumerate((90, 80, 10, 20)):
            self.add(f"e{n}", v, "2026-12-08T19:00")
        result = self.json_of("experiment", "report", "exp-hook")
        self.assertEqual(result["text"], "Posts in arm question had higher median views at 7 d (n = 2 and 2). "
                                         "Observational: other things changed too.")
        self.assertEqual(result["pairs_won"], {"question": 1.0, "number": 0.0})


class LinkTests(MetricsBase):
    def default_items(self):
        (self.dir / "cap.txt").write_text("Watch https://example.org/ep2?lang=fr now", encoding="utf-8")
        return [item("a", caption_file="cap.txt", link="https://example.org/ep2?lang=fr", group="ep2"),
                item("b", caption="Get it https://apps.apple.com/app/id123", link="https://apps.apple.com/app/id123"),
                item("c", caption="Play https://play.google.com/store/apps/details?id=com.x",
                     link="https://play.google.com/store/apps/details?id=com.x")]

    def test_tags_are_added_and_existing_parameters_kept(self):
        rows = {r["item"]: r for r in self.json_of("links")["items"]}
        self.assertEqual(rows["a"]["tagged"], "https://example.org/ep2?lang=fr&utm_source=instagram&utm_medium=social"
                                              "&utm_campaign=ep2&utm_content=a")
        self.assertEqual(rows["b"]["tagged"], "https://apps.apple.com/app/id123?ct=b&mt=8")
        self.assertIn("no pt= provider token", rows["b"]["notes"][0])
        self.assertEqual(rows["c"]["tagged"], "https://play.google.com/store/apps/details?id=com.x&referrer="
                                              "utm_source%3Dinstagram%26utm_medium%3Dsocial%26utm_campaign%3Dc"
                                              "%26utm_content%3Dc")
        self.assertEqual(rows["b"]["action"], "inline caption: edit the manifest by hand")

    def test_apply_rewrites_the_caption_file_once(self):
        code, out, _ = self.run_cli("links")
        self.assertIn("+Watch https://example.org/ep2?lang=fr&utm_source=instagram", out)
        self.assertEqual((self.dir / "cap.txt").read_text(encoding="utf-8"), "Watch https://example.org/ep2?lang=fr now")
        self.run_cli("links", "--apply")
        self.assertIn("utm_content=a now", (self.dir / "cap.txt").read_text(encoding="utf-8"))
        rows = {r["item"]: r for r in self.json_of("links")["items"]}
        self.assertEqual(rows["a"]["action"], "already tagged")

    def test_a_shared_caption_file_is_not_rewritten(self):
        self.manifest = write_manifest(self.dir, self.default_items() + [
            item("a-fb", platform="facebook", caption_file="cap.txt", link="https://example.org/ep2?lang=fr")])
        rows = {r["item"]: r for r in self.json_of("links")["items"]}
        self.assertIn("caption file shared by a, a-fb", rows["a"]["action"])


class NumberAndColumnTests(MetricsBase):
    items = [item("yt-a", platform="youtube", title="How tides work", caption="a", scheduled="2026-12-10T18:00")]

    def import_csv(self, body, header=YT_HEADER):
        path = self.dir / "t.csv"
        path.write_text(header + body, encoding="utf-8")
        return self.run_cli("metrics", "import", str(path), "--source", "youtube-studio-csv",
                            "--observed-at", "2026-12-17T18:00", "--apply")

    def test_ambiguous_or_rounded_numbers_are_refused(self):
        for cell in ("1,2", "1.234", "1.2K"):
            code, out, _ = self.import_csv(f"abc,How tides work,\"Dec 10, 2026\",61,\"{cell}\",8,0:00:32,3\n")
            self.assertEqual(code, 1, cell)
            self.assertIn(repr(cell), out)
        self.assertEqual(self.stored(), [])

    def test_grouped_thousands_are_read_and_the_cell_is_kept(self):
        self.assertEqual(self.import_csv("abc,How tides work,\"Dec 10, 2026\",61,\"1,234\",8,0:00:32,3\n")[0], 0)
        views = next(r for r in self.stored() if r.get("metric") == "views")
        self.assertEqual((views["value"], views["cell"]), (1234, "1,234"))

    def test_a_file_without_any_mapped_metric_is_refused(self):
        code, out, _ = self.import_csv("abc,x\n", header="Content,Something\n")
        self.assertEqual(code, 1)
        self.assertIn("none of the metric columns", out)

    def test_mapped_columns_absent_from_the_file_are_named(self):
        code, out, _ = self.import_csv("abc,How tides work,\"Dec 10, 2026\",5\n",
                                       header="Content,Video title,Video publish time,Views\n")
        self.assertEqual(code, 0, out)
        self.assertIn("not in this file: Average view duration, Subscribers, Likes", out)

    def test_a_bad_time_is_a_refusal_not_a_traceback(self):
        code, out, _ = self.run_cli("metrics", "add", "yt-a", "--metric", "views", "--value", "1", "--at", "soon")
        self.assertEqual(code, 1)
        self.assertIn("not a valid date", out)

    def test_a_custom_map_file_works(self):
        smap = write_json(self.dir, "mine.json", {"format": "csv", "platform": "youtube",
                                                  "columns": {"platform_id": "video_id", "title": "title",
                                                              "published_at": "published"},
                                                  "time_formats": ["%Y-%m-%d"], "metrics": {"views": "views"}})
        path = self.dir / "shorts.csv"
        path.write_text("video_id,title,published,views,stayed_to_watch\nabc,How tides work,2026-12-10,1442,42.9%\n",
                        encoding="utf-8")
        code, out, _ = self.run_cli("metrics", "import", str(path), "--source", str(smap),
                                    "--observed-at", "2026-12-17T18:00", "--apply")
        self.assertEqual(code, 0, out)
        self.assertIn("Columns kept raw and never compared: stayed_to_watch", out)
        self.assertEqual(self.json_of("metrics", "check", "--import", "imp_20261220_1")["mismatches"], [])


class PublishTimeTests(MetricsBase):
    items = [item("ig-a", caption="Who pays", scheduled="2026-12-10T19:00")]

    def test_a_publish_time_far_from_the_manifest_is_flagged(self):
        path = self.dir / "ig.csv"
        path.write_text("Post ID,Description,Publish time,Views\n1,Who pays,10/12/2026 19:00,5\n", encoding="utf-8")
        code, out, _ = self.run_cli("metrics", "import", str(path), "--source", "business-suite-instagram-csv",
                                    "--observed-at", "2026-12-17T19:00")
        self.assertEqual(code, 0)
        self.assertIn("WARNING: ig-a: the source says it went live 2026-10-12T19:00:00+02:00", out)

    def test_a_date_only_publish_time_stays_out_of_the_24h_and_7d_tables(self):
        path = self.observed("o.json", "instagram", "2026-12-17T12:00", [])
        smap = write_json(self.dir, "m.json", {"format": "csv", "platform": "instagram",
                                               "columns": {"platform_id": "id", "published_at": "day"},
                                               "time_formats": ["%Y-%m-%d"], "metrics": {"views": "views"}})
        csv_path = self.dir / "d.csv"
        csv_path.write_text("id,day,views\nzz,2026-11-17,9\nyy,2026-12-10,8\n", encoding="utf-8")
        self.run_cli("metrics", "import", str(csv_path), "--source", str(smap), "--observed-at",
                     "2026-12-17T00:00", "--apply")
        self.assertEqual(self.json_of("metrics", "report", "--window", "7d")["tables"][0]["cells"], [])
        cells = self.json_of("metrics", "report", "--window", "30d")["tables"][0]["cells"]
        self.assertEqual([c["item"] for c in cells], ["id:zz"])
        self.assertTrue(path.exists())


class LifecycleMissingTests(MetricsBase):
    items = [item("ig-a", caption="A", scheduled="2026-12-14T19:00"), item("ig-b", caption="B", scheduled="2026-12-14T19:30")]

    def setUp(self):
        super().setUp()
        self.clock.current = self.clock.current.replace(day=14, hour=12)
        self.run_cli("session", "start", "--apply", "--new-log")
        for item_id, caption in (("ig-a", "A"), ("ig-b", "B")):
            out = self.run_cli("next", "--apply", "--item", item_id)[1]
            from tests.helpers import op_of
            self.run_cli("record", item_id, "--result", "uploaded", "--caption-readback", caption, "--op", op_of(out),
                         "--apply")
            self.clock.advance(120)
        self.clock.current = self.clock.current.replace(day=20)

    def test_an_uploaded_post_without_a_platform_id_is_still_missing(self):
        self.add("ig-a", 5, "2026-12-15T19:00")
        table = self.json_of("metrics", "report", "--window", "24h")["tables"][0]
        self.assertEqual(table["missing"], ["ig-b"])

    def test_a_platform_kind_with_no_values_at_all_still_lists_its_posts(self):
        table = self.json_of("metrics", "report", "--window", "24h")["tables"][0]
        self.assertEqual((table["cells"], table["missing"]), ([], ["ig-a", "ig-b"]))


class FingerprintTests(unittest.TestCase):
    def test_caption_file_does_not_change_an_uploaded_items_fingerprint(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from social_planner.lifecycle import fingerprint
        from social_planner.model import Item
        base = dict(id="a", group="a", platform="instagram", account="main", kind="reel", render=Path("/x/a.mp4"),
                    caption="Hello", title=None, language=None, link=None, replaces=None,
                    scheduled=datetime(2026, 12, 15, 19, 0, tzinfo=ZoneInfo("Europe/Paris")))
        self.assertEqual(fingerprint(Item(**base)), "31f3d8ca379b89be")
        self.assertEqual(fingerprint(Item(**base, caption_file=Path("/x/cap.txt"))), "31f3d8ca379b89be")


class LinkSafetyTests(MetricsBase):
    def default_items(self):
        (self.dir / "p.txt").write_text("See https://ex.org/a.html and https://ex.org/a.", encoding="utf-8")
        (self.dir / "f.txt").write_text("Go https://ex.org/b#part", encoding="utf-8")
        return [item("p", caption_file="p.txt", link="https://ex.org/a"),
                item("f", caption_file="f.txt", link="https://ex.org/b#part", scheduled="2026-12-16T19:00")]

    def test_only_the_whole_link_is_tagged_and_the_fragment_stays_last(self):
        self.run_cli("links", "--apply")
        self.assertEqual((self.dir / "p.txt").read_text(encoding="utf-8"),
                         "See https://ex.org/a.html and https://ex.org/a?utm_source=instagram&utm_medium=social"
                         "&utm_campaign=p&utm_content=p.")
        self.assertEqual((self.dir / "f.txt").read_text(encoding="utf-8"),
                         "Go https://ex.org/b?utm_source=instagram&utm_medium=social&utm_campaign=f&utm_content=f#part")
        self.assertEqual((self.dir / "p.txt.pre-links").read_text(encoding="utf-8"),
                         "See https://ex.org/a.html and https://ex.org/a.")

    def test_a_reserved_item_is_left_alone_and_a_rewrite_is_logged(self):
        self.clock.current = self.clock.current.replace(day=14, hour=12)
        self.run_cli("session", "start", "--apply", "--new-log")
        self.run_cli("next", "--apply", "--item", "p")
        rows = {r["item"]: r for r in self.json_of("links")["items"]}
        self.assertIn("next has issued this item", rows["p"]["action"])
        self.run_cli("links", "--apply")
        from social_planner.log import read_log
        log = read_log(self.dir / LOG_NAME)
        self.assertEqual([e["items"] for e in log if e["cmd"] == "links"], [["f"]])
