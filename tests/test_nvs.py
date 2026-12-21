# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Test storage persistence and the shared NVM layout."""

import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


def _load():
    spec = importlib.util.spec_from_file_location("nvs_test", Path(__file__).resolve().parents[1] / "lib/nvs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class NVSTest(unittest.TestCase):
    def test_file_values_and_reopen(self):
        nvs = _load()
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "store")
            store = nvs.NVS("test", path=path)
            with self.assertRaises(OSError):
                store.get_i32("missing")
            store.set_i32("min", -2147483648)
            store.set_blob("blob", b"abc")
            store.commit()
            reopened = nvs.NVS("test", path=path)
            self.assertEqual(reopened.get_i32("min"), -2147483648)
            buf = bytearray(3)
            self.assertEqual(reopened.get_blob("blob", buf), 3)
            self.assertEqual(buf, b"abc")
            with self.assertRaises(OSError):
                reopened.get_blob("blob", bytearray(2))
            with self.assertRaises(ValueError):
                reopened.set_i32("bad", 2147483648)
            reopened.erase_key("min")
            reopened.commit()
            with self.assertRaises(OSError):
                nvs.NVS("test", path=path).get_i32("min")

    def test_desktop_default_path_is_writable(self):
        nvs = _load()
        with tempfile.TemporaryDirectory() as tmp:
            old_cwd = os.getcwd()
            os.chdir(tmp)
            try:
                store = nvs.NVS("desktop_test")
                store.set_i32("k", 7)
                store.commit()
                self.assertEqual(nvs.NVS("desktop_test").get_i32("k"), 7)
                self.assertTrue((Path(tmp) / ".nvs_desktop_test.bin").is_file())
            finally:
                os.chdir(old_cwd)

    def test_nvm_offset_capacity_and_concurrent_namespaces(self):
        nvs = _load()
        memory = bytearray([0x55] * 128)
        impl = types.SimpleNamespace(name="circuitpython")
        with patch.object(sys, "implementation", impl), patch.dict(sys.modules, {"microcontroller": types.SimpleNamespace(nvm=memory)}):
            first = nvs.NVS("a")
            second = nvs.NVS("b")
            first.set_i32("x", 1)
            second.set_i32("y", 2)
            first.commit()
            second.commit()
            self.assertEqual(nvs.NVS("a").get_i32("x"), 1)
            self.assertEqual(nvs.NVS("b").get_i32("y"), 2)
            self.assertEqual(memory[:64], bytes([0x55] * 64))
            second.set_blob("large", bytes(100))
            with self.assertRaises(OSError):
                second.commit()

    def test_existing_wifi_record_is_not_overwritten(self):
        nvs = _load()
        memory = bytearray(128)
        memory[:6] = b"WSU1" + (70).to_bytes(2, "little")
        impl = types.SimpleNamespace(name="circuitpython")
        with patch.object(sys, "implementation", impl), patch.dict(sys.modules, {"microcontroller": types.SimpleNamespace(nvm=memory)}):
            store = nvs.NVS("test")
            store.set_i32("x", 1)
            before = bytes(memory)
            with self.assertRaisesRegex(OSError, "overlaps"):
                store.commit()
            self.assertEqual(bytes(memory), before)


if __name__ == "__main__":
    unittest.main()
