# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""A board's serial ports as endpointkit ``serial`` endpoints: its UARTs, Bluetooth and Bluetooth LE.

Register the providers, and a board's serial links appear under
``serial``, beside the USB serial adapters its host port finds::

    import endpointkit
    from endpointkit.providers import boardserial

    boardserial.register()
    endpointkit.select("serial", "bt-serial:port")    # serve the Bluetooth port
    ep = endpointkit.selected("serial")[0]
    port = boardserial.open(ep)
    port.write(b"hello\\r\\n")
    data = port.read()                       # what has arrived, or None

Each is listed where the board has it:

- ``uart:``, the UARTs its board config names: an ``rs485`` role, a
  ``uart`` role, or one named for what it's wired to (``gps_uart``). A
  board config that names none lists none: no pins are guessed.
- ``bt-serial:port``, a Bluetooth serial port (SPP) the board serves,
  through ``btclassic.Serial``: a computer pairs and gets a Bluetooth COM
  port, or a phone's serial terminal app connects. On firmware with
  btclassic: the original ESP32 and the ESP32-S31.
- ``ble-serial:nus``, the Nordic UART Service the board serves over
  Bluetooth LE, through `bledev.nus`, which nRF Connect, Web Bluetooth
  terminals and another board's `bledev.nus.connect` speak. On any board
  with Bluetooth LE.

Choosing a Bluetooth endpoint starts serving it, and it's connected while
a device is. Choosing a UART only marks it chosen: the program that uses
it opens it, at the speed it wants. Nothing touches a pin or the radio
before then.

A port never blocks: `Port.read` hands out what has arrived, or None, and
`Port.write` returns None while no device is connected. The BLE port runs on
asyncio; an app's screen runs no event loop, so its reads, its writes and
``endpointkit.poll`` each run the loop's ready tasks once.

In a browser, `endpointkit.providers.webserial` lists the page's ports instead.
"""

import sys

import endpointkit

try:
    import asyncio
except ImportError:  # a firmware without asyncio has no bledev either
    asyncio = None

#: The kind's name.
KIND = "serial"

#: Board config roles that are UARTs, besides those whose name ends in ``_uart``.
UART_ROLES = ("uart", "rs485")

#: What a picker calls a UART role.
LABELS = {"uart": "UART", "rs485": "RS485"}


def _colons(addr):
    return ":".join("%02x" % b for b in addr)


class Port:
    """One open serial link. Nothing blocks: `read` hands out what has arrived.

    ``name`` is the endpoint's label.
    """

    def __init__(self, name):
        self.name = name
        self.closed = False

    def is_open(self):
        """True while a device is there to talk to."""
        return not self.closed

    def any(self):
        """How many bytes are waiting."""
        return 0

    def read(self, nbytes=None):
        """What has arrived, up to *nbytes*, as ``bytes``; None when nothing has."""
        return None

    def readinto(self, buf, nbytes=None):
        """Read into *buf*; how many bytes, or None when nothing has arrived."""
        data = self.read(len(buf) if nbytes is None else min(nbytes, len(buf)))
        if data is None:
            return None
        buf[: len(data)] = data
        return len(data)

    def write(self, buf):
        """Send *buf*; its length, or None while no device is connected."""
        return None

    def close(self):
        """Let go of the link."""
        self.closed = True

    deinit = close

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


# -- the board config's UARTs --------------------------------------------------------


class UartPort(Port):
    """A board's UART, set up by its board config's role. Closing it frees
    the UART for the next `Uarts.open`.

    Args:
        name (str): what it's called.
        device: what the role made: a ``machine.UART``, a ``busio.UART``, or
            an ``rs485.RS485``.
    """

    def __init__(self, name, device):
        Port.__init__(self, name)
        self.device = device
        self._uart = getattr(device, "uart", device)

    def any(self):
        uart = self._uart
        if hasattr(uart, "any"):
            return uart.any()
        return uart.in_waiting  # CircuitPython

    def read(self, nbytes=None):
        if self.closed or not self.any():
            return None
        return self.device.read(-1 if nbytes is None else nbytes)

    def write(self, buf):
        if self.closed:
            return None
        return self.device.write(bytes(buf))

    def close(self):
        if not self.closed:
            self._uart.deinit()
        Port.close(self)


def uart_roles(peripherals):
    """The roles of *peripherals* (a ``board_peripherals`` module) that are
    UARTs, in name order."""
    roles = getattr(peripherals, "PERIPHERALS", ())
    return sorted(r for r in roles if r in UART_ROLES or r.endswith("_uart"))


def uart_label(role):
    """What a picker calls a UART role: "RS485", "UART", or "UART (gps)" for ``gps_uart``."""
    if role in LABELS:
        return LABELS[role]
    return "UART (%s)" % role[: -len("_uart")].replace("_", " ")


class Uarts(endpointkit.Provider):
    """The UARTs a board config names, under ``serial``.

    Each endpoint's id is ``uart:`` and the role's name. A UART is chosen
    and let go without touching its pins; `open` sets it up.

    Args:
        peripherals: the board's ``board_peripherals`` module.
    """

    kind = KIND
    name = "uart"

    def __init__(self, peripherals):
        endpointkit.Provider.__init__(self)
        self.peripherals = peripherals

    def scan(self):
        return [self.endpoint(role, uart_label(role), caps={"role": role}) for role in uart_roles(self.peripherals)]

    def apply(self, endpoint, chosen):
        endpoint.state = endpointkit.CONNECTED if chosen else endpointkit.AVAILABLE

    def open(self, endpoint, baudrate=None):
        """Set up the UART behind *endpoint* through its role, at *baudrate*
        when given and the role's own speed otherwise, as a `UartPort`.

        Raises:
            OSError: the board config has no such role.
        """
        role = endpoint.local_id
        if role not in uart_roles(self.peripherals):
            raise OSError("this board config has no %s" % role)
        device = getattr(self.peripherals, role)()
        uart = getattr(device, "uart", device)
        if hasattr(uart, "init"):
            if baudrate is not None:
                uart.init(baudrate=baudrate)
        else:  # CircuitPython's busio.UART
            if baudrate is not None:
                uart.baudrate = baudrate
            uart.timeout = 0  # its read waits a second by default
        return UartPort(endpoint.label, device)


# -- Bluetooth Classic SPP -----------------------------------------------------------


class BtPort(Port):
    """The board's Bluetooth serial port, through a ``btclassic.Serial``."""

    def __init__(self, name, serial):
        Port.__init__(self, name)
        self.serial = serial

    def is_open(self):
        return not self.closed and self.serial.connected

    def any(self):
        return self.serial.any()

    def read(self, nbytes=None):
        if self.closed or not self.serial.any():
            return None
        return self.serial.read(-1 if nbytes is None else nbytes)

    def write(self, buf):
        if not self.is_open():
            return None
        return self.serial.write(bytes(buf))


class BtSerial(endpointkit.Provider):
    """The Bluetooth serial port (SPP) the board serves, under ``serial``.

    Its one endpoint, ``bt-serial:port``, starts serving when chosen and
    stops when let go. It's connected while a device is, and its label then
    names the device's address.

    Args:
        module: what stands for ``btclassic``; btclassic itself when None.
        service (str): the name other devices list the port under.
    """

    kind = KIND
    name = "bt-serial"

    def __init__(self, module=None, service="Serial Port"):
        endpointkit.Provider.__init__(self)
        if module is None:
            import btclassic as module
        self.bc = module
        self.service = service
        self.serial = None
        self._seen = None

    def _endpoints(self):
        ser = self.serial
        if ser is not None and ser.connected and ser.peer:
            return [self.endpoint("port", "Bluetooth serial: %s" % _colons(ser.peer), endpointkit.CONNECTED,
                                  caps={"address": _colons(ser.peer), "channel": ser.channel})]
        return [self.endpoint("port", "Bluetooth serial port")]

    def scan(self):
        found = self._endpoints()
        self._seen = [(ep.label, ep.state) for ep in found]
        return found

    def poll(self):
        found = self._endpoints()
        seen = [(ep.label, ep.state) for ep in found]
        if seen == self._seen:
            return None
        self._seen = seen
        return found

    def apply(self, endpoint, chosen):
        if chosen:
            if self.serial is None:
                bt = self.bc.Bluetooth()
                if not bt.active():
                    bt.active(True)
                self.serial = self.bc.Serial(bt, name=self.service)
            return
        self.stop()
        endpoint.state = endpointkit.AVAILABLE

    def open(self, endpoint, baudrate=None):
        """The port as a `BtPort`; *baudrate* means nothing over Bluetooth.

        Raises:
            OSError: the port isn't chosen, so nothing serves it.
        """
        if self.serial is None:
            raise OSError("%s isn't chosen, so the board isn't serving it" % endpoint.label)
        return BtPort(endpoint.label, self.serial)

    def stop(self):
        if self.serial is not None:
            self.serial.deinit()
            self.serial = None


# -- Bluetooth LE Nordic UART --------------------------------------------------------


_bledev = None


def _step():
    """Run asyncio's ready tasks once, unless a loop already runs them: `bledev.step`,
    which every link that pumps shares, so their loops never nest."""
    global _bledev
    if _bledev is None:
        import bledev

        _bledev = bledev
    _bledev.step()


class NusPort(Port):
    """The board's Nordic UART link, served by `BleSerial`."""

    def __init__(self, name, provider):
        Port.__init__(self, name)
        self.provider = provider

    def is_open(self):
        return not self.closed and self.provider.connected()

    def any(self):
        _step()
        link = self.provider.link
        return link.any() if link is not None else 0

    def read(self, nbytes=None):
        _step()
        link = self.provider.link
        if self.closed or link is None:
            return None
        return link.read_nowait(-1 if nbytes is None else nbytes)

    def write(self, buf):
        if not self.is_open():
            return None
        data = bytes(buf)
        self.provider.send(data)
        _step()
        return len(data)


class BleSerial(endpointkit.Provider):
    """The Nordic UART Service the board serves over Bluetooth LE, under ``serial``.

    Its one endpoint, ``ble-serial:nus``, advertises the service when chosen,
    as the board's name, and serves one central at a time; when that one
    goes, it advertises again. It's connected while a central is.

    Args:
        ble: the board's radio, ``bluetooth.BLE()`` or ``_bleio.adapter``,
            or a bledev adapter; the board's own when None.
        name (str or None): the name it advertises; the board's when None.
    """

    kind = KIND
    name = "ble-serial"

    def __init__(self, ble=None, name=None):
        endpointkit.Provider.__init__(self)
        self._ble = ble
        self.advertised = name
        self.link = None
        self._task = None
        self._writer = None
        self._out = bytearray()
        self._ready = None
        self._seen = None

    def ble(self):
        if self._ble is None:
            try:
                import bluetooth

                self._ble = bluetooth.BLE()
            except ImportError:
                import _bleio  # CircuitPython

                self._ble = _bleio.adapter
        return self._ble

    def connected(self):
        """True while a central is connected."""
        link = self.link
        return link is not None and link.connection.is_connected()

    async def _serve(self):
        from bledev import nus

        while True:
            link = await nus.serve(self.ble(), self.advertised)
            self.link = link
            self._writer = asyncio.create_task(self._write_loop(link))
            await link.connection.disconnected()
            self._writer.cancel()
            self._writer = None

    async def _write_loop(self, link):
        while True:
            await self._ready.wait()
            self._ready.clear()
            while self._out:
                data, self._out = bytes(self._out), bytearray()
                await link.write(data)

    def send(self, data):
        """Queue *data* for the connected central, in order."""
        self._out.extend(data)
        self._ready.set()

    def _endpoints(self):
        if self.connected():
            return [self.endpoint("nus", "Bluetooth LE serial (Nordic UART), connected", endpointkit.CONNECTED)]
        return [self.endpoint("nus", "Bluetooth LE serial (Nordic UART)")]

    def scan(self):
        found = self._endpoints()
        self._seen = [(ep.label, ep.state) for ep in found]
        return found

    def poll(self):
        if self._task is not None:
            _step()
        found = self._endpoints()
        seen = [(ep.label, ep.state) for ep in found]
        if seen == self._seen:
            return None
        self._seen = seen
        return found

    def apply(self, endpoint, chosen):
        if chosen:
            if self._task is None:
                self._ready = asyncio.Event()
                self._task = asyncio.create_task(self._serve())
                _step()
            return
        self.stop()
        endpoint.state = endpointkit.AVAILABLE

    def open(self, endpoint, baudrate=None):
        """The link as a `NusPort`; *baudrate* means nothing over Bluetooth LE.

        Raises:
            OSError: the service isn't chosen, so nothing serves it.
        """
        if self._task is None:
            raise OSError("%s isn't chosen, so the board isn't serving it" % endpoint.label)
        return NusPort(endpoint.label, self)

    def stop(self):
        for task in (self._writer, self._task):
            if task is not None:
                task.cancel()
        self._task = self._writer = None
        link, self.link = self.link, None
        if link is not None and link.connection.is_connected():
            asyncio.create_task(link.close())
        _step()


# -- the module's own providers ------------------------------------------------------

_providers = []


def _board_peripherals():
    try:
        import board_peripherals
    except ImportError:
        return None
    return board_peripherals


def classic_available():
    """Whether this firmware can serve a Bluetooth serial port: btclassic with ``Serial``."""
    try:
        import btclassic
    except ImportError:
        return False
    return hasattr(btclassic, "Serial")


def ble_available():
    """Whether this board can serve the Nordic UART Service: MicroPython's
    ``bluetooth`` with ``aioble``, or CircuitPython's ``_bleio``, on a board,
    not a computer or a browser. A firmware that leaves ``aioble`` out, as
    the smallest do, has no Nordic UART."""
    if asyncio is None or sys.implementation.name not in ("micropython", "circuitpython"):
        return False
    if sys.platform in ("webassembly", "emscripten", "linux", "win32", "darwin"):
        return False
    for needs in (("bluetooth", "aioble"), ("_bleio",)):
        try:
            for name in needs:
                __import__(name)
            return True
        except ImportError:
            pass
    return False


def available(peripherals=None):
    """Whether `register` has anything to list here: a UART in the board
    config (*peripherals*, imported when None), or Bluetooth to serve."""
    if peripherals is None:
        peripherals = _board_peripherals()
    if peripherals is not None and uart_roles(peripherals):
        return True
    return classic_available() or ble_available()


def register(registry=None, peripherals=None, classic=None, ble=None):
    """Add the ``serial`` kind if it's new, and register the providers this
    board has, once; returns them.

    Args:
        registry (endpointkit.Registry): where to register; endpointkit's own
            when None.
        peripherals: the board's ``board_peripherals``; imported when None.
            A board config that names no UART gives no `Uarts`.
        classic: a `BtSerial`, or False for none; one is made when None and
            `classic_available`.
        ble: a `BleSerial`, or False for none; one is made when None and
            `ble_available`.

    Raises:
        OSError: this board has none of them.
    """
    if _providers:
        return list(_providers)
    if peripherals is None:
        peripherals = _board_peripherals()
    made = []
    if peripherals is not None and uart_roles(peripherals):
        made.append(Uarts(peripherals))
    if classic is None:
        classic = BtSerial() if classic_available() else False
    if classic:
        made.append(classic)
    if ble is None:
        ble = BleSerial() if ble_available() else False
    if ble:
        made.append(ble)
    if not made:
        raise OSError("this board has no serial port to list: no UART in its board config and no Bluetooth")
    if KIND not in endpointkit.KINDS:
        endpointkit.add_kind(KIND, endpointkit.MANY, "Serial ports", "usb")
    reg = registry if registry is not None else endpointkit.registry
    for provider in made:
        reg.register(provider)
    _providers.extend(made)
    return list(made)


def unregister(registry=None):
    """Remove the providers `register` made, letting each link go."""
    reg = registry if registry is not None else endpointkit.registry
    for provider in _providers:
        reg.unregister(provider)
    _providers[:] = []


def open(endpoint, baudrate=None):
    """Open a chosen ``serial`` endpoint of this board's as a `Port`, at
    *baudrate* for a UART.

    Raises:
        OSError: *endpoint* isn't one of this board's, or isn't being served.
    """
    for provider in _providers:
        if endpoint.id.startswith(provider.name + ":"):
            return provider.open(endpoint, baudrate)
    raise OSError("%s isn't one of this board's serial ports" % endpoint.label)
