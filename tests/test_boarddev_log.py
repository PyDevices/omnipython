# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Exercise library logging on CPython and stock MicroPython."""

import os
import sys
import unittest
from unittest.mock import patch

from _mprun import LIB, need_micropython, run


HOOK_SCRIPT = """
import boarddev

error = ValueError("broken device")
boarddev.log("test", "Ready.")
boarddev.log("test", "Failed.", error)
boarddev.log("test", "Hidden.", error, quiet=True)

seen = []

def record(source, message, exc):
    seen.append((source, message, exc))
    boarddev.log("hook", "Nested.")

def broken(source, message, exc):
    raise ValueError

assert boarddev.set_log(record) is None
boarddev.log("test", "Status.")
boarddev.log("test", "Handled.", error, quiet=True)
assert seen == [("test", "Status.", None), ("test", "Handled.", error)]

assert boarddev.set_log(broken) is record
boarddev.log("test", "Hook fails.")
assert boarddev.set_log(record) is broken
boarddev.log("test", "Hook recovered.")
assert seen[-1] == ("test", "Hook recovered.", None)

assert boarddev.set_log(None) is record
boarddev.log("test", "Console restored.")
boarddev.env_set("OMNIPYTHON_LOG", "1")
boarddev.log("test", "Visible.", error, quiet=True)
"""


LIBRARY_SCRIPT = """
import boarddev
from appdev import App
from hmilink import stream

seen = []
boarddev.set_log(lambda *entry: seen.append(entry))
timer_error = RuntimeError("timer failed")

def stop_timers():
    raise timer_error

previous = App(displays=[])
previous.stop_timers = stop_timers
current = App(displays=[])
assert App.current() is current
current.request_quit()

write_error = OSError("write failed")

class BrokenStream:
    def write(self, data):
        raise write_error

link = stream.link(BrokenStream())
link.send(b"hello")
assert link.closed
assert seen == [
    ("appdev.app", "Stopping the previous application's timers failed.", timer_error),
    ("hmilink.stream", "Writing to the stream failed.", write_error),
], seen
"""


class TestLog(unittest.TestCase):
    def run_script(self, interpreter, code):
        script = "import sys\nsys.path.insert(0, %r)\n" % str(LIB) + code
        with patch.dict(os.environ):
            os.environ.pop("OMNIPYTHON_LOG", None)
            result = run([interpreter, "-c", script], timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def check_hook(self, interpreter):
        lines = self.run_script(interpreter, HOOK_SCRIPT).splitlines()
        self.assertEqual(len(lines), 4, lines)
        self.assertEqual(lines[::2], ["test: Ready.", "test: Console restored."])
        for line, message in ((lines[1], "test: Failed."), (lines[3], "test: Visible.")):
            self.assertTrue(line.startswith(message), lines)
            self.assertIn("broken device", line)

    def test_hook_cpython(self):
        self.check_hook(sys.executable)

    def test_hook_micropython(self):
        self.check_hook(need_micropython(self))

    def test_library_failures_cpython(self):
        self.run_script(sys.executable, LIBRARY_SCRIPT)

    def test_library_failures_micropython(self):
        self.run_script(need_micropython(self), LIBRARY_SCRIPT)
