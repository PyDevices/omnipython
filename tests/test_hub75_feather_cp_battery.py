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
    for found, chip, charging in (([0x36], MaxChip, True), ([0x0B], Chip, False), ([0x0B, 0x36], MaxChip, True)):
        gauge, i2c, log = call_battery(found)
        assert type(gauge._chip) is chip, (found, type(gauge._chip))
        assert gauge._chip.i2c is i2c, found
        assert (gauge.percent, gauge.voltage, gauge.charging) == (61.5, 3.91, charging), found
        assert log == [("pin", "I2C_POWER"), ("power", True)], log
        assert not i2c.locked, found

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
