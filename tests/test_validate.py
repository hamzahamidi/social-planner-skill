import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from social_planner.manifest import load_manifest
from social_planner.media import MediaError, Probe
from social_planner.state import State, replay
from social_planner.validate import validate
from tests.helpers import item, write_manifest

NOW = datetime.fromisoformat("2026-12-14T10:00:00+01:00")


def fake_probe(durations):
    def run(path):
        name = Path(path).name
        if name not in durations:
            raise MediaError(f"{name}: unreadable")
        return Probe(duration_s=durations[name], size_bytes=1000, video_codec="h264", width=1080, height=1920,
                     has_audio=True, fps=30.0, black_start=False)
    return run


class ValidateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        for name, body in (("a.mp4", b"A"), ("b.mp4", b"B"), ("dup.mp4", b"A")):
            (self.dir / name).write_bytes(body)

    def tearDown(self):
        self.tmp.cleanup()

    def run_validate(self, items, durations=None, state=None):
        m = load_manifest(write_manifest(self.dir, items, approval="hash"))
        probe = fake_probe({"a.mp4": 20.0, "b.mp4": 20.0, "dup.mp4": 20.0} if durations is None else durations)
        return validate(m, state or State(), NOW, probe)

    def messages(self, findings, level=None):
        return [f"{f.item}: {f.message}" for f in findings if level is None or f.level == level]

    def probed(self, items, **measures):
        m = load_manifest(write_manifest(self.dir, items, approval="hash"))
        base = dict(duration_s=20.0, size_bytes=1000, video_codec="h264", width=1080, height=1920, has_audio=True,
                    fps=30.0, black_start=False)
        base.update(measures)
        return self.messages(validate(m, State(), NOW, lambda path: Probe(**base)))

    def test_media_checks_cite_the_registry(self):
        reel = [item("a", render="a.mp4")]
        self.assertIn("a: render has no audio stream (all.video.audio_present, policy, any path)",
                      self.probed(reel, has_audio=False))
        self.assertIn("a: the first second of the render is black (all.video.first_second_not_black, policy, any path)",
                      self.probed(reel, black_start=True))
        self.assertTrue(any("video codec vp9 is not h264 or hevc (instagram.reel.video" in m
                            for m in self.probed(reel, video_codec="vp9")))
        self.assertTrue(any("120.00 fps is outside 23 to 60" in m for m in self.probed(reel, fps=120.0)))

    def test_a_youtube_short_without_audio_is_reported(self):
        short = [item("a", platform="youtube", kind="short", title="T", render="a.mp4")]
        self.assertIn("a: render has no audio stream (all.video.audio_present, policy, any path)",
                      self.probed(short, has_audio=False))

    def test_a_four_minute_short_cites_the_youtube_entry(self):
        short = [item("a", platform="youtube", kind="short", title="T", render="a.mp4")]
        self.assertTrue(any("240.0 s is over the 180 s limit for a youtube short (youtube.short.duration_max" in m
                            for m in self.probed(short, duration_s=240.0)))

    def test_a_measurement_ffmpeg_could_not_take_is_not_a_pass(self):
        found = self.probed([item("a", render="a.mp4")], has_audio=None, black_start=None, fps=None)
        self.assertTrue(any(m.startswith("a: not checked, FFmpeg could not measure it: all.video.audio_present")
                            for m in found))

    def test_clean_manifest_has_no_findings(self):
        self.assertEqual(self.run_validate([item("a", render="a.mp4"), item("b", render="b.mp4")]), [])

    def test_missing_render_and_empty_caption(self):
        found = self.messages(self.run_validate([item("a", render="nope.mp4", caption="  ")]), "error")
        self.assertTrue(any("render not found" in m for m in found))
        self.assertTrue(any("caption is empty" in m for m in found))

    def test_story_may_have_empty_caption(self):
        self.assertEqual(self.run_validate([item("s", render="a.mp4", caption="", story=True)]), [])

    def test_past_date_flagged_only_when_unverified(self):
        past = item("a", render="a.mp4", scheduled="2026-12-13T19:00")
        self.assertTrue(any("in the past" in m for m in self.messages(self.run_validate([past]))))
        state = replay([{"cmd": "record", "ts": "2026-12-12T10:00:00+01:00", "item": "a",
                         "platform": "instagram", "result": "uploaded", "matched": True}])
        self.assertEqual(self.run_validate([past], state=state), [])

    def test_past_item_confirmed_by_last_audit_is_fine_and_unconfirmed_is_a_warning(self):
        past = item("a", render="a.mp4", scheduled="2026-12-13T19:00")
        state = replay([{"cmd": "audit", "ts": "2026-12-14T09:00:00+01:00", "caption_ok_items": ["a"]}])
        self.assertEqual(self.run_validate([past], state=state), [])
        self.assertEqual([f.level for f in self.run_validate([past])], ["warning"])

    def test_duplicate_hash_same_platform_is_error_cross_platform_is_not(self):
        found = self.messages(self.run_validate([item("a", render="a.mp4"), item("d", render="dup.mp4")]), "error")
        self.assertTrue(any("same render as a" in m for m in found))
        cross = self.run_validate([item("a", render="a.mp4"), item("d", platform="facebook", render="dup.mp4")])
        self.assertEqual(cross, [])

    def test_duration_over_facebook_reel_limit_warns(self):
        over = self.run_validate([item("f", platform="facebook", render="a.mp4")], durations={"a.mp4": 91.0})
        self.assertEqual([f.level for f in over], ["warning"])
        at = self.run_validate([item("f", platform="facebook", render="a.mp4")], durations={"a.mp4": 90.0})
        self.assertEqual(at, [])

    def test_probe_failure_is_error(self):
        found = self.run_validate([item("a", render="a.mp4")], durations={})
        self.assertEqual([f.level for f in found], ["error"])

    def test_link_missing_from_caption_warns(self):
        found = self.run_validate([item("a", render="a.mp4", link="https://example.com/full")])
        self.assertEqual([f.level for f in found], ["warning"])


if __name__ == "__main__":
    unittest.main()
