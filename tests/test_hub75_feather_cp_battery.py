# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""The Feather ESP32-S3 matrix config's CircuitPython ``battery`` role picks
the fuel gauge that answers on the I2C bus, with stand-ins for the bus and
Adafruit's libraries. Runs on CPython and the Unix CircuitPython build."""

import sys

from test_hub75_configs import Module, ROOT

PATH = "%s/cp/fbdisplay/rgb_matrix_featherwing_64x32/board_peripherals.py" % ROOT


class FakeI2C:
    def __init__(self, found):
        self.found = found
        self.locked = False

    def try_lock(self):
        self.locked = True
        return True

    def unlock(self):
        self.locked = False

    def scan(self):
        assert self.locked, "scan needs the bus locked"
        return list(self.found)


class Chip:
    cell_percent = 61.5
    cell_voltage = 3.91

    def __init__(self, i2c):
        self.i2c = i2c
        self.cell_percent = Chip.cell_percent
        self.cell_voltage = Chip.cell_voltage


class MaxChip(Chip):
    charge_rate = 12.0


def call_battery(found):
    """Load the config's board_peripherals and call ``battery()`` on a bus
    that answers at the addresses in *found*. Returns the gauge, the bus and
    what was done to the I2C_POWER pin."""
    i2c = FakeI2C(found)
    log = []

    class Output:
        def __init__(self, pin):
            log.append(("pin", pin))

        def switch_to_output(self, value):
            log.append(("power", value))

    modules = {
        "board": Module(I2C_POWER="I2C_POWER", I2C=lambda: i2c),
        "digitalio": Module(DigitalInOut=Output),
        "boarddev": Module(bind_lazy=lambda ns, mod: None),
        "adafruit_max1704x": Module(MAX17048=MaxChip),
        "adafruit_lc709203f": Module(LC709203F=Chip),
    }
    previous = {key: sys.modules.get(key) for key in modules}
    namespace = {"__name__": "board_peripherals"}
    try:
        sys.modules.update(modules)
        with open(PATH) as file:
            exec(file.read(), namespace)
        return namespace["battery"](), i2c, log
    finally:
        for key, module in previous.items():
            if module is None:
                del sys.modules[key]
            else:
                sys.modules[key] = module


def raises_runtime_error(found):
    try:
        call_battery(found)
    except RuntimeError as error:
        return str(error)
    raise AssertionError("no gauge answered at %r and battery() did not raise" % (found,))


def check():
    for found, chip, charging in (([0x36], MaxChip, True), ([0x0B], Chip, None), ([0x0B, 0x36], MaxChip, True)):
        gauge, i2c, log = call_battery(found)
        assert type(gauge._chip) is chip, (found, type(gauge._chip))
        assert gauge._chip.i2c is i2c, found
        assert (gauge.percent, gauge.voltage) == (61.5, 3.91), found
        assert getattr(gauge, "charging", None) is charging, found
        assert log == [("pin", "I2C_POWER"), ("power", True)], log
        assert not i2c.locked, found

    gauge, _, _ = call_battery([0x0B])
    assert not hasattr(gauge, "charging"), "the LC709203F can't say if it is charging"

    # No cell: below 2.5 V both read None; at 2.5 V and above they read.
    for volts, expected in ((2.49, None), (0.0, None), (2.5, 2.5)):
        Chip.cell_voltage = volts
        try:
            gauge, _, _ = call_battery([0x36])
            assert gauge.voltage == expected, volts
            assert (gauge.percent is None) == (expected is None), volts
        finally:
            Chip.cell_voltage = 3.91
    # The MAX17048 can read past 100 or below 0.
    for raw, clamped in ((104.2, 100), (-1.0, 0)):
        Chip.cell_percent = raw
        try:
            assert call_battery([0x36])[0].percent == clamped, raw
        finally:
            Chip.cell_percent = 61.5

    message = raises_runtime_error([0x20, 0x68])
    assert "0x20" in message and "0x68" in message, message
    assert "nothing" in raises_runtime_error([])


if sys.implementation.name == "cpython":
    import unittest

    class FeatherCpBatteryTest(unittest.TestCase):
        def test_battery_finds_the_chip_that_answers(self):
            check()


if __name__ == "__main__":
    check()
    print("battery stand-in passed")
