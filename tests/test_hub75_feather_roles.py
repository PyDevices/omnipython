# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Exercise the Feather ESP32-S3 matrix config's lazy peripheral roles."""

import importlib.util
from pathlib import Path
import sys
import unittest
from unittest import mock

import _env  # noqa: F401
from test_hub75_configs import CASES, Module, NativeMatrix, matrix_factory


CONFIG = Path("board_configs/fbdisplay/rgb_matrix_featherwing_64x32")


class FeatherRolesTest(unittest.TestCase):
    def test_roles_are_lazy_and_do_not_overlap_matrix(self):
        calls = []

        def i2c(*args, **kwargs):
            calls.append(("i2c", args, kwargs))
            return object()

        def wlan(interface):
            calls.append(("wlan", interface))
            return object()

        def ble():
            calls.append(("ble",))
            return object()

        modules = {
            "machine": Module(I2C=i2c),
            "rgbmatrix": Module(RGBMatrix=matrix_factory(NativeMatrix)),
            "network": Module(WLAN=wlan, STA_IF=42),
            "bluetooth": Module(BLE=ble),
            "bledev": None,
        }
        # The display stand-in checks its own Pin class.
        from test_hub75_configs import Pin as MatrixPin

        class FeatherPin(MatrixPin):
            OUT = 1

            def __init__(self, name, *args, **kwargs):
                super().__init__(name)
                if name == 7:
                    calls.append(("power", name, args, kwargs))

        modules["machine"].Pin = FeatherPin
        with mock.patch.dict(sys.modules, modules):
            with mock.patch.dict(sys.modules, {"board_peripherals": None}):
                sys.modules.pop("board_peripherals")
                sys.path.insert(0, str(CONFIG))
                try:
                    spec = importlib.util.spec_from_file_location("feather_matrix_config", CONFIG / "board_config.py")
                    config = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(config)
                    self.assertEqual(config.PERIPHERALS, frozenset({"i2c", "wlan", "ble"}))
                    self.assertEqual(calls, [])
                    self.assertEqual(config.matrix.pins, CASES["rgb_matrix_featherwing_64x32"])
                    bus = sys.modules["board_peripherals"].i2c()
                    self.assertIs(config.i2c, bus)
                    self.assertIs(config.i2c, bus)
                    self.assertEqual(calls[0], ("power", 7, (FeatherPin.OUT,), {"value": 1}))
                    self.assertEqual(calls[1][0:2], ("i2c", (0,)))
                    kwargs = calls[1][2]
                    self.assertEqual((kwargs["sda"].name, kwargs["scl"].name, kwargs["freq"]), (3, 4, 400000))
                    self.assertTrue({3, 4, 7}.isdisjoint(sum(config.matrix.pins, ())))
                    radio = config.wlan
                    self.assertIs(config.wlan, radio)
                    bluetooth = config.ble
                    self.assertIs(config.ble, bluetooth)
                    self.assertEqual(calls[2:], [("wlan", 42), ("ble",)])
                finally:
                    sys.path.pop(0)


if __name__ == "__main__":
    unittest.main()
