# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""MIDI over Bluetooth LE, both ways round: the board as a BLE-MIDI instrument
that a keyboard, a phone or a computer connects to and plays, or the board
connecting to a BLE-MIDI controller, such as a foot controller, that waits to
be connected to.

::

    from midiports import ble

    if ble.available():
        midi_in, midi_out = ble.ports("Synth")              # be connected to
        midi_in, midi_out = ble.connect_ports("FootCtrl")   # connect to it

With `ports`, the board advertises the standard BLE-MIDI service as ``name``
(the board's name when you pass none), and a BLE-MIDI controller, a phone app
or a computer's MIDI settings connect to it. When the link drops, the board
advertises again, so the next connection needs nothing from your program.

Any BLE-MIDI central in range can connect to a board that advertises, and
some do by themselves: a controller that looks for BLE-MIDI devices takes the
first one it finds, within seconds. Pass ``accept``, which is asked about each
device as it connects, to keep the link for the ones you mean::

    midi_in, midi_out = ble.ports("Synth", accept=lambda address: address == MINE)

A refused device is dropped before anything it sends is read, the board
advertises again, and ``midi_in.refused`` counts it.

With `connect_ports`, the board scans for a BLE-MIDI device advertising as
``name`` (the first one it finds when you pass none) and connects to it. Until
it's found, and again after the link drops, it keeps scanning, so a
controller switched on later, or switched off and on, is picked up without
your program doing anything.

Nothing about Bluetooth starts until you call one of them: `available` only
asks whether the firmware has it.

The ports keep the package's contract. ``read``, ``readinto`` and ``any``
never block and hand out whole messages, running status expanded, SysEx in
one piece. When a link drops with notes still sounding, the input hands out a
note-off for each of them, and a sustain-pedal release for each channel that
had the pedal down, so no note is left hanging; so does closing the port, or
the link stopping on an error, and those last messages can still be read. ``take_timestamp`` gives each
message's arrival time: the time the board picked up its packet, less how much
earlier the sender stamped it than the packet's last message, so notes sent
together in one packet keep their spacing.

Bluetooth here runs on ``asyncio``, as ``bledev`` does. A program with no event
loop of its own, such as an app polling from a timer, needs nothing more: each
``any()`` runs the loop's waiting tasks once, at most every ``pump_ms``. A
program that runs an event loop calls `ports` from inside it, and the loop runs
the tasks.

``state`` says what the link is doing: ``"advertising"`` (`ports`) or
``"scanning"`` (`connect_ports`), ``"connected"`` or ``"closed"``. ``error`` holds what stopped it, if something did, and
``any()`` raises it once what arrived before it has been read.

Needs ``bledev`` and a firmware with Bluetooth LE: MicroPython with
``aioble``, or CircuitPython. A computer's own Bluetooth MIDI devices
appear among its MIDI ports instead (the ``windows`` and ``linux`` modules
here), once the operating system has connected them: on Linux, BlueZ makes
each one a sequencer port named after the device.
"""

import sys
import time

import asyncio

from . import INOUT, PortIn, PortOut, Stamps, _stamp, ticks_us
from . import ticks_add as _ticks_add

#: Messages waiting for a reader before the oldest are dropped and counted.
QUEUE_LIMIT = 256

# The links open now, advertising, looking or connected: while any is, the
# radio is in use (`in_use`).
_links = []

#: The shortest time between two runs of the event loop's waiting tasks.
PUMP_MS = 4
#: How often the link is checked for a drop, in milliseconds.
WATCH_MS = 100
#: How long `connect_ports` scans for its device each time, in milliseconds.
SCAN_MS = 5000
#: How long `connect_ports` waits between one scan that found nothing and the next.
RETRY_MS = 1000

_MASK = 0x1FFF  # BLE-MIDI timestamps: 13 bits of milliseconds


if hasattr(time, "ticks_ms"):
    _ticks_ms = time.ticks_ms
    _ms_since = time.ticks_diff
else:

    def _ticks_ms():
        return int(time.monotonic() * 1000)

    def _ms_since(end, start):
        return end - start


def available():
    """True when this board's firmware has Bluetooth LE for `ports`.

    It imports the firmware's Bluetooth module and starts nothing. On a
    computer or in a browser it's False: there, a Bluetooth MIDI device the
    system has paired is one of its MIDI ports.
    """
    if sys.implementation.name not in ("micropython", "circuitpython"):
        return False
    if sys.platform in ("webassembly", "emscripten"):
        return False
    for name in ("bluetooth", "_bleio"):
        try:
            __import__(name)
            return True
        except ImportError:
            pass
    return False


def _loop_running():
    try:
        if hasattr(asyncio, "get_running_loop"):
            asyncio.get_running_loop()
        else:
            asyncio.current_task()
        return True
    except RuntimeError:
        return False


if hasattr(asyncio, "sleep_ms"):
    _sleep_ms = asyncio.sleep_ms
else:

    def _sleep_ms(ms):
        return asyncio.sleep(ms / 1000)


class _Held:
    """Which notes are sounding and which channels hold the sustain pedal, from
    the messages handed out, so a dropped link can let them all go."""

    def __init__(self):
        self.notes = bytearray(16 * 16)  # a bit per note, 16 bytes per channel
        self.pedal = 0  # a bit per channel

    def see(self, msg):
        status = msg[0]
        kind = status & 0xF0
        ch = status & 0x0F
        if kind == 0x90 and len(msg) == 3:
            i = ch * 16 + (msg[1] >> 3)
            bit = 1 << (msg[1] & 7)
            if msg[2]:
                self.notes[i] |= bit
            else:
                self.notes[i] &= ~bit & 0xFF
        elif kind == 0x80 and len(msg) == 3:
            self.notes[ch * 16 + (msg[1] >> 3)] &= ~(1 << (msg[1] & 7)) & 0xFF
        elif kind == 0xB0 and len(msg) == 3:
            if msg[1] == 64:
                if msg[2] >= 64:
                    self.pedal |= 1 << ch
                else:
                    self.pedal &= ~(1 << ch)
            elif msg[1] in (120, 123):  # all sound off, all notes off
                for i in range(ch * 16, ch * 16 + 16):
                    self.notes[i] = 0

    def release(self):
        """The messages that let go of everything held, and forget it."""
        out = []
        notes = self.notes
        for ch in range(16):
            for i in range(16):
                bits = notes[ch * 16 + i]
                if bits:
                    for b in range(8):
                        if bits & (1 << b):
                            out.append(bytes((0x80 | ch, i * 8 + b, 0)))
                    notes[ch * 16 + i] = 0
            if self.pedal & (1 << ch):
                out.append(bytes((0xB0 | ch, 64, 0)))
        self.pedal = 0
        return out


class BleIn(PortIn):
    """The input port `ports` makes, and the link behind both ports.

    ``name`` is what the board advertises, ``state`` what the link is doing,
    ``peer`` the address of the device connected (``None`` when none is),
    ``links`` how many connections it has had, ``dropped`` how many messages
    were lost because nothing read them, and ``error`` what stopped the link.
    ``refused`` counts the devices ``accept`` turned away, and
    ``refused_peer`` is the last one's address.
    """

    def __init__(self, name, ble, *, accept=None, pump=None, pump_ms=PUMP_MS, queue_limit=QUEUE_LIMIT, stamps=64):
        PortIn.__init__(self)
        import bledev.midi

        self._midi = bledev.midi
        # One step for every link that pumps, so a read that lands inside
        # another link's step never starts a second loop.
        self._step = bledev.step
        self.name = name
        self.direction = INOUT
        self.state = self._idle
        self.peer = None
        self.links = 0
        self.dropped = 0
        self.error = None
        self.accept = accept
        self.refused = 0
        self.refused_peer = None
        self.queue_limit = queue_limit
        self._ble = ble
        self._port = None
        self._held = _Held()
        self._msgs = []
        self._pending = b""
        self._pos = 0
        self._waiting = 0
        self._stamps = Stamps(stamps)
        self._closed = False
        #: Whether closing turns the radio off: `ports` found it off.
        self.radio_off = False
        self._pump = (not _loop_running()) if pump is None else pump
        if self._pump and sys.implementation.name not in ("micropython", "circuitpython"):
            raise RuntimeError("on CPython, open BLE MIDI ports from inside a running asyncio loop")
        self._pump_ms = pump_ms
        self._pumped = _ticks_ms()
        self._task = asyncio.create_task(self._keep())
        _links.append(self)
        if self._pump:
            self._step()  # starts advertising now, not at the first poll

    # -- the link

    #: What ``state`` says while there's no link.
    _idle = "advertising"

    async def _open(self):
        """The next link's `bledev.midi.Port`, or ``None`` to try again."""
        return await self._midi.serve(self._ble, name=self.name)

    async def _keep(self):
        try:
            while not self._closed:
                self.state = self._idle
                port = await self._open()
                if port is None:
                    continue
                if self._closed:
                    port.close()
                    break
                peer = _address(port.connection.device)
                if self.accept is not None and not self.accept(peer):
                    self.refused += 1
                    self.refused_peer = peer
                    try:
                        await port.aclose()
                    except Exception:  # noqa: BLE001 - it's gone either way, or going
                        port.close()
                    continue
                self._port = port
                self.peer = peer
                self.links += 1
                self.state = "connected"
                while not self._closed and port.connection.is_connected() and port.error is None:
                    await _sleep_ms(WATCH_MS)
                self._drain()  # what arrived before the drop comes first
                self._port = None
                self.peer = None
                self.dropped += port.dropped
                port.close()
                if port.error is not None:
                    raise port.error
                self._queue(self._held.release(), ticks_us())
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - kept, said by state, and raised by any()
            self.error = e
            self.state = "stopped: %s" % (e,)
            self._queue(self._held.release(), ticks_us())

    def _queue(self, messages, now):
        held = self._held
        for msg in messages:
            if len(self._msgs) >= self.queue_limit:
                self.dropped += 1
                continue
            held.see(msg)
            self._msgs.append(msg)
            self._waiting += len(msg)
            _stamp(self._stamps, msg[0], now)

    def _drain(self):
        """Take what the link has into the queue, each message stamped with
        when its packet came, less how much earlier its sender stamped it."""
        port = self._port
        if port is None:
            return
        item = port.take()
        if item is None:
            return
        now = ticks_us()
        items = []
        while item is not None:
            items.append(item)
            item = port.take()
        newest = items[-1][0]
        held = self._held
        for ts, msg in items:
            if len(self._msgs) >= self.queue_limit:
                self.dropped += 1
                continue
            held.see(msg)
            self._msgs.append(msg)
            self._waiting += len(msg)
            _stamp(self._stamps, msg[0], _ticks_add(now, -((newest - ts) & _MASK) * 1000))

    def _service(self):
        if self._pump and not self._closed:
            now = _ticks_ms()
            if _ms_since(now, self._pumped) >= self._pump_ms:
                self._pumped = now
                self._step()
        self._drain()

    # -- the port contract

    def any(self):
        """How many MIDI bytes are waiting, after running the link's tasks.
        Raises what stopped the link once nothing is left to read."""
        if not self._closed and self.error is None:
            self._service()
        if not self._waiting and self.error is not None:
            raise self.error
        return self._waiting

    def readinto(self, buf, nbytes=None):
        """Waiting MIDI bytes into ``buf``, whole messages only; how many, or
        ``None``. A message bigger than the buffer comes out in parts."""
        if not self._waiting and not self.any():
            return None
        size = len(buf) if nbytes is None or nbytes > len(buf) else nbytes
        n = 0
        while n < size:
            pending = self._pending
            pos = self._pos
            if pos >= len(pending):
                if not self._msgs:
                    break
                if n and len(self._msgs[0]) > size - n:
                    break  # the next message won't fit whole: leave it for the next read
                pending = self._pending = self._msgs.pop(0)
                pos = 0
            end = min(len(pending), pos + size - n)
            while pos < end:
                buf[n] = pending[pos]
                n += 1
                pos += 1
            self._pos = pos
        self._waiting -= n
        return n or None

    def read(self, nbytes=None):
        """Waiting MIDI bytes as ``bytes``, or ``None``. A SysEx comes out in
        one piece when ``nbytes`` allows: the read buffer grows to hold the
        next message, so ``adafruit_midi``, which can't join a SysEx handed
        out in parts, gets a long one whole."""
        if not self._waiting and not self.any():
            return None
        pending = self._pending
        need = len(pending) - self._pos if self._pos < len(pending) else len(self._msgs[0])
        n = need if need > len(self._scratch) else len(self._scratch)
        return self._read(n if nbytes is None or nbytes > n else nbytes)

    def write(self, buf, nbytes=None):
        port = self._port
        if port is None:
            raise OSError("BLE MIDI: no device connected")
        return port.write(buf, nbytes)

    def close(self):
        """Stop advertising and drop the link. A note still sounding gets
        its note-off, left to be read. The radio goes back off if `ports`
        found it off."""
        if self._closed:
            return
        self._closed = True
        self.state = "closed"
        if self in _links:
            _links.remove(self)
        self._drain()
        port = self._port
        self._port = None
        if port is not None:
            port.close()
        self._queue(self._held.release(), ticks_us())
        self._task.cancel()
        if self._pump:
            try:
                self._step()  # lets the cancel and the disconnect run
            except Exception:  # noqa: BLE001 - closing either way
                pass
        if self.radio_off:
            _radio_stop(self._ble)

    deinit = close


class BleCentralIn(BleIn):
    """The input port `connect_ports` makes, and the link behind both ports:
    `BleIn`, with the board as the central that finds and connects.

    ``name`` is the device it looks for (``None``: the first BLE-MIDI device
    found), ``misses`` how many scans or connections have failed, and
    ``miss`` why the last one did. Those failures aren't the link stopping:
    it tries again after ``retry_ms``.
    """

    _idle = "scanning"

    def __init__(self, name, ble, *, scan_ms=SCAN_MS, retry_ms=RETRY_MS, connect_options=None, **options):
        import bledev

        # Set before BleIn starts the link, which opens it at once.
        self.scan_ms = scan_ms
        self.retry_ms = retry_ms
        self.misses = 0
        self.miss = None
        self._options = dict(connect_options or {})
        self._errors = (bledev.BLEError, bledev.UnsupportedError)
        BleIn.__init__(self, name, ble, **options)

    async def _open(self):
        retry, unsupported = self._errors
        try:
            return await self._midi.connect(self._ble, name=self.name, timeout_ms=self.scan_ms, **self._options)
        except unsupported:
            raise  # this adapter can't be a central: stop, and say so
        except retry as e:  # not found, or it went before the link was set up
            self.misses += 1
            self.miss = e
            await _sleep_ms(self.retry_ms)
            return None


def _address(device):
    """The device's address, or ``None`` when the radio didn't say which it
    is (some firmware reports a central that is slow to answer at connection
    as all zeros)."""
    address = device.address
    if not address or address == "00:00:00:00:00:00":
        return None
    return address


class BleOut(PortOut):
    """The output port `ports` makes: it writes to whatever is connected, and
    raises ``OSError`` when nothing is."""

    def __init__(self, link):
        self.link = link

    def write(self, buf, nbytes=None):
        return self.link.write(buf, nbytes)

    def close(self):
        self.link.close()

    deinit = close


def ports(name=None, *, adapter=None, accept=None, pump=None, pump_ms=PUMP_MS, queue_limit=QUEUE_LIMIT):
    """``(midi_in, midi_out)``: advertise BLE-MIDI as ``name`` and serve
    every connection, one at a time.

    Args:
        name: what the board advertises; the board's name when ``None``.
            On Windows the PC's own Bluetooth name, and it must stay ``None``.
        adapter: a ``bledev`` adapter; ``bledev.auto.adapter()`` when ``None``.
        accept: ``accept(address)``, asked as each device connects, with its
            address (``"aa:bb:cc:dd:ee:ff"``, or ``None`` when the radio
            didn't say): a false answer drops the device before anything it
            sends is read. ``None`` lets every device in.
        pump: whether ``any()`` runs the event loop's waiting tasks. ``None``
            decides from whether a loop is running when `ports` is called.
        pump_ms: the shortest time between two of those runs.
        queue_limit: messages kept for a reader that isn't reading.

    A radio that was off is turned on here, and turned off again when the
    input closes or fails to start, so its memory goes back to the board.

    Raises:
        ImportError: ``bledev`` (or MicroPython's ``aioble``) isn't installed.
    """
    return _open_ports(BleIn, name, adapter, accept=accept, pump=pump, pump_ms=pump_ms, queue_limit=queue_limit)


def connect_ports(
    name=None,
    *,
    adapter=None,
    pump=None,
    pump_ms=PUMP_MS,
    queue_limit=QUEUE_LIMIT,
    scan_ms=SCAN_MS,
    retry_ms=RETRY_MS,
    **connect_options,
):
    """``(midi_in, midi_out)``: find the BLE-MIDI device advertising as
    ``name``, connect to it, and connect again whenever the link drops.

    Args:
        name: the device's advertised name; ``None`` takes the first device
            advertising the BLE-MIDI service.
        adapter: a ``bledev`` adapter; ``bledev.auto.adapter()`` when ``None``.
        pump: whether ``any()`` runs the event loop's waiting tasks. ``None``
            decides from whether a loop is running when this is called.
        pump_ms: the shortest time between two of those runs.
        queue_limit: messages kept for a reader that isn't reading.
        scan_ms: how long each scan looks before it counts as a miss.
        retry_ms: how long to wait after a miss before scanning again.
        connect_options: passed to ``bledev.midi.connect`` and on to the
            device's ``connect()``, such as ``min_conn_interval_us``.

    It returns at once, scanning: ``midi_in.state`` turns ``"connected"``
    when the device is found, and reads return ``None`` until then. Writes
    raise ``OSError`` while nothing is connected.

    Raises:
        ImportError: ``bledev`` (or MicroPython's ``aioble``) isn't installed.
    """
    return _open_ports(
        BleCentralIn,
        name,
        adapter,
        pump=pump,
        pump_ms=pump_ms,
        queue_limit=queue_limit,
        scan_ms=scan_ms,
        retry_ms=retry_ms,
        connect_options=connect_options,
    )


def _open_ports(cls, name, adapter, **options):
    import bledev.midi  # noqa: F401 - raises here, before anything starts, when it's missing

    was_on = _radio_on()
    try:
        if adapter is None:
            import bledev.auto

            adapter = bledev.auto.adapter()
        if name is None and cls is BleIn:
            import boarddev

            # Windows advertises the PC's own name, so it stays None there.
            if adapter.capabilities().get("advertise_name", True):
                name = boarddev.name()
        link = cls(name, adapter, **options)
    except Exception:
        # A radio that failed to start keeps what it took, internal RAM
        # the board's other drivers need, until it's turned off again.
        if was_on is False:
            _radio_stop(adapter)
        raise
    link.radio_off = was_on is False
    return link, BleOut(link)


def in_use():
    """True while a BLE-MIDI link is open: advertising, looking for its device, or connected."""
    return bool(_links)


def _radio_on():
    """Whether the radio is on, or None where asking would turn it on."""
    if sys.implementation.name != "micropython":
        return None
    try:
        import bluetooth
    except ImportError:  # a stand-in adapter on a build without a radio
        return None
    return bool(bluetooth.BLE().active())


def _radio_stop(adapter):
    if adapter is not None:
        adapter.close()
    else:
        import bluetooth

        bluetooth.BLE().active(False)
