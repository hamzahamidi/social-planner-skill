"""Check that a release tag matches every version in the repository, then build the skill zip and print its SHA-256.

Usage: python3 .github/scripts/release_check.py vMAJOR.MINOR.PATCH [--zip PATH]
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "social-planner"
SEMVER = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(-[0-9A-Za-z.-]+)?$")
FIXED_TIME = (2020, 1, 1, 0, 0, 0)


def versions() -> dict:
    init = (SKILL / "social_planner" / "__init__.py").read_text(encoding="utf-8")
    found = {"social_planner/__init__.py": re.search(r'__version__ = "([^"]+)"', init).group(1)}
    for name in (".claude-plugin/plugin.json", "plugin.json"):
        path = ROOT / name
        if path.exists():
            found[name] = json.loads(path.read_text(encoding="utf-8"))["version"]
    return found


def changelog_has(version: str) -> bool:
    path = ROOT / "CHANGELOG.md"
    return path.exists() and re.search(rf"^## {re.escape(version)}\b", path.read_text(encoding="utf-8"), re.M) is not None


def build_zip(version: str, out: Path) -> str:
    files = sorted(p for p in SKILL.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            info = zipfile.ZipInfo(f"social-planner/{path.relative_to(SKILL).as_posix()}", FIXED_TIME)
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, path.read_bytes())
    return hashlib.sha256(out.read_bytes()).hexdigest()


def starts_from_zip(out: Path) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(out) as zf:
            zf.extractall(tmp)
        planner = Path(tmp) / "social-planner" / "planner.py"
        manifest = Path(tmp) / "manifest.json"
        manifest.write_text('{"version": 1, "timezone": "UTC", "items": []}', encoding="utf-8")
        for args in (["--version"], ["commands"], ["--manifest", str(manifest), "requirements"],
                     ["--manifest", str(manifest), "strategy", "--platform", "youtube"],
                     ["--manifest", str(manifest), "audience", "status", "--platform", "facebook"]):
            run = subprocess.run([sys.executable, "-I", str(planner), *args], capture_output=True, text=True,
                                 env=dict(os.environ, SOCIAL_PLANNER_HOME=str(Path(tmp) / "home")))
            if run.returncode != 0:
                return f"planner.py {' '.join(args)} fails from the zip: {(run.stderr or run.stdout).strip()[-300:]}"
    return ""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("--zip", type=Path, help="where to write the skill zip")
    args = parser.parse_args(argv)
    if not SEMVER.match(args.tag):
        print(f"{args.tag} is not vMAJOR.MINOR.PATCH with an optional prerelease suffix")
        return 1
    version = args.tag[1:]
    problems = [f"{name} says {found}, the tag says {version}" for name, found in versions().items() if found != version]
    if not changelog_has(version):
        problems.append(f"CHANGELOG.md has no '## {version}' section")
    data = SKILL / "social_planner" / "data"
    if not (data / "errors.json").is_file() or not all(
            any((data / name).glob("*.json")) for name in ("requirements", "strategy", "audience")):
        problems.append("social_planner/data is incomplete: the zip would not start")
    for problem in problems:
        print(f"FAIL: {problem}")
    if problems:
        return 1
    out = args.zip or Path(f"social-planner-{version}.zip")
    digest = build_zip(version, out)
    failure = starts_from_zip(out)
    if failure:
        print(f"FAIL: {failure}")
        return 1
    print(f"OK: every version says {version}")
    print(f"{digest}  {out.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
