# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""For tests that run a script under unix MicroPython: where the interpreter
is, and running a script from tests/ with lib/ on the path."""

from pathlib import Path
import os
import re
import shutil
import subprocess
import sys
import tempfile

TESTS = Path(__file__).resolve().parent
LIB = TESTS.parent / "lib"


def micropython():
    """``OMNIPYTHON_MICROPYTHON``, ``micropython`` on PATH, or the workspace's
    ``bin/micropython`` beside this checkout; None when there is none."""
    explicit = os.environ.get("OMNIPYTHON_MICROPYTHON")
    if explicit:
        return explicit
    found = shutil.which("micropython")
    if found:
        return found
    for parent in TESTS.parents:
        candidate = parent / "bin" / "micropython"
        if candidate.is_file() and os.access(str(candidate), os.X_OK):
            return str(candidate)
    return None


_frozen = {}
_announced = set()


def has_omnipython_frozen(interpreter):
    """Whether *interpreter* carries OmniPython's modules in its own image."""
    if interpreter not in _frozen:
        with tempfile.TemporaryDirectory() as empty:
            result = subprocess.run(
                [interpreter, "-c", "import wifi_manager"],
                cwd=empty,
                env=dict(os.environ, MICROPYPATH=".frozen"),
                capture_output=True,
                timeout=60,
            )
        _frozen[interpreter] = result.returncode == 0
    return _frozen[interpreter]


def _version(path):
    return tuple(int(part) for part in path.name.split("-", 1)[1].split("."))


def stock_micropython():
    """A MicroPython with none of OmniPython frozen in, for checks that stand
    in for a stock board: ``OMNIPYTHON_STOCK_MICROPYTHON``, the interpreter
    `micropython` finds when that one is stock, or the newest
    ``micropython-X.Y.Z`` beside it or in a ``bin`` above this checkout."""
    explicit = os.environ.get("OMNIPYTHON_STOCK_MICROPYTHON")
    if explicit:
        return explicit
    usual = micropython()
    if usual is None:
        return None
    if not has_omnipython_frozen(usual):
        return usual
    folders = [Path(usual).resolve().parent] + [parent / "bin" for parent in TESTS.parents]
    for folder in folders:
        releases = [
            path
            for path in folder.glob("micropython-*")
            if re.fullmatch(r"micropython-\d+\.\d+\.\d+", path.name) and os.access(str(path), os.X_OK)
        ]
        for path in sorted(releases, key=_version, reverse=True):
            if not has_omnipython_frozen(str(path)):
                return str(path)
    return None


def need_stock_micropython(case):
    """The stock interpreter, named once on stderr; skip or fail without one."""
    interpreter = stock_micropython()
    if interpreter is None:
        usual = micropython()
        if usual is None:
            return need_micropython(case)
        message = (
            "%s has OmniPython frozen in, and this check stands in for a stock board: "
            "point OMNIPYTHON_STOCK_MICROPYTHON at a stock MicroPython. It did NOT run" % usual
        )
        if os.environ.get("OMNIPYTHON_REQUIRE_MICROPYTHON") == "1":
            case.fail(message)
        sys.stderr.write("\n*** " + message + " ***\n")
        case.skipTest(message)
    if interpreter not in _announced:
        _announced.add(interpreter)
        sys.stderr.write("\nstock-board checks run on %s\n" % interpreter)
    return interpreter


def need_micropython(case):
    interpreter = micropython()
    if interpreter is None:
        message = "no micropython binary: this check did NOT run on MicroPython"
        if os.environ.get("OMNIPYTHON_REQUIRE_MICROPYTHON") == "1":
            case.fail(message)
        sys.stderr.write("\n*** " + message + " ***\n")
        case.skipTest(message)
    return interpreter


def run(cmd, *, timeout=300, env=None):
    """Run *cmd* in tests/; return the result. *env* adds variables."""
    env = dict(os.environ, **(env or {}))
    env.setdefault("SDL_VIDEODRIVER", "dummy")
    env.setdefault("SDL_AUDIODRIVER", "dummy")
    env["PYTHONPATH"] = str(LIB) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [str(c) for c in cmd], cwd=str(TESTS), env=env, capture_output=True, text=True, timeout=timeout
    )
