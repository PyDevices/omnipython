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


HANDLED_FAILURES = {
    "appdev": (
        "appdev.app", "The before_quit callback failed.", "error",
        """
from appdev import App

app = App(displays=[])
app.before_quit = fail
app.request_quit()
assert app.quit_requested
""",
    ),
    "audiodev": (
        "audiodev.web_audio", "Resuming browser audio failed.", "error",
        """
from audiodev import web_audio

class SuspendedContext:
    state = "suspended"
    resume = fail

assert web_audio._try_resume_context(SuspendedContext()) == "suspended"
""",
    ),
    "bledev": (
        "bledev.hid", "Reading BLE HID capabilities failed.", "error",
        """
from bledev import hid

class BrokenAdapter:
    capabilities = fail

peripheral = hid.Peripheral(BrokenAdapter(), name="Test keyboard")
assert not peripheral._write_notifies
""",
    ),
    "displaydev": (
        "displaydev.sdldisplay", "Reading the SDL screen size failed.", "error",
        """
class SDL:
    pass

sdl = SDL()
sdl.SDL_PIXELFORMAT_ABGR8888 = sdl.SDL_PIXELFORMAT_RGBA8888 = 0
sdl.SDL_WINDOW_SHOWN = 0
sdl.SDL_RENDERER_ACCELERATED = sdl.SDL_RENDERER_PRESENTVSYNC = 0
sdl.SDL_WINDOWPOS_CENTERED = 0
sdl.SDL_Event = object
sdl.SDL_GetDisplayUsableBounds = sdl.SDL_GetDesktopDisplayMode = fail
sys.modules["_sdl2"] = sdl

from displaydev import sdldisplay

assert sdldisplay._desktop_usable() == (0, 0, 0, 0)
""",
    ),
    "midiports": (
        "midiports.rtpmidi", "Reading the RTP-MIDI session name failed.", "error",
        """
sys.path.insert(0, "../packages/midiports")

from midiports import rtpmidi

boarddev.name = fail
assert rtpmidi._default_name()
""",
    ),
}

# A browser reports a resume() that fails by rejecting its promise.
REJECTED_SCRIPT = """
import sys

import boarddev

seen = []
boarddev.set_log(lambda *entry: seen.append(entry))

class Promise:
    def __init__(self, error):
        self.error = error

    def then(self, ok, err):
        err(self.error)

class Context:
    state = "suspended"

    def __init__(self, error):
        self.error = error

    def resume(self):
        return Promise(self.error)

listeners = {}

class Document:
    def addEventListener(self, name, callback, *opts):
        listeners[name] = callback

class JS:
    document = Document()

from audiodev import web_audio

web_audio.create_proxy = lambda callback: callback
sys.modules["js"] = JS()
error = RuntimeError("closed")

def check(message):
    # A JS error object isn't an exception, so the hook gets one that holds its text.
    assert [entry[:2] for entry in seen] == [("audiodev.web_audio", message)] * 2, seen
    assert seen[0][2] is error
    assert isinstance(seen[1][2], RuntimeError) and str(seen[1][2]) == "InvalidStateError"
    del seen[:]

for reason in (error, "InvalidStateError"):
    assert web_audio._try_resume_context(Context(reason)) == "suspended"
check("Resuming browser audio failed.")
for reason in (error, "InvalidStateError"):
    web_audio._arm_resume_on_gesture(Context(reason))
listeners["pointerdown"]()
check("Resuming browser audio after a gesture failed.")
"""

FAILURE_SETUP = """
import boarddev

seen = []
boarddev.set_log(lambda *entry: seen.append(entry))
error = RuntimeError("private failure details")

def fail(*args):
    raise error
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

    def check_handled_failures(self, interpreter):
        for package, (source, message, exc, script) in HANDLED_FAILURES.items():
            with self.subTest(package=package):
                expected = "\nassert seen == [(%r, %r, %s)], seen\n" % (source, message, exc or "None")
                self.run_script(interpreter, FAILURE_SETUP + script + expected)

    def test_rejected_resume_cpython(self):
        self.run_script(sys.executable, REJECTED_SCRIPT)

    def test_rejected_resume_micropython(self):
        self.run_script(need_micropython(self), REJECTED_SCRIPT)

    def test_handled_failures_cpython(self):
        self.check_handled_failures(sys.executable)

    def test_handled_failures_micropython(self):
        self.check_handled_failures(need_micropython(self))
