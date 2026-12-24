# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""midiports.android with a stand-in MidiManager, as an Android phone lists its devices."""

from pathlib import Path
import sys
import threading
import types
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401  (puts lib/ on sys.path)

for package in ("endpointkit", "midiports"):
    sys.path.insert(0, str(_TESTS.parent / "packages" / package))

import endpointkit  # noqa: E402
import midiports  # noqa: E402
from midiports import android, endpoints  # noqa: E402


class Tap:
    """MidiTap: the bytes a device sent, until poll takes them."""

    def __init__(self):
        self.chunks = []

    def poll(self):
        return self.chunks.pop(0) if self.chunks else None

    def dropped(self):
        return 5


class OutputPort:
    def __init__(self):
        self.tap = None
        self.closed = False

    def connect(self, tap):
        self.tap = tap

    def disconnect(self, tap):
        self.tap = None

    def close(self):
        self.closed = True


class InputPort:
    def __init__(self):
        self.sent = []
        self.closed = False

    def send(self, data, offset, count):
        self.sent.append(bytes(data[offset:offset + count]))

    def close(self):
        self.closed = True


class Device:
    def __init__(self):
        self.outputs = {0: OutputPort(), 1: OutputPort()}
        self.inputs = {0: InputPort()}
        self.closed = False

    def openOutputPort(self, n):
        return self.outputs.get(n)

    def openInputPort(self, n):
        return self.inputs.get(n)

    def close(self):
        self.closed = True


class Info:
    """MidiDeviceInfo: its Bundle of properties and how many ports each way."""

    def __init__(self, number, name, outputs=1, inputs=1, link=None):
        self.number, self.name, self.outputs, self.inputs, self.link = number, name, outputs, inputs, link

    def getId(self):
        return self.number

    def getProperties(self):
        return types.SimpleNamespace(
            getString=lambda key: self.name if key == "name" else None,
            getParcelable=lambda key: self.link if key == "bluetooth_device" else None,
        )

    def getOutputPortCount(self):
        return self.outputs

    def getInputPortCount(self):
        return self.inputs


class Manager:
    def __init__(self, *infos):
        self.infos = list(infos)
        self.devices = {}

    def getDevices(self):
        return list(self.infos)

    def openDevice(self, info, listener, handler):
        self.devices[info.getId()] = device = Device()
        listener.onDeviceOpened(device)


class Opened:
    """The listener the module hands to openDevice, in place of a PythonJavaClass."""

    def __init__(self):
        pass


def phone(*infos, tap=True):
    """Patch the module as it is on a phone with *infos* plugged in."""
    manager = Manager(*infos)
    activity = types.SimpleNamespace(getSystemService=lambda name: manager if name == "midi" else None)

    def autoclass(name):
        if name == "org.kivy.android.PythonActivity":
            return types.SimpleNamespace(mActivity=activity)
        if name == "org.pydevices.runner.MidiTap" and tap:
            return Tap
        raise Exception("class not found: " + name)

    android._cache.clear()
    android._last[:] = [0.0, None, 0]
    patches = [mock.patch.object(android, "autoclass", autoclass),
               mock.patch.object(android, "PythonJavaClass", Opened, create=True),
               mock.patch.object(android, "java_method", lambda signature: lambda fn: fn, create=True)]
    for patch in patches:
        patch.start()
    return manager, patches


class AndroidMidi(unittest.TestCase):
    def _phone(self, *infos, tap=True):
        manager, patches = phone(*infos, tap=tap)
        for patch in patches:
            self.addCleanup(patch.stop)
        return manager

    def test_lists_each_port_in_its_direction(self):
        self._phone(Info(3, "Keystep"), Info(7, "Synth", outputs=0, inputs=2))
        found = [(p.id, p.name, p.direction) for p in android.available()]
        self.assertEqual(found, [("in:3:0", "Keystep", midiports.IN), ("out:3:0", "Keystep", midiports.OUT),
                                 ("out:7:0", "Synth 1", midiports.OUT), ("out:7:1", "Synth 2", midiports.OUT)])

    def test_a_build_without_the_tap_lists_only_outputs(self):
        self._phone(Info(3, "Keystep"), tap=False)
        self.assertEqual([p.id for p in android.available()], ["out:3:0"])

    def test_without_pyjnius_there_is_no_midi(self):
        with mock.patch.object(android, "autoclass", None):
            self.assertEqual(android.state(), "unsupported")
            self.assertEqual(android.available(), ())
            self.assertTrue(android.why())

    def test_changes_moves_when_a_device_comes_and_goes(self):
        manager = self._phone(Info(3, "Keystep"))
        with mock.patch.object(android, "LOOK_EVERY", 0):
            first = android.changes()
            self.assertEqual(android.changes(), first)
            manager.infos.append(Info(4, "Pad"))
            second = android.changes()
            self.assertNotEqual(second, first)
            del manager.infos[:]
            self.assertNotEqual(android.changes(), second)

    def test_reads_what_the_device_sent_with_an_arrival_time_each(self):
        manager = self._phone(Info(3, "Keystep"))
        port = android.open_port(android.available()[0])
        tap = port._tap
        self.assertIs(manager.devices[3].outputs[0].tap, tap)
        tap.chunks += [bytes([0x90, 60, 100]), bytes([0x80, 60, 0, 0xF8])]
        self.assertEqual(port.any(), 7)
        buf = bytearray(8)
        self.assertEqual(port.readinto(buf), 7)
        self.assertEqual(bytes(buf[:7]), b"\x90<d\x80<\x00\xf8")
        stamps = [port.take_timestamp() for _ in range(4)]
        self.assertEqual([s is None for s in stamps], [False, False, False, True])
        self.assertIsNone(port.readinto(buf))
        self.assertEqual(port.dropped, 5)
        port.close()
        self.assertTrue(manager.devices[3].closed)
        self.assertTrue(manager.devices[3].outputs[0].closed)
        with self.assertRaises(OSError):
            port.any()

    def test_writes_whole_messages_to_the_device(self):
        manager = self._phone(Info(3, "Keystep"))
        port = android.open_port(android.available()[1])
        port.write(bytes([0x90, 60]))
        port.write(bytes([100, 0xB0, 7, 99]))
        self.assertEqual(manager.devices[3].inputs[0].sent, [b"\x90<d\xb0\x07c"])
        port.close()
        self.assertTrue(manager.devices[3].inputs[0].closed)
        self.assertTrue(manager.devices[3].closed)

    def test_a_port_in_use_is_an_error_and_lets_the_device_go(self):
        manager = self._phone(Info(3, "Keystep"))
        info = android.available()[0]
        original = Device.openOutputPort
        with mock.patch.object(Device, "openOutputPort", lambda self, n: None):
            with self.assertRaises(OSError):
                android.open_port(info)
        self.assertTrue(manager.devices[3].closed)
        self.assertIs(Device.openOutputPort, original)

    def test_a_bluetooth_device_with_no_name_is_known_by_its_address(self):
        link = types.SimpleNamespace(getName=lambda: None, getAddress=lambda: "C0:4E:30:03:F6:32")
        self._phone(Info(16, None, link=link), Info(17, None))
        with mock.patch.object(android, "cast", lambda name, value: value, create=True):
            names = [info.name for info in android.available()]
        self.assertEqual(names, ["Bluetooth MIDI C0:4E:30:03:F6:32"] * 2 + ["MIDI device 17"] * 2)

    def test_a_bluetooth_name_the_phone_refuses_falls_back_to_the_address(self):
        def refused():
            raise PermissionError("needs BLUETOOTH_CONNECT")

        link = types.SimpleNamespace(getName=refused, getAddress=lambda: "C0:4E:30:03:F6:32")
        self._phone(Info(16, None, link=link), Info(3, "Keystep"))
        with mock.patch.object(android, "cast", lambda name, value: value, create=True):
            names = [info.name for info in android.available()]
        self.assertEqual(names, ["Bluetooth MIDI C0:4E:30:03:F6:32"] * 2 + ["Keystep"] * 2)

    def test_a_device_that_opens_after_the_wait_is_closed(self):
        manager = self._phone(Info(3, "Keystep"))
        late = []
        manager.openDevice = lambda info, listener, handler: late.append(listener)
        with mock.patch.object(android, "OPEN_WAIT", 0):
            with self.assertRaises(OSError):
                android.open_port(android.available()[0])
        device = Device()
        late[0].onDeviceOpened(device)
        self.assertTrue(device.closed)

    def test_giving_up_and_a_late_device_take_turns(self):
        """The wait ends and a device arrives at once: it is stored and used, or closed, never lost."""
        manager = self._phone(Info(3, "Keystep"))
        listeners = []
        manager.openDevice = lambda info, listener, handler: listeners.append(listener)
        held = []
        real = threading.Lock

        class Watched:
            def __init__(self):
                self.inner = real()

            def __enter__(self):
                held.append("take")
                return self.inner.__enter__()

            def __exit__(self, *exc):
                return self.inner.__exit__(*exc)

        with mock.patch.object(android.threading, "Lock", Watched), mock.patch.object(android, "OPEN_WAIT", 0):
            with self.assertRaises(OSError):
                android.open_port(android.available()[0])
        device = Device()
        listeners[0].onDeviceOpened(device)
        self.assertEqual(held, ["take", "take"], "giving up and the callback each take the listener's lock")
        self.assertTrue(device.closed)

    def test_a_device_that_never_opens_says_so(self):
        manager = self._phone(Info(3, "Keystep"))
        manager.openDevice = lambda info, listener, handler: None
        with mock.patch.object(android, "OPEN_WAIT", 0):
            with self.assertRaises(OSError):
                android.open_port(android.available()[0])

    def test_a_phone_registers_its_ports_as_endpoints(self):
        self._phone(Info(3, "Keystep"))
        with mock.patch.object(endpoints.sys, "platform", "android"):
            self.assertIs(endpoints._backend(), android)
        ins = endpoints.HostMidi(midiports.IN, android)
        found = ins.scan()
        self.assertEqual([(ep.local_id, ep.label, ep.device) for ep in found],
                         [("Keystep", "Keystep", "midi:android:name:Keystep")])
        registry = endpointkit.Registry()
        registry.register(ins)
        registry.select("midi.in", [found[0].id])
        self.assertEqual(registry.find(found[0].id).state, endpointkit.CONNECTED)


if __name__ == "__main__":
    unittest.main()
