# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Run a board's serial port checks (tests/boardserial_checks.py) on CPython and unix MicroPython, and each plant failing them."""

import os
import subprocess
import sys
import unittest

import _mprun

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CHECKS = os.path.join(HERE, "boardserial_checks.py")
PLANTS = ("guess_uarts", "radio_at_register", "nus_read_waits_for_write")


def _run(interpreter, plant=None):
    env = dict(os.environ)
    env.pop("BOARDSERIAL_PLANT", None)
    if plant:
        env["BOARDSERIAL_PLANT"] = plant
    return subprocess.run([interpreter, CHECKS], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)


class BoardSerial(unittest.TestCase):
    def test_all(self):
        result = _run(sys.executable)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("all checks passed on cpython", result.stdout)

    def test_each_plant_fails_them(self):
        for plant in PLANTS:
            with self.subTest(plant=plant):
                result = _run(sys.executable, plant)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("FAIL", result.stdout + result.stderr)


class BoardSerialOnMicroPython(unittest.TestCase):
    def test_all(self):
        result = _run(_mprun.need_micropython(self))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("all checks passed on micropython", result.stdout)

    def test_each_plant_fails_them(self):
        interpreter = _mprun.need_micropython(self)
        for plant in PLANTS:
            with self.subTest(plant=plant):
                result = _run(interpreter, plant)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("FAIL", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
