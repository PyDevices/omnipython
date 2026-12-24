# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Run usbdev.device.cpboot's checks (tests/usb_device_cpboot_checks.py) on CPython and unix CircuitPython."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CHECKS = HERE / "usb_device_cpboot_checks.py"


def circuitpython(case):
    """``OMNIPYTHON_CIRCUITPYTHON``, ``circuitpython`` on PATH, or a ``bin/circuitpython`` above this checkout."""
    found = os.environ.get("OMNIPYTHON_CIRCUITPYTHON") or shutil.which("circuitpython")
    if not found:
        candidates = [p / "bin" / "circuitpython" for p in HERE.parents if (p / "bin" / "circuitpython").is_file()]
        found = str(candidates[0]) if candidates else None
    if not found:
        message = "no circuitpython binary: this check did NOT run on CircuitPython"
        if os.environ.get("OMNIPYTHON_REQUIRE_MICROPYTHON") == "1":
            case.fail(message)
        sys.stderr.write("\n*** " + message + " ***\n")
        case.skipTest(message)
    return found


def check_boot(case, interpreter, name):
    with tempfile.TemporaryDirectory() as scratch:
        result = subprocess.run([interpreter, str(CHECKS), scratch], cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    case.assertEqual(result.returncode, 0, result.stdout + result.stderr)
    case.assertIn("all checks passed on " + name, result.stdout)


class UsbDeviceCpboot(unittest.TestCase):
    def test_cpython(self):
        check_boot(self, sys.executable, "cpython")

    def test_circuitpython(self):
        check_boot(self, circuitpython(self), "circuitpython")


if __name__ == "__main__":
    unittest.main()
