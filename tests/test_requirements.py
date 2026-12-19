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


if __name__ == "__main__":
    unittest.main()
