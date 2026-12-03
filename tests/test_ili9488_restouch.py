# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""The ResTouch 3.5 gets each command and parameter byte in its own frame.

Its shift registers latch on chip select rising, so a command with its
parameters in one frame never reaches the ILI9488. Each ``send`` on the fake
bus below stands for one chip-select frame.
"""

import sys
import unittest

import _env

sys.path.insert(0, _env.PATH_ENTRIES[3])

from ili9488_restouch import ILI9488ResTouch  # noqa: E402

_CASET = 0x2A
_PASET = 0x2B
_RAMWR = 0x2C


class FrameBus:
    """Record frames the way spibus sends them."""

    def __init__(self):
        self.frames = []

    def send(self, command=None, data=None):
        self.frames.append(("send", command, bytes(data) if data else b""))

    def send_color(self, command, data):
        self.frames.append(("send_color", command, bytes(data)))


def make(**kw):
    bus = FrameBus()
    display = ILI9488ResTouch(bus, width=320, height=480, rotation=270, bgr=True, invert=True, quiet=True, **kw)
    return display, bus


class TestFrames(unittest.TestCase):
    def test_every_frame_holds_one_command_or_one_byte(self):
        _, bus = make()
        for kind, command, data in bus.frames:
            self.assertEqual(kind, "send")
            self.assertTrue((command is None) != (data == b""), (command, data))
            self.assertLessEqual(len(data), 1)

    def test_init_sends_gamma_byte_by_byte(self):
        _, bus = make()
        i = bus.frames.index(("send", 0xE0, b""))
        values = [data[0] for _, _, data in bus.frames[i + 1 : i + 16]]
        self.assertEqual(values, list(b"\x00\x13\x18\x04\x0f\x06\x3a\x56\x4d\x03\x0a\x06\x30\x3e\x0f"))

    def test_rotation_270_is_landscape_bgr(self):
        display, bus = make()
        self.assertEqual((display.width, display.height), (480, 320))
        i = len(bus.frames) - 1 - bus.frames[::-1].index(("send", 0x36, b""))
        self.assertEqual(bus.frames[i + 1], ("send", None, bytes([0x80 | 0x40 | 0x20 | 0x08])))

    def test_blit_sends_window_then_pixels_alone(self):
        display, bus = make()
        del bus.frames[:]
        buf = bytearray(b"\x00\xf8" * 4)
        display.blit_rect(buf, 1, 2, 2, 2)
        self.assertEqual(bus.frames[0], ("send", _CASET, b""))
        self.assertEqual([d for _, _, d in bus.frames[1:5]], [b"\x00", b"\x01", b"\x00", b"\x02"])
        self.assertEqual(bus.frames[5], ("send", _PASET, b""))
        self.assertEqual([d for _, _, d in bus.frames[6:10]], [b"\x00", b"\x02", b"\x00", b"\x03"])
        self.assertEqual(bus.frames[10:], [("send", _RAMWR, b""), ("send_color", None, bytes(buf))])


if __name__ == "__main__":
    unittest.main()
