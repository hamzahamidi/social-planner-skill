import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from social_planner import brand, weekly
from social_planner.cli import main
from social_planner.manifest import load_manifest
from tests.helpers import FakeClock, isolate_home

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


class ExampleTests(unittest.TestCase):
    def setUp(self):
        self.home = isolate_home(self)
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "examples"
        shutil.copytree(EXAMPLES, self.dir)
        shutil.copy(self.dir / "planner-log.sample.jsonl", self.dir / "planner-log.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["--manifest", str(self.dir / "manifest.json"), *args], clock=FakeClock())
        return code, out.getvalue()

    def test_weekly_example_loads(self):
        plan = weekly.load(EXAMPLES / "weekly.json")
        self.assertEqual([t.kind for t in plan.tasks], ["story", "story", "post", "post", "ad"])

    def test_example_manifest_loads(self):
        self.assertEqual(len(load_manifest(EXAMPLES / "manifest.json").items), 9)

    def test_example_brand_profile_loads_without_problems(self):
        profile, problems = brand.load(EXAMPLES / "manifest.json")
        self.assertEqual(problems, [])
        self.assertEqual(brand.check(load_manifest(EXAMPLES / "manifest.json"), profile), [])

    def test_example_audit_finds_planted_problems(self):
        observed = [str(p) for p in sorted((self.dir / "observed").glob("*.json"))]
        code, out = self.run_cli("--json", "--no-probe", "audit", *observed)
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(data["missing"], ["tide-4-en-ig"])
        self.assertEqual(len(data["thin_days"]), 1)
        self.assertEqual(data["thin_days"][0]["day"], "2026-12-18")
        self.assertEqual(len(data["ghosts"]), 1)
        self.assertEqual([m["item"] for m in data["caption_problems"]], ["tide-3-fr-ig"])
        self.assertEqual(data["ambiguous"], [])
        self.assertEqual(data["unplanned"], [])
        self.assertEqual([w["status"] for w in data["story_weeks"]], ["ok", "below"])
        code, out = self.run_cli("--json", "--no-probe", "drafts", *observed)
        drafts = json.loads(out)["drafts"]
        self.assertEqual([(d["delete"], d["replacement"]) for d in drafts], [(True, "tide-6-en-ig")])


if __name__ == "__main__":
    unittest.main()


class SharedLoginExampleTests(unittest.TestCase):
    def setUp(self):
        isolate_home(self)

    def status(self, name):
        out = io.StringIO()
        with redirect_stdout(out):
            main(["--manifest", str(EXAMPLES / "shared-login" / name / "manifest.json"), "--no-probe", "status",
                  "--json"], clock=FakeClock())
        return json.loads(out.getvalue())

    def test_both_manifests_name_one_login_and_one_ledger(self):
        news = load_manifest(EXAMPLES / "shared-login" / "news" / "manifest.json")
        shorts = load_manifest(EXAMPLES / "shared-login" / "shorts" / "manifest.json")
        self.assertEqual((news.meta_login, shorts.meta_login), ("meta-example", "meta-example"))
        self.assertEqual(self.status("news")["ledger"], self.status("shorts")["ledger"])
