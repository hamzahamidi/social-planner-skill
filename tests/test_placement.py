import io
import json
import random
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime
from pathlib import Path

from social_planner import placement, variety
from social_planner.cli import main
from social_planner.manifest import ManifestError, load_manifest
from social_planner.media import Probe
from social_planner.state import State
from social_planner.validate import validate
from tests.helpers import FakeClock, isolate_home, item, write_json, write_manifest

NOW = datetime.fromisoformat("2026-12-14T10:00:00+01:00")


def cand(id, platform="instagram", **extra):
    extra.setdefault("caption", f"Caption {id}")
    base = item(id, platform=platform, **extra)
    del base["scheduled"]
    return base


class PlacementTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_place(self, existing, candidates, slots=None, start="2026-12-15", days=3, state=None, **rules):
        m = load_manifest(write_manifest(self.dir, existing, **rules))
        path = write_json(self.dir, "candidates.json", {"slots": slots or {"*": ["19:00"]}, "items": candidates})
        cands = placement.load_candidates(path, m)
        return m, placement.place(m, state or State(), cands, date.fromisoformat(start), days, NOW)

    def placed(self, result):
        return [(p["item"], p["scheduled"]) for p in result["placed"]]

    def test_places_by_expiry_then_priority_then_id(self):
        cands = [cand("c"), cand("b", priority=5), cand("a"), cand("z", expires="2026-12-16T00:00")]
        _, result = self.run_place([], cands)
        self.assertEqual(self.placed(result), [("z", "2026-12-15T19:00"), ("b", "2026-12-16T19:00"),
                                               ("a", "2026-12-17T19:00")])
        self.assertEqual([u["item"] for u in result["unplaced"]], ["c"])
        self.assertIn("no free slot from 2026-12-15 to 2026-12-17", result["unplaced"][0]["reason"])

    def test_same_inputs_give_byte_identical_output(self):
        cands = [cand(f"i{n}", topic="ab"[n % 2]) for n in range(8)]
        outputs = set()
        for seed in range(5):
            shuffled = list(cands)
            random.Random(seed).shuffle(shuffled)
            m, result = self.run_place([], shuffled, slots={"*": ["12:00", "19:00"]}, max_consecutive_per_topic=1)
            outputs.add(json.dumps(result, ensure_ascii=False) + placement.text(result))
        self.assertEqual(len(outputs), 1)

    def test_every_unplaced_item_has_a_reason(self):
        cands = [cand(f"i{n}") for n in range(6)] + [cand("y", platform="youtube"), cand("old", expires="2026-12-15T08:00")]
        _, result = self.run_place([], cands, slots={"instagram": ["19:00"]})
        self.assertEqual(len(result["placed"]) + len(result["unplaced"]), len(cands))
        reasons = {u["item"]: u["reason"] for u in result["unplaced"]}
        self.assertTrue(all(reasons.values()))
        self.assertEqual(reasons["y"], "no slot times for youtube in the candidates file")
        self.assertIn("expires", reasons["old"])

    def test_slot_taken_on_the_same_channel(self):
        existing = [item("e1", scheduled="2026-12-15T19:00")]
        _, result = self.run_place(existing, [cand("a"), cand("b", account="second")])
        self.assertEqual(self.placed(result), [("a", "2026-12-16T19:00"), ("b", "2026-12-15T19:00")])
        self.assertEqual(result["placed"][0]["skipped"],
                         [{"slot": "2026-12-15T19:00", "rule": "slot", "reason": "instagram main already has e1 at 19:00"}])

    def test_respects_max_posts_per_day(self):
        existing = [item("e1", scheduled="2026-12-15T12:00")]
        _, result = self.run_place(existing, [cand("a")], max_posts_per_day={"instagram": 1})
        self.assertEqual(self.placed(result), [("a", "2026-12-16T19:00")])
        self.assertEqual(result["placed"][0]["skipped"][0]["rule"], "max_posts_per_day")

    def test_respects_consecutive_topic(self):
        existing = [item("e1", scheduled="2026-12-15T19:00", topic="moon"),
                    item("e2", scheduled="2026-12-17T19:00", topic="sun")]
        cands = [cand("a", topic="moon"), cand("b", topic="star")]
        _, result = self.run_place(existing, cands, days=4, max_consecutive_per_topic=1)
        self.assertEqual(self.placed(result), [("a", "2026-12-18T19:00"), ("b", "2026-12-16T19:00")])
        self.assertEqual([s["rule"] for s in result["placed"][0]["skipped"]],
                         ["slot", "max_consecutive_per_topic", "slot"])

    def test_respects_topic_share(self):
        existing = [item(f"e{n}", scheduled=f"2026-12-15T{10 + n}:00", topic="moon") for n in range(3)]
        existing.append(item("s", scheduled="2026-12-15T09:00", topic="sun"))
        _, result = self.run_place(existing, [cand("a", topic="moon")], days=2,
                                   max_topic_share={"share": 0.75, "days": 14, "min_posts": 4})
        self.assertEqual(result["placed"], [])
        self.assertIn("max_topic_share", {r["rule"] for r in result["unplaced"][0]["refused"]})

    def test_respects_quiet_hours(self):
        _, result = self.run_place([], [cand("a")], slots={"*": ["06:00", "08:00"]}, days=1)
        self.assertEqual(self.placed(result), [("a", "2026-12-15T08:00")])
        self.assertEqual(result["placed"][0]["skipped"][0]["rule"], "quiet_hours")

    def test_quiet_hours_apply_to_meta_only(self):
        _, result = self.run_place([], [cand("y", platform="youtube")], slots={"*": ["06:00"]}, days=1)
        self.assertEqual(self.placed(result), [("y", "2026-12-15T06:00")])

    def test_respects_brand_no_url_after_quota(self):
        (self.dir / "brand.json").write_text(json.dumps({"link_policy": {"facebook": "no-url-after-quota"}}),
                                             encoding="utf-8")
        existing = [item("e1", platform="facebook", kind="post", scheduled="2026-12-15T12:00",
                         caption="x https://e.com", link="https://e.com")]
        cands = [cand("a", platform="facebook", kind="post", caption="plain https://e.com"),
                 cand("b", platform="facebook", kind="post")]
        _, result = self.run_place(existing, cands, link_quota={"facebook": 1})
        self.assertEqual(self.placed(result), [("b", "2026-12-15T19:00")])
        self.assertEqual(result["unplaced"][0]["refused"][0]["rule"], "link_policy")

    def test_respects_meta_24h_cap(self):
        existing = [item(f"e{n}", platform="facebook", kind="post", scheduled=f"2026-12-15T{8 + n:02d}:00") for n in range(2)]
        slots = {"*": ["18:00", "19:00"]}
        _, result = self.run_place(existing, [cand("a"), cand("b")], slots=slots, days=2, meta_uploads_per_24h=3,
                                   meta_uploads_ceiling_24h=14, meta_uploads_per_platform_24h=3)
        self.assertEqual(self.placed(result), [("a", "2026-12-15T18:00"), ("b", "2026-12-16T18:00")])
        refused = result["placed"][1]["skipped"]
        self.assertEqual([r["rule"] for r in refused], ["slot", "meta_uploads_per_24h"])
        self.assertIn("maximum 3", refused[1]["reason"])

    def test_respects_meta_cap_per_platform(self):
        existing = [item("e1", scheduled="2026-12-15T08:00")]
        _, result = self.run_place(existing, [cand("a")], slots={"*": ["19:00"]}, days=2,
                                   meta_uploads_per_platform_24h=1)
        self.assertEqual(self.placed(result), [("a", "2026-12-16T19:00")])
        self.assertEqual(result["placed"][0]["skipped"][0]["rule"], "meta_uploads_per_platform_24h")

    def test_respects_link_quota(self):
        existing = [item("e1", platform="facebook", kind="post", scheduled="2026-12-15T12:00",
                         caption="x https://e.com", link="https://e.com")]
        cands = [cand("a", platform="facebook", kind="post", link="https://e.com", caption="y https://e.com"),
                 cand("b", platform="facebook", kind="post")]
        _, result = self.run_place(existing, cands, link_quota={"facebook": 1})
        self.assertEqual(self.placed(result), [("b", "2026-12-15T19:00")])
        self.assertEqual(result["unplaced"][0]["refused"][0]["rule"], "link_quota")

    def test_past_slots_are_not_offered(self):
        _, result = self.run_place([], [cand("a")], start="2026-12-13", slots={"*": ["09:00", "19:00"]})
        self.assertEqual(self.placed(result), [("a", "2026-12-14T19:00")])

    def test_id_already_in_the_manifest_is_unplaced(self):
        _, result = self.run_place([item("a")], [cand("a")])
        self.assertEqual(result["unplaced"], [{"item": "a", "reason": "already in the manifest", "refused": []}])

    def test_counts_live_posts_from_the_last_audit(self):
        state = State(other_posts={"instagram main": [{"platform": "instagram", "account": "main",
                                                       "scheduled": "2026-12-15T19:00:00+01:00", "topic": None,
                                                       "label": "live 2026-12-15T19:00"}]})
        _, result = self.run_place([], [cand("a")], state=state, max_posts_per_day={"instagram": 1})
        self.assertEqual(self.placed(result), [("a", "2026-12-16T19:00")])

    def test_proposal_merges_into_a_valid_manifest_without_new_violations(self):
        existing = [item("e1", scheduled="2026-12-15T19:00", topic="moon")]
        cands = [cand(f"c{n}", topic="moon sun".split()[n % 2]) for n in range(5)]
        m, result = self.run_place(existing, cands, slots={"*": ["12:00", "19:00"]}, max_consecutive_per_topic=1,
                                   max_posts_per_day={"instagram": 2})
        self.assertTrue(result["add"])
        data = json.loads(m.path.read_text(encoding="utf-8"))
        data["items"] += result["add"]
        m.path.write_text(json.dumps(data), encoding="utf-8")
        merged = load_manifest(m.path)
        self.assertEqual(variety.check(variety.planned_posts(merged), merged.rules, merged.timezone), [])
        placed = {row["id"] for row in result["add"]}
        found = validate(merged, State(), NOW, lambda p: Probe(20.0, 1, "h264", 1080, 1920))
        found = [f for f in found if f.message != "no render set"]
        self.assertEqual([f for f in found if f.item in placed or f.level == "error"], [])

    def test_bad_candidates_are_refused(self):
        m = load_manifest(write_manifest(self.dir, []))
        path = write_json(self.dir, "candidates.json", {"slots": {"*": ["25:00"]}, "items": [
            cand("a", platform="tiktok"), dict(cand("b"), scheduled="2026-12-15T19:00"), cand("c"), cand("c")]})
        with self.assertRaises(ManifestError) as caught:
            placement.load_candidates(path, m)
        text = "\n".join(caught.exception.problems)
        for expected in ("slots", "tiktok", "scheduled", "duplicate id c"):
            self.assertIn(expected, text)


class PlaceCliTests(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.manifest = write_manifest(self.dir, [item("e1", scheduled="2026-12-15T19:00")])
        self.cands = write_json(self.dir, "candidates.json", {"slots": {"*": ["19:00"]},
                                                              "items": [cand("a"), cand("b"), cand("c")]})

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--manifest", str(self.manifest), *args], clock=FakeClock())
        return code, out.getvalue()

    def test_place_never_writes_the_manifest_or_log(self):
        before = self.manifest.read_bytes()
        code, out = self.run_cli("place", str(self.cands), "--days", "2", "--apply")
        self.assertEqual(code, 1)
        self.assertEqual(self.manifest.read_bytes(), before)
        self.assertFalse((self.dir / "planner-log.jsonl").exists())
        self.assertIn("+ ", out)
        self.assertIn("Not placed (2)", out)

    def test_place_json_is_stable(self):
        first = self.run_cli("--json", "place", str(self.cands), "--from", "2026-12-15", "--days", "5")
        second = self.run_cli("--json", "place", str(self.cands), "--from", "2026-12-15", "--days", "5")
        self.assertEqual(first, second)
        self.assertEqual(first[0], 0)
        data = json.loads(first[1])
        self.assertEqual([i["scheduled"] for i in data["add"]], ["2026-12-16T19:00", "2026-12-17T19:00",
                                                                 "2026-12-18T19:00"])


if __name__ == "__main__":
    unittest.main()
