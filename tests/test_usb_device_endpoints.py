# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Run usbdev.device.endpoints' checks (tests/usb_device_endpoints_checks.py) on CPython and unix MicroPython."""

import os
import subprocess
import sys
import unittest

import _mprun

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CHECKS = os.path.join(HERE, "usb_device_endpoints_checks.py")


def check_endpoints(case, interpreter, name, *args, options=()):
    command = [interpreter, *options, CHECKS, *args]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=120)
    case.assertEqual(result.returncode, 0, result.stdout + result.stderr)
    case.assertIn("all checks passed on " + name, result.stdout)


class UsbDeviceEndpoints(unittest.TestCase):
    def test_all(self):
        check_endpoints(self, sys.executable, "cpython")

    def test_background(self):
        check_endpoints(self, sys.executable, "cpython", "background")


class UsbDeviceEndpointsOnMicroPython(unittest.TestCase):
    # The sound card check keeps seconds of audio, more than the default heap holds.
    OPTIONS = ("-X", "heapsize=32M")

    def test_all(self):
        check_endpoints(self, _mprun.need_micropython(self), "micropython", options=self.OPTIONS)

    def test_background(self):
        check_endpoints(self, _mprun.need_micropython(self), "micropython", "background", options=self.OPTIONS)


if __name__ == "__main__":
    unittest.main()
