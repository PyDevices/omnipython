# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""``FBDisplay.refresh_period_ms`` follows a panel that flips on its own sync.

A native double-buffered framebuffer holds ``present()``/``wait()`` until the
panel has taken the frame, so timing flips gives the panel's period. A display
with no such flip keeps the 33 ms default.
"""

import time
import unittest

import _env  # noqa: F401
from _support import FakeFrameBuffer, quiet

import boarddev
from displaydev.fbdisplay import FBDisplay


class SyncedFrameBuffer(FakeFrameBuffer):
    """Flips on a fixed period: ``wait()`` returns at the next frame boundary."""

    auto_refresh = False

    def __init__(self, period_ms, width=8, height=4):
        super().__init__(width, height)
        self.period_s = period_ms / 1000
        self.flips = 0
        self._edge = time.perf_counter()

    def present(self):
        self.flips += 1

    def wait(self):
        self._edge += self.period_s
        left = self._edge - time.perf_counter()
        if left > 0:
            time.sleep(left)
        else:
            self._edge = time.perf_counter()


class UnsyncedFrameBuffer(SyncedFrameBuffer):
    """present() and wait() return at once, as on a framebuffer that doesn't sync."""

    def wait(self):
        pass


def display(fb):
    with quiet():
        return FBDisplay(fb)


class TestMeasuredPeriod(unittest.TestCase):
    def setUp(self):
        boarddev._overrides.pop("OMNIPYTHON_REFRESH_MS", None)
        self.addCleanup(boarddev._overrides.pop, "OMNIPYTHON_REFRESH_MS", None)

    def test_a_60_hz_panel_reports_its_period(self):
        d = display(SyncedFrameBuffer(16.7))
        self.assertGreaterEqual(d.refresh_period_ms, 16)
        self.assertLessEqual(d.refresh_period_ms, 19)

    def test_a_slower_panel_reports_its_own_period(self):
        d = display(SyncedFrameBuffer(25))
        self.assertGreaterEqual(d.refresh_period_ms, 24)
        self.assertLessEqual(d.refresh_period_ms, 28)

    def test_the_panel_ends_on_the_buffer_it_started_on(self):
        fb = SyncedFrameBuffer(10)
        display(fb)
        self.assertEqual(fb.flips % 2, 0)

    def test_the_measurement_is_short(self):
        fb = SyncedFrameBuffer(16.7)
        start = time.perf_counter()
        display(fb)
        self.assertLess(time.perf_counter() - start, 0.2)

    def test_a_flip_that_does_not_wait_keeps_the_default(self):
        self.assertEqual(display(UnsyncedFrameBuffer(16.7)).refresh_period_ms, 33)

    def test_a_framebuffer_that_refreshes_itself_keeps_the_default(self):
        fb = SyncedFrameBuffer(16.7)
        fb.auto_refresh = True
        self.assertEqual(display(fb).refresh_period_ms, 33)
        self.assertEqual(fb.flips, 0)

    def test_a_framebuffer_with_no_flip_keeps_the_default(self):
        self.assertEqual(display(FakeFrameBuffer(8, 4)).refresh_period_ms, 33)

    def test_the_environment_override_still_wins(self):
        boarddev.env_set("OMNIPYTHON_REFRESH_MS", 40)
        self.assertEqual(display(SyncedFrameBuffer(16.7)).refresh_period_ms, 40)


if __name__ == "__main__":
    unittest.main()
