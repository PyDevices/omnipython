# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""``BusDisplay`` splits pixel writes for a bus with a send limit.

CircuitPython's ``paralleldisplaybus.ParallelBus`` on Espressif chips refuses a
send of more than 512 bytes. With ``_max_send`` set, ``blit_rect`` and
``fill_rect`` send no piece longer than the limit, each piece gets its own
window, and the pieces together cover the rectangle with the caller's bytes in
order. With no limit, a write is one send, as before.
"""

import struct
import unittest

import _env  # noqa: F401

from displaydev.busdisplay import BusDisplay

_CASET = 0x2A
_RASET = 0x2B
_RAMWR = 0x2C
_SEQUENCE = b"\x11\x80\x78"  # SLPOUT + 120 ms


class Bus:
    def __init__(self):
        self.sent = []

    def send(self, command, data=b"", **kwargs):
        self.sent.append((command, bytes(data)))


def pieces(bus):
    """[(x1, x2, y1, y2, data)] for each RAMWR, with the window set before it."""
    out = []
    cols = rows = None
    for command, data in bus.sent:
        if command == _CASET:
            cols = struct.unpack(">HH", data)
        elif command == _RASET:
            rows = struct.unpack(">HH", data)
        elif command == _RAMWR:
            out.append((cols[0], cols[1], rows[0], rows[1], data))
    return out


def display(width, height, limit):
    bus = Bus()
    d = BusDisplay(bus, _SEQUENCE, width=width, height=height, quiet=True)
    d._max_send = limit
    del bus.sent[:]
    return d, bus


class TestSendLimit(unittest.TestCase):
    def check_cover(self, got, x, y, w, h, data):
        image = {}
        for x1, x2, y1, y2, piece in got:
            self.assertLessEqual(len(piece), 512)
            self.assertEqual(len(piece), (x2 - x1 + 1) * (y2 - y1 + 1) * 2)
            i = 0
            for row in range(y1, y2 + 1):
                for col in range(x1, x2 + 1):
                    image[(col, row)] = piece[i : i + 2]
                    i += 2
        want = {}
        i = 0
        for row in range(y, y + h):
            for col in range(x, x + w):
                want[(col, row)] = data[i : i + 2]
                i += 2
        self.assertEqual(image, want)

    def test_blit_of_narrow_rows_goes_as_whole_rows(self):
        d, bus = display(240, 320, 512)
        data = bytes(range(256)) * (100 * 10 * 2 // 256 + 1)
        data = data[: 100 * 10 * 2]
        d.blit_rect(bytearray(data), 5, 7, 100, 10)
        got = pieces(bus)
        self.assertTrue(all(x1 == 5 and x2 == 104 for x1, x2, _y1, _y2, _ in got))
        self.check_cover(got, 5, 7, 100, 10, data)

    def test_blit_of_wide_rows_splits_each_row(self):
        d, bus = display(480, 320, 512)
        data = bytes((i * 7) & 0xFF for i in range(300 * 3 * 2))
        d.blit_rect(bytearray(data), 0, 0, 300, 3)
        got = pieces(bus)
        self.assertTrue(all(y1 == y2 for _x1, _x2, y1, y2, _ in got))
        self.check_cover(got, 0, 0, 300, 3, data)

    def test_fill_of_tall_columns_splits_each_column(self):
        d, bus = display(240, 320, 512)
        d.fill_rect(0, 0, 3, 320, 0xF800)
        got = pieces(bus)
        self.check_cover(got, 0, 0, 3, 320, b"\x00\xf8" * (3 * 320))

    def test_no_limit_is_one_send(self):
        d, bus = display(240, 320, 0)
        d.blit_rect(bytearray(100 * 10 * 2), 0, 0, 100, 10)
        self.assertEqual(len(pieces(bus)), 1)


if __name__ == "__main__":
    unittest.main()
