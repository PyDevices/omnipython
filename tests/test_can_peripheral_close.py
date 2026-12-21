# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""The ESP32-S3 touch LCD boards' can() closes the bus when the USB-to-CAN switch fails."""

import importlib.util
import sys
import types
import unittest
from unittest import mock

import _env  # noqa: F401

CONFIGS = (
    ("board_configs/fbdisplay/esp32-s3-touch-lcd-7", False),
    ("board_configs/fbdisplay/esp32-s3-touch-lcd-4_3", False),
    ("board_configs/cp/fbdisplay/esp32-s3-touch-lcd-7", True),
    ("board_configs/cp/fbdisplay/esp32-s3-touch-lcd-4_3", True),
)


class FakeBus:
    """One controller: opening it a second time while it is open fails."""

    def __init__(self):
        self.is_open = False
        self.events = []

    def open(self, tx, rx, baudrate=500_000, **kwargs):
        if self.is_open:
            raise RuntimeError("All CAN peripherals are in use")
        self.is_open = True
        self.events.append("open")
        bus = mock.Mock()
        bus.deinit.side_effect = lambda: self._close()
        return bus

    def _close(self):
        self.is_open = False
        self.events.append("deinit")


class ExpanderWrite(Exception):
    pass


class CanClosesOnSwitchErrorTest(unittest.TestCase):
    def load(self, folder, circuitpython):
        """The config's board_peripherals with fakes in sys.modules until the test ends."""
        self.controller = FakeBus()
        self.expander = mock.Mock()
        modules = {
            "canbus": types.SimpleNamespace(open=self.controller.open),
            "boarddev": mock.Mock(),
            "board": mock.Mock(),
            "board_config": types.SimpleNamespace(io_expander=self.expander),
        }
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        path = _env.ROOT / folder / "board_peripherals.py"
        spec = importlib.util.spec_from_file_location("_can_close_under_test", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if circuitpython:
            module._expander = self.expander
        return module

    def test_a_failed_switch_closes_the_bus_and_raises(self):
        for folder, cp in CONFIGS:
            with self.subTest(folder=folder):
                module = self.load(folder, cp)
                failure = ExpanderWrite("i2c nack")
                self.expander.digital_write.side_effect = failure
                with self.assertRaises(ExpanderWrite) as caught:
                    module.can()
                self.assertIs(caught.exception, failure)
                self.assertEqual(self.controller.events, ["open", "deinit"])

    def test_the_second_call_works(self):
        for folder, cp in CONFIGS:
            with self.subTest(folder=folder):
                module = self.load(folder, cp)
                self.expander.digital_write.side_effect = [ExpanderWrite("i2c nack"), None]
                with self.assertRaises(ExpanderWrite):
                    module.can()
                self.assertIsNotNone(module.can())
                self.assertTrue(self.controller.is_open)

    def test_a_failed_open_leaves_the_connector_on_usb(self):
        for folder, cp in CONFIGS:
            with self.subTest(folder=folder):
                module = self.load(folder, cp)
                self.controller.is_open = True
                with self.assertRaisesRegex(RuntimeError, "in use"):
                    module.can()
                self.expander.digital_write.assert_not_called()


if __name__ == "__main__":
    unittest.main()
