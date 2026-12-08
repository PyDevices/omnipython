# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""midiports' BLE MIDI port, checked over ``bledev.fake``.

A plain script, not unittest, so the same file runs on CPython and on
MicroPython::

    python tests/midiports_ble_checks.py
    micropython tests/midiports_ble_checks.py
    python tests/midiports_ble_checks.py --plant=no-release   # must FAIL

The board's side is ``midiports.ble.ports()`` on a fake peripheral; the other
side is ``bledev.midi.connect()`` on a fake central, the way a controller or a
phone connects. The other way round, ``midiports.ble.connect_ports()`` is the
board as a fake central, and ``bledev.midi.serve()`` on a fake peripheral is
the foot controller it finds, connects to, and connects to again after the
controller drops the link. The packet format itself (timestamps, running status, SysEx
across packets) is checked against hand-worked vectors in
``bledev_midi_codec.py``; these checks follow it through to the port: whole
messages out, arrival stamps that keep a packet's spacing, and notes let go
when the link drops.

``--plant=NAME`` breaks the port one way (see ``PLANTS``) to show a check
catches it. ``tests/test_midiports.py`` runs this every way.
"""

import sys

try:
    _here = __file__
except NameError:  # pragma: no cover
    _here = sys.argv[0]
_sep = "\\" if "\\" in _here else "/"
_dir = _here.rsplit(_sep, 1)[0] if _sep in _here else "."
sys.path.insert(0, _dir + _sep + ".." + _sep + "lib")
sys.path.insert(0, _dir + _sep + ".." + _sep + "packages" + _sep + "midiports")

import asyncio

import bledev
from bledev import midi
from bledev.fake import Air, FakeBLE

import midiports
from midiports import ble

MICROPYTHON = sys.implementation.name == "micropython"
#: ``--adafruit=DIR`` (where ``adafruit_midi/`` is, as test_midiports.py
#: fetches it) adds the checks that run Adafruit's library over the port.
ADAFRUIT = False
CHECK_TIMEOUT_S = 10
NAME = "synth"
PEDAL = "footctrl"

#: Faults the checks must catch.
PLANTS = ("no-release", "flat-stamps", "split-message", "radio-left-on", "accept-ignored", "nested-step")

TESTS = []


def check(fn):
    TESTS.append(fn)
    return fn


class Failed(Exception):
    pass


def expect(cond, message="expectation failed"):
    if not cond:
        raise Failed(message)


def equal(a, b, what="value"):
    if a != b:
        raise Failed("%s: %r != %r" % (what, a, b))


def _plant(name):
    if name == "no-release":
        ble._Held.release = lambda self: []
    elif name == "flat-stamps":
        ble._ticks_add = lambda t, d: t
    elif name == "split-message":
        def take(self, _take=midi.Port.take):
            item = _take(self)
            if item is not None and len(item[1]) == 3:
                return item[0], item[1][:2]
            return item

        midi.Port.take = take
    elif name == "radio-left-on":
        ble._radio_stop = lambda adapter: None
    elif name == "accept-ignored":
        ble._address = lambda device: "00:00:00:00:00:01"
    elif name == "nested-step":
        async def one_pass():
            await asyncio.sleep(0)

        bledev.step = lambda: asyncio.run(one_pass())
    else:
        raise SystemExit("no plant %r" % name)


async def pair(air, mtu=midi.MTU):
    """The board's ports and a controller connected to them."""
    board = FakeBLE(air=air)
    controller = FakeBLE(air=air, peripheral=False)
    midi_in, midi_out = ble.ports(NAME, adapter=board)
    expect(not midi_in._pump, "ports() inside a loop leaves the loop to run the tasks")
    equal(midi_in.state, "advertising", "state before a connection")
    client = await midi.connect(controller, name=NAME, mtu=mtu, timeout_ms=2000)
    await until(lambda: midi_in.state == "connected")
    return midi_in, midi_out, client, controller


async def until(cond, ms=2000):
    for _ in range(ms):
        if cond():
            return
        await asyncio.sleep(0.001)
    raise Failed("waited %d ms" % ms)


async def messages(port, n, ms=3000, buf=None):
    """``n`` whole messages read from ``port``."""
    buf = buf or bytearray(64)
    out = []
    for _ in range(ms):
        while True:
            k = port.readinto(buf)
            if not k:
                break
            out.extend(split(bytes(buf[:k])))
        if len(out) >= n:
            return out
        await asyncio.sleep(0.001)
    raise Failed("%d of %d messages came" % (len(out), n))


def split(data):
    """Whole messages from bytes a port handed out, checking each is whole."""
    out = []
    i = 0
    while i < len(data):
        status = data[i]
        expect(status >= 0x80, "a read starts with a status byte, not %02x" % status)
        if status == 0xF0:
            end = data.index(b"\xf7", i) + 1
        else:
            end = i + 1 + midiports.message_length(status)
        expect(end <= len(data), "a message split across reads: %s" % data[i:].hex() if hasattr(data, "hex") else "split")
        out.append(data[i:end])
        i = end
    return out


@check
async def available_is_false_without_a_radio(air):
    import sys as _sys

    has = False
    for name in ("bluetooth", "_bleio"):
        try:
            __import__(name)
            has = True
        except ImportError:
            pass
    equal(ble.available(), has and _sys.implementation.name != "cpython", "available()")


@check
async def nothing_waits_before_a_connection(air):
    midi_in, midi_out, client, _ = await pair(air)
    equal(midi_in.any(), 0, "any() with nothing sent")
    equal(midi_in.read(), None, "read() with nothing sent")
    equal(midi_in.readinto(bytearray(8)), None, "readinto() with nothing sent")
    equal(midi_in.take_timestamp(), None, "no stamp with nothing sent")
    equal(midi_in.links, 1, "one link")
    midi_in.close()


@check
async def running_status_comes_out_whole(air):
    midi_in, _, client, _ = await pair(air)
    client.write(b"\x90\x3c\x64\x3e\x50\xc0\x05\x07")  # running status, and a one-byte one
    got = await messages(midi_in, 4)
    equal(got, [b"\x90\x3c\x64", b"\x90\x3e\x50", b"\xc0\x05", b"\xc0\x07"], "messages")
    for _ in range(4):
        expect(midi_in.take_timestamp() is not None, "a stamp for each message")
    equal(midi_in.take_timestamp(), None, "no more stamps than messages")
    midi_in.close()


@check
async def a_packets_spacing_survives_in_its_stamps(air):
    midi_in, _, client, _ = await pair(air)
    # Three notes in one packet, stamped 0, 10 and 30 ms apart on the
    # sender's clock, across the 13-bit wrap.
    for ts, note in ((8180, 60), (8190, 64), (18, 67)):
        client.send(bytes((0x90, note, 100)), timestamp=ts)
    await messages(midi_in, 3)
    a, b, c = midi_in.take_timestamp(), midi_in.take_timestamp(), midi_in.take_timestamp()
    equal(midiports.ticks_diff(b, a), 10000, "10 ms between the first two")
    equal(midiports.ticks_diff(c, b), 20000, "20 ms, across the wrap")
    midi_in.close()


@check
async def sysex_across_packets_is_one_message(air):
    midi_in, _, client, _ = await pair(air, mtu=23)
    sysex = bytes([0xF0] + [i % 128 for i in range(300)] + [0xF7])
    client.write(sysex + b"\x90\x40\x40")
    got = await messages(midi_in, 2, buf=bytearray(400))
    equal(got, [sysex, b"\x90\x40\x40"], "a 302-byte SysEx at MTU 23, then a note")
    midi_in.close()


@check
async def sysex_of_64_and_1024_bytes_go_both_ways(air):
    midi_in, midi_out, client, _ = await pair(air)
    small = bytes([0xF0] + [i % 128 for i in range(62)] + [0xF7])
    large = bytes([0xF0] + [(i * 7) % 128 for i in range(1022)] + [0xF7])
    equal((len(small), len(large)), (64, 1024), "the two sizes")
    client.write(small + large + b"\x90\x40\x40")
    got = await messages(midi_in, 3, buf=bytearray(1100))
    equal(got, [small, large, b"\x90\x40\x40"], "up: a 64-byte and a 1 KB SysEx, then a note")
    midi_out.write(small + large)
    first = await client.receive(timeout_ms=2000)
    second = await client.receive(timeout_ms=2000)
    equal([first[1], second[1]], [small, large], "down: the same two, whole")
    midi_in.close()


@check
async def adafruit_midi_round_trip(air):
    if not ADAFRUIT:
        print("     (skipped: no --adafruit=DIR)")
        return
    import adafruit_midi
    from adafruit_midi.control_change import ControlChange
    from adafruit_midi.note_off import NoteOff
    from adafruit_midi.note_on import NoteOn
    from adafruit_midi.system_exclusive import SystemExclusive
    from adafruit_midi.timing_clock import TimingClock

    midi_in, midi_out, client, _ = await pair(air)
    board = adafruit_midi.MIDI(midi_in=midi_in, midi_out=midi_out, in_channel=0, out_channel=0, in_buf_size=1100)
    # controller -> board: the bytes a controller sends, parsed by adafruit_midi
    client.write(b"\x90\x3c\x64\x3e\x50\x80\x3c\x00\xb0\x07\x7f")  # running status
    client.write(bytes([0xF0, 0x7D] + list(range(61)) + [0xF7]))  # a 64-byte SysEx
    client.write(bytes([0xF0, 0x7D] + [i % 128 for i in range(1021)] + [0xF7]))  # 1 KB
    client.write(b"\xf8")
    seen = []
    for _ in range(3000):
        message = board.receive()
        if message is not None:
            seen.append(message)
        if len(seen) >= 7:
            break
        await asyncio.sleep(0.001)
    equal(len(seen), 7, "seven messages parsed")
    expect(isinstance(seen[0], NoteOn) and seen[0].note == 0x3C and seen[0].velocity == 0x64, "NoteOn 60")
    expect(isinstance(seen[1], NoteOn) and seen[1].note == 0x3E and seen[1].velocity == 0x50, "NoteOn 62 on running status")
    expect(isinstance(seen[2], NoteOff) or (isinstance(seen[2], NoteOn) and seen[2].velocity == 0), "note off")
    expect(isinstance(seen[3], ControlChange) and seen[3].control == 7 and seen[3].value == 127, "control change")
    # A clock byte may pass a SysEx that waits for room in the reader's buffer.
    sysex = [m for m in seen if isinstance(m, SystemExclusive)]
    expect(len(sysex) == 2, "two SysEx messages, got " + str([type(m).__name__ for m in seen]))
    equal([len(m.data) for m in sysex], [61, 1021], "the 64-byte and 1 KB SysEx, whole and in order")
    expect(len([m for m in seen if isinstance(m, TimingClock)]) == 1, "a clock byte")
    # board -> controller: adafruit_midi's bytes arrive whole, stamped
    board.send(NoteOn(72, 100))
    board.send(SystemExclusive([0x7D], bytes(range(61))))
    board.send(NoteOff(72, 0))
    ts, message = await client.receive(timeout_ms=1000)
    equal(message, b"\x90\x48\x64", "NoteOn out")
    expect(0 <= ts <= 0x1FFF, "a 13-bit timestamp")
    _, message = await client.receive(timeout_ms=1000)
    equal(message, bytes([0xF0, 0x7D] + list(range(61)) + [0xF7]), "SysEx out")
    _, message = await client.receive(timeout_ms=1000)
    equal(message[0] & 0xF0, 0x80, "NoteOff out")
    midi_in.close()


@check
async def four_hundred_notes_and_a_hundred_chords_arrive(air):
    midi_in, _, client, _ = await pair(air)
    sent = []
    for i in range(400):
        sent.append(bytes((0x90 | (i % 16), 36 + i % 60, 1 + i % 127)))
        sent.append(bytes((0x80 | (i % 16), 36 + i % 60, 0)))
    for i in range(100):
        root = 40 + i % 30
        for k in (0, 4, 7, 12):
            sent.append(bytes((0x91, root + k, 90)))
        for k in (0, 4, 7, 12):
            sent.append(bytes((0x81, root + k, 0)))
    got = []
    for i in range(0, len(sent), 16):
        client.write(b"".join(sent[i:i + 16]))
        got.extend(await messages(midi_in, 0, ms=1))
        await asyncio.sleep(0.002)
    await client.drain()
    got.extend(await messages(midi_in, len(sent) - len(got)))
    equal(len(got), len(sent), "message count")
    equal(got, sent, "every message, in order")
    equal(midi_in.dropped, 0, "dropped")
    midi_in.close()


@check
async def a_dropped_link_lets_every_held_note_go(air):
    midi_in, _, client, controller = await pair(air)
    client.write(b"\x90\x3c\x64\x40\x64\xb0\x40\x7f\x92\x43\x50\x90\x3e\x40\x80\x3e\x00\x93\x30\x40\x93\x30\x00")
    await messages(midi_in, 7)
    while midi_in.take_timestamp() is not None:
        pass
    await client.aclose()  # the controller goes, notes 60 and 64 (pedal down) and 67 still on
    got = await messages(midi_in, 4)
    equal(got, [b"\x80\x3c\x00", b"\x80\x40\x00", b"\xb0\x40\x00", b"\x82\x43\x00"], "note-offs and pedal up after the drop")
    expect(midi_in.take_timestamp() is not None, "the note-offs are stamped")
    await until(lambda: midi_in.state == "advertising")
    # It advertises again, and the next controller plays.
    client = await midi.connect(controller, name=NAME, timeout_ms=2000)
    await until(lambda: midi_in.state == "connected")
    equal(midi_in.links, 2, "a second link")
    client.write(b"\x90\x45\x60")
    equal(await messages(midi_in, 1), [b"\x90\x45\x60"], "the next controller's note")
    midi_in.close()
    equal(midi_in.state, "closed", "state after close")
    equal(await messages(midi_in, 1), [b"\x80\x45\x00"], "the note-off closing left")
    equal(midi_in.any(), 0, "then a closed port has nothing")


@check
async def a_refused_device_is_dropped_and_the_next_one_plays(air):
    board = FakeBLE(air=air)
    stranger = FakeBLE(air=air, peripheral=False)
    mine = FakeBLE(air=air, peripheral=False)
    asked = []

    def accept(address):
        asked.append(address)
        return address == mine.address

    midi_in, _ = ble.ports(NAME, adapter=board, accept=accept)
    try:
        # Dropped at once, before it has even subscribed; connect() tries
        # again, and is dropped again each time.
        await midi.connect(stranger, name=NAME, timeout_ms=2000)
        raise Failed("the stranger got a link")
    except bledev.DisconnectedError:
        pass
    expect(midi_in.refused >= 1, "the stranger was refused")
    equal(midi_in.refused_peer, stranger.address, "who was refused")
    await until(lambda: midi_in.state == "advertising")
    equal(midi_in.links, 0, "a refused device is not a link")
    client = await midi.connect(mine, name=NAME, timeout_ms=2000)
    await until(lambda: midi_in.state == "connected")
    equal(midi_in.peer, mine.address, "the device let in")
    equal(asked, [stranger.address] * midi_in.refused + [mine.address], "accept asked about each, with its address")
    client.write(b"\x90\x45\x60")
    equal(await messages(midi_in, 1), [b"\x90\x45\x60"], "only the accepted device's note arrives")
    midi_in.close()


@check
async def closing_lets_every_held_note_go(air):
    midi_in, _, client, _ = await pair(air)
    client.write(b"\x90\x3c\x64\xb3\x40\x7f")
    await messages(midi_in, 2)
    midi_in.close()  # notes 60 and the pedal on channel 4 still down
    equal(await messages(midi_in, 2), [b"\x80\x3c\x00", b"\xb3\x40\x00"], "note-off and pedal up after close")
    equal(midi_in.any(), 0, "then nothing")


@check
async def the_output_reaches_the_controller(air):
    midi_in, midi_out, client, _ = await pair(air)
    midi_out.write(b"\xb0\x07\x40")
    ts, message = await client.receive(timeout_ms=1000)
    equal(message, b"\xb0\x07\x40", "board -> controller")
    midi_in.close()
    try:
        midi_out.write(b"\x90\x3c\x40")
    except OSError:
        pass
    else:
        raise Failed("a write with nothing connected raises")


@check
async def a_failure_is_raised_not_hidden(air):
    class Broken(FakeBLE):
        async def advertise(self, *args, **kwargs):
            raise OSError(19, "radio gone")

    midi_in, _ = ble.ports(NAME, adapter=Broken(air=air))
    await asyncio.sleep(0.01)
    expect(midi_in.state.startswith("stopped"), "state says it stopped: %r" % midi_in.state)
    for _ in range(2):  # and keeps saying so
        try:
            midi_in.any()
        except OSError:
            pass
        else:
            raise Failed("any() raises what stopped the link")


@check
async def a_radio_found_off_goes_back_off(air):
    radio, link = ble._radio_on, ble.BleIn
    stops = []

    class Counted(FakeBLE):
        def close(self):
            stops.append(1)
            FakeBLE.close(self)

    def broken(*args, **kwargs):
        raise OSError(116, "ETIMEDOUT")

    try:
        ble._radio_on = lambda: True  # a radio something else turned on: left on
        midi_in, _ = ble.ports(NAME, adapter=Counted(air=air))
        midi_in.close()
        equal(len(stops), 0, "radio stops when it was found on")
        ble._radio_on = lambda: False
        midi_in, _ = ble.ports(NAME, adapter=Counted(air=air))
        midi_in.close()
        equal(len(stops), 1, "radio stops after close() when it was found off")
        ble.BleIn = broken
        try:
            ble.ports(NAME, adapter=Counted(air=air))
        except OSError:
            pass
        else:
            raise Failed("a radio that fails to start raises")
        equal(len(stops), 2, "radio stops after a failure to start")
    finally:
        ble._radio_on, ble.BleIn = radio, link


# -- the board as the central: connect_ports() ------------------------------------------


async def pedal_pair(air):
    """The board's ports connected to a foot controller that was waiting."""
    pedal = FakeBLE(air=air)
    board = FakeBLE(air=air, peripheral=False)
    serving = asyncio.create_task(midi.serve(pedal, name=PEDAL, timeout_ms=3000))
    midi_in, midi_out = ble.connect_ports(PEDAL, adapter=board, scan_ms=300, retry_ms=5)
    expect(not midi_in._pump, "connect_ports() inside a loop leaves the loop to run the tasks")
    equal(midi_in.state, "scanning", "state before it finds the controller")
    port = await serving
    await until(lambda: midi_in.state == "connected")
    return midi_in, midi_out, port, pedal


@check
async def connect_ports_finds_the_controller_and_reads_it_whole(air):
    midi_in, midi_out, pedal_port, _ = await pedal_pair(air)
    equal(midi_in.read(), None, "read() with nothing sent")
    equal(midi_in.links, 1, "one link")
    pedal_port.write(b"\xb0\x40\x7f\x40\x00\x90\x3c\x64")  # running status, then a note
    got = await messages(midi_in, 3)
    equal(got, [b"\xb0\x40\x7f", b"\xb0\x40\x00", b"\x90\x3c\x64"], "messages")
    for _ in range(3):
        expect(midi_in.take_timestamp() is not None, "a stamp for each message")
    equal(midi_in.take_timestamp(), None, "no more stamps than messages")
    midi_out.write(b"\xc0\x05")
    _, message = await pedal_port.receive(timeout_ms=1000)
    equal(message, b"\xc0\x05", "board -> controller")
    midi_in.close()
    equal(await messages(midi_in, 1), [b"\x80\x3c\x00"], "the note-off closing left")


@check
async def connect_ports_scans_until_the_controller_is_switched_on(air):
    board = FakeBLE(air=air, peripheral=False)
    midi_in, _ = ble.connect_ports(PEDAL, adapter=board, scan_ms=20, retry_ms=5)
    await until(lambda: midi_in.misses >= 2)
    equal(midi_in.state, "scanning", "still scanning after scans that found nothing")
    expect(midi_in.error is None, "a scan that finds nothing doesn't stop the link")
    equal(midi_in.any(), 0, "nothing to read meanwhile")
    port = await midi.serve(FakeBLE(air=air), name=PEDAL, timeout_ms=3000)
    await until(lambda: midi_in.state == "connected")
    port.write(b"\x90\x40\x40")
    equal(await messages(midi_in, 1), [b"\x90\x40\x40"], "the late controller's note")
    midi_in.close()


@check
async def connect_ports_reconnects_after_a_drop_and_lets_notes_go(air):
    midi_in, _, pedal_port, pedal = await pedal_pair(air)
    pedal_port.write(b"\x90\x3c\x64\xb1\x40\x7f")
    await messages(midi_in, 2)
    while midi_in.take_timestamp() is not None:
        pass
    serving = asyncio.create_task(midi.serve(pedal, name=PEDAL, timeout_ms=3000))
    await pedal_port.aclose()  # the controller drops the link, note 60 and channel 2's pedal down
    got = await messages(midi_in, 2)
    equal(got, [b"\x80\x3c\x00", b"\xb1\x40\x00"], "note-off and pedal up after the drop")
    expect(midi_in.take_timestamp() is not None, "the note-off is stamped")
    pedal_port = await serving  # and it's found again
    await until(lambda: midi_in.state == "connected")
    equal(midi_in.links, 2, "a second link")
    pedal_port.write(b"\x90\x45\x60")
    equal(await messages(midi_in, 1), [b"\x90\x45\x60"], "a note on the second link")
    midi_in.close()
    equal(midi_in.state, "closed", "state after close")


@check
async def connect_ports_without_a_central_says_so(air):
    midi_in, _ = ble.connect_ports(PEDAL, adapter=FakeBLE(air=air, central=False), scan_ms=20, retry_ms=5)
    await until(lambda: midi_in.error is not None)
    expect(midi_in.state.startswith("stopped"), "state says it stopped: %r" % midi_in.state)
    try:
        midi_in.any()
    except Exception:
        pass
    else:
        raise Failed("any() raises what stopped the link")


def pumped(air):
    """With no loop running, ``any()`` runs the link's tasks itself, as an
    app polling from a timer needs (MicroPython: one event loop for all)."""
    board = FakeBLE(air=air)
    controller = FakeBLE(air=air, peripheral=False)
    midi_in, _ = ble.ports(NAME, adapter=board, pump_ms=0)
    expect(midi_in._pump, "ports() outside a loop runs the tasks itself")
    box = {}

    async def play():
        client = await midi.connect(controller, name=NAME, timeout_ms=2000)
        client.write(b"\x90\x3c\x64\x40\x64")
        await client.drain()
        box["client"] = client

    task = asyncio.create_task(play())
    got = []
    buf = bytearray(16)
    for _ in range(5000):
        k = midi_in.readinto(buf)
        if k:
            got.extend(split(bytes(buf[:k])))
        if len(got) >= 2:
            break
    equal(got, [b"\x90\x3c\x64", b"\x90\x40\x64"], "notes read by polling alone")
    equal(midi_in.state, "connected", "state")
    task.cancel()
    midi_in.close()


def pumped_central(air):
    """connect_ports() with no loop running: polling alone finds the
    controller, reads it, and finds it again after it drops the link."""
    pedal = FakeBLE(air=air)
    board = FakeBLE(air=air, peripheral=False)
    midi_in, _ = ble.connect_ports(PEDAL, adapter=board, pump_ms=0, scan_ms=300, retry_ms=5)
    expect(midi_in._pump, "connect_ports() outside a loop runs the tasks itself")
    box = {}

    async def pedal_side():
        for round_ in range(2):
            port = await midi.serve(pedal, name=PEDAL, timeout_ms=3000)
            port.write(bytes((0x90, 0x3C + round_, 0x64)))
            await port.drain()
            for _ in range(300):
                if box.get("heard", 0) > round_:
                    break
                await asyncio.sleep(0.001)
            await port.aclose()

    task = asyncio.create_task(pedal_side())
    got = []
    buf = bytearray(16)
    for _ in range(50000):
        k = midi_in.readinto(buf)
        if k:
            got.extend(split(bytes(buf[:k])))
            box["heard"] = len([m for m in got if m[0] == 0x90])
        if len(got) >= 4:
            break
    equal(got, [b"\x90\x3c\x64", b"\x80\x3c\x00", b"\x90\x3d\x64", b"\x80\x3d\x00"],
          "a note, its note-off at the drop, and the same on the second link, by polling alone")
    equal(midi_in.links, 2, "two links")
    task.cancel()
    midi_in.close()


def read_inside_a_task(air):
    """A read from inside a running task, which is where a timer's callback
    lands while one port's tasks run, leaves that task able to wait, and both
    links still carry notes. Two loops nested there once ended with the outer
    task having no current task: ``'NoneType' object has no attribute 'data'``
    at its next wait, and a central whose scan died that way."""
    board = FakeBLE(air=air)
    controller = FakeBLE(air=air, peripheral=False)
    pedal = FakeBLE(air=air)
    scanner = FakeBLE(air=air, peripheral=False)
    midi_in, _ = ble.ports(NAME, adapter=board, pump_ms=0)
    pedal_in, _ = ble.connect_ports(PEDAL, adapter=scanner, pump_ms=0, scan_ms=300, retry_ms=5)
    box = {"waits": 0}
    turn = asyncio.Event()

    async def ticker():
        while "done" not in box:
            turn.set()
            await asyncio.sleep_ms(1)

    async def reader():
        # What a timer callback does when it lands here: read both ports.
        try:
            me = asyncio.current_task()
            for _ in range(200):
                midi_in.any()
                pedal_in.any()
                # Checked before the wait: with no current task, MicroPython's
                # wait crashes the unix build outright.
                if asyncio.current_task() is not me:
                    raise Failed("another task is current")
                turn.clear()
                await turn.wait()
                box["waits"] += 1
        except Exception as e:  # noqa: BLE001 - reported here, as nothing else can
            # Nested loops there also take the outer step's own task, so it
            # never returns: report and stop the run instead of hanging.
            print("FAIL read_inside_a_task -", type(e).__name__, e)
            raise SystemExit(1)
        box["done"] = True

    async def play():
        client = await midi.connect(controller, name=NAME, timeout_ms=2000)
        client.write(b"\x90\x3c\x64")
        await client.drain()
        box["client"] = client

    async def pedal_side():
        port = await midi.serve(pedal, name=PEDAL, timeout_ms=3000)
        port.write(b"\x90\x40\x64")
        await port.drain()
        box["pedal"] = port

    tasks = [asyncio.create_task(f()) for f in (ticker, reader, play, pedal_side)]
    got = []
    heard = []
    buf = bytearray(16)
    for _ in range(50000):
        k = midi_in.readinto(buf)
        if k:
            got.extend(split(bytes(buf[:k])))
        k = pedal_in.readinto(buf)
        if k:
            heard.extend(split(bytes(buf[:k])))
        if "done" in box and got and heard:
            break
    for task in tasks:
        task.cancel()
    try:
        equal(box["waits"], 200, "waits after a read inside the task")
        equal(pedal_in.error, None, "the central's link")
        equal(got, [b"\x90\x3c\x64"], "the controller's note")
        equal(heard, [b"\x90\x40\x64"], "the pedal's note, through the central")
    finally:
        midi_in.close()
        pedal_in.close()


def run(only=None):
    failed = 0
    count = 0
    for fn in TESTS:
        if only and fn.__name__ not in only:
            continue
        count += 1
        if MICROPYTHON:
            asyncio.new_event_loop()
        try:
            asyncio.run(asyncio.wait_for(fn(Air()), CHECK_TIMEOUT_S))
        except Exception as e:
            failed += 1
            print("FAIL", fn.__name__, "-", type(e).__name__, e)
        else:
            print("PASS", fn.__name__)
    if MICROPYTHON and (not only or "pumped" in only):
        count += 1
        asyncio.new_event_loop()
        try:
            pumped(Air())
        except Exception as e:
            failed += 1
            print("FAIL pumped -", type(e).__name__, e)
        else:
            print("PASS pumped")
    if MICROPYTHON and (not only or "pumped_central" in only):
        count += 1
        asyncio.new_event_loop()
        try:
            pumped_central(Air())
        except Exception as e:
            failed += 1
            print("FAIL pumped_central -", type(e).__name__, e)
        else:
            print("PASS pumped_central")
    if MICROPYTHON and (not only or "read_inside_a_task" in only):
        count += 1
        asyncio.new_event_loop()
        try:
            read_inside_a_task(Air())
        except Exception as e:
            failed += 1
            print("FAIL read_inside_a_task -", type(e).__name__, e)
        else:
            print("PASS read_inside_a_task")
    print("%d checks, %d failed (%s)" % (count, failed, sys.implementation.name))
    return failed


def main(argv):
    only = []
    for arg in argv:
        if arg.startswith("--adafruit="):
            global ADAFRUIT
            ADAFRUIT = True
            sys.path.insert(0, arg.split("=", 1)[1])
        elif arg.startswith("--plant="):
            _plant(arg.split("=", 1)[1])
            print("PLANTED", arg.split("=", 1)[1])
        else:
            only.append(arg)
    sys.exit(1 if run(only) else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
