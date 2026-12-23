import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from social_planner import gate, providers
from social_planner.lifecycle import fingerprint
from social_planner.log import append
from social_planner.manifest import ManifestError, load_manifest
from social_planner.media import Probe
from social_planner.state import replay
from social_planner.validate import validate
from tests.helpers import isolate_home, item, write_manifest

NOW = datetime.fromisoformat("2026-12-14T10:00:00+01:00")
VIDEO = "dQw4w9WgXcQ"


class NextVideoTests(unittest.TestCase):
    def setUp(self):
        isolate_home(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def load(self, *items, **rules):
        return load_manifest(write_manifest(self.tmp, list(items), **rules))

    def findings(self, manifest):
        found = validate(manifest, replay([]), NOW, lambda p: Probe(10, 10))
        return [(f.level, f.item) for f in found if "next_video" in f.message]

    def pending(self, manifest, item_id):
        entry = gate.next_item(manifest, replay([]), NOW, item_id=item_id)
        entry["op"] = "aaaaaaaaaaaa"
        log = Path(self.tmp) / "log.jsonl"
        append(log, entry, NOW)
        return replay([json.loads(line) for line in log.read_text().splitlines()])

    def record(self, manifest, state, **extra):
        return gate.record(manifest, state, "a", "uploaded", NOW, readback="Hello", op="aaaaaaaaaaaa", **extra)

    def test_a_missing_next_video_warns_by_default_and_fails_when_required(self):
        self.assertEqual(self.findings(self.load(item("a", "youtube"))), [("warning", "a")])
        self.assertEqual(self.findings(self.load(item("a", "youtube"), require_next_video=True)), [("error", "a")])

    def test_only_youtube_shorts_and_videos_need_one(self):
        manifest = self.load(item("a"), item("b", "x"), item("c", "youtube", kind="post"), require_next_video=True)
        self.assertEqual(self.findings(manifest), [])

    def test_false_marks_a_deliberate_exception(self):
        manifest = self.load(item("a", "youtube", next_video=False), require_next_video=True)
        self.assertEqual(self.findings(manifest), [])
        self.assertEqual(gate.next_item(manifest, replay([]), NOW)["item"], "a")

    def test_next_refuses_a_missing_one_only_when_required(self):
        self.assertEqual(gate.next_item(self.load(item("a", "youtube")), replay([]), NOW)["item"], "a")
        with self.assertRaisesRegex(gate.Refusal, "next_video"):
            gate.next_item(self.load(item("a", "youtube"), require_next_video=True), replay([]), NOW)

    def test_steps_name_the_feature_for_each_kind(self):
        manifest = self.load(item("a", "youtube", next_video=VIDEO), item("b", "youtube", kind="video", next_video=VIDEO))
        self.assertIn("Related video", "\n".join(gate.instructions(manifest.by_id("a"))))
        self.assertIn("end screen", "\n".join(gate.instructions(manifest.by_id("b"))))
        self.assertIn("--next-video-readback", "\n".join(gate.instructions(manifest.by_id("b"))))

    def test_every_provider_gets_the_step(self):
        manifest = self.load(item("a", "youtube", kind="video", next_video=VIDEO))
        entry = {"fp": "f", "op": "aaaaaaaaaaaa"}
        tried = [d for d in map(providers.get, providers.names()) if "youtube" in d["platforms"] and "schedule" in d["operations"]]
        self.assertGreater(len(tried), 1)
        for desc in tried:
            steps = "\n".join(providers.operation(desc, manifest.by_id("a"), entry)["steps"])
            self.assertIn("end screen", steps, desc["id"])

    def test_record_needs_the_link_read_back(self):
        manifest = self.load(item("a", "youtube", next_video=f"https://youtu.be/{VIDEO}"))
        state = self.pending(manifest, "a")
        with self.assertRaisesRegex(gate.Refusal, "--next-video-readback"):
            self.record(manifest, state)
        with self.assertRaisesRegex(gate.Refusal, "leads to"):
            self.record(manifest, state, next_video_readback="aaaaaaaaaaa")
        entry = self.record(manifest, state, next_video_readback=f"https://www.youtube.com/watch?v={VIDEO}")
        self.assertEqual(entry["next_video"], VIDEO)

    def test_an_item_without_one_records_as_before(self):
        manifest = self.load(item("a", "youtube"))
        self.assertNotIn("next_video", self.record(manifest, self.pending(manifest, "a")))

    def test_changing_it_changes_the_fingerprint_and_leaving_it_out_does_not(self):
        plain = fingerprint(self.load(item("a", "youtube")).by_id("a"))
        self.assertEqual(plain, fingerprint(self.load(item("a", "youtube", next_video=False)).by_id("a")))
        self.assertNotEqual(plain, fingerprint(self.load(item("a", "youtube", next_video=VIDEO)).by_id("a")))

    def test_bad_values_are_refused(self):
        for bad in ("", "my best video", True, 3):
            with self.assertRaises(ManifestError):
                self.load(item("a", "youtube", next_video=bad))
        with self.assertRaises(ManifestError):
            self.load(item("a", "instagram", next_video=VIDEO))
        with self.assertRaises(ManifestError):
            self.load(item("a", "youtube"), require_next_video="yes")


if __name__ == "__main__":
    unittest.main()
