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
    @classmethod
    def setUpClass(cls):
        print("Testing FeatherWing config %s and driver %s" % (
            Path(os.environ.get("FEATHERWING_CONFIG_SOURCE", _CONFIG)).resolve(),
            _ROOT / "drivers/touch/stmpe610.py",
        ), flush=True)

    def run_config(self, firmware, *, fail_version=False, first_id_high=0x08, fail_transfer=None, touch_bytes=()):
        events = []
        self.events = events
        levels = {}
        self.levels = levels
        fifo = list(touch_bytes)
        id_high = first_id_high

        def check_transfer(kind):
            if fail_transfer == kind:
                raise OSError("SPI transfer failed")

        def value_at(register):
            nonlocal id_high
            if fail_version:
                return 0
            if register == 0:
                value = id_high
                id_high = 0x08
                return value
            if register == 0x57:
                return fifo.pop(0)
            if register == 0x40:
                return 0x80 if fifo else 0
            if register == 0x4B:
                return 0 if fifo else 0x20
            return 0x11 if register == 1 else 0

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
                check_transfer("write")

            def readinto(self, data):
                assert levels[38] == 0
                events.append(("read", self.request))
                check_transfer("read")
                data[0] = value_at(self.request & 0x7F)

        class BlockingBus:
            def __init__(self, **kwargs):
                self.config = kwargs
                events.append(("display", kwargs))

            def deinit(self):
                events.append(("deinit",))

        class PrivateBus(BlockingBus):
            def _attach_stmpe610(self, cs, rate):
                raise AssertionError("private SPI transport selected")

            def _stmpe610_transfer(self, register, data):
                raise AssertionError("private SPI transport selected")

        class Device:
            def __init__(self, bus):
                self.bus = bus

            def write(self, data):
                events.append(("device_write", bytes(data)))
                check_transfer("write")

            def write_readinto(self, outgoing, incoming):
                assert len(outgoing) == len(incoming)
                assert outgoing[0] & 0x80 and not any(outgoing[1:])
                events.append(("device_read", bytes(outgoing)))
                check_transfer("read")
                incoming[0] = 0xEE  # The byte read while the command is clocked out.
                incoming[1] = value_at(outgoing[0] & 0x7F)

        class DMABus(BlockingBus):
            def device(self, cs, *, baudrate, polarity=0, phase=0):
                events.append(("device", cs, baudrate, polarity, phase))
                check_transfer("attach")
                return Device(self)

        buses = {"public": DMABus, "private": PrivateBus, "legacy": BlockingBus}

        def ili9341(bus, **kwargs):
            events.append(("panel", kwargs))
            return kwargs

        spec = importlib.util.spec_from_file_location("stmpe610", _ROOT / "drivers/touch/stmpe610.py")
        driver = importlib.util.module_from_spec(spec)
        fakes = {
            "machine": SimpleNamespace(Pin=Pin, SPI=SPI),
            "time": SimpleNamespace(sleep_ms=lambda ms: None),
            "spibus": SimpleNamespace(SPIBus=buses[firmware]),
            "stmpe610": driver,
            "ili9341": SimpleNamespace(ILI9341=ili9341),
            "board_peripherals": SimpleNamespace(PERIPHERALS={}, load_peripherals=lambda namespace: None),
        }
        source = Path(os.environ.get("FEATHERWING_CONFIG_SOURCE", _CONFIG)).resolve()
        with patch.dict(sys.modules, fakes):
            spec.loader.exec_module(driver)
            namespace = runpy.run_path(str(source))
            expected = ((0, 0),) if touch_bytes else ()
            self.assertEqual(namespace["touch_read"](), expected)
        return namespace, levels

    def test_dma_uses_one_host_and_swaps_in_bus(self):
        config, levels = self.run_config("public")
        self.assertIs(config["_shared_dma"], True)
        bus = config["display_bus"]
        self.assertIs(config["touch_spi"].bus, bus)
        self.assertEqual(bus.config, dict(id=1, baudrate=24_000_000, sck=36,
                                         mosi=35, miso=37, command=3,
                                         chip_select=1, dma=32768, swap_bytes=True))
        self.assertIs(config["display_drv"]["reverse_bytes_in_word"], False)
        self.assertEqual(self.events[1:4], [
            ("device", 38, 1_000_000, 0, 1),
            ("device_read", bytes((0x80, 0))),
            ("device_read", bytes((0x81, 0))),
        ])
        first_write = ("device_write", bytes((3, 2)))
        self.assertEqual(self.events[4], first_write)
        self.assertIn(("device_read", bytes((0xC0, 0))), self.events)
        self.assertIn(("device_read", bytes((0xCB, 0))), self.events)
        self.assertFalse(levels)
        self.assertFalse(any(event[0] in ("machine", "init") for event in self.events))

    def test_older_firmware_uses_machine_spi_and_driver_swap(self):
        for firmware in ("legacy", "private"):
            with self.subTest(firmware=firmware):
                config, levels = self.run_config(firmware)
                options = config["display_bus"].config
                self.assertEqual(options["miso"], 37)
                self.assertNotIn("dma", options)
                self.assertNotIn("swap_bytes", options)
                self.assertIs(config["display_drv"]["reverse_bytes_in_word"], True)
                self.assertIn(("machine", 1, (36, 35, 37)), self.events)
                self.assertIn(("init", dict(baudrate=1_000_000, polarity=0, phase=1)), self.events)
                self.assertEqual(levels[38], 1)
                read = self.events.index(("read", 0x80))
                self.assertEqual(self.events[read - 2:read + 2], [
                    ("pin", 38, 0), ("write", bytes((0x80,))),
                    ("read", 0x80), ("pin", 38, 1),
                ])

    def test_touch_sample_uses_the_same_fifo_register_on_both_transports(self):
        # Raw x=3919 and y=143 map to the calibrated origin.
        for firmware in ("public", "legacy"):
            with self.subTest(firmware=firmware):
                self.run_config(firmware, touch_bytes=(0xF4, 0xF0, 0x8F, 0x28))
                read = ("device_read", bytes((0xD7, 0))) if firmware == "public" else ("read", 0xD7)
                self.assertEqual(self.events.count(read), 4)

    def test_failed_touch_probe_releases_display_bus(self):
        with self.assertRaisesRegex(RuntimeError, "STMPE610 not found \\(version 0x0000\\)"):
            self.run_config("public", fail_version=True)
        self.assertEqual(self.events.count(("device_read", bytes((0x80, 0)))), 2)
        self.assertFalse(any(event[0] == "device_write" for event in self.events))
        self.assertEqual(self.events[-1], ("deinit",))
        self.assertFalse(any(event[0] == "panel" for event in self.events))

    def test_dma_reads_id_again_after_a_bad_first_reply(self):
        self.run_config("public", first_id_high=0x80)
        self.assertEqual(self.events[2:6], [
            ("device_read", bytes((0x80, 0))),
            ("device_read", bytes((0x81, 0))),
            ("device_read", bytes((0x80, 0))),
            ("device_read", bytes((0x81, 0))),
        ])

    def test_failed_transfer_releases_display_bus_and_legacy_select(self):
        for firmware, transfers in (
            ("public", ("attach", "read", "write")),
            ("legacy", ("read", "write")),
        ):
            for transfer in transfers:
                with self.subTest(firmware=firmware, transfer=transfer):
                    with self.assertRaisesRegex(OSError, "SPI transfer failed"):
                        self.run_config(firmware, fail_transfer=transfer)
                    self.assertEqual(self.events[-1], ("deinit",))
                    if firmware == "legacy":
                        self.assertEqual(self.events[-2], ("pin", 38, 1))
                    else:
                        self.assertFalse(self.levels)
                    self.run_config(firmware)


if __name__ == "__main__":
    unittest.main()
