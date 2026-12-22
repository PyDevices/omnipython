# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check the MAX17048 driver against a stand-in bus: the registers it reads
and how it decodes them."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "drivers" / "power"))

from max17048 import MAX17048  # noqa: E402


class FakeI2C:
    """A ``machine.I2C`` stand-in holding big-endian 16-bit registers."""

    def __init__(self, regs):
        self.regs = regs
        self.reads = []

    def readfrom_mem_into(self, addr, reg, buf):
        assert addr == 0x36
        self.reads.append(reg)
        value = self.regs[reg]
        buf[0] = value >> 8
        buf[1] = value & 0xFF


def gauge(vcell_volts=3.9, soc=0x3280, crate=0, version=0x0012):
    regs = {0x02: round(vcell_volts / 78.125e-6), 0x04: soc, 0x08: version, 0x16: crate}
    return MAX17048(FakeI2C(regs))


class Decode(unittest.TestCase):
    def test_voltage_is_78_125_microvolts_a_bit(self):
        self.assertAlmostEqual(gauge(3.9).voltage, 3.9, places=4)
        self.assertEqual(MAX17048(FakeI2C({0x02: 0xC000, 0x08: 0x0011})).voltage, 0xC000 * 78.125e-6)

    def test_percent_is_high_byte_plus_low_byte_over_256(self):
        self.assertEqual(gauge(soc=0x3280).percent, 50.5)

    def test_percent_clamps(self):
        self.assertEqual(gauge(soc=0xFF00).percent, 100)

    def test_charging_follows_the_sign_of_the_rate(self):
        self.assertTrue(gauge(crate=10).charging)
        self.assertFalse(gauge(crate=0).charging)
        self.assertFalse(gauge(crate=0xFFF6).charging)  # -10
        self.assertAlmostEqual(gauge(crate=0xFFF6).charge_rate, -2.08)

    def test_reads_the_documented_registers(self):
        g = gauge()
        g.voltage
        g.percent
        self.assertEqual(g._i2c.reads, [0x08, 0x02, 0x02, 0x04])


class NoBattery(unittest.TestCase):
    def test_below_2_5_volts_reads_none(self):
        g = gauge(2.4)
        self.assertFalse(g.present)
        self.assertIsNone(g.voltage)
        self.assertIsNone(g.percent)
        self.assertFalse(g.charging)

    def test_2_5_volts_is_a_battery(self):
        self.assertTrue(gauge(2.5).present)


class Identity(unittest.TestCase):
    def test_another_chip_raises(self):
        with self.assertRaises(OSError):
            gauge(version=0x0200)


if __name__ == "__main__":
    unittest.main()
