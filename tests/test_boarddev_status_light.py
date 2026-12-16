# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check what importing a board does to the status light and its pins."""

import gc
import importlib.util
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import weakref

import _env
import boarddev


class StatusLightTests(unittest.TestCase):
    def setUp(self):
        self.events = events = []
        self.refs = refs = []
        self.bp = SimpleNamespace(PERIPHERALS={"pixels"}, pixels=self.fail)

        class Pin:
            OUT = "out"

            def __init__(self, name, mode=None, value=None):
                self.name = name
                events.append(("pin", name, mode, value))
                refs.append(weakref.ref(self))

        class NeoPixel:
            def __init__(self, pin, count):
                self.pin = pin
                events.append(("pixel", pin.name, count))
                refs.append(weakref.ref(self))

            def __setitem__(self, index, rgb):
                events.append(("set", index, rgb))

            def write(self):
                events.append(("write",))

        class PWM:
            def __init__(self, pin, *, freq, duty_u16):
                events.append(("pwm", pin.name, freq, duty_u16))
                refs.append(weakref.ref(self))

            def duty_u16(self):
                pass

        class DigitalInOut:
            def __init__(self, pin):
                events.append(("claim", pin))
                refs.append(weakref.ref(self))

            def switch_to_output(self, value):
                events.append(("output", value))

            def deinit(self):
                events.append(("release",))

        def write(data, raw):
            self.assertIs(data, refs[-1]())
            events.append(("grb", bytes(raw)))

        self.machine = SimpleNamespace(Pin=Pin, PWM=PWM)
        self.writer = SimpleNamespace(neopixel_write=write)
        self.enterContext(patch.dict(sys.modules, {
            "machine": self.machine,
            "neopixel": SimpleNamespace(NeoPixel=NeoPixel),
            "board": SimpleNamespace(NEOPIXEL=5, POWER=8),
            "digitalio": SimpleNamespace(DigitalInOut=DigitalInOut),
            "neopixel_write": self.writer,
        }))
        self.enterContext(patch.object(sys, "platform", "esp32"))
        self.enterContext(patch.object(sys.implementation, "name", "micropython"))
        self.enterContext(patch.dict(boarddev._overrides, clear=True))
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("OMNIPYTHON_STATUS_LIGHT", None)

    def bind(self, **light):
        if light:
            self.bp.STATUS_LIGHT = light
        ns = {}
        boarddev.bind_lazy(ns, self.bp)
        self.assertNotIn("pixels", ns)
        self.assertIn("pixels", ns["__dir__"]())
        return ns

    def assert_released(self):
        gc.collect()
        self.assertTrue(self.refs)
        self.assertTrue(all(ref() is None for ref in self.refs))

    def test_pixel_power_then_one_write_even_when_bound_twice(self):
        self.bind(kind="neopixel", pin=5, power=8)
        self.bind()
        self.assertEqual(self.events, [
            ("pin", 8, "out", 1), ("pin", 5, "out", None),
            ("pixel", 5, 1), ("set", 0, (6, 0, 10)), ("write",),
        ])
        self.assert_released()

    def test_direct_import_then_load_peripherals_preserves_user_colour(self):
        path = _env.ROOT / "board_configs/nodisplay/qtpy_esp32_pico/board_peripherals.py"
        spec = importlib.util.spec_from_file_location("board_peripherals", path)
        bp = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = bp
        spec.loader.exec_module(bp)
        self.assertEqual(self.events[-1], ("write",))
        self.assert_released()
        self.events.clear()
        bp.load_peripherals({})
        self.assertEqual(self.events, [])

    def test_pwm_half_duty(self):
        self.bind(kind="led", pin=27)
        self.assertEqual(self.events[-1], ("pwm", 27, 1000, 32768))
        self.assert_released()

    def test_legacy_pwm_duty(self):
        def pwm(pin, *, freq, duty):
            self.events.append(("pwm", pin.name, freq, duty))

        self.machine.PWM = pwm
        self.bind(kind="led", pin="LED")
        self.assertEqual(self.events[-1], ("pwm", "LED", 1000, 512))

    def test_circuitpython_plain_led_leaves_both_pins_free(self):
        sys.implementation.name = "circuitpython"
        self.bind(kind="led", pin="LED", power=8)
        self.assertEqual(self.events, [])

    def test_circuitpython_writes_grb_then_releases_pin(self):
        sys.implementation.name = "circuitpython"
        self.bind(kind="neopixel", pin="NEOPIXEL")
        self.assertEqual(self.events, [
            ("claim", 5), ("output", False), ("grb", b"\x00\x06\x0a"), ("release",),
        ])
        self.assert_released()

    def test_circuitpython_pixel_behind_power_pin_is_left_alone(self):
        sys.implementation.name = "circuitpython"
        self.bind(kind="neopixel", pin="NEOPIXEL", power="POWER")
        self.assertEqual(self.events, [])

    def test_failed_write_releases_pin_logs_quietly_and_still_binds(self):
        sys.implementation.name = "circuitpython"
        error = OSError("write failed")
        with patch.object(self.writer, "neopixel_write", side_effect=error), patch.object(boarddev, "log") as log:
            ns = self.bind(kind="neopixel", pin="NEOPIXEL")
            self.assertEqual(self.events[-1], ("release",))
            log.assert_called_once()
            self.assertIs(log.call_args.args[2], error)
            self.assertIn("'NEOPIXEL'", log.call_args.args[1])
            self.assertFalse(log.call_args.kwargs.get("quiet", False))
        self.bp.pixels = lambda: "user pixel"
        self.assertEqual(ns["__getattr__"]("pixels"), "user pixel")

    def test_opt_out_before_first_import(self):
        boarddev.env_set("OMNIPYTHON_STATUS_LIGHT", "off")
        self.bp.STATUS_LIGHT = boarddev.status_light({"kind": "neopixel", "pin": 5, "power": 8})
        boarddev.env_set("OMNIPYTHON_STATUS_LIGHT", "on")
        self.bind()
        self.assertEqual(self.events, [])

    def test_no_declaration(self):
        self.bind()
        self.assertEqual(self.events, [])

    def test_desktop_and_browser_are_silent_missing_driver_is_quiet(self):
        with patch.object(boarddev, "log") as log:
            for platform in ("linux", "webassembly"):
                with patch.object(sys, "platform", platform):
                    self.bind(kind="neopixel", pin=5, power=8)
            log.assert_not_called()
            for module in ("machine", "neopixel"):
                with patch.dict(sys.modules, {module: None}):
                    self.bind(kind="neopixel", pin=5, power=8)
            self.assertEqual(log.call_count, 2)
            for call in log.call_args_list:
                self.assertIsInstance(call.args[2], ImportError)
                self.assertTrue(call.kwargs["quiet"])
        self.assertEqual(self.events, [])

    def test_bad_pin_prints_one_line_and_board_still_loads(self):
        import io
        from contextlib import redirect_stdout

        out = io.StringIO()
        with patch.object(self.machine, "Pin", side_effect=ValueError("invalid pin")), redirect_stdout(out):
            ns = self.bind(kind="led", pin=99)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("pin 99", lines[0])
        self.bp.pixels = lambda: "user pixel"
        self.assertEqual(ns["__getattr__"]("pixels"), "user pixel")
