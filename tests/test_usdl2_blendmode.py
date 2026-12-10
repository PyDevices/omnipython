# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""_sdl2's blend modes are SDL2's own, so each draws as its name says.

A half-transparent red pixel is copied onto opaque blue with each mode and
read back. ``SDL_BLENDMODE_NONE`` must replace the blue, ``SDL_BLENDMODE_BLEND``
must mix the two, and ``SDL_BLENDMODE_ADD`` must add the red to the blue.
These run with ``SDL_VIDEODRIVER=dummy`` and SDL's software renderer.
"""

from pathlib import Path
import struct
import sys
import unittest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401

try:
    import _sdl2
except Exception as exc:  # SDL2 missing on this host
    _sdl2 = None
    _SKIP = str(exc)
else:
    _SKIP = ""

#: SDL_BlendMode's values in SDL2's SDL_blendmode.h.
SDL2_BLENDMODES = {"NONE": 0, "BLEND": 1, "ADD": 2, "MOD": 4, "MUL": 8}


@unittest.skipIf(_sdl2 is None, _SKIP)
class TestBlendModes(unittest.TestCase):
    def test_values_are_sdl2s(self):
        for name, value in SDL2_BLENDMODES.items():
            with self.subTest(name=name):
                self.assertEqual(getattr(_sdl2, "SDL_BLENDMODE_" + name), value)

    def test_each_mode_draws_as_named(self):
        self.assertEqual(_sdl2.SDL_Init(_sdl2.SDL_INIT_VIDEO), 0, _sdl2.SDL_GetError())
        self.addCleanup(_sdl2.SDL_Quit)
        window = _sdl2.SDL_CreateWindow("blend", 0, 0, 4, 4, _sdl2.SDL_WINDOW_HIDDEN)
        self.assertTrue(window, _sdl2.SDL_GetError())
        self.addCleanup(_sdl2.SDL_DestroyWindow, window)
        renderer = _sdl2.SDL_CreateRenderer(window, -1, _sdl2.SDL_RENDERER_SOFTWARE)
        self.assertTrue(renderer, _sdl2.SDL_GetError())
        self.addCleanup(_sdl2.SDL_DestroyRenderer, renderer)
        texture = _sdl2.SDL_CreateTexture(
            renderer, _sdl2.SDL_PIXELFORMAT_ARGB8888, _sdl2.SDL_TEXTUREACCESS_STREAMING, 1, 1
        )
        self.assertTrue(texture, _sdl2.SDL_GetError())
        self.addCleanup(_sdl2.SDL_DestroyTexture, texture)
        _sdl2.SDL_UpdateTexture(texture, None, struct.pack("<I", 0x80FF0000), 4)

        def draw(mode):
            _sdl2.SDL_SetRenderDrawColor(renderer, 0, 0, 255, 255)
            _sdl2.SDL_RenderClear(renderer)
            self.assertEqual(_sdl2.SDL_SetTextureBlendMode(texture, mode), 0, _sdl2.SDL_GetError())
            _sdl2.SDL_RenderCopy(renderer, texture, None, None)
            pixel = bytearray(4)
            _sdl2.SDL_RenderReadPixels(
                renderer, _sdl2.SDL_Rect(0, 0, 1, 1), _sdl2.SDL_PIXELFORMAT_ARGB8888, pixel, 4
            )
            argb = struct.unpack("<I", pixel)[0]
            return (argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF

        self.assertEqual(draw(_sdl2.SDL_BLENDMODE_NONE), (255, 0, 0))
        red, green, blue = draw(_sdl2.SDL_BLENDMODE_BLEND)
        self.assertEqual(green, 0)
        self.assertTrue(120 <= red <= 136 and 120 <= blue <= 136, (red, green, blue))
        red, green, blue = draw(_sdl2.SDL_BLENDMODE_ADD)
        self.assertEqual((green, blue), (0, 255))
        self.assertTrue(120 <= red <= 136, (red, green, blue))


if __name__ == "__main__":
    unittest.main()
