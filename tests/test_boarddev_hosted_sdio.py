# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check how ESP32-P4 board configs save their ESP-Hosted SDIO wiring."""

import errno
import importlib.util
import sys
import unittest
from types import MappingProxyType, SimpleNamespace
from unittest import mock

import _env
import boarddev

_EYE_CONFIG = {"slot": 1, "clk": 28, "cmd": 27, "d0": 29, "d1": 30, "d2": 31, "d3": 32, "reset": 9}
_EYE_BLOB = bytes((1, 28, 27, 29, 30, 31, 32, 9))
_KEY = "hosted_sdio"
_NVS_NOT_FOUND = -0x1102
_NVS_INVALID_HANDLE = -0x1107
_NVS_INVALID_LENGTH = -0x110C


class HostedSdioTests(unittest.TestCase):
    def setUp(self):
        self.values = {}
        self.nvs = mock.Mock()
        self.nvs.get_i32.side_effect = self.get_i32
        self.nvs.set_i32.side_effect = self.values.__setitem__
        self.nvs.get_blob.side_effect = self.get_blob
        self.nvs.set_blob.side_effect = self.values.__setitem__
        self.nvs.erase_key.side_effect = self.erase_key
        self.esp32 = SimpleNamespace(NVS=mock.Mock(return_value=self.nvs))
        self.enterContext(mock.patch.dict(sys.modules, {"esp32": self.esp32}))

    def get_i32(self, key):
        if key not in self.values:
            raise OSError(_NVS_NOT_FOUND, "ESP_ERR_NVS_NOT_FOUND")
        return self.values[key]

    def get_blob(self, key, buf):
        if key not in self.values:
            raise OSError(_NVS_NOT_FOUND, "ESP_ERR_NVS_NOT_FOUND")
        if len(self.values[key]) > len(buf):
            raise OSError(_NVS_INVALID_LENGTH, "ESP_ERR_NVS_INVALID_LENGTH")
        value = self.values[key]
        buf[: len(value)] = value
        return len(value)

    def erase_key(self, key):
        if key not in self.values:
            raise OSError(_NVS_NOT_FOUND, "ESP_ERR_NVS_NOT_FOUND")
        del self.values[key]

    def runtime(self, implementation="micropython", platform="esp32"):
        self.enterContext(mock.patch.object(sys.implementation, "name", implementation))
        self.enterContext(mock.patch.object(sys, "platform", platform))

    def test_writes_eye_blob_once(self):
        self.runtime()
        mod = SimpleNamespace(HOSTED_SDIO=MappingProxyType(_EYE_CONFIG))
        boarddev.configure_hosted_sdio(mod)
        boarddev.configure_hosted_sdio(mod)
        self.assertEqual(self.esp32.NVS.call_args_list, [mock.call("omnipython")] * 2)
        self.nvs.set_blob.assert_called_once_with(_KEY, _EYE_BLOB)
        self.nvs.commit.assert_called_once_with()

    def test_replaces_different_or_wrong_length_blob(self):
        self.runtime()
        mod = SimpleNamespace(HOSTED_SDIO=dict(_EYE_CONFIG, slot=0, clk=54, reset=0))
        value = bytes((0, 54, 27, 29, 30, 31, 32, 0))
        for old_value in (_EYE_BLOB, value[:-1], value + b"\0"):
            with self.subTest(old_value=old_value):
                self.values[_KEY] = old_value
                self.nvs.reset_mock()
                boarddev.configure_hosted_sdio(mod)
                self.nvs.set_blob.assert_called_once_with(_KEY, value)
                self.nvs.commit.assert_called_once_with()

    def test_default_erases_existing_key_and_skips_commit_when_missing(self):
        self.runtime()
        self.values[_KEY] = _EYE_BLOB
        mod = SimpleNamespace(HOSTED_SDIO="default")
        boarddev.configure_hosted_sdio(mod)
        self.assertNotIn(_KEY, self.values)
        boarddev.configure_hosted_sdio(mod)
        self.assertEqual(self.nvs.erase_key.call_args_list, [mock.call(_KEY)] * 2)
        self.nvs.set_blob.assert_not_called()
        self.nvs.commit.assert_called_once_with()

    def test_erase_propagates_unexpected_nvs_errors(self):
        self.runtime()
        mod = SimpleNamespace(HOSTED_SDIO="default")
        for code in (_NVS_INVALID_HANDLE, errno.EIO, errno.ETIMEDOUT):
            with self.subTest(code=code):
                self.nvs.reset_mock()
                self.nvs.erase_key.side_effect = OSError(code, "nvs error")
                with self.assertRaises(OSError) as ctx:
                    boarddev.configure_hosted_sdio(mod)
                self.assertEqual(ctx.exception.args[0], code)
                self.nvs.set_blob.assert_not_called()
                self.nvs.commit.assert_not_called()

    def test_read_propagates_unexpected_nvs_errors_without_writing(self):
        self.runtime()
        mod = SimpleNamespace(HOSTED_SDIO=_EYE_CONFIG)
        for code in (_NVS_INVALID_HANDLE, errno.EIO, errno.ETIMEDOUT):
            with self.subTest(code=code):
                self.nvs.reset_mock()
                self.nvs.get_blob.side_effect = OSError(code, "nvs error")
                with self.assertRaises(OSError) as ctx:
                    boarddev.configure_hosted_sdio(mod)
                self.assertEqual(ctx.exception.args[0], code)
                self.nvs.set_blob.assert_not_called()
                self.nvs.commit.assert_not_called()

    def test_rejects_invalid_config_before_touching_nvs(self):
        self.runtime()
        missing_key = dict(_EYE_CONFIG)
        del missing_key["reset"]
        for cfg in (
            "unknown",
            list(_EYE_CONFIG),
            missing_key,
            dict(_EYE_CONFIG, extra=33),
            dict(_EYE_CONFIG, slot=2),
            dict(_EYE_CONFIG, slot=True),
            dict(_EYE_CONFIG, slot=1.0),
            dict(_EYE_CONFIG, clk=-1),
            dict(_EYE_CONFIG, clk=55),
            dict(_EYE_CONFIG, clk=False),
            dict(_EYE_CONFIG, clk=28.0),
            dict(_EYE_CONFIG, clk=_EYE_CONFIG["cmd"]),
        ):
            with self.subTest(cfg=cfg), self.assertRaises(ValueError):
                boarddev.configure_hosted_sdio(SimpleNamespace(HOSTED_SDIO=cfg))
        self.esp32.NVS.assert_not_called()

    def test_ignores_config_outside_esp32_micropython(self):
        mod = SimpleNamespace(HOSTED_SDIO=_EYE_CONFIG)
        for implementation, platform in (("cpython", "esp32"), ("micropython", "rp2")):
            with (
                self.subTest(implementation=implementation, platform=platform),
                mock.patch.object(sys.implementation, "name", implementation),
                mock.patch.object(sys, "platform", platform),
            ):
                boarddev.configure_hosted_sdio(mod)
        self.esp32.NVS.assert_not_called()

    def test_no_declaration_leaves_saved_config_alone(self):
        self.runtime()
        boarddev.configure_hosted_sdio(SimpleNamespace())
        self.esp32.NVS.assert_not_called()

    def test_eye_load_peripherals_saves_both_routes_and_keeps_roles_lazy(self):
        path = _env.ROOT / "board_configs/busdisplay/spi/esp32-p4x-eye/board_peripherals.py"
        spec = importlib.util.spec_from_file_location("eye_peripherals_under_test", path)
        bp = importlib.util.module_from_spec(spec)
        self.enterContext(mock.patch.dict(sys.modules, {spec.name: bp, "machine": SimpleNamespace()}))
        spec.loader.exec_module(bp)
        for name in bp.PERIPHERALS:
            setattr(bp, name, mock.Mock(side_effect=AssertionError("eager role: " + name)))
        self.runtime()

        for _ in range(2):
            ns = {}
            bp.load_peripherals(ns)
            self.assertTrue(bp.PERIPHERALS.isdisjoint(ns))
            self.assertTrue(bp.PERIPHERALS.issubset(ns["__dir__"]()))
        self.nvs.set_i32.assert_called_once_with("usb_mode", 0)
        self.nvs.set_blob.assert_called_once_with(_KEY, _EYE_BLOB)
        self.assertEqual(self.nvs.commit.call_count, 2)
