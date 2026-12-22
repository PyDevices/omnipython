# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""A board's own MIDI links as endpointkit endpoints, the way a computer's ports are.

On a board, `midiports.endpoints.register` lists each link the board can
carry MIDI over, once under ``midi.in`` and once under ``midi.out``. The
endpoint is the other end of the link, and the kind is what flows, seen from
the board: what the connected USB host plays into the board is ``midi.in``.

"Connected USB host" (``usb-device-midi-in:0``, ``usb-device-midi-out:0``)
    The board is a USB-MIDI device that a USB host plays and hears
    (`midiports.usb_device`). Listed where the firmware can be one:
    MicroPython with ``machine.USBDevice``, micropython-lib's
    ``usb-device-midi`` and ``usbdev-device-endpoints``, which shares the port
    with the board's other USB device roles; or CircuitPython with
    ``usb_midi`` on. Choosing it re-enumerates the board on the USB host,
    keeping its serial port.
"Paired device over Bluetooth" (``ble-device-midi-in:0``, ``ble-device-midi-out:0``)
    The board advertises BLE-MIDI under its name (`midiports.ble`), and a
    computer, a phone or a controller connects to it. Listed where the
    firmware has Bluetooth LE and ``bledev`` is installed.
"MIDI socket" (``uart-midi-in:0``, ``uart-midi-out:0``)
    A 5-pin DIN or TRS socket on a UART (`midiports.uart`). Listed only
    where the board's ``board_peripherals`` has a ``midi_uart`` role saying
    which UART and pins carry it: a UART's pins can't be guessed.
"Network (RTP-MIDI)" (``rtpmidi-midi-in:0``, ``rtpmidi-midi-out:0``)
    The board opens AppleMIDI UDP ports and advertises ``_apple-midi._udp``
    under its name (`midiports.rtpmidi`). Listed where the firmware has
    networking and UDP sockets.

On the first two the board is the device another one connects to, and their
endpoints say so with ``caps["role"] == "device"``. Those choices start off
by default. On MicroPython the USB port's `keep_on_start` setting also
covers USB MIDI. A USB MIDI keyboard
plugged into the board's USB host port isn't here: ``usbdev.host.endpoints``
lists that.

Bluetooth MIDI controllers advertising near the board are listed after these,
each by its name, once a picker has looked (`midiports.blenearby`).

Each link is one two-way connection, so choosing it under either kind opens
it, and letting it go under both closes it. Until a program reads the input
(`midiports.endpoints.merged_in`), `endpointkit.poll` keeps a Bluetooth link
answering, so a computer can connect to a board that isn't reading yet.
"""

import sys

from . import IN, OUT, PortIn, PortInfo, PortOut

#: What each link is called in a picker.
USB_LABEL = "Connected USB host"
BLE_LABEL = "Paired device over Bluetooth"
UART_LABEL = "MIDI socket"
RTP_LABEL = "Network (RTP-MIDI)"

#: The ``board_peripherals`` role that opens a MIDI socket's UART.
UART_ROLE = "midi_uart"

#: The key MIDI takes among the board's USB device roles.
USB_KEY = "midi"

#: The capabilities of an endpoint where the board is the device another connects to.
DEVICE = {"role": "device"}

#: Where an operating system owns MIDI, a computer or a browser page, so
#: there's no board link to list.
HOSTS = ("win32", "linux", "darwin", "webassembly", "emscripten")


class Link:
    """One of the board's MIDI links, as a backend `midiports.endpoints.HostMidi` lists.

    Args:
        name (str): the provider's name before ``-midi-in`` or ``-midi-out``.
        label (str): what a person sees.
        opener (callable): opens the link; returns ``(midi_in, midi_out)``.
        closer (callable): closes it, given that pair.
        caps (dict): the endpoints' capabilities, or None. A device-side
            link (``caps`` of `DEVICE`) isn't remembered across a restart.
        pump (bool): whether `service` reads the input to keep the link's
            tasks running, as Bluetooth's need.
    """

    #: The endpoints' local ids are the ports' ``id``, not their names.
    LOCAL_IDS = True
    _offers_midi = True

    def __init__(self, name, label, opener, closer, caps=None, pump=False):
        self.__name__ = name
        self._fixed_device = "usb:local" if name == "usb-device" else None
        self.label = label
        self.CAPS = caps
        self.REMEMBER = not (caps and caps.get("role") == DEVICE["role"])
        self._opener = opener
        self._closer = closer
        self._pump = pump
        self.link = None
        self.users = 0

    def available(self):
        """The link, both ways round."""
        return (PortInfo("0", self.label, IN), PortInfo("0", self.label, OUT))

    def open_port(self, info):
        """One direction of the link, opening the link if neither is open."""
        if self.link is None:
            self.link = self._opener()
        self.users += 1
        return _In(self) if info.direction == IN else _Out(self)

    def let_go(self):
        """One direction is done with the link; the last one closes it."""
        self.users -= 1
        if self.users > 0:
            return
        link, self.link = self.link, None
        self.users = 0
        if link is not None:
            self._closer(link)

    def service(self):
        """Run the link's tasks while nothing reads it; `HostMidi.poll` calls this."""
        if not self._pump or self.link is None:
            return
        try:
            self.link[0].any()
        except Exception:  # noqa: BLE001 - the link keeps it and raises it to its reader
            pass


class _In(PortIn):
    def __init__(self, owner):
        PortIn.__init__(self)
        self._owner = owner
        self._port = owner.link[0]

    def any(self):
        return self._port.any()

    def readinto(self, buf, nbytes=None):
        return self._port.readinto(buf, nbytes)

    def read(self, nbytes=None):
        return self._port.read(nbytes)

    def take_timestamp(self):
        return self._port.take_timestamp()

    def close(self):
        owner, self._owner = self._owner, None
        if owner is not None:
            owner.let_go()

    deinit = close


class _Out(PortOut):
    def __init__(self, owner):
        self._owner = owner
        self._port = owner.link[1]

    def write(self, buf, nbytes=None):
        return self._port.write(buf, len(buf) if nbytes is None else nbytes)

    def close(self):
        owner, self._owner = self._owner, None
        if owner is not None:
            owner.let_go()

    deinit = close


# -- USB device ------------------------------------------------------------------


def _usb_midi():
    """CircuitPython's ``usb_midi``, or None."""
    try:
        import usb_midi
    except ImportError:
        return None
    return usb_midi


def _shared_usb_port():
    if _usb_midi() is not None:
        return None  # boot.py owns the USB descriptors
    try:
        import machine
    except ImportError:
        return None
    if not hasattr(machine, "USBDevice"):
        return None
    try:
        from usbdev.device import endpoints
    except ImportError:
        return None
    return endpoints.port


def _usb_possible():
    """Whether this firmware can be a USB-MIDI device beside its other USB roles."""
    usb_midi = _usb_midi()
    if usb_midi is not None:
        return bool(usb_midi.ports)
    if _shared_usb_port() is None:
        return False
    try:
        import usb.device.midi  # noqa: F401 - usb-device-midi, what usb_device needs
    except ImportError:
        return False
    return True


class _UsbLink(Link):
    def __init__(self, registry=None):
        Link.__init__(self, "usb-device", USB_LABEL, _usb_open, _usb_close, DEVICE)
        self._port = _shared_usb_port()
        if self._port is not None and registry is not None:
            self._port.bind_registry(registry)

    def keeps(self):
        return self._port is not None and self._port.keep_on_start

    def settlement_error(self):
        port = self._port
        if port is not None:
            port.settled()
            failure = port.last_failure
            if failure and USB_KEY not in port.functions:
                return failure[0]


def _usb_open():
    from . import usb_device

    if _usb_midi() is not None:
        return usb_device.ports()  # CircuitPython made the interface in boot.py
    from usbdev.device import endpoints

    itf = usb_device.MIDIPortsInterface()
    endpoints.port.add(USB_KEY, itf, defer=True)
    return itf.ports


def _usb_close(link):
    if _usb_midi() is not None:
        return  # boot.py's interface stays
    from usbdev.device import endpoints

    endpoints.port.remove(USB_KEY, defer=True)


# -- Bluetooth LE ----------------------------------------------------------------


def _ble_possible():
    from . import ble

    if not ble.available():
        return False
    try:
        import bledev.midi  # noqa: F401
    except ImportError:
        return False
    return True


def _nearby_possible():
    from . import blenearby

    return blenearby.possible()


def _ble_open():
    from . import ble

    return ble.ports()


def _close_input(link):
    link[0].close()


# -- RTP-MIDI --------------------------------------------------------------------


def _rtp_possible():
    from . import rtpmidi

    if not rtpmidi.available():
        return False
    try:
        import network  # noqa: F401

        return True
    except ImportError:
        pass
    if sys.implementation.name == "circuitpython":
        try:
            import wifi  # noqa: F401

            return True
        except ImportError:
            pass
    return False


def _rtp_open():
    from . import rtpmidi

    return rtpmidi.ports()


# -- UART ------------------------------------------------------------------------


def _uart_role():
    """The board's ``midi_uart`` role, or None when its config names none."""
    try:
        import board_peripherals
    except ImportError:
        return None
    if UART_ROLE not in getattr(board_peripherals, "PERIPHERALS", ()):
        return None
    return getattr(board_peripherals, UART_ROLE)


def links(registry=None):
    """Every MIDI link this board can open, as backends: USB, then
    Bluetooth, then a MIDI socket, then RTP-MIDI (each a `Link`), then the
    Bluetooth MIDI devices nearby (`midiports.blenearby.Nearby`). Empty on a
    computer or in a browser.

    Args:
        registry (endpointkit.Registry or None): whose store saves USB roles.
    """
    found = []
    if sys.platform in HOSTS:
        return found
    if _usb_possible():
        found.append(_UsbLink(registry))
    if _ble_possible():
        found.append(Link("ble-device", BLE_LABEL, _ble_open, _close_input, DEVICE, pump=True))
    role = _uart_role()
    if role is not None:
        found.append(Link("uart", UART_LABEL, role, _close_input))
    if _rtp_possible():
        found.append(Link("rtpmidi", RTP_LABEL, _rtp_open, _close_input, {"role": "network"}, pump=True))
    if _nearby_possible():
        from . import blenearby

        found.append(blenearby.Nearby())
    return found
