# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Name keys, match a shortcut, and read a USB keyboard's codes.

keycodes holds the key codes and modifier masks that keyboard events carry,
the same numbers SDL uses. This shows the three things a program does
with them: turn a code into a name, check for a shortcut like Ctrl+S, and
translate the codes a USB or Bluetooth keyboard sends.

Needs: nothing but keycodes, so no board or keyboard.

Run it:
    micropython keys_simpletest.py

Tested on: the unix ports of MicroPython and CircuitPython, and CPython
3.12 on Linux and 3.14 on Windows.

Also on stock firmware: MicroPython 1.29.0 on an Ai-Thinker
ESP32-Audio-Kit, and CircuitPython 10.3.2 on an Adafruit Qualia ESP32-S3.

Also on OmniPython 0.8.2.dev9: micropython and circuitpython on Linux,
micropython.exe and circuitpython.exe on Windows 11, and its MicroPython
firmware on a Waveshare ESP32-P4-WIFI6-DEV-KIT. And on OmniPython's
CircuitPython 11 beta firmware on the same board.
"""

import keycodes

# Names and codes go both ways.
print("K_RETURN is called", keycodes.keyname(keycodes.K_RETURN))
print("'Escape' is code", keycodes.key("Escape"))

# A shortcut is a key and the modifiers it needs.
SAVE = (keycodes.K_s, keycodes.KMOD_CTRL)
print("Right Ctrl+S saves:", keycodes.chord_matches(SAVE, keycodes.K_s, keycodes.KMOD_RCTRL))
print("Plain S saves:", keycodes.chord_matches(SAVE, keycodes.K_s, keycodes.KMOD_NONE))

# A HID keyboard report says "usage 0x04 with modifier bit 1": Shift+A.
code = keycodes.hid_keycode(0x04)
mods = keycodes.hid_modifiers(0b10)
print("The keyboard sent", keycodes.modname(mods), "+", keycodes.keyname(code))
