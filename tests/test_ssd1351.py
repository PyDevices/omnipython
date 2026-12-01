# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""SSD1351 driver: the bytes it puts on the bus.

The driver was Adafruit's CircuitPython one, on CircuitPython's own
``busdisplay`` module, so it didn't import on MicroPython or CPython. Now it is
built on displaydev's BusDisplay, and CircuitPython configs install the
Adafruit copy from ``drivers/display/circuitpython/``. These tests drive it
through a recording bus and check each command against the SSD1351 datasheet:
one byte per column and row address, the re-map register in place of MADCTL
and COLMOD, and 0xA6/0xA7 in place of INVOFF/INVON.
"""

import importlib.util
import json
from pathlib import Path
import sys
import unittest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402

_ROOT = _TESTS.parent


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, _ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ssd1351 = _load("ssd1351", "drivers/display/ssd1351.py")

# Commands an ILI9341-style panel takes that the SSD1351 doesn't have.
_NOT_SSD1351 = {0x20, 0x21, 0x2A, 0x2B, 0x2C, 0x36, 0x3A}


class RecordingBus:
    def __init__(self):
        self.sent = []

    def send(self, command, data=b""):
        self.sent.append((command, bytes(data)))


def _make(**kwargs):
    bus = RecordingBus()
    kwargs.setdefault("width", 128)
    kwargs.setdefault("height", 128)
    drv = ssd1351.SSD1351(bus, **kwargs)
    return drv, bus


def _last(bus, command):
    found = [data for cmd, data in bus.sent if cmd == command]
    return found[-1] if found else None


class InitTest(unittest.TestCase):
    def test_sends_only_ssd1351_commands(self):
        _, bus = _make()
        stray = [hex(cmd) for cmd, _ in bus.sent if cmd in _NOT_SSD1351]
        self.assertEqual(stray, [])

    def test_init_sequence_then_remap_and_normal(self):
        _, bus = _make()
        commands = [cmd for cmd, _ in bus.sent]
        self.assertEqual(commands[:3], [0xFD, 0xFD, 0xAE])
        self.assertIn(0xAF, commands)
        self.assertEqual(bus.sent[commands.index(0xAF) + 1], (0xA0, b"\x26"))
        self.assertEqual(bus.sent[-1], (0xA6, b""))

    def test_mux_follows_height(self):
        _, bus = _make(height=96)
        self.assertEqual(_last(bus, 0xCA), bytes([95]))
        _, bus = _make()
        self.assertEqual(_last(bus, 0xCA), bytes([127]))

    def test_invert(self):
        drv, bus = _make(invert=True)
        self.assertEqual(bus.sent[-1], (0xA7, b""))
        drv.invert_colors(False)
        self.assertEqual(bus.sent[-1], (0xA6, b""))

    def test_bgr_swaps_color_order(self):
        _, bus = _make(bgr=True)
        self.assertEqual(_last(bus, 0xA0), b"\x22")

    def test_mirrored_is_refused(self):
        with self.assertRaises(ValueError):
            _make(mirrored=True)


class WindowTest(unittest.TestCase):
    def test_single_byte_bounds(self):
        drv, bus = _make()
        bus.sent.clear()
        drv.blit_rect(memoryview(bytearray(4)), 3, 4, 2, 1)
        self.assertEqual(bus.sent, [(0x15, b"\x03\x04"), (0x75, b"\x04\x04"), (0x5C, b"\x00" * 4)])

    def test_fill_rect_writes_ram_with_0x5c(self):
        drv, bus = _make()
        bus.sent.clear()
        drv.fill_rect(3, 4, 2, 1, 0xF800)
        self.assertEqual(bus.sent, [(0x15, b"\x03\x04"), (0x75, b"\x04\x04"), (0x5C, b"\x00\xf8" * 2)])

    def test_pixel_writes_ram_with_0x5c(self):
        drv, bus = _make()
        bus.sent.clear()
        drv.pixel(5, 6, 0x07E0)
        self.assertEqual(bus.sent, [(0x15, b"\x05\x05"), (0x75, b"\x06\x06"), (0x5C, b"\xe0\x07")])

    def test_colstart_and_rowstart(self):
        drv, bus = _make(height=96, colstart=0, rowstart=32)
        bus.sent.clear()
        drv.blit_rect(memoryview(bytearray(2)), 0, 0, 1, 1)
        self.assertEqual(bus.sent[:2], [(0x15, b"\x00\x00"), (0x75, b"\x20\x20")])


class RotationTest(unittest.TestCase):
    # Re-map per rotation: 180 reverses both scans; 90 and 270 write rows first.
    REMAP = {0: 0x26, 90: 0x25, 180: 0x34, 270: 0x37}

    def test_remap_per_rotation(self):
        for rotation, remap in self.REMAP.items():
            with self.subTest(rotation=rotation):
                _, bus = _make(rotation=rotation)
                self.assertEqual(_last(bus, 0xA0), bytes([remap]))

    def test_rotation_setter_sends_remap(self):
        drv, bus = _make()
        drv.rotation = 90
        self.assertEqual(_last(bus, 0xA0), b"\x25")

    def test_quarter_turns_transpose_the_window(self):
        for rotation in (90, 270):
            with self.subTest(rotation=rotation):
                drv, bus = _make(rotation=rotation)
                bus.sent.clear()
                drv.blit_rect(memoryview(bytearray(12)), 3, 4, 2, 3)
                # A logical row goes down a RAM column: columns carry y, rows x.
                self.assertEqual(bus.sent[:2], [(0x15, b"\x04\x06"), (0x75, b"\x03\x04")])

    def test_half_turn_keeps_the_window(self):
        drv, bus = _make(rotation=180)
        bus.sent.clear()
        drv.blit_rect(memoryview(bytearray(12)), 3, 4, 2, 3)
        self.assertEqual(bus.sent[:2], [(0x15, b"\x03\x04"), (0x75, b"\x04\x06")])


class InstallersTest(unittest.TestCase):
    def test_circuitpython_config_installs_the_adafruit_copy(self):
        body = json.loads((_ROOT / "board_configs/cp/busdisplay/spi/ssd1351_128_oled/package.json").read_text())
        self.assertIn(
            ["ssd1351.py", "github:PyDevices/omnipython/drivers/display/circuitpython/ssd1351.py"],
            body["urls"],
        )

    def test_micropython_config_installs_this_driver(self):
        body = json.loads((_ROOT / "board_configs/busdisplay/spi/ssd1351_128_oled/package.json").read_text())
        self.assertIn(["ssd1351.py", "github:PyDevices/omnipython/drivers/display/ssd1351.py"], body["urls"])


if __name__ == "__main__":
    unittest.main()
