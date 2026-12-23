import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from social_planner import metrics, strategy
from social_planner.requirements import RegistryError
from tests.helpers import item
from tests.test_metrics import MetricsBase

ROOT = Path(__file__).resolve().parent.parent


def signal(**over):
    base = {"id": "x.test", "platform": "x", "signal": "s", "do": "d", "label": "official",
            "source": "https://example.org", "verified": "2026-12-23"}
    base.update(over)
    return base


class RegistryTests(unittest.TestCase):
    def load(self, *entries, name="x"):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, f"{name}.json").write_text(json.dumps({"read_from": "there", "entries": list(entries)}),
                                                 encoding="utf-8")
            return strategy.load(Path(tmp))

    def test_every_platform_has_sourced_signals(self):
        found = strategy.load()
        self.assertEqual(set(found), {"facebook", "instagram", "tiktok", "x", "youtube"})
        for platform in found.values():
            self.assertTrue(platform.read_from)
            self.assertTrue(platform.signals)

    def test_source_code_entries_pin_a_commit(self):
        for platform in strategy.load().values():
            for s in platform.signals:
                if s.label == "source-code":
                    self.assertRegex(s.source, r"/blob/[0-9a-f]{40}/")

    def test_bad_entries_are_refused(self):
        for bad, text in ((signal(label="rumour"), "label"), (signal(source="a blog"), "link"),
                          (signal(metric="vibes"), "unknown metric"), (signal(verified="23/12/2026"), "verified"),
                          (signal(colour="red"), "unknown fields"), (signal(do=""), "missing do"),
                          (signal(platform="youtube"), "another platform")):
            with self.subTest(text), self.assertRaises(RegistryError) as caught:
                self.load(bad)
            self.assertIn(text, str(caught.exception))
        with self.assertRaises(RegistryError):
            self.load(signal(), signal())
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(RegistryError):
            strategy.load(Path(tmp))

    def test_the_committed_table_matches_the_registry(self):
        self.assertEqual((ROOT / "docs" / "strategy.md").read_text(encoding="utf-8"), strategy.markdown() + "\n",
                         "run planner.py strategy --markdown > docs/strategy.md")


class StrategyTests(MetricsBase):
    def default_items(self):
        reels = [item(f"r{n}", scheduled=f"2026-12-05T{8 + n:02d}:00", caption=f"Reel {n}", language="en")
                 for n in range(10)]
        return reels + [item("p0", kind="post", scheduled="2026-12-05T07:00", caption="Photo")]

    def fill(self, metric, values, prefix="r"):
        for n, value in enumerate(values):
            hour = 8 + n if prefix == "r" else 7
            self.add(f"{prefix}{n}", value, f"2026-12-12T{hour:02d}:00", metric=metric)

    def platform(self, *args, name="instagram"):
        return next(p for p in self.json_of("strategy", *args) if p["platform"] == name)

    def block(self, *args, kind="reel"):
        return next(b for b in self.platform(*args)["kinds"] if b["kind"] == kind)

    def own(self, signal_id, *args):
        return next(s["own"] for s in self.block(*args)["signals"] if s["id"] == signal_id)

    def test_without_results_it_asks_for_a_reading_and_still_shows_the_signals(self):
        block = self.block()
        self.assertIsNone(block["views"])
        self.assertEqual(block["next"]["step"], "read")
        self.assertIn("instagram.reel.shared", [s["id"] for s in self.platform()["signals"]])

    def test_too_few_posts_are_not_compared(self):
        self.fill("views", [10, 20, 30, 40])
        self.assertIn("4 of the 5", self.block()["next"]["text"])

    def test_a_signal_nobody_read_is_asked_for_before_any_test(self):
        self.fill("views", range(100, 1100, 100))
        step = self.block()["next"]
        self.assertEqual((step["step"], step["signal"]), ("read", "instagram.reel.shared"))

    def test_the_signal_that_separates_the_best_posts_is_the_next_test(self):
        self.fill("views", range(100, 1100, 100))
        self.fill("reach", [1000] * 10)
        self.fill("shares", [2] * 10)
        self.fill("follows_from_post", [0] * 10)
        self.fill("avg_view_duration_s", [3, 3, 3, 3, 3, 9, 9, 9, 9, 9])
        own = self.own("instagram.reel.watched")
        self.assertEqual((own["bottom"], own["top"]), (3, 9))
        self.assertEqual(self.own("instagram.reel.shared")["median"], 2)
        step = self.block()["next"]
        self.assertEqual((step["step"], step["signal"]), ("test", "instagram.reel.watched"))

    def test_a_signal_that_is_lower_on_the_best_posts_is_not_recommended(self):
        self.fill("views", range(100, 1100, 100))
        self.fill("reach", [1000] * 10)
        self.fill("shares", [2] * 10)
        self.fill("follows_from_post", [0] * 10)
        self.fill("avg_view_duration_s", [9, 9, 9, 9, 9, 3, 3, 3, 3, 3])
        self.assertIn("No signal separates", self.block()["next"]["text"])

    def test_halves_need_twice_the_minimum(self):
        self.fill("views", range(100, 1000, 100))
        self.fill("avg_view_duration_s", range(1, 10))
        self.assertIsNone(self.own("instagram.reel.watched")["top"])
        self.assertIsNotNone(self.own("instagram.reel.watched", "--min", "4")["top"])

    def test_zero_reach_never_divides(self):
        self.fill("views", [10])
        self.fill("reach", [0])
        self.fill("shares", [1])
        self.assertEqual(self.own("instagram.reel.shared")["n"], 0)

    def test_formats_stand_side_by_side_on_one_platform(self):
        self.fill("views", [300, 500])
        self.fill("views", [2], prefix="p")
        formats = self.platform()["formats"]
        self.assertEqual((formats["reel"]["median"], formats["post"]["median"]), (400, 2))

    def test_another_window_with_enough_posts_is_named(self):
        for n in range(5):
            self.add(f"r{n}", 100 + n, f"2026-12-06T{8 + n:02d}:00")
        self.assertIn("--window 24h", self.block()["next"]["text"])

    def test_it_writes_nothing_and_prints_the_source_kind(self):
        before = sorted(p.name for p in self.dir.iterdir())
        code, out, _ = self.run_cli("strategy", "--platform", "tiktok")
        self.assertEqual(code, 0)
        self.assertIn("[official, read 2026-12-23]", out)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), before)

    def test_an_old_entry_asks_for_a_new_reading(self):
        self.clock = type(self.clock)("2027-06-01T12:00:00+02:00")
        self.assertIn("old: check the source again", self.run_cli("strategy", "--platform", "x")[1])

    def test_a_minimum_below_one_is_refused(self):
        self.assertEqual(self.run_cli("strategy", "--min", "0")[0], 1)


class DueTests(MetricsBase):
    items = (item("old", scheduled="2026-12-01T12:00", caption="Old"),
             item("open", scheduled="2026-12-13T12:00", caption="Open"),
             item("read", scheduled="2026-12-13T12:00", caption="Read", language="fr"),
             item("soon", scheduled="2026-12-18T12:00", caption="Soon"),
             item("planned", scheduled="2026-12-13T13:00", caption="Never uploaded"))

    def test_only_uploaded_posts_without_a_reading_are_due(self):
        from social_planner.log import append
        for name in ("old", "open", "read", "soon"):
            append(self.dir / "planner-log.jsonl",
                   {"cmd": "record", "item": name, "platform": "instagram", "account": "main", "result": "uploaded",
                    "caption_ok": True}, self.clock.now())
        self.add("read", 5, "2026-12-20T12:00")
        due = self.json_of("strategy")[0]["due"]
        self.assertEqual([(d["item"], d["now"]) for d in due], [("open", True), ("soon", False)])


class NewMetricTests(MetricsBase):
    items = (item("s1", platform="youtube", kind="short", scheduled="2026-12-05T12:00", caption="C", title="Tides"),)

    def test_the_studio_export_carries_the_retention_columns(self):
        for suffix in ("", " (%)"):
            with self.subTest(suffix):
                path = self.dir / f"studio{len(suffix)}.csv"
                path.write_text(f"Content,Video title,Video publish time,Views,Stayed to watch{suffix},"
                                f"Average percentage viewed{suffix}\nabc,Tides,\"Dec 5, 2026\",100,41.5,63\n",
                                encoding="utf-8")
                result = self.json_of("metrics", "import", str(path), "--source", "youtube-studio-csv",
                                      "--observed-at", "2026-12-12T12:00", "--apply")
                self.assertFalse([c for c in result["columns_missing"] if "tayed" in c or "percentage" in c])
        stored = {r["metric"]: r["value"] for r in self.stored() if r["cmd"] == "metric"}
        self.assertEqual((stored["stayed_to_watch_pct"], stored["avg_pct_viewed"]), (41.5, 63))


if __name__ == "__main__":
    unittest.main()
