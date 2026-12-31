# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check the imports and version of a staged OmniPython source install."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import _mprun
from test_libbuild import libbuild

_VERSION = "9.8.7.dev6"
_CHECK = """
import sys

target = {target!r}
sys.path.insert(0, target)
import omnipython

expected = ["__class__", "__name__", "__dict__", "__file__", "__path__", "__version__"]
if sys.implementation.name == "cpython":
    expected.sort()

new_modules = ("backends", "inputevents", "keycodes", "avmp4mux", "orientation",
               "netsockets", "boardssdp", "httpserver")
assert omnipython.__file__.startswith(target), omnipython.__file__
assert omnipython.__version__ == {version!r}
assert dir(omnipython) == expected, dir(omnipython)
for name in new_modules:
    assert name not in sys.modules, name

for name in new_modules:
    module = __import__(name)
    assert module.__name__ == name
    assert module.__file__.startswith(target), module.__file__
assert sys.modules["avmp4mux"].__file__.endswith("avmp4mux.py"), sys.modules["avmp4mux"].__file__
assert dir(omnipython) == expected, dir(omnipython)

for name in ("backends", "events", "keys", "mp4mux", "orientation", "sockets", "ssdp", "webserver", "httpserver"):
    for statement in ("import omnipython." + name, "from omnipython import " + name):
        try:
            exec(statement)
        except ImportError:
            pass
        else:
            raise AssertionError(statement + " still works")
assert dir(omnipython) == expected, dir(omnipython)
print(dir(omnipython))
"""


class InstalledImports(unittest.TestCase):
    def _check(self, interpreter):
        with tempfile.TemporaryDirectory() as scratch:
            target = Path(scratch) / "lib"
            shutil.copytree(_mprun.LIB, target, ignore=shutil.ignore_patterns("__pycache__"))
            initializer = Path("omnipython") / "__init__.py"
            (target / initializer).write_bytes(libbuild.tagged_source(_mprun.LIB / initializer, _VERSION))

            env = dict(os.environ, PYTHONPATH="", MICROPYPATH=str(target))
            result = subprocess.run(
                [interpreter, "-c", _CHECK.format(target=str(target), version=_VERSION)],
                cwd=scratch, env=env, capture_output=True, text=True, timeout=10,
            )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_cpython(self):
        self._check(sys.executable)

    def test_micropython(self):
        self._check(_mprun.need_stock_micropython(self))

    def test_circuitpython(self):
        interpreter = os.environ.get("OMNIPYTHON_CIRCUITPYTHON") or shutil.which("circuitpython")
        if interpreter is None:
            self.skipTest("no circuitpython binary")
        self._check(interpreter)
