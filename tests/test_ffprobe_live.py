import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from social_planner.media import ffprobe


@unittest.skipUnless(shutil.which("ffprobe") and shutil.which("ffmpeg"), "ffmpeg and ffprobe not installed")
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
        self.assertTrue(0.9 <= probe.duration_s <= 1.1)
        self.assertEqual(probe.video_codec, "h264")
        self.assertEqual((probe.width, probe.height), (64, 64))
        self.assertGreater(probe.size_bytes, 0)


if __name__ == "__main__":
    unittest.main()
