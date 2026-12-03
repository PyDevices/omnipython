# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""SDLDisplay and PGDisplay opened maximised: the panel is the window over the scale.

These run with ``SDL_VIDEODRIVER=dummy``, which never maximises a window, so the
size the window reports is played back: the size it was created at for a few
polls, then the maximised one, the way a desktop maximises a window a moment
after it appears.
"""

from pathlib import Path
import sys
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401

try:
    from displaydev import sdldisplay
except Exception as exc:  # usdl2 / SDL2 missing on this host
    sdldisplay = None
    _SDL_SKIP = str(exc)
else:
    _SDL_SKIP = ""

try:
    import pygame as pg

    from displaydev import pgdisplay
except Exception as exc:  # pygame-ce missing on this host
    pgdisplay = None
    _PG_SKIP = str(exc)
else:
    _PG_SKIP = ""

_MAXIMISED = (1920, 1009)


def _sizes(created, then=_MAXIMISED, polls=3):
    """The sizes a window reports: *created* for *polls* polls, then *then* for good."""
    seen = [0]

    def size(*_args):
        seen[0] += 1
        return created if seen[0] <= polls else then

    return size


@unittest.skipIf(sdldisplay is None, _SDL_SKIP)
class SDLMaximized(unittest.TestCase):
    def _open(self, **kwargs):
        created = []
        real_create = sdldisplay.usdl2.SDL_CreateWindow

        def create(title, x, y, w, h, flags):
            created.append((w, h, flags))
            return real_create(title, x, y, w, h, flags)

        def output_size(display):
            if self._play is None:
                self._play = _sizes(created[-1][:2])
            return self._play()

        self._play = None
        with mock.patch.object(sdldisplay.usdl2, "SDL_CreateWindow", side_effect=create), mock.patch.object(
            sdldisplay.SDLDisplay, "_output_size", output_size
        ):
            display = sdldisplay.SDLDisplay(800, 480, quiet=True, maximized=True, **kwargs)
        self.addCleanup(display._deinit)
        self.created = created[-1]
        return display

    def test_the_panel_is_the_window_over_the_scale(self):
        d = self._open(scale=3)
        self.assertEqual((d.width, d.height), (640, 336))
        self.assertEqual(d._scale, 3.0)

    def test_the_scale_is_never_fitted_down(self):
        # 800x480 at 2x doesn't fit the dummy 1024x768 screen unmaximised.
        d = self._open(scale=2)
        self.assertEqual((d.width, d.height), (960, 504))
        self.assertEqual(d._scale, 2.0)

    def test_rotation_turns_the_panel_not_the_window(self):
        d = self._open(scale=2, rotation=90)
        self.assertEqual((d.width, d.height), (960, 504))
        self.assertEqual((d._width, d._height), (504, 960))

    def test_the_window_is_resizable_and_asked_to_maximise(self):
        self._open(scale=2)
        flags = self.created[2]
        self.assertTrue(flags & sdldisplay.usdl2.SDL_WINDOW_MAXIMIZED)
        self.assertTrue(flags & sdldisplay.usdl2.SDL_WINDOW_RESIZABLE)

    def test_a_window_never_maximised_gives_its_own_size(self):
        d = self._open(scale=2)
        with mock.patch.object(sdldisplay.SDLDisplay, "_output_size", lambda self: (1000, 601)):
            d._fill_window((1000, 601), timeout_s=0.05)
        self.assertEqual((d.width, d.height), (500, 300))

    def test_a_scale_of_zero_is_refused(self):
        with self.assertRaises(ValueError):
            sdldisplay.SDLDisplay(800, 480, quiet=True, maximized=True, scale=0)


@unittest.skipIf(pgdisplay is None, _PG_SKIP)
class PGMaximized(unittest.TestCase):
    def _fake_window(self):
        test = self

        class Window:
            def __init__(self, title, size, resizable=False, maximized=False):
                test.asked = {"size": tuple(size), "resizable": resizable, "maximized": maximized}
                self.id = 7
                self._size = _sizes(tuple(size))

            @property
            def size(self):
                return self._size()

            def get_surface(self):
                return pg.Surface(_MAXIMISED)

        return Window

    def _open(self, **kwargs):
        with mock.patch.object(pgdisplay, "_pg_window_cls", return_value=self._fake_window()):
            display = pgdisplay.PGDisplay(800, 480, quiet=True, maximized=True, **kwargs)
        return display

    def test_the_panel_is_the_window_over_the_scale(self):
        d = self._open(scale=3)
        self.assertEqual((d.width, d.height), (640, 336))
        self.assertEqual(d._buffer.get_size(), (640, 336))
        self.assertEqual(d.touch_scale, 3)
        self.assertTrue(self.asked["maximized"] and self.asked["resizable"])

    def test_rotation_turns_the_panel_not_the_window(self):
        d = self._open(scale=2, rotation=90)
        self.assertEqual((d.width, d.height), (960, 504))
        self.assertEqual((d._width, d._height), (504, 960))


if __name__ == "__main__":
    unittest.main()
