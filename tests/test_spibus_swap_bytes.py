# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""The pure-Python ``SPIBus`` takes ``swap_bytes`` and ``dma`` as the firmware bus does.

Board configs written for the firmware bus pass ``swap_bytes=True`` (and one
passes ``dma=``). With ``swap_bytes``, ``send_color()`` sends each 16-bit word
with its bytes swapped, ``send()`` never swaps, and the caller's buffer is left
as it was. These load ``drivers/bus/spibus.py`` with a stand-in ``machine``
that records what goes on the wire.
"""

import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

_ROOT = Path(__file__).resolve().parents[1]
_PATH = _ROOT / "drivers" / "bus" / "spibus.py"
_DC = 7
_CS = 8


def _fakes(wire):
    machine = types.ModuleType("machine")
    pins = {}

    class Pin:
        IN = 0
        OUT = 1

        def __init__(self, pin, mode=None, value=None):
            self.id = pin
            self.level = value
            pins[pin] = self

        def __call__(self, v):
            self.level = v

        def value(self, v):
            self.level = v

    class SPI:
        MSB = 0
        LSB = 1

        def __init__(self, *args, **kwargs):
            pass

        def init(self, **kwargs):
            pass

        def write(self, buf):
            dc = pins[_DC].level if _DC in pins else None
            wire.append((dc, bytes(buf)))

        def deinit(self):
            pass

    machine.Pin = Pin
    machine.SPI = SPI
    machine.SoftSPI = SPI
    micropython = types.ModuleType("micropython")
    micropython.const = lambda value: value
    time = types.ModuleType("time")
    time.sleep_us = lambda us: None
    return {"machine": machine, "micropython": micropython, "time": time}


def _load(wire):
    with mock.patch.dict(sys.modules, _fakes(wire)):
        spec = importlib.util.spec_from_file_location("spibus_under_test", _PATH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def _bus(wire, **kwargs):
    module = _load(wire)
    with mock.patch("builtins.print"):
        return module.SPIBus(sck=1, mosi=2, command=_DC, chip_select=_CS, **kwargs)


def _data(wire):
    """The data bytes on the wire, joined."""
    return b"".join(b for dc, b in wire if dc == 1)


class TestSwapBytes(unittest.TestCase):
    def test_send_color_swaps_each_word(self):
        wire = []
        bus = _bus(wire, swap_bytes=True)
        del wire[:]
        bus.send_color(0x2C, bytearray(b"\x01\x02\x03\x04"))
        self.assertEqual(wire, [(0, b"\x2c"), (1, b"\x02\x01\x04\x03")])

    def test_send_never_swaps(self):
        wire = []
        bus = _bus(wire, swap_bytes=True)
        del wire[:]
        bus.send(0x2A, b"\x00\x10\x00\xef")
        self.assertEqual(_data(wire), b"\x00\x10\x00\xef")

    def test_callers_buffer_is_unchanged(self):
        wire = []
        bus = _bus(wire, swap_bytes=True)
        buf = bytearray(range(16))
        bus.send_color(0x2C, memoryview(buf))
        self.assertEqual(buf, bytearray(range(16)))

    def test_data_longer_than_a_chunk_is_swapped_whole(self):
        wire = []
        bus = _bus(wire, swap_bytes=True)
        del wire[:]
        buf = bytes((i * 7) & 0xFF for i in range(10002))
        bus.send_color(0x2C, buf)
        swapped = bytearray(len(buf))
        swapped[0::2] = buf[1::2]
        swapped[1::2] = buf[0::2]
        self.assertEqual(_data(wire), bytes(swapped))

    def test_odd_length_is_refused_before_anything_is_sent(self):
        wire = []
        bus = _bus(wire, swap_bytes=True)
        del wire[:]
        with self.assertRaises(ValueError):
            bus.send_color(0x2C, b"\x01\x02\x03")
        self.assertEqual(wire, [])

    def test_swap_bytes_needs_a_command_pin(self):
        module = _load([])
        with mock.patch("builtins.print"), self.assertRaises(ValueError):
            module.SPIBus(sck=1, mosi=2, chip_select=_CS, swap_bytes=True)

    def test_without_swap_bytes_data_goes_as_is(self):
        wire = []
        bus = _bus(wire)
        del wire[:]
        bus.send_color(0x2C, b"\x01\x02\x03\x04")
        self.assertEqual(_data(wire), b"\x01\x02\x03\x04")

    def test_dma_is_accepted(self):
        wire = []
        bus = _bus(wire, dma=32768, swap_bytes=True)
        del wire[:]
        bus.send_color(0x2C, b"\x01\x02")
        self.assertEqual(_data(wire), b"\x02\x01")


if __name__ == "__main__":
    unittest.main()
