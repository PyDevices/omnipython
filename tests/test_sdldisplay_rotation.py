# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""A show that lands in the middle of a rotation waits for it to finish.

Rotating swaps the display's texture for a new one. A timer callback can run
between any two lines of that (multimer's signal on CPython), and an app's
timer often shows the display. These tests run such a show after each SDL
call of the swap, and check that it never meets a destroyed texture and that
the rotated panel is presented once the swap is done. They run with
``SDL_VIDEODRIVER=dummy``.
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
    from displaydev import sdldisplay
except Exception as exc:  # usdl2 / SDL2 missing on this host
    sdldisplay = None
    _SKIP = str(exc)
else:
    _SKIP = ""

# The SDL calls a rotation makes, in order; a show runs after each.
_STEPS = (
    "SDL_CreateTexture",
    "SDL_SetTextureBlendMode",
    "SDL_SetRenderTarget",
    "SDL_RenderCopyEx",
    "SDL_DestroyTexture",
)


@unittest.skipIf(sdldisplay is None, _SKIP)
class TestShowDuringRotation(unittest.TestCase):
    def _open(self):
        display = sdldisplay.SDLDisplay(48, 80, quiet=True)
        self.addCleanup(display._deinit)
        display.fill_rect(0, 0, 48, 80, 0xF800)
        display.show()
        return display

    def _rotate_with_a_show_after(self, display, step):
        real = getattr(usdl2, step)
        errors = []
        held = []

        def then_show(*args):
            result = real(*args)
            # A timer callback landing here, as multimer's can.
            try:
                display.show()
                held.append(display._show_pending)
            except RuntimeError as exc:
                errors.append(str(exc))
            return result

        with mock.patch.object(usdl2, step, side_effect=then_show):
            display.rotation = 90
        return errors, held

    def test_a_show_at_any_step_meets_no_destroyed_texture(self):
        for step in _STEPS:
            with self.subTest(step=step):
                display = self._open()
                errors, held = self._rotate_with_a_show_after(display, step)
                self.assertEqual(errors, [])
                self.assertTrue(held, "the show ran inside the rotation")

    def test_the_show_waits_and_the_next_show_presents_the_rotated_panel(self):
        display = self._open()
        _errors, held = self._rotate_with_a_show_after(display, "SDL_RenderCopyEx")
        self.assertEqual(held, [True], "held while the rotation runs")
        self.assertEqual((display.width, display.height), (80, 48))
        display.show()
        self.assertFalse(display._show_pending)
        pixels, width, height = display.capture_rgb()
        middle = (height // 2 * width + width // 2) * 3
        self.assertEqual(pixels[middle : middle + 3], b"\xff\x00\x00", "the red panel, rotated")


if __name__ == "__main__":
    unittest.main()
