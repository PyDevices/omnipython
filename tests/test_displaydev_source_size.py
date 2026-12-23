# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""A desktop window that draws at a smaller size than it shows: fit, bars and pointer mapping.

Run ``SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python -m unittest tests.test_displaydev_source_size``.
The Win32 backend is covered by running the same checks with Windows Python
(`WinSourceSize` skips elsewhere).
"""

import ctypes
import os
from pathlib import Path
import struct
import sys
import unittest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

try:
    import _sdl2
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

RED565 = 0xF800
WINDOW = (320, 240)
SOURCE = (100, 100)
# A 100x100 source in a 320x240 window shows at 240x240, 40 pixels in from the left.
VIEWPORT = (40, 0, 240, 240)


class Fitting:
    """What every backend answers once its source is 100x100 in a 320x240 window."""

    def test_the_display_reports_the_source_size(self):
        self.assertEqual((self.display.width, self.display.height), SOURCE)

    def test_the_source_is_centred_with_the_largest_whole_fit(self):
        self.assertEqual(self.display._source_viewport(*WINDOW), VIEWPORT)

    def test_a_taller_window_gets_bars_above_and_below(self):
        self.assertEqual(self.display._source_viewport(100, 300), (0, 100, 100, 100))

    def test_a_window_with_no_area_has_no_viewport(self):
        self.assertEqual(self.display._source_viewport(0, 240), (0, 0, 0, 0))

    def test_bad_sizes_raise(self):
        for bad in ((0, 10), (10, -1), (10.5, 10), ("10", 10), (None, 10)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.display.set_source_size(*bad)
        self.assertEqual((self.display.width, self.display.height), SOURCE)


@unittest.skipIf(sdldisplay is None, _SDL_SKIP)
class SDLSourceSize(Fitting, unittest.TestCase):
    def setUp(self):
        self.display = sdldisplay.SDLDisplay(*WINDOW, quiet=True)
        self.addCleanup(self.display._deinit)
        self.display.set_source_size(*SOURCE)

    def _window_pixels(self):
        """Present nothing, but composite the frame, and read the window back as RGB24."""
        d = self.display
        _sdl2.SDL_SetRenderDrawColor(d._renderer, 0, 0, 0, 255)
        _sdl2.SDL_RenderClear(d._renderer)
        d.render()
        w, h = d._output_size()
        pixels = bytearray(w * h * 3)
        # With a logical size set, SDL reads back only its viewport.
        _sdl2.SDL_RenderSetLogicalSize(d._renderer, 0, 0)
        _sdl2.SDL_RenderReadPixels(d._renderer, None, _sdl2.SDL_PIXELFORMAT_RGB24, pixels, w * 3)
        _sdl2.SDL_RenderSetLogicalSize(d._renderer, d.width, d.height)
        return lambda x, y: tuple(pixels[(y * w + x) * 3 : (y * w + x) * 3 + 3])

    def test_the_frame_fills_the_viewport_and_the_bars_stay_black(self):
        self.display.fill_rect(0, 0, *SOURCE, RED565)
        at = self._window_pixels()
        self.assertEqual(at(160, 120), (255, 0, 0))
        self.assertEqual(at(40, 0), (255, 0, 0))
        self.assertEqual(at(278, 238), (255, 0, 0))
        self.assertEqual(at(39, 120), (0, 0, 0))
        self.assertEqual(at(280, 120), (0, 0, 0))

    def test_a_drawn_corner_lands_in_its_scaled_corner(self):
        self.display.fill_rect(0, 0, *SOURCE, 0)
        self.display.fill_rect(50, 50, 50, 50, RED565)
        at = self._window_pixels()
        self.assertEqual(at(60, 20), (0, 0, 0))
        self.assertEqual(at(270, 230), (255, 0, 0))
        self.assertEqual(at(150, 110), (0, 0, 0))

    def test_capture_shows_the_window_with_its_bars(self):
        self.display.fill_rect(0, 0, *SOURCE, RED565)
        pixels, w, h = self.display.capture_rgb()
        self.assertEqual((w, h), WINDOW)
        at = lambda x, y: tuple(pixels[(y * w + x) * 3 : (y * w + x) * 3 + 3])  # noqa: E731
        self.assertEqual(at(160, 120), (255, 0, 0))
        self.assertEqual(at(10, 120), (0, 0, 0))

    def _push(self, raw):
        lib = getattr(_sdl2, "_libSDL2", None)
        if lib is None:
            self.skipTest("this _sdl2 binding has no SDL_PushEvent")
        lib.SDL_PushEvent.argtypes = [ctypes.c_void_p]
        lib.SDL_PushEvent(ctypes.cast(ctypes.create_string_buffer(raw, 56), ctypes.c_void_p))

    def _pushed(self, raw, kind):
        """Push one event and return the one display event of its kind, ignoring window and motion chatter."""
        self.display.get_events()
        self._push(raw)
        (event,) = [e for e in self.display.get_events() if e.type == kind]
        return event

    def test_clicks_arrive_in_source_coordinates(self):
        win = self.display._window_id
        for window_pos, source_pos in (((160, 120), (49, 49)), ((40, 0), (0, 0)), ((279, 239), (99, 99))):
            with self.subTest(window_pos=window_pos):
                raw = struct.pack("<IIIIBBBBii", _sdl2.SDL_MOUSEBUTTONDOWN, 0, win, 0, 1, 1, 1, 0, *window_pos)
                self.assertEqual(self._pushed(raw, _sdl2.SDL_MOUSEBUTTONDOWN).pos, source_pos)

    def test_touches_arrive_in_source_coordinates(self):
        win = self.display._window_id
        # Fingers are 0..1 across the window; the source's left edge is 40/320 in.
        for window_pos, source_pos in (((0.5, 0.5), (50, 50)), ((0.125, 0.5), (0, 50)), ((0.875, 1.0), (100, 100))):
            with self.subTest(window_pos=window_pos):
                raw = struct.pack("<IIqqffffI", _sdl2.SDL_FINGERDOWN, 0, 1, 2, *window_pos, 0, 0, 0)[:44]
                event = self._pushed(raw + struct.pack("<I", win), _sdl2.SDL_FINGERDOWN)
                self.assertEqual(event.pos, source_pos)


@unittest.skipIf(pygamedisplay is None, _PG_SKIP)
class PGSourceSize(Fitting, unittest.TestCase):
    def setUp(self):
        self.display = pygamedisplay.PGDisplay(*WINDOW, quiet=True)
        self.addCleanup(self.display._deinit)
        self.display.set_source_size(*SOURCE)

    def test_the_frame_fills_the_viewport_and_the_bars_stay_black(self):
        self.display.fill_rect(0, 0, *SOURCE, RED565)
        self.display.show()
        window = self.display._window
        self.assertEqual(tuple(window.get_at((160, 120)))[:3], (255, 0, 0))
        self.assertEqual(tuple(window.get_at((40, 0)))[:3], (255, 0, 0))
        self.assertEqual(tuple(window.get_at((278, 238)))[:3], (255, 0, 0))
        self.assertEqual(tuple(window.get_at((39, 120)))[:3], (0, 0, 0))
        self.assertEqual(tuple(window.get_at((280, 120)))[:3], (0, 0, 0))

    def test_a_drawn_corner_lands_in_its_scaled_corner(self):
        self.display.fill_rect(0, 0, *SOURCE, 0)
        self.display.fill_rect(50, 50, 50, 50, RED565)
        self.display.show()
        window = self.display._window
        self.assertEqual(tuple(window.get_at((60, 20)))[:3], (0, 0, 0))
        self.assertEqual(tuple(window.get_at((270, 230)))[:3], (255, 0, 0))
        self.assertEqual(tuple(window.get_at((150, 110)))[:3], (0, 0, 0))

    def test_clicks_arrive_in_source_coordinates(self):
        window = self.display._pg_window
        for window_pos, source_pos in (((160, 120), (50, 50)), ((40, 0), (0, 0)), ((279, 239), (99, 99))):
            with self.subTest(window_pos=window_pos):
                pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, pos=window_pos, button=1, window=window))
                (event,) = self.display.get_events()
                self.assertEqual(event.pos, source_pos)

    def test_motion_and_touches_arrive_in_source_coordinates(self):
        window = self.display._pg_window
        pg.event.post(pg.event.Event(pg.MOUSEMOTION, pos=(160, 120), rel=(24, 12), buttons=(0, 0, 0), window=window))
        (event,) = self.display.get_events()
        self.assertEqual((event.pos, event.rel), ((50, 50), (10, 5)))
        pg.event.post(pg.event.Event(pg.FINGERDOWN, x=0.5, y=0.5, finger_id=3, window=window))
        (event,) = self.display.get_events()
        self.assertEqual(event.pos, (50, 50))


@unittest.skipUnless(sys.platform == "win32", "Win32 only")
class WinSourceSize(Fitting, unittest.TestCase):
    def setUp(self):
        from displaydev import windisplay

        self.windisplay = windisplay
        self.display = windisplay.WinDisplay(*WINDOW, quiet=True)
        self.addCleanup(self.display.deinit)
        self.display.set_source_size(*SOURCE)
        self.display.show()

    def _pixel(self, x, y):
        user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
        user32.GetDC.restype = ctypes.c_void_p
        user32.GetDC.argtypes = [ctypes.c_void_p]
        gdi32.GetPixel.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        hdc = user32.GetDC(self.display._hwnd)
        try:
            color = gdi32.GetPixel(hdc, x, y)
        finally:
            user32.ReleaseDC(self.display._hwnd, hdc)
        return color & 0xFF, (color >> 8) & 0xFF, (color >> 16) & 0xFF

    def test_the_frame_fills_the_viewport_and_the_bars_stay_black(self):
        self.display.fill_rect(0, 0, *SOURCE, RED565)
        self.display.show()
        self.assertEqual(self._pixel(160, 120), (255, 0, 0))
        self.assertEqual(self._pixel(40, 0), (255, 0, 0))
        self.assertEqual(self._pixel(278, 238), (255, 0, 0))
        self.assertEqual(self._pixel(39, 120), (0, 0, 0))
        self.assertEqual(self._pixel(280, 120), (0, 0, 0))

    def test_a_drawn_corner_lands_in_its_scaled_corner(self):
        self.display.fill_rect(0, 0, *SOURCE, 0)
        self.display.fill_rect(50, 50, 50, 50, RED565)
        self.display.show()
        self.assertEqual(self._pixel(60, 20), (0, 0, 0))
        self.assertEqual(self._pixel(270, 230), (255, 0, 0))
        self.assertEqual(self._pixel(150, 110), (0, 0, 0))

    def test_an_odd_width_keeps_its_rows_aligned(self):
        self.display.set_source_size(51, 51)
        self.display.fill_rect(0, 0, 51, 51, 0)
        self.display.fill_rect(25, 0, 26, 51, RED565)
        self.display.show()
        # 51x51 in 320x240 shows at 240x240, x 40..280; the red half starts 25/51 across.
        self.assertEqual(self._pixel(40 + 20 * 240 // 51, 120), (0, 0, 0))
        self.assertEqual(self._pixel(40 + 30 * 240 // 51, 120), (255, 0, 0))

    def test_clicks_arrive_in_source_coordinates(self):
        user32 = ctypes.windll.user32
        user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
        for client_pos, source_pos in (((160, 120), (50, 50)), ((40, 0), (0, 0)), ((279, 239), (99, 99))):
            with self.subTest(client_pos=client_pos):
                lparam = (client_pos[1] << 16) | client_pos[0]
                user32.SendMessageW(self.display._hwnd, 0x0201, 1, lparam)  # WM_LBUTTONDOWN
                user32.SendMessageW(self.display._hwnd, 0x0202, 0, lparam)  # WM_LBUTTONUP
                events = [e for e in self.display.get_events() or [] if hasattr(e, "button")]
                self.assertEqual(events[0].pos, source_pos)


if __name__ == "__main__":
    unittest.main()
