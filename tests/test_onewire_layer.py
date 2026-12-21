# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Exercise the CircuitPython 1-Wire adapter with a simulated bus."""

import importlib.util
from pathlib import Path
import sys
import types
from unittest.mock import patch

import pytest


class Pin:
    pass


class Bus:
    def __init__(self, pin):
        self.pin = pin
        self.present = True
        self.bits = []
        self.written = []
    def reset(self):
        return not self.present
    def read_bit(self):
        return self.bits.pop(0)
    def write_bit(self, value):
        self.written.append(value)
    def deinit(self):
        self.released = True


@pytest.fixture
def module():
    pin = Pin()
    modules = {"board": types.SimpleNamespace(D1=pin), "microcontroller": types.SimpleNamespace(Pin=Pin, pin=types.SimpleNamespace(GPIO1=pin)), "onewireio": types.SimpleNamespace(OneWire=Bus)}
    spec = importlib.util.spec_from_file_location("onewire_test", Path(__file__).resolve().parents[1] / "drivers/bus/onewire.py")
    result = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(result)
    return result


def test_reset_bytes_crc_and_release(module):
    bus = module.OneWire(1)
    assert bus.reset() is True
    bus._bus.present = False
    assert bus.reset() is False
    with pytest.raises(module.OneWireError):
        bus.reset(True)
    bus._bus.bits = [1, 0, 1, 0, 0, 0, 0, 1]
    assert bus.readbyte() == 0x85
    bus.writebyte(0x85)
    assert bus._bus.written == [True, False, True, False, False, False, False, True]
    assert bus.crc8(b"123456789") == 0xA1
    bus.deinit()
    assert bus._bus.released


def test_scan_one_device(module):
    bus = module.OneWire("D1")
    rom = bytes.fromhex("280102030405069e")
    for byte in rom:
        for i in range(8):
            bit = (byte >> i) & 1
            bus._bus.bits.extend((bit, 1 - bit))
    assert bus.scan() == [rom]
