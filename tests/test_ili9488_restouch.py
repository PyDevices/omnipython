# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""The ResTouch 3.5 takes one 16-bit word per 16 clocks of a chip-select frame.

Its shift registers count clocks from chip select falling, so a command or a
parameter sent as a single byte never reaches the ILI9488. The fake bus below
records what is on the wire between chip select falling and rising.
"""

import sys
import unittest

import _env

sys.path.insert(0, _env.PATH_ENTRIES[3])

from ili9488_restouch import ILI9488ResTouch  # noqa: E402

_CASET = 0x2A
_PASET = 0x2B
_RAMWR = 0x2C


class Wire:
    """Collect the bytes of each chip-select frame, marked command or data."""

    def __init__(self):
        self.frames = []
        self.level = 1

    def chip_select(self, level):
        if level == 0 and self.level == 1:
            self.frames.append([])
        self.level = level

    def _put(self, kind, data):
        assert self.level == 0, "sent with chip select high"
        self.frames[-1].extend((kind, byte) for byte in bytes(data))

    def send(self, command=None, data=None):
        if command is not None:
            self._put("c", bytes([command]))
        if data:
            self._put("d", data)

    send_color = send


def words(frame):
    """Pair a frame's bytes into the words the panel latches."""
    assert len(frame) % 2 == 0, frame
    # The panel samples data/command on a word's last clock.
    return [(frame[i + 1][0], frame[i][1] << 8 | frame[i + 1][1]) for i in range(0, len(frame), 2)]


def make():
    wire = Wire()
    display = ILI9488ResTouch(
        wire, wire.chip_select, width=320, height=480, rotation=270, bgr=True, invert=True, quiet=True
    )
    return display, wire


def command_and_params(wire, command):
    frame = next(w for w in map(words, reversed(wire.frames)) if w[0] == ("c", command))
    return [value for kind, value in frame[1:] if kind == "d"]


class TestFrames(unittest.TestCase):
    def test_every_frame_is_whole_words_starting_with_a_command(self):
        _, wire = make()
        self.assertEqual(wire.level, 1)
        for frame in wire.frames:
            first, rest = words(frame)[0], words(frame)[1:]
            self.assertEqual(first[0], "c")
            self.assertEqual({kind for kind, _ in rest} - {"d"}, set())
            self.assertTrue(all(value < 0x100 for _, value in words(frame)))

    def test_init_sends_all_the_gamma_values(self):
        _, wire = make()
        self.assertEqual(
            command_and_params(wire, 0xE0), list(b"\x00\x13\x18\x04\x0f\x06\x3a\x56\x4d\x03\x0a\x06\x30\x3e\x0f")
        )

    def test_rotation_270_is_landscape_bgr(self):
        display, wire = make()
        self.assertEqual((display.width, display.height), (480, 320))
        self.assertEqual(command_and_params(wire, 0x36), [0x80 | 0x40 | 0x20 | 0x08])

    def test_blit_sends_window_then_pixels(self):
        display, wire = make()
        del wire.frames[:]
        buf = bytearray(b"\x00\xf8" * 4)
        display.blit_rect(buf, 1, 2, 2, 2)
        self.assertEqual(command_and_params(wire, _CASET), [0, 1, 0, 2])
        self.assertEqual(command_and_params(wire, _PASET), [0, 2, 0, 3])
        self.assertEqual(wire.frames[-1], [("c", 0), ("c", _RAMWR)] + [("d", b) for b in buf])


if __name__ == "__main__":
    unittest.main()
