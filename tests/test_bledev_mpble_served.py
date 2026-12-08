# SPDX-FileCopyrightText: 2026 Brad Barnett / PyDevices
#
# SPDX-License-Identifier: MIT
"""bledev.mpble knows when a server's services left the GATT table, off the board.

A board has one radio and one GATT table, however many adapters wrap it.
Registering services replaces the table and turning the radio off empties
it, so the services served before are no longer there. Their characteristics
must say so (`bledev._registered` is False), or a keyboard, BLE-MIDI or
Improv server that registered once advertises services the radio no longer
has, and a host that connects finds nothing.
"""

import importlib
import sys
import types
import unittest

import _env  # noqa: F401


def _load():
    aioble = types.ModuleType("aioble")
    handles = [0]

    class Service:
        def __init__(self, uuid):
            self.uuid = uuid

    class BufferedCharacteristic:
        def __init__(self, service, uuid, **flags):
            handles[0] += 1
            self._value_handle = handles[0]
            self.flags = 0
            self.value = None

        def write(self, data, send_update=False):
            self.value = data

    class Descriptor:
        def __init__(self, characteristic, uuid, **options):
            pass

    aioble.Service = Service
    aioble.BufferedCharacteristic = BufferedCharacteristic
    aioble.Descriptor = Descriptor
    aioble.register_services = lambda *services: None
    aioble.stop = lambda: None
    core = types.ModuleType("aioble.core")
    core.register_irq_handler = lambda irq, shutdown: None
    core.ble = None
    device = types.ModuleType("aioble.device")
    device.DeviceConnection = type("DeviceConnection", (), {"_connected": {}})
    central = types.ModuleType("aioble.central")
    central._active_scanner = None
    aioble.core = core
    aioble.device = device
    aioble.central = central
    bluetooth = types.ModuleType("bluetooth")
    bluetooth.UUID = str
    mods = {
        "bluetooth": bluetooth,
        "aioble": aioble,
        "aioble.core": core,
        "aioble.device": device,
        "aioble.central": central,
    }
    saved = {name: sys.modules.get(name) for name in list(mods) + ["bledev.mpble"]}
    sys.modules.update(mods)
    sys.modules.pop("bledev.mpble", None)
    return importlib.import_module("bledev.mpble"), saved


class TestServed(unittest.TestCase):
    def setUp(self):
        self.mpble, self._saved = _load()
        import bledev

        self.bledev = bledev

    def tearDown(self):
        for name, mod in self._saved.items():
            if mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = mod

    def _adapter(self):
        # MPBLE's methods on a bare object: the radio's own state is module-wide.
        return types.SimpleNamespace(_services=())

    def _service(self, n):
        bledev = self.bledev
        service = bledev.Service("6e40000%d-b5a3-f393-e0a9-e50e24dcca9e" % n)
        bledev.Characteristic(service, "6e40001%d-b5a3-f393-e0a9-e50e24dcca9e" % n, read=True, initial=b"x")
        return service

    def test_another_adapter_registering_unbinds_the_first(self):
        keyboard, midi = self._service(1), self._service(2)
        self.mpble.MPBLE.register_services(self._adapter(), keyboard)
        self.assertTrue(self.bledev._registered(keyboard))
        self.mpble.MPBLE.register_services(self._adapter(), midi)
        self.assertFalse(self.bledev._registered(keyboard), "the keyboard's services left the table")
        self.assertTrue(self.bledev._registered(midi))

    def test_turning_the_radio_off_unbinds(self):
        keyboard = self._service(1)
        ble = self._adapter()
        self.mpble.MPBLE.register_services(ble, keyboard)
        self.mpble.MPBLE.close(ble)
        self.assertFalse(self.bledev._registered(keyboard), "a radio turned off serves nothing")


if __name__ == "__main__":
    unittest.main()
