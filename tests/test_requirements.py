import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from social_planner import requirements
from social_planner.manifest import load_manifest
from social_planner.model import KINDS, PLATFORMS, Rules
from social_planner.state import State
from social_planner.validate import validate
from tests.helpers import item, write_manifest

OLD_DEFAULTS = {"youtube": {"short": 180}, "instagram": {"reel": 180}, "facebook": {"reel": 90, "story": 120},
                "x": {"video": 140}, "*": {"story": 60}}


def entry(**over):
    base = {"id": "x.test", "platform": "x", "path": "api", "rule": "r", "label": "official",
            "source": "https://example.org", "verified": "2026-12-19", "severity": "warning", "configurable": False}
    base.update(over)
    return base


class RegistryTests(unittest.TestCase):
    def load(self, *entries):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "x.json").write_text(json.dumps({"entries": list(entries)}), encoding="utf-8")
            return requirements.load(Path(tmp))

    def test_shipped_registry_loads_with_unique_ids_and_sources(self):
        entries = requirements.load()
        self.assertGreater(len(entries), 40)
        self.assertTrue(all(e.source and e.verified for e in entries))

    def test_duration_defaults_behave_as_before(self):
        old = Rules(duration_limits={k: dict(v) for k, v in OLD_DEFAULTS.items()})
        new = Rules()
        for platform in PLATFORMS:
            for kind in KINDS:
                self.assertEqual(new.duration_limit(platform, kind), old.duration_limit(platform, kind),
                                 (platform, kind))

    def test_bad_entries_are_refused(self):
        for bad, text in ((entry(label="rumour"), "label"), (entry(verified="19/12/2026"), "verified"),
                          (entry(source=" "), "source"), (entry(label="unverified", severity="error"), "only warn"),
                          (entry(colour="red"), "unknown fields")):
            with self.assertRaises(requirements.RegistryError) as caught:
                self.load(bad)
            self.assertIn(text, str(caught.exception))
        with self.assertRaises(requirements.RegistryError):
            self.load(entry(), entry())

    def test_a_missing_registry_is_an_error_not_an_empty_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(requirements.RegistryError) as caught:
                requirements.load(Path(tmp))
        self.assertIn("no requirements registry", str(caught.exception))

    def test_stale_entries_are_listed(self):
        entries = self.load(entry(verified="2026-01-01"), entry(id="x.fresh"))
        self.assertEqual([e.id for e in requirements.stale(date(2026, 12, 19), entries)], ["x.test"])


    def test_validate_warns_about_a_stale_entry_on_the_injected_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = load_manifest(write_manifest(tmp, [item("a", kind="post", caption="C")]))
            today = validate(manifest, State(), datetime(2026, 12, 20, tzinfo=timezone.utc), probe=None)
            later = validate(manifest, State(), datetime(2027, 7, 1, tzinfo=timezone.utc), probe=None)
        self.assertFalse([f for f in today if "registry entry" in f.message])
        stale = [f for f in later if "registry entry" in f.message]
        self.assertTrue(stale)
        self.assertEqual({f.level for f in stale}, {"warning"})



    def test_the_committed_table_matches_the_registry(self):
        committed = Path(__file__).resolve().parent.parent / "docs" / "requirements.md"
        self.assertEqual(committed.read_text(encoding="utf-8"), requirements.markdown() + "\n",
                         "run planner.py requirements --markdown > docs/requirements.md")


class TextLimitTests(unittest.TestCase):
    def findings(self, **fields):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = load_manifest(write_manifest(tmp, [item("a", **dict({"kind": "post"}, **fields))]))
            return [f for f in validate(manifest, State(), datetime(2026, 12, 14, tzinfo=timezone.utc), probe=None)
                    if f.item == "a"]

    def messages(self, **fields):
        return " | ".join(f.message for f in self.findings(**fields))

    def test_instagram_caption_over_2200_cites_the_entry(self):
        self.assertIn("caption has 2300 characters, over 2200 (instagram.caption.length_max, official, api path)",
                      self.messages(caption="a" * 2300))
        self.assertNotIn("over 2200", self.messages(caption="a" * 2200))

    def test_instagram_hashtags_and_mentions(self):
        self.assertIn("31 hashtags, over 30", self.messages(caption=" ".join(f"#t{n}" for n in range(31))))
        self.assertNotIn("hashtags, over", self.messages(caption=" ".join(f"#t{n}" for n in range(30))))
        self.assertIn("21 mentions, over 20", self.messages(caption=" ".join(f"@u{n}" for n in range(21))))

    def test_youtube_title_and_description(self):
        out = self.messages(platform="youtube", kind="video", title="t" * 101, caption="a < b")
        self.assertIn("title has 101 characters, over 100", out)
        self.assertIn("caption contains < or >", out)

    def test_x_weighted_length_counts_urls_as_23(self):
        url = "https://example.com/" + "p" * 100
        self.assertNotIn("weighted", self.messages(platform="x", caption="a" * 257 + url))
        self.assertIn("281 weighted characters, over 280", self.messages(platform="x", caption="a" * 258 + url))
        self.assertIn("281 weighted characters", self.messages(platform="x", caption="日" * 140 + "a"))

    def test_api_path_limits_warn_on_the_web_path(self):
        self.assertEqual({f.level for f in self.findings(caption="a" * 2300) if "2200" in f.message}, {"warning"})


if __name__ == "__main__":
    unittest.main()
