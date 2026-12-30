# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Real LVGL DIRECT-mode regression test: once a panel or its shared
framebuffer views are released, the event loop must never enter
``lv.timer_handler()`` and paint into the freed buffers.

Runs in a child process against real ``lvgl`` on CPython and unix MicroPython
(when available).
"""

import os
import subprocess
import sys
import unittest

import _env
import _mprun

try:
    import lvgl  # noqa: F401

    HAVE_LVGL = True
except ImportError:
    HAVE_LVGL = False

CHILD_DEINIT = r'''
import sys
import lvgl as lv
import appdev.lvgl as al
from displaydev.fbdisplay import FBDisplay

print("LOADED", al.__file__)

class FakeMipidsi(bytearray):
    width = 64
    height = 16
    row_stride = 128
    auto_refresh = False

    def __init__(self):
        super().__init__(128 * 16)
        self.fb0 = bytearray(128 * 16)
        self.fb1 = bytearray(128 * 16)
        self.deinited = False

    def framebuffers(self):
        return (self.fb0, self.fb1)

    def present(self):
        if self.deinited:
            raise RuntimeError("MIPI DSI display is deinited")

    def wait(self):
        if self.deinited:
            raise RuntimeError("MIPI DSI display is deinited")

    def refresh(self):
        if self.deinited:
            raise RuntimeError("MIPI DSI display is deinited")

raw = FakeMipidsi()
panel = FBDisplay(raw, quiet=True)
lv.init()
drv = al.DisplayDriver(panel, [])
assert drv._share_fb, "expected DIRECT mode"
al._drivers = [drv]
al._driver_ref = drv
loop = al.event_loop(period_ms=10)
loop.enable()

bar = lv.obj(lv.layer_top())
bar.set_pos(0, 0)
bar.set_size(64, 16)
bar.set_style_bg_color(lv.color_hex(0x202020), 0)
bar.set_style_bg_opa(lv.OPA.COVER, 0)
bar.set_style_border_width(0, 0)
bar.set_style_radius(0, 0)
lv.tick_inc(50)
loop.tick()
first = int.from_bytes(raw.fb0[0:4], "little")
assert first == 0x21042104, "unexpected first draw: 0x%08x" % first

# Panel released and backing buffers reused (0xAA sentinel).
panel.deinit()
raw.deinited = True
for i in range(len(raw.fb0)):
    raw.fb0[i] = 0xAA
    raw.fb1[i] = 0xAA

bar.invalidate()
lv.tick_inc(50)
loop.tick()

after0 = int.from_bytes(raw.fb0[0:4], "little")
after1 = int.from_bytes(raw.fb1[0:4], "little")
print("RESULT", hex(after0), hex(after1), loop.timer.running, lv.is_initialized())
assert after0 == 0xAAAAAAAA, "fb0 overwritten after deinit: 0x%08x" % after0
assert after1 == 0xAAAAAAAA, "fb1 overwritten after deinit: 0x%08x" % after1
assert not loop.timer.running, "LVGL timer stayed armed after release"
assert not lv.is_initialized(), "LVGL stayed initialized after release"
'''

CHILD_DETACHED_VIEW_MP = r'''
import sys
import lvgl as lv
import appdev.lvgl as al
from displaydev.fbdisplay import FBDisplay

print("LOADED", al.__file__)

class FakeMipidsi(bytearray):
    width = 64
    height = 16
    row_stride = 128
    auto_refresh = False

    def __init__(self):
        super().__init__(128 * 16)
        self.fb0 = bytearray(128 * 16)
        self.fb1 = bytearray(128 * 16)
        self.deinited = False

    def framebuffers(self):
        return (self.fb0, self.fb1)

    def present(self):
        if self.deinited:
            raise RuntimeError("MIPI DSI display is deinited")

    def wait(self):
        if self.deinited:
            raise RuntimeError("MIPI DSI display is deinited")

    def refresh(self):
        if self.deinited:
            raise RuntimeError("MIPI DSI display is deinited")

raw = FakeMipidsi()
panel = FBDisplay(raw, quiet=True)
lv.init()
drv = al.DisplayDriver(panel, [])
assert drv._share_fb, "expected DIRECT mode"
al._drivers = [drv]
al._driver_ref = drv
loop = al.event_loop(period_ms=10)
loop.enable()

bar = lv.obj(lv.layer_top())
bar.set_pos(0, 0)
bar.set_size(64, 16)
bar.set_style_bg_color(lv.color_hex(0x202020), 0)
bar.set_style_bg_opa(lv.OPA.COVER, 0)
bar.set_style_border_width(0, 0)
bar.set_style_radius(0, 0)
lv.tick_inc(50)
loop.tick()
assert int.from_bytes(raw.fb0[0:4], "little") == 0x21042104

# Native display replaced underneath FBDisplay: _deinitialized stays False,
# while displayif detaches the borrowed bytearray views to length 0.
raw.deinited = True
raw.fb0[:] = b""
raw.fb1[:] = b""
assert not panel._deinitialized

bar.invalidate()
lv.tick_inc(50)
loop.tick()

print("DETACHED", loop.timer.running, lv.is_initialized())
assert not loop.timer.running, "LVGL timer stayed armed after view detach"
assert not lv.is_initialized(), "LVGL stayed initialized after view detach"
'''


class TestReleasedDirectRealLVGL(unittest.TestCase):
    @unittest.skipUnless(HAVE_LVGL, "no lvgl binding")
    def test_deinited_direct_panel_does_not_overwrite_buffers_cpython(self):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(_env.ROOT / "lib") + os.pathsep + env.get("PYTHONPATH", "")
        result = subprocess.run(
            [sys.executable, "-c", CHILD_DEINIT],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(str(_env.ROOT / "lib"), result.stdout)
        self.assertIn("RESULT 0xaaaaaaaa 0xaaaaaaaa False False", result.stdout)

    def test_deinited_direct_panel_does_not_overwrite_buffers_micropython(self):
        interpreter = _mprun.need_micropython(self)
        env = {"MICROPYPATH": str(_mprun.LIB) + ":.frozen"}
        probe = _mprun.run([interpreter, "-c", "import lvgl"], timeout=30, env=env)
        if probe.returncode:
            self.skipTest("this MicroPython has no lvgl module")
        result = _mprun.run([interpreter, "-c", CHILD_DEINIT], timeout=30, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(str(_mprun.LIB), result.stdout)
        self.assertIn("RESULT 0xaaaaaaaa 0xaaaaaaaa False False", result.stdout)

    def test_detached_native_views_stop_lvgl_micropython(self):
        interpreter = _mprun.need_micropython(self)
        env = {"MICROPYPATH": str(_mprun.LIB) + ":.frozen"}
        probe = _mprun.run([interpreter, "-c", "import lvgl"], timeout=30, env=env)
        if probe.returncode:
            self.skipTest("this MicroPython has no lvgl module")
        result = _mprun.run([interpreter, "-c", CHILD_DETACHED_VIEW_MP], timeout=30, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(str(_mprun.LIB), result.stdout)
        self.assertIn("DETACHED False False", result.stdout)


if __name__ == "__main__":
    unittest.main()
