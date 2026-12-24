# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""MIDI through Android's own MidiManager, from CPython in the Android Runner.

Every MIDI device Android lists is a port here: a USB keyboard or interface,
a Bluetooth LE MIDI device, or a virtual port another app offers. Android
lists them without asking, so ``state()`` is ``"granted"`` wherever MIDI works.

It needs pyjnius, and reading a device needs ``org.pydevices.runner.MidiTap``,
a short Java class in the Runner and in apps built from the template that
holds what a device sends until ``readinto`` asks (pyjnius can't subclass
Android's abstract ``MidiReceiver``). A build without it lists only outputs.
A port's ``dropped`` counts what the tap lost while nothing read it.

Ids carry the direction and Android's numbers, ``"in:3:0"`` being device 3's
first output port, which a program reads. Android numbers a device again each
time it's plugged in, so a choice is kept by name, as `midiports.endpoints` does.
"""

import threading
import time

from . import IN, OUT, PortIn, PortInfo, Stamps, _count, _stamp, ticks_us
from .webmidi import _WholeOut

try:
    from jnius import PythonJavaClass, autoclass, cast, java_method
except ImportError:
    autoclass = cast = None

OPEN_WAIT = 3  # seconds to wait for Android to open a device
LOOK_EVERY = 0.5  # seconds between `changes` asking Android for its devices

_directional_ids = True

_cache = {}  # "tap" and "opener": the classes, made once
_last = [0.0, None, 0]  # when `changes` looked, the devices it saw, its count


def _java(name):
    if autoclass is None:
        raise OSError("MIDI on Android needs pyjnius")
    return autoclass(name)


def _manager():
    activity = _java("org.kivy.android.PythonActivity").mActivity
    return activity.getSystemService("midi")


def _tap_class():
    """The Runner's ``MidiTap``, or None in a build without it."""
    if "tap" not in _cache:
        try:
            _cache["tap"] = _java("org.pydevices.runner.MidiTap")
        except Exception:  # noqa: BLE001 - a missing class is a JavaException
            _cache["tap"] = None
    return _cache["tap"]


def state():
    """``"granted"`` where Android has MIDI, else ``"unsupported"``."""
    try:
        return "granted" if _manager() is not None else "unsupported"
    except Exception:  # noqa: BLE001 - no pyjnius, or no activity yet
        return "unsupported"


def why():
    """Why there are no ports, in a sentence, or ``None``."""
    return None if state() == "granted" else "This Android has no MIDI"


def request():
    """Nothing: Android lists its MIDI devices without asking."""


def _devices():
    return list(_manager().getDevices())


def changes():
    """A count that moves when a device comes or goes, looking twice a second at most."""
    now = time.monotonic()
    if now - _last[0] >= LOOK_EVERY:
        _last[0] = now
        ids = tuple(device.getId() for device in _devices()) if state() == "granted" else ()
        if ids != _last[1]:
            _last[1] = ids
            _last[2] += 1
    return _last[2]


def _name(device):
    properties = device.getProperties()
    for key in ("name", "product", "manufacturer"):
        name = properties.getString(key)
        if name:
            return str(name)
    # A Bluetooth device often carries no name of its own: its address stays the same between opens, its id doesn't.
    link = properties.getParcelable("bluetooth_device")
    if link is not None:
        link = cast("android.bluetooth.BluetoothDevice", link)
        try:
            name = link.getName()
        except Exception:  # noqa: BLE001 - Android 12 and later refuse getName without the Bluetooth permission
            name = None
        return str(name or "Bluetooth MIDI " + link.getAddress())
    return "MIDI device %d" % device.getId()


def available():
    """Every MIDI port Android lists, both directions, as ``PortInfo``."""
    if state() != "granted":
        return ()
    readable = _tap_class() is not None
    found = []
    for device in _devices():
        name = _name(device)
        # A device's output ports are what a program reads, its input ports what it writes.
        for way, count in ((IN, device.getOutputPortCount() if readable else 0), (OUT, device.getInputPortCount())):
            for n in range(count):
                label = name if count == 1 else "%s %d" % (name, n + 1)
                found.append(PortInfo(id="%s:%d:%d" % (way, device.getId(), n), name=label, direction=way))
    return tuple(found)


def _device_port(info):
    """The device's number, so its two directions are one device."""
    return info.id.split(":")[1]


def _opener_class():
    if "opener" not in _cache:

        class Opened(PythonJavaClass):
            __javainterfaces__ = ["android/media/midi/MidiManager$OnDeviceOpenedListener"]
            __javacontext__ = "app"

            def __init__(self):
                super().__init__()
                self.device = None
                self.done = False
                self.gave_up = False
                # Android calls back on its own thread: keep storing a device and giving up one step each.
                self.lock = threading.Lock()

            @java_method("(Landroid/media/midi/MidiDevice;)V")
            def onDeviceOpened(self, device):
                with self.lock:
                    if self.gave_up and device is not None:
                        device.close()  # nobody is waiting for it any more
                        return
                    self.device = device
                    self.done = True

        _cache["opener"] = Opened
    return _cache["opener"]


def _open_device(device_id):
    manager = _manager()
    for info in _devices():
        if info.getId() == device_id:
            break
    else:
        raise OSError("that MIDI device has gone")
    box = _opener_class()()
    manager.openDevice(info, box, None)
    end = time.monotonic() + OPEN_WAIT
    while not box.done and time.monotonic() < end:
        time.sleep(0.01)
    with box.lock:  # a device that arrives from here on is closed, not stored
        if box.device is None:
            box.gave_up = True
    if box.device is None:
        raise OSError("Android wouldn't open MIDI device %s" % _name(info))
    return box.device


def open_port(info):
    """Open one port, given a ``PortInfo``."""
    direction, device_id, number = info.id.split(":")
    device = _open_device(int(device_id))
    try:
        if direction == IN:
            return AndroidMidiIn(info, device, int(number))
        return AndroidMidiOut(info, device, int(number))
    except Exception:
        device.close()
        raise


class AndroidMidiIn(PortIn):
    """A device's output port, read from a ``MidiTap``."""

    def __init__(self, info, device, number):
        PortIn.__init__(self)
        self.info = info
        self._device = device
        self._pending = bytearray()
        self._stamps = Stamps(128)
        self._port = device.openOutputPort(number)
        if self._port is None:
            raise OSError("%s is in use" % info.name)
        self._tap = _tap_class()()
        self._port.connect(self._tap)

    @property
    def dropped(self):
        """How many chunks of MIDI the tap dropped because nothing was reading."""
        return self._tap.dropped()

    def _drain(self):
        if self._port is None:
            raise OSError("MIDI port is closed")
        now = ticks_us()
        chunk = self._tap.poll()
        while chunk is not None:
            data = bytes(chunk)
            for status in data:
                _stamp(self._stamps, status, now)
            self._pending.extend(data)
            chunk = self._tap.poll()

    def any(self):
        self._drain()
        return len(self._pending)

    def readinto(self, buf, nbytes=None):
        self._drain()
        n = min(_count(buf, nbytes), len(self._pending))
        if not n:
            return None
        for i in range(n):
            buf[i] = self._pending[i]
        self._pending = self._pending[n:]
        return n

    def close(self):
        port, self._port = self._port, None
        if port is None:
            return
        try:
            port.disconnect(self._tap)
            port.close()
        finally:
            self._device.close()

    deinit = close


class AndroidMidiOut(_WholeOut):
    """A device's input port: whole messages sent with ``MidiInputPort.send``."""

    def __init__(self, info, device, number):
        _WholeOut.__init__(self)
        self.info = info
        self._device = device
        self._port = device.openInputPort(number)
        if self._port is None:
            raise OSError("%s is in use" % info.name)

    def _deliver(self, data):
        self._port.send(bytes(data), 0, len(data))

    def close(self):
        port, self._port = self._port, None
        _WholeOut.close(self)
        if port is not None:
            try:
                port.close()
            finally:
                self._device.close()

    deinit = close
