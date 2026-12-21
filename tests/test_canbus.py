# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""canbus.open: what it opens, and which error names which missing part."""

import types
import unittest
from unittest import mock

import _env  # noqa: F401

from bus import canbus  # noqa: E402


class OpenTest(unittest.TestCase):
    def open_on(self, interpreter, modules, **kwargs):
        with mock.patch.object(canbus.sys, "implementation", types.SimpleNamespace(name=interpreter)):
            with mock.patch.dict("sys.modules", modules):
                return canbus.open(20, 19, **kwargs)

    def test_micropython_hands_canio_the_gpio_numbers(self):
        canio = mock.Mock()
        self.open_on("micropython", {"machine": mock.Mock(), "canio": canio}, loopback=True)
        self.assertEqual(canio.CAN.call_args.args, (20, 19))
        self.assertTrue(canio.CAN.call_args.kwargs["loopback"])

    def test_circuitpython_hands_canio_pin_objects(self):
        canio, controller = mock.Mock(), mock.Mock()
        self.open_on("circuitpython", {"microcontroller": controller, "canio": canio})
        self.assertEqual(canio.CAN.call_args.args, (controller.pin.GPIO20, controller.pin.GPIO19))

    def test_firmware_without_a_controller(self):
        with self.assertRaisesRegex(NotImplementedError, "machine.CAN"):
            self.open_on("micropython", {"machine": types.ModuleType("machine"), "canio": mock.Mock()})
        with self.assertRaisesRegex(NotImplementedError, "canio"):
            self.open_on("circuitpython", {"canio": None})

    def test_a_missing_canio_file_is_an_import_error(self):
        with self.assertRaises(ImportError):
            self.open_on("micropython", {"machine": mock.Mock(), "canio": None})


if __name__ == "__main__":
    unittest.main()
