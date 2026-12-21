# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""``boarddev`` reading ``settings.toml`` on CPython and on unix MicroPython.

``settings_toml_checks.py`` holds the checks: the values CircuitPython's
``os.getenv`` returns for the same file, malformed lines, and the readers
``env_get``, ``env_int``, ``env_float`` and ``env_bool`` over a board's
``os``.
"""

import subprocess
import sys
import unittest

import _mprun

CHECKS = str(_mprun.TESTS / "settings_toml_checks.py")


class SettingsTomlTest(unittest.TestCase):
    def _check(self, interpreter):
        result = subprocess.run([interpreter, CHECKS], capture_output=True, text=True, timeout=60)
        out = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, out)
        self.assertIn("OK", out)

    def test_cpython(self):
        self._check(sys.executable)

    def test_micropython(self):
        self._check(_mprun.need_micropython(self))


if __name__ == "__main__":
    unittest.main()
