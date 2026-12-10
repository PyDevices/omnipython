# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""_sdl2 reads a gamepad's state, and finds one plugged in after it started.

The gamepad is SDL's own virtual joystick (``SDL_JoystickAttachVirtual``), so
no hardware is needed: its buttons, axes and hat are set through _sdl2 and
read back the way a program reads a real one.
"""

from pathlib import Path
import sys
import unittest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401

try:
    import _sdl2
except Exception as exc:  # _sdl2 / SDL2 missing on this host
    _sdl2 = None
    _SKIP = str(exc)
else:
    _SKIP = ""


@unittest.skipIf(_sdl2 is None, _SKIP)
class TestJoystickState(unittest.TestCase):
    def setUp(self):
        _sdl2.SDL_SetHint(_sdl2.SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, "1")
        self.assertEqual(_sdl2.SDL_InitSubSystem(_sdl2.SDL_INIT_JOYSTICK), 0, _sdl2.SDL_GetError())
        self.addCleanup(_sdl2.SDL_QuitSubSystem, _sdl2.SDL_INIT_JOYSTICK)
        _sdl2.SDL_JoystickEventState(_sdl2.SDL_IGNORE)
        self.before = _sdl2.SDL_NumJoysticks()

    def test_a_pad_plugged_in_later_is_found_and_read(self):
        index = _sdl2.SDL_JoystickAttachVirtual(_sdl2.SDL_JOYSTICK_TYPE_GAMECONTROLLER, 6, 11, 1)
        self.assertGreaterEqual(index, 0, _sdl2.SDL_GetError())
        _sdl2.SDL_JoystickUpdate()
        self.assertEqual(_sdl2.SDL_NumJoysticks(), self.before + 1)
        pad = _sdl2.SDL_JoystickOpen(index)
        self.assertTrue(pad)
        self.assertEqual(
            (_sdl2.SDL_JoystickNumAxes(pad), _sdl2.SDL_JoystickNumButtons(pad), _sdl2.SDL_JoystickNumHats(pad)),
            (6, 11, 1),
        )
        _sdl2.SDL_JoystickSetVirtualButton(pad, 3, 1)
        _sdl2.SDL_JoystickSetVirtualAxis(pad, 1, -32768)
        _sdl2.SDL_JoystickSetVirtualHat(pad, 0, _sdl2.SDL_HAT_DOWN | _sdl2.SDL_HAT_LEFT)
        _sdl2.SDL_JoystickUpdate()
        self.assertEqual(_sdl2.SDL_JoystickGetButton(pad, 3), 1)
        self.assertEqual(_sdl2.SDL_JoystickGetButton(pad, 0), 0)
        self.assertEqual(_sdl2.SDL_JoystickGetAxis(pad, 1), -32768)
        self.assertEqual(_sdl2.SDL_JoystickGetHat(pad, 0), _sdl2.SDL_HAT_DOWN | _sdl2.SDL_HAT_LEFT)
        self.assertEqual(_sdl2.SDL_JoystickGetAttached(pad), 1)
        _sdl2.SDL_JoystickDetachVirtual(index)
        _sdl2.SDL_JoystickUpdate()
        self.assertEqual(_sdl2.SDL_JoystickGetAttached(pad), 0)
        self.assertEqual(_sdl2.SDL_NumJoysticks(), self.before)
        _sdl2.SDL_JoystickClose(pad)

    def test_the_subsystem_says_it_is_running(self):
        self.assertTrue(_sdl2.SDL_WasInit(_sdl2.SDL_INIT_JOYSTICK))


if __name__ == "__main__":
    unittest.main()
