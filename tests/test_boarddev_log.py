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
    if message == "Status.":
        boarddev.log("hook", "Nested.")

def broken(source, message, exc):
    raise ValueError("bad hook")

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
for off in ("0", "false", ""):
    boarddev.env_set("OMNIPYTHON_LOG", off)
    boarddev.log("test", "Hidden.", error, quiet=True)
boarddev.env_set("OMNIPYTHON_LOG", "1")
boarddev.log("test", "Visible.", error, quiet=True)
"""

THREADS_SCRIPT = """
import _thread
import time
import boarddev

seen = []
done = []

def slow(source, message, exc):
    time.sleep(0.02)
    seen.append(message)

def work(n):
    boarddev.log("test", "from %d" % n)
    done.append(n)

boarddev.set_log(slow)
for n in range(5):
    _thread.start_new_thread(work, (n,))
for _ in range(200):
    if len(done) == 5:
        break
    time.sleep(0.02)
assert sorted(seen) == ["from %d" % n for n in range(5)], seen
"""


TRACE_SCRIPT = """
import boarddev

def breaks():
    raise TypeError("broken")

try:
    breaks()
except TypeError as error:
    boarddev.log("test", "Failed.", error, trace=True)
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
        return result.stdout + result.stderr

    def check_hook(self, interpreter):
        out = self.run_script(interpreter, HOOK_SCRIPT)
        lines = [line for line in out.splitlines() if line.startswith(("test: ", "hook: "))]
        for line, start in zip(lines, (
            "test: Ready.",
            "test: Failed. ValueError('broken device'",
            "hook: Nested.",
            "test: Hook fails.",
            "test: Console restored.",
            "test: Visible. ValueError('broken device'",
        )):
            self.assertTrue(line.startswith(start), out)
        self.assertEqual(len(lines), 6, out)
        self.assertIn("bad hook", out)

    def check_trace(self, interpreter):
        out = self.run_script(interpreter, TRACE_SCRIPT)
        self.assertIn("in breaks", out)
        self.assertIn("test: Failed. TypeError('broken'", out)

    def test_hook_cpython(self):
        self.check_hook(sys.executable)

    def test_hook_micropython(self):
        self.check_hook(need_micropython(self))

    def test_threads_cpython(self):
        self.run_script(sys.executable, THREADS_SCRIPT)

    def test_threads_micropython(self):
        self.run_script(need_micropython(self), THREADS_SCRIPT)

    def test_trace_cpython(self):
        self.check_trace(sys.executable)

    def test_trace_micropython(self):
        self.check_trace(need_micropython(self))

    def test_library_failures_cpython(self):
        self.run_script(sys.executable, LIBRARY_SCRIPT)

    def test_library_failures_micropython(self):
        self.run_script(need_micropython(self), LIBRARY_SCRIPT)
