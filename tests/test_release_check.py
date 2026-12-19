import importlib.util
import io
import json
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("release_check", ROOT / ".github" / "scripts" / "release_check.py")
release_check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release_check)


class ReleaseCheckTests(unittest.TestCase):
    def run_check(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = release_check.main(list(args))
        return code, out.getvalue()

    def test_every_version_file_agrees(self):
        found = release_check.versions()
        self.assertEqual(set(found), {"social_planner/__init__.py", ".claude-plugin/plugin.json", "plugin.json"})
        self.assertEqual(len(set(found.values())), 1, found)

    def test_the_current_version_passes_and_builds_the_same_zip_twice(self):
        version = release_check.versions()["plugin.json"]
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Path(tmp) / "a.zip", Path(tmp) / "b.zip"
            code, out = self.run_check(f"v{version}", "--zip", str(first))
            self.assertEqual(code, 0, out)
            self.run_check(f"v{version}", "--zip", str(second))
            self.assertEqual(first.read_bytes(), second.read_bytes())
            names = zipfile.ZipFile(first).namelist()
        self.assertIn("social-planner/SKILL.md", names)
        self.assertIn("social-planner/social_planner/data/errors.json", names)
        self.assertFalse(any("__pycache__" in n for n in names))

    def test_a_tag_that_differs_fails_on_every_file(self):
        code, out = self.run_check("v99.0.0")
        self.assertEqual(code, 1)
        self.assertEqual(out.count("the tag says 99.0.0"), 3)

    def test_a_tag_that_is_not_semver_fails(self):
        self.assertEqual(self.run_check("0.4.0")[0], 1)
        self.assertEqual(self.run_check("v0.4")[0], 1)

    def test_the_portable_manifest_keeps_the_claude_name_and_description(self):
        claude = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        portable = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual((portable["name"], portable["description"]), (claude["name"], claude["description"]))

    def test_a_zip_without_its_data_files_does_not_start(self):
        version = release_check.versions()["plugin.json"]
        with tempfile.TemporaryDirectory() as tmp:
            whole, broken = Path(tmp) / "whole.zip", Path(tmp) / "broken.zip"
            release_check.build_zip(version, whole)
            self.assertEqual(release_check.starts_from_zip(whole), "")
            with zipfile.ZipFile(whole) as src, zipfile.ZipFile(broken, "w") as dst:
                for info in src.infolist():
                    if "/data/" not in info.filename:
                        dst.writestr(info, src.read(info))
            self.assertIn("fails from the zip", release_check.starts_from_zip(broken))
