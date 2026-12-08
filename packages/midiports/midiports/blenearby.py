# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Bluetooth MIDI controllers near a board, listed by name to play it with.

On a board with Bluetooth LE, `midiports.endpoints.register` lists the
BLE-MIDI devices advertising nearby (a keyboard, a pad controller, a phone
app, another board) under ``midi.in`` and ``midi.out``, each by its name,
as ``ble-nearby-midi-in:<name>``. Choosing one connects the board to it
(`midiports.ble.connect_ports`), and the board connects again whenever the
link drops. Choosing it under both kinds opens one link.

The board looks for devices while a picker shows the list (the provider's
``look()``), for `SCAN_MS` at a time, and lists what it found until the
board restarts. A look that found the radio off turns it off again when it
ends, unless something chosen meanwhile uses it. A choice is kept across a
restart: the board then looks for that device by name until it answers, so
a controller switched on later still connects. A chosen device is listed as
connected once the board has reached it, not while it's still looking.

This is the endpoints' backend, the way `midiports.onboard`'s links are:
``available()``, ``open_port(info)``, ``linked(info)``, ``look()``,
``recall()``, ``service()`` and ``changes()``. ``bledev`` runs on asyncio;
where no event loop runs, as on an app's screen, `service` (every
`endpointkit.poll`) runs its ready tasks.
"""

import asyncio
import sys

from . import IN, OUT, PortInfo
from . import ble as _ble
from .onboard import _In, _Out

#: How long one look for devices lasts, in milliseconds.
SCAN_MS = 5000

#: The providers' names: ``ble-nearby-midi-in`` and ``ble-nearby-midi-out``.
NAMES = {IN: "ble-nearby-midi-in", OUT: "ble-nearby-midi-out"}

_ON_BOARD = sys.implementation.name in ("micropython", "circuitpython")
_stepping = False

if hasattr(asyncio, "sleep_ms"):
    _sleep_ms = asyncio.sleep_ms
else:

    def _sleep_ms(ms):
        return asyncio.sleep(ms / 1000)


async def _yield():
    await _sleep_ms(0)


def _loop_running():
    try:
        if hasattr(asyncio, "get_running_loop"):
            asyncio.get_running_loop()
        else:
            asyncio.current_task()
        return True
    except RuntimeError:
        return False


def possible():
    """True where the board can connect to BLE-MIDI devices: Bluetooth LE and ``bledev``."""
    from . import ble

    if not ble.available():
        return False
    try:
        import bledev.midi  # noqa: F401
    except ImportError:
        return False
    return True


def _radio_kept():
    """Whether the board is a Bluetooth LE keyboard or serves its REPL, which keep the radio on."""
    btdevice = sys.modules.get("btdevice")
    if btdevice is not None and btdevice.ble_in_use():
        return True
    repl = sys.modules.get("bledev.repl")
    return repl is not None and repl.is_running()


class _Device:
    """One device's link, shared by its input and output ports."""

    def __init__(self, owner, name, link):
        self.owner = owner
        self.name = name
        self.link = link
        self.users = 0

    def let_go(self):
        self.users -= 1
        if self.users > 0:
            return
        self.owner.devices.pop(self.name, None)
        link, self.link = self.link, None
        if link is not None:
            link[0].close()


class Nearby:
    """The BLE-MIDI devices near the board, as a backend `midiports.endpoints.HostMidi` lists.

    Args:
        adapter: a ``bledev`` adapter; ``bledev.auto.adapter()`` when None.
        scan_ms (int): how long one look lasts.
        connect (callable): stands in for `midiports.ble.connect_ports`.
    """

    NAMES = NAMES

    def __init__(self, adapter=None, scan_ms=SCAN_MS, connect=None):
        self.__name__ = "ble-nearby"
        self._adapter = adapter
        self.scan_ms = scan_ms
        self._connect = connect
        #: Names of the devices found, in the order found.
        self.found = []
        #: Names chosen before that haven't been found yet.
        self.recalled = []
        #: name -> the open link.
        self.devices = {}
        #: Why the last look failed, or None.
        self.error = None
        self._scan = None
        self._changes = 0
        self._linked = []
        # True while a look that found the radio off runs: a link opened
        # then turns the radio off when it closes, as the look would have.
        self._found_off = False

    def adapter(self):
        if self._adapter is None:
            import bledev.auto

            self._adapter = bledev.auto.adapter()
        return self._adapter

    def _names(self):
        names = list(self.found)
        for name in self.recalled + list(self.devices):
            if name not in names:
                names.append(name)
        return names

    def available(self):
        """Each device found, chosen before, or open, both ways round."""
        infos = []
        for name in self._names():
            infos.append(PortInfo(name, name, IN))
            infos.append(PortInfo(name, name, OUT))
        return infos

    def changes(self):
        """A number that changes whenever the list does."""
        return self._changes

    def look(self):
        """Look for devices for `scan_ms`, unless a look is under way."""
        task = self._scan
        if task is not None and not task.done():
            return
        if not _ON_BOARD and not _loop_running():
            return  # nothing would run the look
        self._scan = asyncio.create_task(self._look())
        self._step()

    async def _look(self):
        from bledev.midi import SERVICE

        self._found_off = _ble._radio_on() is False
        try:
            async with self.adapter().scan(self.scan_ms, active=True) as scanner:
                async for result in scanner:
                    if SERVICE not in result.services():
                        continue
                    name = result.name()
                    if name and name not in self.found:
                        self.found.append(name)
                        self._changes += 1
            self.error = None
        except Exception as exc:  # noqa: BLE001 - kept to say why; the next look tries again
            self.error = str(exc) or exc.__class__.__name__
        finally:
            if self._found_off:
                self._found_off = False
                if not (self.devices or _ble.in_use() or _radio_kept()):
                    _ble._radio_stop(self.adapter())

    def recall(self, local_id):
        """A device chosen before: listed from now on, and looked for when it's opened."""
        if local_id not in self.recalled:
            self.recalled.append(local_id)
            self._changes += 1
        return True

    def open_port(self, info):
        """One direction of the device's link, connecting if neither is open."""
        device = self.devices.get(info.name)
        if device is None:
            connect = self._connect
            if connect is None:
                from .ble import connect_ports as connect
            device = _Device(self, info.name, connect(info.name))
            if self._found_off:
                device.link[0].radio_off = True
            self.devices[info.name] = device
        device.users += 1
        return _In(device) if info.direction == IN else _Out(device)

    def linked(self, info):
        """Whether the board has reached the device ``info`` names (a chosen one may still be looking)."""
        device = self.devices.get(info.name)
        link = device.link if device is not None else None
        return link is not None and getattr(link[0], "state", "connected") == "connected"

    def service(self):
        """Run the looks' and the links' tasks while nothing reads them."""
        for device in list(self.devices.values()):
            try:
                device.link[0].any()  # runs the link's tasks too
            except Exception:  # noqa: BLE001 - the link keeps it and raises it to its reader
                pass
        linked = [name for name in self.devices if self.linked(PortInfo(name, name, IN))]
        if linked != self._linked:
            self._linked = linked
            self._changes += 1
        task = self._scan
        if task is not None and not task.done():
            self._step()

    def _step(self):
        global _stepping
        if _stepping or not _ON_BOARD or _loop_running():
            return  # a running loop runs the tasks itself
        _stepping = True
        try:
            asyncio.run(_yield())
        finally:
            _stepping = False
