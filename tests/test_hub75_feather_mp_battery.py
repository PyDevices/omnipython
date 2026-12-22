# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""The Feather ESP32-S3 matrix config's MicroPython ``battery`` role picks the
fuel gauge that answers on the I2C bus, with a stand-in bus and the real
drivers."""

import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

import _env  # noqa: F401
from test_hub75_configs import Module

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "board_configs" / "fbdisplay" / "rgb_matrix_featherwing_64x32"

sys.path.insert(0, str(ROOT / "drivers" / "power"))
from lc709203f import _crc8  # noqa: E402


class FakeBus:
    """Answers a scan and, for each address, word reads from a table."""

    def __init__(self, chips):
        self.chips = chips

    def scan(self):
        return sorted(self.chips)

    def readfrom_mem_into(self, addr, reg, buf):
        buf[:] = self.chips[addr](reg)

    def writeto_mem(self, addr, reg, data):
        pass


def max17048(reg):
    words = {0x02: 0xB3B0, 0x04: 0x3280, 0x08: 0x0012, 0x16: 0x000A}
    return bytes((words[reg] >> 8, words[reg] & 0xFF))


def lc709203f(reg):
    value = {0x09: 3700, 0x0D: 40}[reg]
    lo, hi = value & 0xFF, value >> 8
    return bytes((lo, hi, _crc8((0x16, reg, 0x17, lo, hi))))


def peripherals(bus):
    class Pin:
        OUT = 1

        def __init__(self, *args, **kwargs):
            pass

    modules = {"machine": Module(Pin=Pin, I2C=lambda *a, **k: bus)}
    with mock.patch.dict(sys.modules, modules):
        spec = importlib.util.spec_from_file_location("feather_peripherals", CONFIG / "board_peripherals.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.battery()


class BatteryRole(unittest.TestCase):
    def test_max17048_answers(self):
        gauge = peripherals(FakeBus({0x36: max17048}))
        self.assertEqual(type(gauge).__name__, "MAX17048")
        self.assertAlmostEqual(gauge.voltage, 3.59375)
        self.assertEqual(gauge.percent, 50.5)
        self.assertTrue(gauge.charging)

    def test_lc709203f_answers(self):
        gauge = peripherals(FakeBus({0x0B: lc709203f}))
        self.assertEqual(type(gauge).__name__, "LC709203F")
        self.assertEqual((gauge.voltage, gauge.percent), (3.7, 40))
        self.assertFalse(hasattr(gauge, "charging"))

    def test_both_present_picks_the_max17048(self):
        gauge = peripherals(FakeBus({0x36: max17048, 0x0B: lc709203f}))
        self.assertEqual(type(gauge).__name__, "MAX17048")

    def test_neither_raises_and_names_what_answered(self):
        with self.assertRaises(RuntimeError) as caught:
            peripherals(FakeBus({0x20: None}))
        self.assertIn("0x20", str(caught.exception))
        with self.assertRaises(RuntimeError) as caught:
            peripherals(FakeBus({}))
        self.assertIn("nothing", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
