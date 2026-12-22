# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check the LC709203F driver against a stand-in bus: the bytes it writes at
setup, the CRC on every frame and how it decodes readings."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "drivers" / "power"))

import lc709203f  # noqa: E402
from lc709203f import LC709203F, _crc8  # noqa: E402


class FakeI2C:
    """A ``machine.I2C`` stand-in for the chip. It checks the CRC of every
    write and appends the CRC to every read."""

    def __init__(self, regs):
        self.regs = regs
        self.writes = []
        self.corrupt_crc = False

    def writeto_mem(self, addr, reg, data):
        assert addr == 0x0B
        lo, hi, crc = data
        assert crc == _crc8(bytes((0x16, reg, lo, hi))), "bad CRC on write"
        self.writes.append((reg, (hi << 8) | lo))

    def readfrom_mem_into(self, addr, reg, buf):
        assert addr == 0x0B
        value = self.regs[reg]
        lo, hi = value & 0xFF, value >> 8
        crc = _crc8(bytes((0x16, reg, 0x17, lo, hi)))
        buf[:] = bytes((lo, hi, crc ^ 1 if self.corrupt_crc else crc))


def gauge(mv=3900, rsoc=61, **kwargs):
    return LC709203F(FakeI2C({0x09: mv, 0x0D: rsoc}), **kwargs)


class Crc(unittest.TestCase):
    def test_known_values(self):
        # CRC-8 poly 0x07 of "123456789" is 0xF4: the standard check value.
        self.assertEqual(_crc8(b"123456789"), 0xF4)
        # The init write's frame, by long division of the bits by x^8+x^2+x+1.
        value = ((0x16 << 24) | (0x07 << 16) | (0x55 << 8) | 0xAA) << 8
        for bit in range(39, 7, -1):
            if value >> bit & 1:
                value ^= 0x107 << (bit - 8)
        self.assertEqual(_crc8(bytes((0x16, 0x07, 0x55, 0xAA))), value)


class Setup(unittest.TestCase):
    def test_init_writes_in_order(self):
        g = gauge(pack_mah=1000)
        self.assertEqual(
            g._i2c.writes,
            [(0x15, 0x0001), (0x0B, 0x19), (0x12, 1), (0x07, 0xAA55)],
        )

    def test_pack_sizes_map_to_apa(self):
        self.assertEqual(gauge(pack_mah=3000)._i2c.writes[1], (0x0B, 0x36))
        self.assertEqual(gauge()._i2c.writes[1], (0x0B, 0x10))  # 500 by default

    def test_unlisted_pack_size_raises(self):
        with self.assertRaises(ValueError):
            gauge(pack_mah=1500)


class WakeRetry(unittest.TestCase):
    def test_a_nack_on_the_first_try_is_retried(self):
        class Sleepy(FakeI2C):
            fails = 1

            def writeto_mem(self, addr, reg, data):
                if self.fails:
                    self.fails -= 1
                    raise OSError(19)
                super().writeto_mem(addr, reg, data)

        bus = Sleepy({0x09: 3900, 0x0D: 61})
        LC709203F(bus)
        self.assertEqual(bus.writes[0], (0x15, 0x0001))
        self.assertEqual(len(bus.writes), 4)

    def test_a_chip_that_never_answers_raises(self):
        class Dead(FakeI2C):
            tries = 0

            def writeto_mem(self, addr, reg, data):
                self.tries += 1
                raise OSError(19)

        bus = Dead({})
        with self.assertRaises(OSError):
            LC709203F(bus)
        self.assertEqual(bus.tries, 3)


class Decode(unittest.TestCase):
    def test_voltage_and_percent(self):
        g = gauge(3912, 61)
        self.assertEqual(g.voltage, 3.912)
        self.assertEqual(g.percent, 61)
        self.assertTrue(g.present)

    def test_percent_clamps(self):
        self.assertEqual(gauge(rsoc=130).percent, 100)

    def test_no_charging(self):
        self.assertFalse(hasattr(gauge(), "charging"))


class NoBattery(unittest.TestCase):
    def test_below_2_5_volts_reads_none(self):
        g = gauge(mv=2400)
        self.assertFalse(g.present)
        self.assertIsNone(g.voltage)
        self.assertIsNone(g.percent)

    def test_2_5_volts_is_a_battery(self):
        self.assertTrue(gauge(mv=2500).present)


class BadCrc(unittest.TestCase):
    def test_wrong_crc_raises(self):
        g = gauge()
        g._i2c.corrupt_crc = True
        with self.assertRaises(OSError):
            g.voltage
        with self.assertRaises(OSError):
            g.percent

    def test_the_check_fails_when_the_polynomial_changes(self):
        g = gauge()
        real = lc709203f._crc8
        lc709203f._crc8 = lambda data: 0
        try:
            with self.assertRaises(OSError):
                g.voltage
        finally:
            lc709203f._crc8 = real


if __name__ == "__main__":
    unittest.main()
