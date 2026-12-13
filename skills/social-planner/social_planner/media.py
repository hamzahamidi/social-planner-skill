import hashlib
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional


class MediaError(Exception):
    pass


@dataclass(frozen=True)
class Probe:
    duration_s: float
    size_bytes: int
    video_codec: Optional[str]
    width: Optional[int]
    height: Optional[int]


ProbeRunner = Callable[[Path], Probe]


def ffprobe(path: Path) -> Probe:
    if not shutil.which("ffprobe"):
        raise MediaError("ffprobe not found; install FFmpeg or run with --no-probe")
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration,size:stream=codec_type,codec_name,width,height",
        "-of", "json", str(path),
    ]
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0:
        raise MediaError(f"{Path(path).name}: ffprobe failed ({done.stderr.strip() or done.returncode})")
    data = json.loads(done.stdout or "{}")
    fmt = data.get("format", {})
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    return Probe(
        duration_s=float(fmt.get("duration") or 0),
        size_bytes=int(fmt.get("size") or 0),
        video_codec=video.get("codec_name"),
        width=video.get("width"),
        height=video.get("height"),
    )


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()
