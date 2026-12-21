# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Test storage persistence and the shared NVM layout."""

import importlib.util
from pathlib import Path
import sys
import types
from unittest.mock import patch

import pytest


def load():
    spec = importlib.util.spec_from_file_location("nvs_test", Path(__file__).resolve().parents[1] / "lib/nvs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_file_values_and_reopen(tmp_path):
    nvs = load()
    path = str(tmp_path / "store")
    store = nvs.NVS("test", path=path)
    with pytest.raises(OSError):
        store.get_i32("missing")
    store.set_i32("min", -2147483648)
    store.set_blob("blob", b"abc")
    store.commit()
    reopened = nvs.NVS("test", path=path)
    assert reopened.get_i32("min") == -2147483648
    buf = bytearray(3)
    assert reopened.get_blob("blob", buf) == 3
    assert buf == b"abc"
    with pytest.raises(OSError):
        reopened.get_blob("blob", bytearray(2))
    with pytest.raises(ValueError):
        reopened.set_i32("bad", 2147483648)
    reopened.erase_key("min")
    reopened.commit()
    with pytest.raises(OSError):
        nvs.NVS("test", path=path).get_i32("min")


def test_nvm_offset_capacity_and_concurrent_namespaces():
    nvs = load()
    memory = bytearray([0x55] * 128)
    impl = types.SimpleNamespace(name="circuitpython")
    with patch.object(sys, "implementation", impl), patch.dict(sys.modules, {"microcontroller": types.SimpleNamespace(nvm=memory)}):
        first = nvs.NVS("a")
        second = nvs.NVS("b")
        first.set_i32("x", 1)
        second.set_i32("y", 2)
        first.commit()
        second.commit()
        assert nvs.NVS("a").get_i32("x") == 1
        assert nvs.NVS("b").get_i32("y") == 2
        assert memory[:64] == bytes([0x55] * 64)
        second.set_blob("large", bytes(100))
        with pytest.raises(OSError):
            second.commit()


def test_existing_wifi_record_is_not_overwritten():
    nvs = load()
    memory = bytearray(128)
    memory[:6] = b"WSU1" + (70).to_bytes(2, "little")
    impl = types.SimpleNamespace(name="circuitpython")
    with patch.object(sys, "implementation", impl), patch.dict(sys.modules, {"microcontroller": types.SimpleNamespace(nvm=memory)}):
        store = nvs.NVS("test")
        store.set_i32("x", 1)
        before = bytes(memory)
        with pytest.raises(OSError, match="overlaps"):
            store.commit()
        assert bytes(memory) == before
