# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""SSD1331 driver: the bytes it puts on the bus, and with what D/C level.

The driver was Adafruit's CircuitPython one moved onto displaydev's
BusDisplay, which sent ILI9341-style commands: 4-byte windows, 0x2C, MADCTL,
COLMOD and INVON/INVOFF, with every parameter as data. The SSD1331 takes
every command byte with D/C low, one byte per address, no RAM write command
and its own re-map and display-mode commands. These tests drive the driver
through a bus that records each byte's D/C level, and check it against the
SSD1331 datasheet. CircuitPython configs install the Adafruit copy from
``drivers/display/circuitpython/``.
"""

import importlib.util
import json
from pathlib import Path
import sys
import unittest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401

_ROOT = _TESTS.parent


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, _ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ssd1331 = _load("ssd1331", "drivers/display/ssd1331.py")

class WireBus:
    """Records what a D/C bus sends: ("C", byte) with D/C low, ("D", bytes) high.

    With ``swap=True`` it has a ``send_color`` that swaps each 16-bit word, as
    ``spibus.SPIBus(swap_bytes=True)`` does.
    """

    def __init__(self, swap=False):
        self.wire = []
        if swap:
            self.send_color = self._send_color

    def send(self, command=None, data=None):
        if command is not None:
            self.wire.append(("C", command))
        if data:
            self.wire.append(("D", bytes(data)))

    def _send_color(self, command, data):
        data = bytes(data)
        self.send(command, b"".join(data[i : i + 2][::-1] for i in range(0, len(data), 2)))

    def commands(self):
        return [b for level, b in self.wire if level == "C"]


def _make(swap=False, **kwargs):
    bus = WireBus(swap)
    kwargs.setdefault("width", 96)
    kwargs.setdefault("height", 64)
    return ssd1331.SSD1331(bus, **kwargs), bus


def _after(bus, command):
    """The command bytes that follow the last ``command`` byte on the wire."""
    cmds = bus.commands()
    i = len(cmds) - 1 - cmds[::-1].index(command)
    return cmds[i + 1 :]


class InitTest(unittest.TestCase):
    def test_every_init_byte_goes_with_dc_low(self):
        _, bus = _make()
        self.assertEqual([level for level, _ in bus.wire if level != "C"], [])

    def test_init_sequence_matches_the_datasheet_order(self):
        _, bus = _make()
        cmds = bus.commands()
        # DISPLAY_OFF, then the re-map and its parameter, as two command bytes.
        self.assertEqual(cmds[:3], [0xAE, 0xA0, 0x72])
        self.assertIn(0xAF, cmds)
        # After DISPLAY_ON, the driver's re-map and normal display.
        self.assertEqual(_after(bus, 0xAF), [0xA0, 0x72, 0xA4])

    def test_sends_the_init_sequence_and_nothing_else(self):
        # The whole bring-up, every byte a command: Adafruit's sequence with
        # its length bytes dropped, then the re-map and normal display. No
        # MADCTL, COLMOD or INVOFF after it.
        expected = []
        seq = ssd1331._INIT_SEQUENCE
        i = 0
        while i < len(seq):
            n = seq[i + 1]
            expected += list(seq[i : i + 1]) + list(seq[i + 2 : i + 2 + n])
            i += 2 + n
        _, bus = _make()
        self.assertEqual(bus.commands(), expected + [0xA0, 0x72, 0xA4])

    def test_mux_follows_height(self):
        _, bus = _make(height=48)
        cmds = bus.commands()
        self.assertEqual(cmds[cmds.index(0xA8) + 1], 47)
        _, bus = _make()
        cmds = bus.commands()
        self.assertEqual(cmds[cmds.index(0xA8) + 1], 63)

    def test_invert(self):
        drv, bus = _make(invert=True)
        self.assertEqual(bus.commands()[-1], 0xA7)
        drv.invert_colors(False)
        self.assertEqual(bus.commands()[-1], 0xA4)

    def test_sleep_turns_the_display_off_and_on(self):
        drv, bus = _make()
        drv.sleep_mode(True)
        self.assertEqual(bus.commands()[-1], 0xAE)
        drv.sleep_mode(False)
        self.assertEqual(bus.commands()[-1], 0xAF)

    def test_bgr_swaps_color_order(self):
        _, bus = _make(bgr=True)
        self.assertEqual(_after(bus, 0xAF)[:2], [0xA0, 0x76])

    def test_mirrored_is_refused(self):
        with self.assertRaises(ValueError):
            _make(mirrored=True)


class WindowTest(unittest.TestCase):
    def test_fill_rect_window_then_data(self):
        drv, bus = _make(swap=True)
        bus.wire.clear()
        drv.fill_rect(3, 4, 2, 1, 0xF800)
        # Column 3-4, row 4-4, every byte a command; then the colors as data,
        # high byte first, with no RAM write command.
        self.assertEqual(
            bus.wire,
            [("C", 0x15), ("C", 3), ("C", 4), ("C", 0x75), ("C", 4), ("C", 4), ("D", b"\xf8\x00" * 2)],
        )

    def test_pixel(self):
        drv, bus = _make(swap=True)
        bus.wire.clear()
        drv.pixel(5, 6, 0x07E0)
        self.assertEqual(
            bus.wire,
            [("C", 0x15), ("C", 5), ("C", 5), ("C", 0x75), ("C", 6), ("C", 6), ("D", b"\x07\xe0")],
        )

    def test_blit_rect_on_a_bus_without_send_color(self):
        drv, bus = _make()
        bus.wire.clear()
        drv.blit_rect(memoryview(bytearray(b"\x01\x02\x03\x04")), 0, 63, 2, 1)
        self.assertEqual(
            bus.wire,
            [("C", 0x15), ("C", 0), ("C", 1), ("C", 0x75), ("C", 63), ("C", 63), ("D", b"\x01\x02\x03\x04")],
        )

    def test_tall_fill_sends_one_window_per_column(self):
        drv, bus = _make(swap=True)
        bus.wire.clear()
        drv.fill_rect(0, 0, 2, 3, 0x001F)
        data = [d for level, d in bus.wire if level == "D"]
        self.assertEqual(data, [b"\x00\x1f" * 3] * 2)
        self.assertEqual(bus.commands(), [0x15, 0, 0, 0x75, 0, 2, 0x15, 1, 1, 0x75, 0, 2])


class RotationTest(unittest.TestCase):
    # Re-map per rotation: 180 reverses both scans; 90 and 270 write rows first.
    REMAP = {0: 0x72, 90: 0x71, 180: 0x60, 270: 0x63}

    def test_remap_per_rotation(self):
        for rotation, remap in self.REMAP.items():
            with self.subTest(rotation=rotation):
                _, bus = _make(rotation=rotation)
                self.assertEqual(_after(bus, 0xAF)[:2], [0xA0, remap])

    def test_rotation_setter_sends_remap(self):
        drv, bus = _make()
        bus.wire.clear()
        drv.rotation = 90
        self.assertEqual(bus.commands()[:2], [0xA0, 0x71])

    def test_quarter_turns_transpose_the_window(self):
        for rotation in (90, 270):
            with self.subTest(rotation=rotation):
                drv, bus = _make(rotation=rotation)
                bus.wire.clear()
                drv.blit_rect(memoryview(bytearray(12)), 3, 4, 2, 3)
                # A logical row goes down a RAM column: columns carry y, rows x.
                self.assertEqual(bus.commands(), [0x15, 4, 6, 0x75, 3, 4])


class InstallersTest(unittest.TestCase):
    def test_circuitpython_config_installs_the_adafruit_copy(self):
        body = json.loads((_ROOT / "board_configs/cp/busdisplay/spi/ssd1331_096_oled/package.json").read_text())
        self.assertIn(
            ["ssd1331.py", "github:PyDevices/omnipython/drivers/display/circuitpython/ssd1331.py"],
            body["urls"],
        )

    def test_micropython_config_swaps_bytes(self):
        text = (_ROOT / "board_configs/busdisplay/spi/ssd1331_096_oled/board_config.py").read_text()
        self.assertIn("swap_bytes=True", text)


if __name__ == "__main__":
    unittest.main()
