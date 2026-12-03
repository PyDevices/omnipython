# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Touch drivers give every finger, each with the chip's id for it."""

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

import _env  # noqa: F401

_TOUCH = Path(__file__).resolve().parents[1] / "drivers" / "touch"


def _load(name):
    stand_ins = {
        "micropython": types.SimpleNamespace(const=lambda x: x),
        "machine": types.SimpleNamespace(Pin=type("Pin", (), {"OUT": 1, "IN": 0, "PULL_UP": 2})),
    }
    with mock.patch.dict(sys.modules, stand_ins):
        spec = importlib.util.spec_from_file_location("_t_" + name, _TOUCH / (name + ".py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


class _Regs:
    """An I2C bus that answers register reads from a table, as the chip would."""

    def __init__(self, regs):
        self.regs = regs
        self.reads = 0
        self.writes = []

    def readfrom_mem_into(self, addr, reg, buf, addrsize=8):
        self.reads += 1
        data = self.regs.get(reg, b"")
        for i in range(len(buf)):
            buf[i] = data[i] if i < len(data) else 0

    def readfrom_mem(self, addr, reg, n, addrsize=8):
        buf = bytearray(n)
        self.readfrom_mem_into(addr, reg, buf, addrsize)
        return bytes(buf)

    def writeto_mem(self, addr, reg, buf, addrsize=8):
        self.writes.append((reg, bytes(buf)))


def _ft_point(event, x, fid, y, weight):
    return bytes((event << 6 | x >> 8, x & 0xFF, fid << 4 | y >> 8, y & 0xFF, weight, 0))


class FT6x36Points(unittest.TestCase):
    def setUp(self):
        self.ft = _load("ft6x36")

    def test_two_fingers_with_their_ids(self):
        bus = _Regs({0x02: b"\x02", 0x03: _ft_point(2, 300, 1, 200, 9) + _ft_point(2, 40, 0, 50, 7)})
        touch = self.ft.FT6x36(bus)
        self.assertEqual(touch.read_points(), ((300, 200, 9, 1), (40, 50, 7, 0)))
        self.assertEqual(bus.reads, 2)

    def test_nothing_touching_is_one_read(self):
        for status in (b"\x00", b"\xff"):
            bus = _Regs({0x02: status})
            self.assertEqual(self.ft.FT6x36(bus).read_points(), ())
            self.assertEqual(bus.reads, 1)


class GT911Points(unittest.TestCase):
    def test_five_fingers_with_their_ids(self):
        gt = _load("gt911")
        touch = gt.GT911.__new__(gt.GT911)
        touch.address = 0x5D
        touch._hw_axis_config = True
        touch.points_data = [[0, 0, 0, 0] for _ in range(5)]
        pts = b"".join(bytes((fid, x & 0xFF, x >> 8, y & 0xFF, y >> 8, 20, 0, 0))
                       for fid, x, y in ((3, 100, 50), (0, 700, 400), (4, 10, 10), (1, 400, 240), (2, 799, 479)))
        touch.bus = _Regs({0x814E: b"\x85", 0x814F: pts})
        got = touch.read_points()
        self.assertEqual([p[3] for p in got], [3, 0, 4, 1, 2])
        self.assertEqual(got[4][:2], (799, 479))
        self.assertEqual(touch.bus.writes, [(0x814E, b"\x00")])


if __name__ == "__main__":
    unittest.main()
