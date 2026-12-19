import hashlib
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional


UNPROBED = "unchecked"


class MediaError(Exception):
    pass


@dataclass(frozen=True)
class Probe:
    duration_s: float
    size_bytes: int
    video_codec: Optional[str]
    width: Optional[int]
    height: Optional[int]
    has_audio: Optional[bool] = None
    fps: Optional[float] = None
    black_start: Optional[bool] = None


ProbeRunner = Callable[[Path], Probe]


def ffprobe(path: Path) -> Probe:
    if not shutil.which("ffprobe"):
        raise MediaError("ffprobe not found; install FFmpeg or run with --no-probe")
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration,size:stream=codec_type,codec_name,width,height,avg_frame_rate",
        "-of", "json", str(path),
    ]
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0:
        raise MediaError(f"{Path(path).name}: ffprobe failed ({done.stderr.strip() or done.returncode})")
    data = json.loads(done.stdout or "{}")
    fmt = data.get("format", {})
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    return Probe(
        duration_s=float(fmt.get("duration") or 0),
        size_bytes=int(fmt.get("size") or 0),
        video_codec=video.get("codec_name"),
        width=video.get("width"),
        height=video.get("height"),
        has_audio=any(s.get("codec_type") == "audio" for s in streams),
        fps=_rate(video.get("avg_frame_rate")),
        black_start=black_first_second(path) if video else None,
    )


def _rate(text) -> Optional[float]:
    try:
        num, den = (float(x) for x in str(text).split("/"))
        return num / den if den else None
    except ValueError:
        return None


def black_first_second(path: Path) -> Optional[bool]:
    if not shutil.which("ffmpeg"):
        return None
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-t", "1", "-i", str(path),
           "-vf", "blackdetect=d=0.9:pix_th=0.10", "-an", "-f", "null", "-"]
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0:
        return None
    return "black_start:0 " in done.stderr or "black_start:0\n" in done.stderr


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()
