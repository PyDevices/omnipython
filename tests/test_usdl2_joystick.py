# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""usdl2 reads a gamepad's state, and finds one plugged in after it started.

The gamepad is SDL's own virtual joystick (``SDL_JoystickAttachVirtual``), so
no hardware is needed: its buttons, axes and hat are set through usdl2 and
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
    import usdl2
except Exception as exc:  # usdl2 / SDL2 missing on this host
    usdl2 = None
    _SKIP = str(exc)
else:
    _SKIP = ""


@unittest.skipIf(usdl2 is None, _SKIP)
class TestJoystickState(unittest.TestCase):
    def setUp(self):
        usdl2.SDL_SetHint(usdl2.SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, "1")
        self.assertEqual(usdl2.SDL_InitSubSystem(usdl2.SDL_INIT_JOYSTICK), 0, usdl2.SDL_GetError())
        self.addCleanup(usdl2.SDL_QuitSubSystem, usdl2.SDL_INIT_JOYSTICK)
        usdl2.SDL_JoystickEventState(usdl2.SDL_IGNORE)
        self.before = usdl2.SDL_NumJoysticks()

    def test_a_pad_plugged_in_later_is_found_and_read(self):
        index = usdl2.SDL_JoystickAttachVirtual(usdl2.SDL_JOYSTICK_TYPE_GAMECONTROLLER, 6, 11, 1)
        self.assertGreaterEqual(index, 0, usdl2.SDL_GetError())
        usdl2.SDL_JoystickUpdate()
        self.assertEqual(usdl2.SDL_NumJoysticks(), self.before + 1)
        pad = usdl2.SDL_JoystickOpen(index)
        self.assertTrue(pad)
        self.assertEqual(
            (usdl2.SDL_JoystickNumAxes(pad), usdl2.SDL_JoystickNumButtons(pad), usdl2.SDL_JoystickNumHats(pad)),
            (6, 11, 1),
        )
        usdl2.SDL_JoystickSetVirtualButton(pad, 3, 1)
        usdl2.SDL_JoystickSetVirtualAxis(pad, 1, -32768)
        usdl2.SDL_JoystickSetVirtualHat(pad, 0, usdl2.SDL_HAT_DOWN | usdl2.SDL_HAT_LEFT)
        usdl2.SDL_JoystickUpdate()
        self.assertEqual(usdl2.SDL_JoystickGetButton(pad, 3), 1)
        self.assertEqual(usdl2.SDL_JoystickGetButton(pad, 0), 0)
        self.assertEqual(usdl2.SDL_JoystickGetAxis(pad, 1), -32768)
        self.assertEqual(usdl2.SDL_JoystickGetHat(pad, 0), usdl2.SDL_HAT_DOWN | usdl2.SDL_HAT_LEFT)
        self.assertEqual(usdl2.SDL_JoystickGetAttached(pad), 1)
        usdl2.SDL_JoystickDetachVirtual(index)
        usdl2.SDL_JoystickUpdate()
        self.assertEqual(usdl2.SDL_JoystickGetAttached(pad), 0)
        self.assertEqual(usdl2.SDL_NumJoysticks(), self.before)
        usdl2.SDL_JoystickClose(pad)

    def test_the_subsystem_says_it_is_running(self):
        self.assertTrue(usdl2.SDL_WasInit(usdl2.SDL_INIT_JOYSTICK))


if __name__ == "__main__":
    unittest.main()
