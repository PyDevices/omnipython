# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Import the FeatherS3 HX8357 config with both SPI transports."""

import importlib.util
import os
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


_ROOT = Path(__file__).resolve().parents[1]
_CONFIG = _ROOT / "board_configs/busdisplay/spi/pitft_hx8357_featherwing_on_feathers3/board_config.py"


class FeatherWingTest(unittest.TestCase):
    def run_config(self, shared, fail_version=False, events=None):
        if events is None:
            events = []
        self.events = events
        levels = {}

        def value_at(register):
            if fail_version:
                return 0
            return {0: 0x08, 1: 0x11, 0x40: 0, 0x4B: 0x20}.get(register, 0)

        class Pin:
            OUT = 1

            def __init__(self, number, mode=None, value=None):
                self.number = number
                if value is not None:
                    self(value)

            def __call__(self, value):
                levels[self.number] = value
                events.append(("pin", self.number, value))

        class SPI:
            def __init__(self, host, **kwargs):
                events.append(("machine", host, tuple(kwargs[k].number for k in ("sck", "mosi", "miso"))))

            def init(self, **kwargs):
                events.append(("init", kwargs))

            def write(self, data):
                assert levels[38] == 0
                self.request = data[0]
                events.append(("write", bytes(data)))

            def readinto(self, data):
                assert levels[38] == 0
                data[0] = value_at(self.request & 0x7F)
                events.append(("read", self.request))

        class BlockingBus:
            def __init__(self, **kwargs):
                self.config = kwargs
                events.append(("display", kwargs))

            def deinit(self):
                events.append(("deinit",))

        class DMABus(BlockingBus):
            def _attach_stmpe610(self, cs, rate):
                events.append(("attach", cs, rate))

            def _stmpe610_transfer(self, register, data):
                events.append(("transfer", register, data if isinstance(data, int) else len(data)))
                if not isinstance(data, int):
                    data[0] = value_at(register & 0x7F)

        def ili9341(bus, **kwargs):
            events.append(("panel", kwargs))
            return kwargs

        spec = importlib.util.spec_from_file_location("stmpe610", _ROOT / "drivers/touch/stmpe610.py")
        driver = importlib.util.module_from_spec(spec)
        fakes = {
            "machine": SimpleNamespace(Pin=Pin, SPI=SPI),
            "time": SimpleNamespace(sleep_ms=lambda ms: None),
            "spibus": SimpleNamespace(SPIBus=DMABus if shared else BlockingBus),
            "stmpe610": driver,
            "ili9341": SimpleNamespace(ILI9341=ili9341),
            "board_peripherals": SimpleNamespace(PERIPHERALS={}, load_peripherals=lambda namespace: None),
        }
        with patch.dict(sys.modules, fakes):
            spec.loader.exec_module(driver)
            namespace = runpy.run_path(os.environ.get("FEATHERWING_CONFIG_SOURCE", str(_CONFIG)))
            self.assertEqual(namespace["touch_read"](), ())
        return namespace, levels

    def test_dma_uses_one_host_and_swaps_in_bus(self):
        config, levels = self.run_config(shared=True)
        bus = config["display_bus"]
        self.assertIs(config["touch_spi"], bus)
        self.assertEqual(bus.config, dict(id=1, baudrate=24_000_000, sck=36,
                                         mosi=35, miso=37, command=3,
                                         chip_select=1, dma=32768, swap_bytes=True))
        self.assertIs(config["display_drv"]["reverse_bytes_in_word"], False)
        self.assertEqual(self.events[1:4], [
            ("attach", 38, 1_000_000), ("transfer", 0, 1), ("transfer", 1, 1)
        ])
        self.assertIn(("transfer", 3, 2), self.events)
        self.assertFalse(levels)
        self.assertFalse(any(event[0] in ("machine", "init") for event in self.events))

    def test_older_firmware_uses_machine_spi_and_driver_swap(self):
        config, levels = self.run_config(shared=False)
        options = config["display_bus"].config
        self.assertEqual(options["miso"], 37)
        self.assertNotIn("dma", options)
        self.assertNotIn("swap_bytes", options)
        self.assertIs(config["display_drv"]["reverse_bytes_in_word"], True)
        self.assertIn(("machine", 1, (36, 35, 37)), self.events)
        self.assertIn(("init", dict(baudrate=1_000_000, polarity=0, phase=1)), self.events)
        self.assertEqual(levels[38], 1)
        self.assertIn(("read", 0x80), self.events)

    def test_failed_touch_probe_releases_display_bus(self):
        events = []
        with self.assertRaisesRegex(RuntimeError, "STMPE610 not found"):
            self.run_config(shared=True, fail_version=True, events=events)
        self.assertEqual(events[-1], ("deinit",))
        self.assertFalse(any(event[0] == "panel" for event in events))


if __name__ == "__main__":
    unittest.main()
