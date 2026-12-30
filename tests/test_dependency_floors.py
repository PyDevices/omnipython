# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Exercise the dependency floor CLI in an isolated release checkout."""

import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path("tools/dependency_floors.py")
SOURCE = Path("requirements/dependency-floors.json")
DESKTOP = Path("utils/requirements.txt")


class TestDependencyFloors(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        targets = runpy.run_path(str(ROOT / SCRIPT))["TARGETS"]
        ci_files = (path.relative_to(ROOT) for path in ROOT.glob("requirements/ci-*.txt"))
        self.files = [SCRIPT, SOURCE, *ci_files, *map(Path, targets)]
        for path in self.files:
            destination = self.root / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / path, destination)
        self.event = self.root / "event.json"

    def run_cli(self, *args, floors=""):
        self.event.write_text(json.dumps({"inputs": {"floors": floors}}), encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(self.root / SCRIPT), *args],
            env={**os.environ, "GITHUB_EVENT_PATH": str(self.event)},
            cwd=self.root,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )

    def test_check_detects_and_regeneration_repairs_planted_drift(self):
        path = self.root / DESKTOP
        current = json.loads((self.root / SOURCE).read_bytes())["omnipython-pygraphics"]
        requirement = f"omnipython-pygraphics>={current}".encode()
        original = path.read_bytes().replace(requirement, requirement + b",<1000")
        path.write_bytes(original.replace(requirement, b"omnipython-pygraphics>=999.0.0"))
        result = self.run_cli("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"stale dependency floors in {DESKTOP}", result.stderr)
        result = self.run_cli("--prepare")
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"stale dependency floors in {DESKTOP}", result.stderr)

        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.run_cli("--check").returncode, 0)

    def test_prepare_updates_packaging_ci_and_documentation(self):
        old_desktop = (self.root / DESKTOP).read_text(encoding="utf-8")
        old_floors = json.loads((self.root / SOURCE).read_bytes())
        overrides = {"omnipython-pygraphics": "999.0.0rc1", "pdwidgets-core": "999.0.0",
                     "omnipython-desktop": "999.0.0"}
        result = self.run_cli("--prepare", floors=json.dumps(overrides))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((self.root / SOURCE).read_bytes()), old_floors | overrides)

        old_requirement = f"omnipython-pygraphics>={old_floors['omnipython-pygraphics']}"
        new_requirement = "omnipython-pygraphics>=999.0.0rc1"
        self.assertEqual((self.root / DESKTOP).read_text(encoding="utf-8"),
                         old_desktop.replace(old_requirement, new_requirement))
        self.assertIn(new_requirement, (self.root / "requirements/ci-omnipython-pygraphics.txt").read_text())
        self.assertIn('"omnipython>=999.0.0"', (self.root / "packages/pdwidgets/pyproject.toml").read_text())
        self.assertIn("omnipython-desktop>=999.0.0", (self.root / "README.md").read_text())
        self.assertEqual(self.run_cli("--check").returncode, 0)

    def test_invalid_overrides_leave_every_file_intact(self):
        before = {path: (self.root / path).read_bytes() for path in self.files}
        for value, reason in (
            ('{"pdwidgets-core": "999.0.0", "omnipython": "1.2.3; false"}', "invalid floor"),
            ('{"omnipython": "0.0.0"}', "cannot be lowered"),
            ('{"omnipython": "1.0.0", "omnipython": "2.0.0"}', "duplicate key"),
            ('{"unknown": "1.0.0"}', "unknown dependency floor"),
        ):
            with self.subTest(value=value):
                result = self.run_cli("--prepare", floors=value)
                self.assertEqual(result.returncode, 1)
                self.assertIn(reason, result.stderr)
                self.assertEqual({path: (self.root / path).read_bytes() for path in self.files}, before)
        result = self.run_cli("--prepare")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual({path: (self.root / path).read_bytes() for path in self.files}, before)
