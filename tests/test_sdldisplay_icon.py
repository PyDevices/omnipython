# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""SDLDisplay gives its window the interpreter's icon, or the app's.

On Linux and macOS SDL has no executable icon to fall back on, so without
``SDL_SetWindowIcon`` the window shows the desktop's generic one. These run
with ``SDL_VIDEODRIVER=dummy``, which keeps no icon, so the calls into
``usdl2`` are recorded and the pixels they carried are checked.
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
    import usdl2
    from displaydev import _windowicon, sdldisplay
except Exception as exc:  # usdl2 / SDL2 missing on this host
    sdldisplay = None
    _SKIP = str(exc)
else:
    _SKIP = ""


@unittest.skipIf(sdldisplay is None, _SKIP)
class TestWindowIcon(unittest.TestCase):
    def setUp(self):
        self.surfaces = []
        self.icons = []
        create = usdl2.SDL_CreateRGBSurfaceWithFormatFrom

        def record_surface(pixels, width, height, depth, pitch, fmt):
            surface = create(pixels, width, height, depth, pitch, fmt)
            self.surfaces.append((bytes(pixels), width, height, pitch, fmt, surface))
            return surface

        patches = (
            mock.patch.object(usdl2, "SDL_CreateRGBSurfaceWithFormatFrom", side_effect=record_surface),
            mock.patch.object(
                usdl2, "SDL_SetWindowIcon", side_effect=lambda w, s: self.icons.append((w, s))
            ),
            mock.patch.object(sys, "platform", "linux"),
        )
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def _open(self, **kwargs):
        display = sdldisplay.SDLDisplay(64, 48, quiet=True, **kwargs)
        self.addCleanup(display._deinit)
        return display

    def test_window_gets_the_interpreter_icon(self):
        display = self._open()
        self.assertEqual(len(self.icons), 1)
        window, surface = self.icons[0]
        self.assertEqual(window, display._window)
        pixels, width, height, pitch, fmt, made = self.surfaces[0]
        self.assertEqual(surface, made)
        self.assertTrue(made)
        self.assertEqual((width, height, pitch), (48, 48, 48 * 4))
        self.assertEqual(pixels, bytes(_windowicon.rgba()))
        self.assertEqual(fmt, sdldisplay._ICON_FORMAT)

    def test_icon_holds_the_mark_not_a_blank(self):
        pixels = bytes(_windowicon.rgba())
        self.assertEqual(len(pixels), _windowicon.SIZE * _windowicon.SIZE * 4)
        # The corners are transparent and the middle is opaque.
        self.assertEqual(pixels[3], 0)
        middle = (_windowicon.SIZE // 2 * _windowicon.SIZE + _windowicon.SIZE // 2) * 4
        self.assertEqual(pixels[middle + 3], 255)

    def test_app_icon_replaces_it(self):
        mine = bytes((0, 128, 255, 255)) * 16
        display = self._open(icon=(mine, 4, 4))
        self.assertEqual(len(self.icons), 1)
        self.assertEqual(self.surfaces[0][:3], (mine, 4, 4))
        display.set_icon(mine, 4, 4)
        self.assertEqual(len(self.icons), 2)

    def test_none_leaves_the_desktop_icon(self):
        self._open(icon=None)
        self.assertEqual(self.icons, [])

    def test_windows_micropython_keeps_the_exe_icon(self):
        with mock.patch.object(sys, "platform", "win32"), mock.patch.object(
            sys.implementation, "name", "micropython"
        ):
            self.assertIsNone(sdldisplay._default_icon())

    def test_short_pixels_refused(self):
        display = self._open(icon=None)
        with self.assertRaises(ValueError):
            display.set_icon(b"\x00" * 15, 2, 2)


if __name__ == "__main__":
    unittest.main()
