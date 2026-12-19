import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from social_planner import brand
from social_planner.manifest import load_manifest
from social_planner.media import Probe
from social_planner.state import State
from social_planner.validate import validate
from tests.helpers import item, write_manifest

NOW = datetime.fromisoformat("2026-12-14T10:00:00+01:00")


def probe(path):
    return Probe(duration_s=20.0, size_bytes=100, video_codec="h264", width=1080, height=1920,
                 has_audio=True, fps=30.0, black_start=False)


class BrandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def findings(self, items, profile=None, raw=None, **rules):
        if profile is not None:
            (self.dir / "brand.json").write_text(json.dumps(profile), encoding="utf-8")
        if raw is not None:
            (self.dir / "brand.json").write_text(raw, encoding="utf-8")
        m = load_manifest(write_manifest(self.dir, items, approval="hash", **rules))
        return validate(m, State(), NOW, probe)

    def brand_messages(self, items, profile=None, raw=None, **rules):
        found = self.findings(items, profile, raw, **rules)
        return [(f.level, f.item, f.message) for f in found if f.message.startswith("brand")]

    def test_no_brand_file_adds_nothing(self):
        items = [item("a", caption="guaranteed #a #b #c #d #e #f #g")]
        self.assertEqual(self.brand_messages(items), [])

    def test_banned_word_warns(self):
        found = self.brand_messages([item("a", caption="Results Guaranteed, or not."), item("b", caption="guaranteeds")],
                                    {"banned_words": ["guaranteed"]})
        self.assertEqual(found, [("warning", "a", 'brand.json: caption uses the banned word "guaranteed"')])

    def test_banned_word_in_title_warns(self):
        found = self.brand_messages([item("a", platform="youtube", title="A guaranteed win", caption="ok")],
                                    {"banned_words": ["guaranteed"]})
        self.assertEqual(found, [("warning", "a", 'brand.json: title uses the banned word "guaranteed"')])

    def test_required_credit_missing_warns(self):
        profile = {"required_credits": [{"when": "render uses music", "pattern": "Music:", "kinds": ["reel"]}]}
        items = [item("a", caption="No credit"), item("b", caption="Music: Song by Someone"),
                 item("c", platform="youtube", caption="Not a reel")]
        found = self.brand_messages(items, profile)
        self.assertEqual(found, [("warning", "a", 'brand.json: caption lacks the credit "Music:" (render uses music)')])

    def test_required_credit_selectors(self):
        profile = {"required_credits": [{"pattern": "Music:", "topics": ["tides"], "platforms": ["instagram"],
                                         "ids": ["tide-*"]}]}
        items = [item("tide-1", caption="x", topic="tides"), item("tide-2", caption="x", topic="moon"),
                 item("other", caption="x", topic="tides")]
        found = self.brand_messages(items, profile)
        self.assertEqual([f[1] for f in found], ["tide-1"])

    def test_hashtag_maximum_warns(self):
        found = self.brand_messages([item("a", caption="#a #b #c"), item("b", caption="#a #b")], {"hashtags": {"max": 2}})
        self.assertEqual(found, [("warning", "a", "brand.json: caption has 3 hashtags, the brand maximum is 2")])

    def test_required_hashtag_missing_warns(self):
        found = self.brand_messages([item("a", caption="#Tides today"), item("b", caption="nothing")],
                                    {"hashtags": {"required": ["#tides"]}})
        self.assertEqual(found, [("warning", "b", "brand.json: caption lacks the hashtag #tides")])

    def test_language_outside_brand_warns(self):
        found = self.brand_messages([item("a", language="de"), item("b", language="fr"), item("c")],
                                    {"languages": ["fr", "en"]})
        self.assertEqual(found, [("warning", "a", "brand.json: language de is not one of fr, en")])

    def test_no_url_policy_warns(self):
        found = self.brand_messages([item("a", caption="see https://example.com"), item("b", platform="x", caption="https://e.com")],
                                    {"link_policy": {"instagram": "no-url"}})
        self.assertEqual(found, [("warning", "a", "brand.json: caption has a URL, and the instagram link policy is no-url")])

    def test_no_url_after_quota_policy_warns(self):
        items = [item(f"f{n}", platform="facebook", kind="post", scheduled=f"2026-12-{15 + n}T19:00",
                      caption=f"Post https://example.com/{n}", link=f"https://example.com/{n}") for n in range(3)]
        items.append(item("f9", platform="facebook", kind="post", scheduled="2026-12-30T19:00", caption="Plain https://e.com"))
        items.append(item("j1", platform="facebook", kind="post", scheduled="2027-01-02T19:00",
                          caption="New month https://e.com", link="https://e.com"))
        found = self.brand_messages(items, {"link_policy": {"facebook": "no-url-after-quota"}}, link_quota={"facebook": 2})
        self.assertEqual([f[1] for f in found], ["f2", "f9"])
        self.assertEqual(found[0][2], "brand.json: caption has a URL after the 2 facebook link posts allowed in "
                                      "2026-12 (link policy no-url-after-quota)")

    def test_unreadable_brand_file_warns_without_blocking(self):
        found = self.findings([item("a")], raw="{not json")
        brand_found = [f for f in found if f.message.startswith("brand")]
        self.assertEqual([f.level for f in brand_found], ["warning"])
        self.assertIn("invalid JSON", brand_found[0].message)

    def test_bad_shapes_warn_and_unknown_keys_warn(self):
        found = self.brand_messages([item("a")], {"banned_words": "x", "hashtags": {"max": "five"}, "colour": "red",
                                                  "link_policy": {"facebook": "sometimes"}})
        self.assertEqual(sorted(m for _, _, m in found), [
            "brand.json: banned_words must be a list of words",
            "brand.json: hashtags.max must be a whole number",
            'brand.json: link_policy.facebook must be "allow", "no-url" or "no-url-after-quota"',
            "brand.json: unknown key colour",
        ])

    def test_brand_findings_are_never_errors(self):
        profile = {"banned_words": ["hello"], "hashtags": {"max": 0}, "languages": ["fr"],
                   "required_credits": [{"pattern": "Music:"}], "link_policy": {"instagram": "no-url"}}
        found = self.findings([item("a", caption="Hello #x https://e.com", language="en")], profile)
        self.assertTrue(all(f.level == "warning" for f in found if f.message.startswith("brand")))
        self.assertEqual(len([f for f in found if f.message.startswith("brand")]), 5)

    def test_descriptive_keys_are_accepted(self):
        profile = {"name": "Example", "voice": ["short sentences"], "handles": {"instagram": "@example"},
                   "inventory": ["renders/*.mp4"]}
        self.assertEqual(self.brand_messages([item("a")], profile), [])

    def test_load_returns_none_without_file(self):
        profile, problems = brand.load(self.dir / "manifest.json")
        self.assertIsNone(profile)
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
