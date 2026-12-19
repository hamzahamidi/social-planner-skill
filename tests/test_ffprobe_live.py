import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from social_planner.media import black_first_second, ffprobe


def _works(tool):
    if not shutil.which(tool):
        return False
    return subprocess.run([tool, "-version"], capture_output=True).returncode == 0


@unittest.skipUnless(_works("ffprobe") and _works("ffmpeg"), "ffmpeg and ffprobe not installed or not working")
class FfprobeLiveTests(unittest.TestCase):
    def test_live_ffprobe(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "clip.mp4"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=1",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip)],
                check=True,
            )
            probe = ffprobe(clip)
            black = black_first_second(clip)
        self.assertTrue(0.9 <= probe.duration_s <= 1.1)
        self.assertEqual(probe.video_codec, "h264")
        self.assertEqual((probe.width, probe.height), (64, 64))
        self.assertGreater(probe.size_bytes, 0)
        self.assertEqual((probe.has_audio, black), (False, True))

    def test_live_audio_frame_rate_and_a_coloured_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "clip.mp4"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=2:r=25",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-shortest",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(clip)],
                check=True,
            )
            probe = ffprobe(clip)
            black = black_first_second(clip)
        self.assertEqual((probe.has_audio, black), (True, False))
        self.assertAlmostEqual(probe.fps, 25.0, places=1)


if __name__ == "__main__":
    unittest.main()
