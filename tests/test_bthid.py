# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Run bthid's checks (tests/bthid_checks.py) on CPython and unix MicroPython, with plants."""

import os
import subprocess
import sys
import tempfile
import unittest

import _mprun

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKS = os.path.join(HERE, "bthid_checks.py")
PLANTS = ("no_quiet", "no_resource", "every_kind", "no_described", "no_device", "no_forget")


def _run(interpreter, *args):
    # The checks keep a scratch file of paired devices in the working folder.
    with tempfile.TemporaryDirectory() as scratch:
        return subprocess.run([interpreter, CHECKS, *args], cwd=scratch, capture_output=True, text=True, timeout=300)


class BtHid(unittest.TestCase):
    def assertPasses(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(" 0 failed", result.stdout)

    def test_cpython(self):
        self.assertPasses(_run(sys.executable))

    def test_micropython(self):
        interpreter = _mprun.need_micropython(self)
        result = _run_mp(interpreter)
        self.assertPasses(result)
        self.assertIn("(micropython)", result.stdout)

    def test_every_plant_fails(self):
        for plant in PLANTS:
            with self.subTest(plant=plant):
                result = _run(sys.executable, "--plant=" + plant)
                self.assertIn("PLANTED " + plant, result.stdout)
                self.assertNotEqual(result.returncode, 0, "plant %r went unnoticed:\n%s" % (plant, result.stdout))


def _run_mp(interpreter):
    with tempfile.TemporaryDirectory() as scratch:
        return subprocess.run([interpreter, "-X", "heapsize=32M", CHECKS], cwd=scratch, capture_output=True, text=True,
                              timeout=300)


if __name__ == "__main__":
    unittest.main()
