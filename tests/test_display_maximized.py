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
except Exception as exc:  # _sdl2 / SDL2 missing on this host
    sdldisplay = None
    _SDL_SKIP = str(exc)
else:
    _SDL_SKIP = ""

try:
    import pygame as pg

    from displaydev import pygamedisplay
except Exception as exc:  # pygame-ce missing on this host
    pygamedisplay = None
    _PG_SKIP = str(exc)
else:
    _PG_SKIP = ""

from displaydev._desktop import maximized_auto_scale

_MAXIMISED = (1920, 1009)


def _sizes(created, then=_MAXIMISED, polls=3):
    """The sizes a window reports: *created* for *polls* polls, then *then* for good."""
    seen = [0]

    def size(*_args):
        seen[0] += 1
        return created if seen[0] <= polls else then

    return size


class AutoScale(unittest.TestCase):
    """With no scale, the largest whole one that keeps the panel at least 800x480."""

    def test_a_1600_by_900_laptop_picks_1(self):
        # Maximised on Windows the client is 1600x829; 2x would be 800x414.
        self.assertEqual(maximized_auto_scale(1600, 829), 1)

    def test_bigger_screens_pick_more(self):
        self.assertEqual(maximized_auto_scale(1920, 1009), 2)
        self.assertEqual(maximized_auto_scale(2560, 1369), 2)
        self.assertEqual(maximized_auto_scale(3840, 2080), 4)

    def test_both_sides_must_hold(self):
        # Wide but short: 2400 // 800 is 3, 959 // 480 is 1.
        self.assertEqual(maximized_auto_scale(2400, 959), 1)
        self.assertEqual(maximized_auto_scale(1599, 1200), 1)

    def test_upright_holds_480_by_800(self):
        self.assertEqual(maximized_auto_scale(1009, 1920), 2)

    def test_the_floor_is_1(self):
        self.assertEqual(maximized_auto_scale(640, 400), 1)
        self.assertEqual(maximized_auto_scale(1, 1), 1)


@unittest.skipIf(sdldisplay is None, _SDL_SKIP)
class SDLMaximized(unittest.TestCase):
    def _open(self, then=_MAXIMISED, **kwargs):
        created = []
        real_create = sdldisplay._sdl2.SDL_CreateWindow

        def create(title, x, y, w, h, flags):
            created.append((w, h, flags))
            return real_create(title, x, y, w, h, flags)

        def output_size(display):
            if self._play is None:
                self._play = _sizes(created[-1][:2], then)
            return self._play()

        self._play = None
        with mock.patch.object(sdldisplay._sdl2, "SDL_CreateWindow", side_effect=create), mock.patch.object(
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
        self.assertTrue(flags & sdldisplay._sdl2.SDL_WINDOW_MAXIMIZED)
        self.assertTrue(flags & sdldisplay._sdl2.SDL_WINDOW_RESIZABLE)

    def test_a_window_never_maximised_gives_its_own_size(self):
        d = self._open(scale=2)
        with mock.patch.object(sdldisplay.SDLDisplay, "_output_size", lambda self: (1000, 601)):
            d._fill_window((1000, 601), timeout_s=0.05)
        self.assertEqual((d.width, d.height), (500, 300))

    def test_a_scale_of_zero_is_refused(self):
        with mock.patch.object(sys, "unraisablehook") as unraisable:
            with self.assertRaises(ValueError):
                sdldisplay.SDLDisplay(800, 480, quiet=True, maximized=True, scale=0)
        unraisable.assert_not_called()

    def test_no_scale_picks_from_the_maximised_window(self):
        d = self._open(scale=None)
        self.assertEqual(d._scale, 2.0)
        self.assertEqual((d.width, d.height), (960, 504))

    def test_no_scale_on_a_1600_by_900_laptop_is_1(self):
        d = self._open(then=(1600, 829), scale=None)
        self.assertEqual(d._scale, 1.0)
        self.assertEqual((d.width, d.height), (1600, 829))

    def test_a_scale_given_wins(self):
        d = self._open(then=(1600, 829), scale=2)
        self.assertEqual((d.width, d.height), (800, 414))

    def test_no_scale_needs_maximized(self):
        with mock.patch.object(sys, "unraisablehook") as unraisable:
            with self.assertRaises(ValueError):
                sdldisplay.SDLDisplay(800, 480, quiet=True, scale=None)
        unraisable.assert_not_called()

    def test_renderer_exception_releases_the_window(self):
        sdl = sdldisplay._sdl2
        display = sdldisplay.SDLDisplay.__new__(sdldisplay.SDLDisplay)
        with mock.patch.object(sdl, "SDL_CreateRenderer", side_effect=RuntimeError("renderer failed")):
            with self.assertRaisesRegex(RuntimeError, "renderer failed"):
                display.__init__(quiet=True, icon=False)

        window = display._window
        with mock.patch.object(sdl, "SDL_DestroyWindow", wraps=sdl.SDL_DestroyWindow) as destroy:
            display.deinit()
            display.deinit()
        destroy.assert_called_once_with(window)


@unittest.skipIf(pygamedisplay is None, _PG_SKIP)
class PGMaximized(unittest.TestCase):
    def _fake_window(self, then=_MAXIMISED):
        test = self

        class Window:
            def __init__(self, title, size, resizable=False, maximized=False):
                test.asked = {"size": tuple(size), "resizable": resizable, "maximized": maximized}
                self.id = 7
                self._size = _sizes(tuple(size), then)

            @property
            def size(self):
                return self._size()

            def get_surface(self):
                return pg.Surface(_MAXIMISED)

        return Window

    def _open(self, then=_MAXIMISED, **kwargs):
        with mock.patch.object(pygamedisplay, "_pg_window_cls", return_value=self._fake_window(then)):
            display = pygamedisplay.PGDisplay(800, 480, quiet=True, maximized=True, **kwargs)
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

    def test_no_scale_picks_from_the_maximised_window(self):
        d = self._open(scale=None)
        self.assertEqual((d._scale, d.touch_scale), (2.0, 2.0))
        self.assertEqual((d.width, d.height), (960, 504))

    def test_no_scale_on_a_1600_by_900_laptop_is_1(self):
        d = self._open(then=(1600, 829), scale=None)
        self.assertEqual((d._scale, d.touch_scale), (1.0, 1.0))
        self.assertEqual((d.width, d.height), (1600, 829))

    def test_no_scale_needs_maximized(self):
        with self.assertRaises(ValueError):
            pygamedisplay.PGDisplay(800, 480, quiet=True, scale=None)


if __name__ == "__main__":
    unittest.main()
