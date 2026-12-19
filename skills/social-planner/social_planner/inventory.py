import json
from datetime import datetime, timezone
from pathlib import Path

from .manifest import ManifestError
from .media import MediaError, sha256

MEDIA = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".mp3", ".m4a", ".wav", ".aac"}


def referenced(manifest_path) -> set:
    path = Path(manifest_path).resolve()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ManifestError([f"{path}: {exc.strerror}"])
    except json.JSONDecodeError as exc:
        raise ManifestError([f"{path}: invalid JSON at line {exc.lineno}: {exc.msg}"])
    found = set()
    for raw in data.get("items", []) if isinstance(data, dict) else []:
        for key in ("render", "caption_file"):
            if isinstance(raw, dict) and isinstance(raw.get(key), str) and raw[key]:
                found.add((path.parent / raw[key]).resolve())
    return found


def matched(base: Path, patterns) -> list:
    files = set()
    for pattern in patterns:
        try:
            files.update(p.resolve() for p in base.glob(pattern) if p.is_file())
        except (ValueError, NotImplementedError):
            raise ManifestError([f"brand.json: inventory pattern {pattern!r} must be relative to the manifest folder"])
    return sorted(files)


def _relative(path: Path, base: Path) -> str:
    try:
        return path.relative_to(base).as_posix()
    except ValueError:
        return path.as_posix()


def scan(manifest_path, patterns, others, probe) -> dict:
    base = Path(manifest_path).resolve().parent
    known = referenced(manifest_path)
    for other in others:
        known |= referenced(other)
    hashes = {}
    for path in sorted(known):
        if path.is_file():
            hashes.setdefault(sha256(path), _relative(path, base))
    files = matched(base, patterns)
    rows = []
    for path in files:
        if path in known:
            continue
        stat = path.stat()
        digest = sha256(path)
        duration = None
        if probe is not None and path.suffix.lower() in MEDIA:
            try:
                duration = probe(path).duration_s
            except MediaError:
                duration = None
        rows.append({"path": _relative(path, base), "size_bytes": stat.st_size, "sha256": digest,
                     "duration_s": duration,
                     "modified": datetime.fromtimestamp(int(stat.st_mtime), timezone.utc).isoformat(),
                     "same_as": hashes.get(digest)})
    return {"patterns": list(patterns), "scanned": len(files), "unlisted": rows}


def text(result) -> str:
    rows = result["unlisted"]
    lines = [f"{len(rows)} of {result['scanned']} files matched by brand.json inventory are in no manifest."]
    for r in rows:
        duration = f", {r['duration_s']:.1f} s" if r["duration_s"] is not None else ""
        same = f", same bytes as {r['same_as']}" if r["same_as"] else ""
        lines.append(f"  {r['path']}: {r['size_bytes']} bytes{duration}, sha256 {r['sha256'][:12]}, "
                     f"modified {r['modified'][:10]}{same}")
    return "\n".join(lines)
