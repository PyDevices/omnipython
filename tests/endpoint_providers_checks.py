# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Checks of the desktop endpointkit providers, runnable on MicroPython and CPython.

    python tests/endpoint_providers_checks.py           # from the repo root, or
    micropython tests/endpoint_providers_checks.py

Each provider runs against a stand-in for its hardware, then once against
the host to show it lists without failing. test_endpoint_providers.py runs
this under both interpreters.
"""

import binascii
import os
import sys

_root = os.getcwd()
for _p in ("lib", "utils", "packages/endpointkit", "packages/midiports"):
    sys.path.insert(0, _root + "/" + _p)

import endpointkit  # noqa: E402
from endpointkit import Registry  # noqa: E402

FAILS = []


def check(cond, what):
    if not cond:
        FAILS.append(what)
        print("FAIL", what)


def ids(eps):
    return [ep.id for ep in eps]


# -- MIDI ------------------------------------------------------------------------


class FakePortIn:
    def __init__(self, data):
        self.data = list(data)
        self.closed = False

    def readinto(self, buf, nbytes=None):
        if not self.data:
            return None
        chunk = self.data.pop(0)
        buf[: len(chunk)] = chunk
        return len(chunk)

    def read(self, nbytes=None):
        buf = bytearray(64)
        n = self.readinto(buf, nbytes)
        return bytes(buf[:n]) if n else None

    def any(self):
        return sum(len(c) for c in self.data)

    def take_timestamp(self):
        return 7

    def close(self):
        self.closed = True


class FakePortOut:
    def __init__(self):
        self.sent = []
        self.closed = False

    def write(self, buf, nbytes=None):
        self.sent.append(bytes(buf[:nbytes]))
        return nbytes

    def close(self):
        self.closed = True


class FakeMidiBackend:
    __name__ = "midiports.fakemidi"

    def __init__(self):
        from midiports import PortInfo

        self.PortInfo = PortInfo
        self.ports = [
            PortInfo("in:0", "Keys", "in"),
            PortInfo("in:1", "Pad", "in"),
            PortInfo("in:2", "Pad", "in"),
            PortInfo("out:0", "Synth", "out"),
            PortInfo("out:1", "Drums", "out"),
        ]
        self.opened = {}

    def available(self):
        return tuple(self.ports)

    def open_port(self, info):
        port = FakePortIn([b"\x90\x3c\x40"]) if info.direction == "in" else FakePortOut()
        self.opened[info.id] = port
        return port


class _Raw:
    """A raw byte source that hands its bytes out ``step`` at a time."""

    def __init__(self, data, step):
        self.data = bytes(data)
        self.step = step

    def readinto(self, buf, nbytes=None):
        n = min(self.step, len(self.data), len(buf) if nbytes is None else nbytes)
        if not n:
            return None
        buf[:n] = self.data[:n]
        self.data = self.data[n:]
        return n


def t_merged_sysex():
    from midiports import WholeMessages
    from midiports.endpoints import Merged

    sysex = b"\xf0" + bytes(i % 128 for i in range(298)) + b"\xf7"
    note = b"\x90\x40\x7f"

    class One:
        open = {"a": WholeMessages(_Raw(note + sysex, 20))}

    merged = Merged(One())
    got = [merged.read(), merged.read(), merged.read()]
    check(got == [note, sysex, None], "merged read() hands a 300-byte SysEx out whole")


def t_midi_devices():
    from midiports import IN, OUT
    from midiports.endpoints import HostMidi

    r = Registry()
    backend = FakeMidiBackend()
    backend.ports += [backend.PortInfo("shared", "Controller", way) for way in (IN, OUT)]
    r.register(HostMidi(IN, backend, rescan_ms=0))
    r.register(HostMidi(OUT, backend, rescan_ms=0))
    device_id = "midi:fakemidi:shared"
    check({(s.kind, s.role) for s in r.services(device_id)}
          == {("midi.in", endpointkit.USE), ("midi.out", endpointkit.USE)}, "one MIDI controller, two used directions")
    check(len(r.devices("midi")) == 6, "different MIDI ports keep separate devices")
    backend.ports[-1] = backend.PortInfo("replacement", "Controller", OUT)
    r.poll()
    check(len(r.services(device_id)) == 1, "changed identity reaches the registry even with the same label")

    backend._directional_ids = True
    r = Registry()
    r.register(HostMidi(IN, backend))
    r.register(HostMidi(OUT, backend))
    check(len(r.services("midi:fakemidi:name:Controller")) == 2, "a unique name joins direction-specific IDs")
    backend.ports.append(backend.PortInfo("out:2", "Pad", OUT))
    r.refresh("midi.out")
    check(len(r.services("midi:fakemidi:id:out:2")) == 1, "duplicate names in either direction stay separate")


def t_midi():
    from midiports import IN, OUT
    from midiports.endpoints import FanOut, HostMidi, Merged

    r = Registry()
    r.set_auto("midi.in", False)
    be = FakeMidiBackend()
    ins = r.register(HostMidi(IN, be, rescan_ms=0))
    outs = r.register(HostMidi(OUT, be, rescan_ms=0))
    check(ids(r.endpoints("midi.in")) == ["fakemidi-midi-in:Keys", "fakemidi-midi-in:Pad", "fakemidi-midi-in:Pad #2"], "MIDI inputs by name, twins numbered")
    check(ids(r.endpoints("midi.out")) == ["fakemidi-midi-out:Synth", "fakemidi-midi-out:Drums"], "MIDI outputs")
    r.select("midi.in", ["fakemidi-midi-in:Keys", "fakemidi-midi-in:Pad #2"])
    check(sorted(be.opened) == ["in:0", "in:2"], "choosing opens the ports")
    merged = Merged(ins)
    buf = bytearray(8)
    got = [merged.readinto(buf), merged.readinto(buf), merged.readinto(buf)]
    check(got == [3, 3, None], "merged input reads every chosen port")
    check(merged.take_timestamp() == 7, "merged stamps come from the port read")
    r.select("midi.in", ["fakemidi-midi-in:Keys", "fakemidi-midi-in:Pad"])  # Pad opens fresh
    got = [Merged(ins).read(), Merged(ins).read()]
    check(got == [b"\x90\x3c\x40", None], "merged read() reads a chosen port")
    r.select("midi.in", ["fakemidi-midi-in:Keys", "fakemidi-midi-in:Pad #2"])
    t_merged_sysex()
    r.select("midi.out", ["fakemidi-midi-out:Synth", "fakemidi-midi-out:Drums"])
    FanOut(outs).write(b"\x80\x3c\x00")
    check(be.opened["out:0"].sent == [b"\x80\x3c\x00"] and be.opened["out:1"].sent == [b"\x80\x3c\x00"], "fan-out writes to each")
    r.select("midi.in", "fakemidi-midi-in:Keys")
    check(be.opened["in:2"].closed and not be.opened["in:0"].closed, "letting go closes the port")
    from midiports import PortInfo

    r.set_auto("midi.in", True)
    be.ports.append(PortInfo("in:3", "Late keyboard", "in"))
    r.poll()
    check("fakemidi-midi-in:Late keyboard" in ids(r.endpoints("midi.in")), "a port plugged in later is found")
    be.ports = [p for p in be.ports if p.name != "Keys"]
    r.poll()
    check(be.opened["in:0"].closed, "an unplugged chosen port is closed")
    check(r.selection("midi.in") == ["fakemidi-midi-in:Keys", "fakemidi-midi-in:Late keyboard"],
          "the unplugged port stays chosen and plug and play adds the new input")


class FakeLinkPorts:
    """What a board link's opener hands back: an input with a note waiting, an output that keeps what it's sent."""

    def __init__(self):
        self.midi_in = FakePortIn([b"\x90\x3c\x40"])
        self.midi_out = FakePortOut()
        self.pumped = 0
        any_was = self.midi_in.any

        def counted():
            self.pumped += 1
            return any_was()

        self.midi_in.any = counted


class _Peripherals:
    pass


class FakeBoard:
    """Stands in for a board's USB device, Bluetooth LE and board_peripherals, for `midiports.onboard`."""

    def __init__(self, usb=True, ble=True, uart=True, nearby=False):
        from midiports import onboard, rtpsessions

        self.onboard = onboard
        self.rtpsessions = rtpsessions
        self.sessions_possible = rtpsessions.possible
        rtpsessions.possible = lambda: False  # t_rtp_sessions covers them
        self.opened = {}
        self.closed = []
        self.saved = {n: getattr(onboard, n) for n in ("HOSTS", "_usb_possible", "_usb_open", "_usb_close", "_ble_possible", "_ble_open", "_nearby_possible")}
        self.saved_bp = sys.modules.get("board_peripherals")
        onboard.HOSTS = ()
        onboard._usb_possible = lambda: usb
        onboard._usb_open = lambda: self._open("usb")
        onboard._usb_close = lambda link: self.closed.append("usb")
        onboard._ble_possible = lambda: ble
        onboard._ble_open = lambda: self._open("ble")
        onboard._nearby_possible = lambda: nearby
        bp = _Peripherals()  # MicroPython has no types.ModuleType; import takes what sys.modules holds
        bp.PERIPHERALS = frozenset(("midi_uart",) if uart else ())
        bp.midi_uart = lambda: self._open("uart")
        sys.modules["board_peripherals"] = bp

    def _open(self, name):
        ports = FakeLinkPorts()
        self.opened[name] = ports
        return ports.midi_in, ports.midi_out

    def restore(self):
        for n, v in self.saved.items():
            setattr(self.onboard, n, v)
        self.rtpsessions.possible = self.sessions_possible
        if self.saved_bp is None:
            sys.modules.pop("board_peripherals", None)
        else:
            sys.modules["board_peripherals"] = self.saved_bp


def _board_register(r):
    from midiports import endpoints

    endpoints._providers.clear()
    saved = endpoints._backend
    endpoints._backend = lambda: None
    try:
        return endpoints.register(r)
    finally:
        endpoints._backend = saved


def t_board_midi():
    from midiports import endpoints

    board = FakeBoard()
    try:
        r = Registry()
        _board_register(r)
        want_in = ["usb-device-midi-in:0", "ble-device-midi-in:0", "uart-midi-in:0"]
        want_out = ["usb-device-midi-out:0", "ble-device-midi-out:0", "uart-midi-out:0"]
        check(ids(r.endpoints("midi.in")) == want_in, "a board lists USB, Bluetooth and its MIDI socket as inputs: %r" % ids(r.endpoints("midi.in")))
        check(ids(r.endpoints("midi.out")) == want_out, "and as outputs: %r" % ids(r.endpoints("midi.out")))
        labels = [ep.label for ep in r.endpoints("midi.in")]
        check(labels == ["Connected USB host", "Paired device over Bluetooth", "MIDI socket"], "each by the other end's name: %r" % labels)
        roles = [ep.caps.get("role") for ep in r.endpoints("midi.out")]
        check(roles == ["device", "device", None], "USB and Bluetooth are the board's device side: %r" % roles)
        for device_id, transport in (("usb:local", "usb"), ("midi:ble-device:0", "midi"), ("midi:uart:0", "midi")):
            device = r.find_device(device_id)
            check(device is not None and device.transport == transport, "the board has a device for " + device_id)
            check({(s.kind, s.role) for s in r.services(device_id)}
                  == {("midi.in", endpointkit.OFFER), ("midi.out", endpointkit.OFFER)}, "the link offers both MIDI directions")
        check(board.opened == {}, "listing opens nothing")
        kept = [p.name for p in r.providers("midi.in") if p.remember]
        check(kept == ["uart-midi-in"], "only the MIDI socket's choice is kept across a restart: %r" % kept)

        r.select("midi.in", ["usb-device-midi-in:0"])
        r.select("midi.out", ["usb-device-midi-out:0"])
        check(list(board.opened) == ["usb"], "choosing USB both ways opens it once: %r" % list(board.opened))
        check(endpoints.merged_in().read() == b"\x90\x3c\x40", "what the USB host plays reaches merged_in")
        endpoints.fan_out().write(b"\x80\x3c\x00")
        check(board.opened["usb"].midi_out.sent == [b"\x80\x3c\x00"], "fan_out reaches the USB host")
        r.select("midi.in", [])
        check(board.closed == [], "letting the input go leaves the link up for the output")
        r.select("midi.out", [])
        check(board.closed == ["usb"], "letting both go closes it")

        r.select("midi.in", ["ble-device-midi-in:0"])
        ble = board.opened["ble"]
        before = ble.pumped
        r.poll()
        check(ble.pumped > before, "polling keeps a Bluetooth link answering while nothing reads it")
        r.select("midi.in", ["uart-midi-in:0"])
        check("uart" in board.opened, "the MIDI socket opens through the board's midi_uart role")
        check(ble.midi_in.closed, "and Bluetooth, let go, closes its input")
    finally:
        board.restore()
        endpoints._providers.clear()

    board = FakeBoard(uart=False)
    try:
        r = Registry()
        _board_register(r)
        check(ids(r.endpoints("midi.in")) == ["usb-device-midi-in:0", "ble-device-midi-in:0"], "no midi_uart role, no MIDI socket: %r" % ids(r.endpoints("midi.in")))
    finally:
        board.restore()
        endpoints._providers.clear()

    board = FakeBoard(usb=False, ble=False, uart=False)
    try:
        try:
            _board_register(Registry())
            check(False, "a board with no MIDI link says so")
        except OSError:
            pass
    finally:
        board.restore()
        endpoints._providers.clear()


def _wait(cond, step):
    import time

    for _ in range(400):
        step()
        if cond():
            return True
        time.sleep(0.005)
    return False


def t_rtp_sessions():
    from midiports import endpoints, rtpmidi, rtpsessions

    if not rtpmidi.available():
        print("no UDP sockets here: network MIDI sessions not checked")
        return
    host = None
    for port in range(5310, 5370, 2):
        try:
            host = rtpmidi.ports("Studio session", port=port, advertise=False)
            break
        except OSError:
            pass
    check(host is not None, "a session to join opens on localhost")
    if host is None:
        return
    own = rtpmidi._default_name()
    board = FakeBoard(usb=False, ble=False, uart=False)
    board.rtpsessions.possible = lambda: True
    synth = FakeSynth()
    try:
        r = Registry()
        endpoints.add_backend(synth, r)
        _board_register(r)
        ask = "rtpsessions-midi-in:allow"
        check(ids(r.endpoints("midi.in")) == [ask], "a board lists the endpoint that looks for sessions: %r" % ids(r.endpoints("midi.in")))
        ep = r.endpoints("midi.in")[0]
        check(ep.label == "Find network MIDI sessions" and ep.caps.get("grant"), "tapping it looks: %r %r" % (ep.label, ep.caps))
        looked = []

        def look(ms):
            looked.append(ms)
            return ((own, "127.0.0.1", 5004), ("Studio session", "127.0.0.1", host[0].port))

        rtpsessions.request(look)
        r.poll()
        check(looked == [rtpsessions.LOOK_MS], "a tap looks once")
        want_in = [ask, "rtpsessions-midi-in:Studio session"]
        check(ids(r.endpoints("midi.in")) == want_in, "the session is listed under MIDI in, and this device's own is not: %r" % ids(r.endpoints("midi.in")))
        check(ids(r.endpoints("midi.out")) == ["synth:board", "rtpsessions-midi-out:allow", "rtpsessions-midi-out:Studio session"], "and under MIDI out: %r" % ids(r.endpoints("midi.out")))

        r.select("midi.in", ["rtpsessions-midi-in:Studio session"])
        r.select("midi.out", ["rtpsessions-midi-out:Studio session"])
        check(len(rtpsessions._open) == 1, "choosing it both ways joins it once")
        link = rtpsessions._open["Studio session"].link[0]
        joined = _wait(lambda: host[0].links == 1 and link.state == "connected", lambda: (host[0].any(), r.poll()))
        check(joined, "the session takes the join: host links %d, state %s" % (host[0].links, link.state))
        host[1].write(b"\x90\x3c\x40")
        got = []
        _wait(lambda: got, lambda: (host[0].any(), got.append(endpoints.merged_in().read()) if link.any() else None))
        check(got == [b"\x90\x3c\x40"], "what the session plays reaches merged_in: %r" % got)
        endpoints.fan_out().write(b"\x80\x3c\x00")
        heard = []
        _wait(lambda: heard, lambda: (link.any(), heard.append(host[0].read()) if host[0].any() else None))
        check(heard == [b"\x80\x3c\x00"], "fan_out reaches the session: %r" % heard)
        r.select("midi.in", [])
        check(rtpsessions._open, "letting the input go stays joined for the output")
        r.select("midi.out", [])
        check(not rtpsessions._open and link._closed, "letting both go leaves")
        left = _wait(lambda: not host[0].peers, lambda: host[0].any())
        check(left, "and the session sees it leave")

        r.select("midi.in", ["rtpsessions-midi-in:Studio session"])
        rtpsessions.forget()
        endpoints._providers.clear()
        r2 = Registry()
        r2._chosen["midi.in"] = ["rtpsessions-midi-in:Studio session"]
        _board_register(r2)
        r2.poll()
        check("rtpsessions-midi-in:Studio session" in ids(r2.endpoints("midi.in")), "a session chosen before a restart is listed again: %r" % ids(r2.endpoints("midi.in")))
        check("Studio session" in rtpsessions._open and rtpsessions._found["Studio session"] is None, "and joined by its name: %r" % (rtpsessions._found,))
        r2.select("midi.in", [])

        rtpsessions.forget()
        rtpsessions.request(lambda ms: ())
        r3 = Registry()
        endpoints._providers.clear()
        _board_register(r3)
        ep = r3.endpoints("midi.in")[0]
        check(ep.caps.get("why") == "None answered: tap to look again", "a look that finds nothing says so: %r" % ep.caps)
    finally:
        rtpsessions.forget()
        board.restore()
        _clear_midi()
        host[0].close()


class FakeScanResult:
    def __init__(self, name, midi=True):
        from bledev.midi import SERVICE

        self._name = name
        self._services = [SERVICE] if midi else []

    def name(self):
        return self._name

    def services(self):
        return self._services


class FakeScanner:
    def __init__(self, results):
        self.results = list(results)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self.results:
            raise StopAsyncIteration
        return self.results.pop(0)


class FakeCentral:
    """A bledev adapter whose every scan hears the same advertisements."""

    def __init__(self, results):
        self.results = results
        self.scans = 0

    def scan(self, duration_ms, active=False):
        self.scans += 1
        return FakeScanner(self.results)


def _look(provider):
    import asyncio

    async def go():
        provider.look()
        for _ in range(5):
            await asyncio.sleep(0)

    asyncio.run(go())


def t_ble_nearby_midi():
    from midiports import blenearby, endpoints

    opened = {}

    def connect(name):
        opened[name] = FakeLinkPorts()
        return opened[name].midi_in, opened[name].midi_out

    radio = FakeCentral([FakeScanResult("K-Board"), FakeScanResult("Heart rate", midi=False), FakeScanResult("Pads")])
    nearby = blenearby.Nearby(adapter=radio, connect=connect)
    board = FakeBoard(usb=False, ble=True, uart=False, nearby=True)
    board.onboard._nearby_possible = lambda: True
    saved_nearby = blenearby.Nearby
    blenearby.Nearby = lambda: nearby
    try:
        r = Registry()
        _board_register(r)
        check(ids(r.endpoints("midi.in")) == ["ble-device-midi-in:0"], "nothing nearby is listed before a look: %r" % ids(r.endpoints("midi.in")))
        provider = [p for p in r.providers("midi.in") if p.name == "ble-nearby-midi-in"][0]
        _look(provider)
        r.poll()
        want = ["ble-device-midi-in:0", "ble-nearby-midi-in:K-Board", "ble-nearby-midi-in:Pads"]
        check(ids(r.endpoints("midi.in")) == want, "a look lists the BLE-MIDI devices nearby by name: %r" % ids(r.endpoints("midi.in")))
        check("ble-nearby-midi-out:K-Board" in ids(r.endpoints("midi.out")), "both ways round")
        check(provider.remember, "a controller chosen is kept across a restart")
        check(not opened, "an advertisement does not open a nearby Bluetooth MIDI input")
        r.select("midi.in", ["ble-nearby-midi-in:K-Board"])
        r.select("midi.out", ["ble-nearby-midi-out:K-Board"])
        check(list(opened) == ["K-Board"], "choosing it both ways connects once, by name: %r" % list(opened))
        check(endpoints.merged_in().read() == b"\x90\x3c\x40", "what the controller plays reaches merged_in")
        before = opened["K-Board"].pumped
        r.poll()
        check(opened["K-Board"].pumped > before, "polling keeps the link's tasks running while nothing reads it")
        r.select("midi.in", [])
        r.select("midi.out", [])
        check(opened["K-Board"].midi_in.closed and not nearby.devices, "letting both go drops the link")
    finally:
        board.restore()
        blenearby.Nearby = saved_nearby
        endpoints._providers.clear()

    # After a restart: the saved choice brings the device back by name before any look.
    opened.clear()
    nearby = blenearby.Nearby(adapter=FakeCentral([]), connect=connect)
    board = FakeBoard(usb=False, ble=True, uart=False, nearby=True)
    blenearby.Nearby = lambda: nearby
    try:
        r = Registry()
        _board_register(r)
        r.select("midi.in", ["ble-nearby-midi-in:K-Board"])
        check(list(opened) == ["K-Board"], "a choice kept from before connects by name without a look: %r" % list(opened))
        check("ble-nearby-midi-in:K-Board" in ids(r.endpoints("midi.in")), "and lists it")
        r.poll()
        check("ble-nearby-midi-in:K-Board" in ids(r.endpoints("midi.in")), "and keeps listing it")
    finally:
        board.restore()
        blenearby.Nearby = saved_nearby
        endpoints._providers.clear()


def t_ble_nearby_radio_and_link_state():
    import asyncio

    from midiports import IN, ble, blenearby, endpoints

    stops = []
    links = {}

    class Slow(FakeScanner):
        async def __anext__(self):
            await asyncio.sleep(0)  # a scan takes a while: things happen meanwhile
            return await FakeScanner.__anext__(self)

    class Radio(FakeCentral):
        def scan(self, duration_ms, active=False):
            return Slow(self.results)

        def close(self):
            stops.append(1)

    def connect(name):
        links[name] = FakeLinkPorts()
        links[name].midi_in.state = "scanning"
        return links[name].midi_in, links[name].midi_out

    def state_of(r):
        return [ep.state for ep in r.endpoints("midi.in") if ep.local_id == "K-Board"][0]

    saved_on = ble._radio_on
    nearby = blenearby.Nearby(adapter=Radio([FakeScanResult("K-Board")]), connect=connect)
    r = Registry()
    provider = r.register(endpoints.HostMidi(IN, nearby))
    try:
        ble._radio_on = lambda: True
        _look(provider)
        r.poll()
        check("ble-nearby-midi-in:K-Board" in ids(r.endpoints("midi.in")), "a look lists it")
        check(stops == [], "a look leaves on a radio it found on")
        ble._radio_on = lambda: False
        _look(provider)
        check(stops == [1], "a look that found the radio off turns it off when it ends: %r" % stops)

        async def choose_while_looking():
            provider.look()
            await asyncio.sleep(0)
            r.select("midi.in", ["ble-nearby-midi-in:K-Board"])
            for _ in range(5):
                await asyncio.sleep(0)

        asyncio.run(choose_while_looking())
        check(stops == [1], "a look leaves the radio on for a controller chosen meanwhile")
        check(getattr(links["K-Board"].midi_in, "radio_off", False), "and that link turns it off when it closes")
        r.poll()
        check(state_of(r) == endpointkit.AVAILABLE, "a chosen controller isn't connected while the board still looks for it: %r" % state_of(r))
        links["K-Board"].midi_in.state = "connected"
        r.poll()
        check(state_of(r) == endpointkit.CONNECTED, "it's connected once the board reaches it: %r" % state_of(r))
        links["K-Board"].midi_in.state = "scanning"
        r.poll()
        check(state_of(r) == endpointkit.AVAILABLE, "and not once the link drops: %r" % state_of(r))
        r.select("midi.in", [])
    finally:
        ble._radio_on = saved_on


class FakeSynth:
    """An in-process MIDI output, as a synth in the same program is: `midiports.endpoints.add_backend` takes it."""

    def __init__(self):
        from midiports import OUT

        self.DIRECTIONS = (OUT,)
        self.NAMES = {OUT: "synth"}
        self.LOCAL_IDS = True
        self.ports = []

    def available(self):
        from midiports import OUT, PortInfo

        return (PortInfo(id="board", name="Board synth", direction=OUT),)

    def open_port(self, info):
        port = FakePortOut()
        self.ports.append(port)
        return port


class FakePortOut:
    def __init__(self):
        self.sent = []
        self.closed = False

    def write(self, buf, nbytes=None):
        self.sent.append(bytes(buf[:nbytes] if nbytes is not None else buf))
        return len(self.sent[-1])

    def close(self):
        self.closed = True


def _clear_midi():
    from midiports import endpoints

    endpoints._providers.clear()
    del endpoints._backends[:]
    for direction in endpoints._added:
        del endpoints._added[direction][:]


def t_midi_registration_notifies_after_the_reader_can_open():
    from midiports import endpoints

    for register in (endpoints.register, endpoints.add_backend):
        registry = Registry()
        backend = FakeMidiBackend()
        backend.ports = backend.ports[:1]
        opened = []

        def reopen(event, kind):
            if event == endpointkit.AUTO:
                opened.append((registry.last_auto(kind), endpoints.merged_in().read()))

        registry.subscribe("midi.in", reopen)
        try:
            if register is endpoints.add_backend:
                register(backend, registry)
            else:
                register(registry, backend)
            check(opened == [(("fakemidi-midi-in:Keys", []), b"\x90\x3c\x40")],
                  "%s makes an automatically chosen input readable in its callback: %r"
                  % (register.__name__, opened))
        finally:
            for provider in registry.providers():
                registry.unregister(provider)
            _clear_midi()


def t_in_process_midi():
    from midiports import endpoints

    board = FakeBoard(usb=False, ble=False, uart=False)
    try:
        r = Registry()
        synth = FakeSynth()
        found = endpoints.add_backend(synth, r)
        check(found[0] is None and found[1] is not None, "an output-only backend has an output provider alone: %r" % (found,))
        check(endpoints.add_backend(synth, r) == found, "adding it again returns what it has")
        check(_board_register(r) == (None, None), "a board with no link but a synth registers without raising")
        check(ids(r.endpoints("midi.out")) == ["synth:board"], "the synth is listed by the name it gives: %r" % ids(r.endpoints("midi.out")))
        check(r.endpoints("midi.out")[0].label == "Board synth", "and its label")
        check(ids(r.endpoints("midi.in")) == [], "with no input")
        check(synth.ports == [], "listing opens nothing")
        r.select("midi.out", ["synth:board"])
        endpoints.fan_out().write(b"\x90\x3c\x40")
        check(synth.ports and synth.ports[0].sent == [b"\x90\x3c\x40"], "fan_out reaches the synth")
        check(endpoints.merged_in().read() is None, "merged_in with no inputs reads nothing")
        endpoints.remove_backend(synth, r)
        check(ids(r.endpoints("midi.out")) == [], "removing it takes it off the list")
        check(synth.ports[0].closed, "and closes its port")
        check(r.chosen("midi.out") == ["synth:board"], "its choice waits for it to come back")
        endpoints.add_backend(synth, r)
        check(len(synth.ports) == 2, "and starts again when it does")
    finally:
        board.restore()
        _clear_midi()

    board = FakeBoard(uart=False)
    try:
        r = Registry()
        _board_register(r)
        synth = FakeSynth()
        endpoints.add_backend(synth, r)
        want = ["usb-device-midi-out:0", "ble-device-midi-out:0", "synth:board"]
        check(ids(r.endpoints("midi.out")) == want, "added after register, it's listed after the links: %r" % ids(r.endpoints("midi.out")))
        r.select("midi.out", ["usb-device-midi-out:0", "synth:board"])
        endpoints.fan_out().write(b"\x80\x3c\x00")
        check(board.opened["usb"].midi_out.sent == [b"\x80\x3c\x00"], "fan_out reaches the link")
        check(synth.ports[0].sent == [b"\x80\x3c\x00"], "and the synth beside it")
    finally:
        board.restore()
        _clear_midi()


# -- audio -----------------------------------------------------------------------


def t_audio():
    from audiodev.endpoints import HostAudio, device, devices

    names = {False: ["Speakers", "Headphones"], True: ["Microphone"]}
    r = Registry()
    out = r.register(HostAudio(False, "win_audio", lambda b, c: names[c], rescan_ms=0))
    r.register(HostAudio(True, "win_audio", lambda b, c: names[c], rescan_ms=0))
    check(ids(r.endpoints("audio.out")) == ["win_audio-out:default", "win_audio-out:Speakers", "win_audio-out:Headphones"], "outputs with the default first")
    check(ids(r.endpoints("audio.in")) == ["win_audio-in:default", "win_audio-in:Microphone"], "inputs")
    check(device("audio.out", r) is None, "nothing chosen plays on the default")
    r.select("audio.out", ["win_audio-out:Headphones", "win_audio-out:Speakers"])
    check(device("audio.out", r) == "Headphones", "device is the first choice's name")
    check(devices("audio.out", r) == ["Headphones", "Speakers"], "devices lists every choice")
    names[False].append("USB card")
    check(r.poll() and "win_audio-out:USB card" in ids(r.endpoints("audio.out")), "a device plugged in later is found")

    def broken(b, c):
        raise OSError("no audio service")

    r2 = Registry()
    r2.register(HostAudio(False, "win_audio", broken))
    check(ids(r2.endpoints("audio.out")) == ["win_audio-out:default"], "a backend that can't list still offers the default")

    def no_enumeration(b, c):
        raise AttributeError("'module' object has no attribute 'IMMDeviceEnumerator_EnumAudioEndpoints'")

    r3 = Registry()
    r3.register(HostAudio(False, "win_audio", no_enumeration))
    check(ids(r3.endpoints("audio.out")) == ["win_audio-out:default"], "a Windows build with no device listing still offers the default")
    del out


# -- cameras ---------------------------------------------------------------------


def t_camera():
    import hostcamera

    found = [("Logi Webcam C920e", "Logi Webcam C920e"), ("HP 5MP Camera", "HP 5MP Camera")]
    r = Registry()
    r.register(hostcamera.Cameras(lambda: list(found), rescan_ms=0))
    check(ids(r.endpoints("camera")) == ["host-camera:Logi Webcam C920e", "host-camera:HP 5MP Camera"], "cameras are listed")
    check(hostcamera.device(r) is None, "nothing chosen opens the first camera")
    r.select("camera", "host-camera:HP 5MP Camera")
    check(hostcamera.device(r) == "HP 5MP Camera", "device is the chosen camera's")
    found.append(("/dev/video4", "USB Webcam"))
    check(r.poll() and "host-camera:USB Webcam" in ids(r.endpoints("camera")), "a camera plugged in later is found")
    parsed = hostcamera.parse_dshow('[in#0 @ 1] "Cam" (video)\n[in#0 @ 1]   Alternative name "@device"\n[in#0 @ 1] "Mic" (audio)\n')
    check(parsed == ["Cam"], "the DirectShow listing's cameras, not its microphones: %r" % (parsed,))
    if hostcamera.subprocess is None:
        r2 = Registry()
        r2.register(hostcamera.Cameras())
        check(r2.endpoints("camera") == [], "an interpreter with no subprocess lists no camera")
        try:
            hostcamera.open_camera()
            check(False, "an interpreter with no subprocess can't open a camera")
        except OSError:
            pass


# -- input -----------------------------------------------------------------------


def t_input():
    from displaydev.endpoints import Fixed, Gamepads

    pads = ["Xbox Controller", "Xbox Controller"]
    r = Registry()
    r.register(Fixed("keys", "host-keys", "keyboard", "Computer keyboard"))
    r.register(Gamepads(lambda: pads, rescan_ms=0))
    check(ids(r.endpoints("keys")) == ["host-keys:keyboard"], "the keyboard is always there")
    check(ids(r.endpoints("gamepad")) == ["host-gamepad:Xbox Controller", "host-gamepad:Xbox Controller #2"], "twin gamepads numbered")
    pads.pop()
    check(r.poll() and len(r.endpoints("gamepad")) == 1, "a gamepad gone is noticed")


# -- network ---------------------------------------------------------------------


def t_net():
    import hostnet

    r = Registry()
    addr = ["192.168.9.9"]
    net = r.register(hostnet.HostNet(lambda: addr[0], lambda: ["eth0", "wlan0"], rescan_ms=0))
    eps = r.endpoints("net")
    check(ids(eps) == ["host-net:default", "host-net:eth0", "host-net:wlan0"], "default link first, then interfaces")
    check(eps[0].state == endpointkit.CONNECTED and eps[0].label == "Network (192.168.9.9)", "the default link shows its address")
    r.select("net", "host-net:eth0")
    check(r.find("host-net:eth0").error is not None, "choosing another link is refused")
    r.select("net", "host-net:default")
    check(r.find("host-net:default").error is None, "the default link can be chosen")
    addr[0] = None
    r.poll()
    check(r.find("host-net:default").state == endpointkit.UNAVAILABLE, "no route shows as unavailable")
    del net


class FakeStation:
    """wifi_manager's radio: networks in range, the one it's on, and joins
    that work with the right password ("wrong password" otherwise)."""

    def __init__(self, seen, passwords, on=None):
        self.seen = seen
        self.passwords = passwords
        self.on = on
        self.joins = []
        self.surveys = 0

    def survey(self):
        self.surveys += 1
        return dict(self.seen)

    def ssid(self):
        return self.on

    def ip(self):
        return "10.0.0.7" if self.on else None

    def join(self, ssid, password, timeout):
        # Like the real station, a join leaves the network it was on first.
        self.joins.append(ssid)
        self.on = None
        if ssid not in self.seen:
            return "network not found"
        if self.passwords.get(ssid, "") != password:
            return "wrong password"
        self.on = ssid
        return None


class FakeRouting:
    """The firmware's one default interface, as ipconfig(default=True) sets it."""

    def __init__(self):
        self.default = None


class FakeLAN:
    """network.LAN on firmware that can pick the default interface (``routing``) or can't (None)."""

    def __init__(self, routing, active=True, address="192.168.137.32"):
        self.routing = routing
        self.on = active
        self.lease = address

    def active(self, on=None):
        if on is None:
            return self.on
        self.on = on
        return None

    def isconnected(self):
        return self.on and self.lease is not None

    def ipconfig(self, *args, **kwargs):
        if self.routing is None and (kwargs or args[0] == "default"):
            raise ValueError("unexpected key")
        if kwargs:
            self.routing.default = self
            return None
        if args[0] == "default":
            return self.routing.default is self
        return (self.lease or "0.0.0.0", "255.255.255.0")


class RoutedStation(FakeStation):
    """A station that takes the default back, as wifi_manager's radio does."""

    def __init__(self, routing, *args, **kwargs):
        FakeStation.__init__(self, *args, **kwargs)
        self.routing = routing
        routing.default = self  # Wi-Fi's route priority puts it first

    def make_default(self):
        self.routing.default = self


def t_eth():
    from endpointkit.providers import eth as ethnet
    import wifi_manager
    from endpointkit.providers import wifi as wifinet

    saved = wifi_manager._known
    wifi_manager._known = lambda: [{"ssid": "Home", "password": "homepw"}]
    try:
        routing = FakeRouting()
        radio = RoutedStation(routing, {"Home": (-50, True)}, {"Home": "homepw"}, on="Home")
        lan = FakeLAN(routing)
        r = Registry()
        wifinet._provider[:] = []
        ethnet._provider[:] = []
        wifinet.register(r, radio)
        eth = ethnet.register(r, lan)
        eth.rescan_ms = 0
        check(r.selection("net") == ["wifi:Home"], "registering Ethernet leaves the Wi-Fi choice alone")
        ep = r.find("eth:0")
        check(ep is not None and ep.state == endpointkit.CONNECTED, "a port with a lease is connected")
        check(ep.label == "Ethernet (192.168.137.32)" and ep.caps["default"] is False, "the port shows its address, not carrying traffic")
        r.select("net", "eth:0")
        check(routing.default is lan and ep.error is None, "choosing Ethernet makes it the default")
        check(radio.on == "Home", "Wi-Fi stays up when Ethernet carries traffic")
        r.poll()
        check(r.find("eth:0").caps["default"] is True, "the next poll shows Ethernet carrying traffic")
        r.select("net", "wifi:Home")
        check(routing.default is radio and r.find("wifi:Home").error is None, "choosing the Wi-Fi network it's on takes traffic back")
        check(lan.on and not eth.brought_up, "Ethernet stays up after it's let go")
        lan.lease = None
        r.poll()
        check(r.find("eth:0").state == endpointkit.AVAILABLE and r.find("eth:0").label == "Ethernet", "a pulled cable shows within a poll")
        ethnet._provider[:] = []
        r.unregister(eth)
        off = FakeLAN(routing, active=False, address=None)
        eth = ethnet.register(r, off)
        r.select("net", "eth:0")
        check(off.on and eth.brought_up and routing.default is off, "choosing a port that's off turns it on")
        ethnet._provider[:] = []
        r.unregister(eth)
        r.select("net", "wifi:Home")
        routed = FakeLAN(routing)
        routing.default = routed
        r2 = Registry()
        ethnet.register(r2, routed)
        check(r2.selection("net") == ["eth:0"], "registering adopts Ethernet when it already carries traffic")
        ethnet._provider[:] = []
        stock = FakeLAN(None)
        r3 = Registry()
        eth = ethnet.register(r3, stock)
        check(r3.find("eth:0").caps["default"] is None, "firmware that can't pick the default says so")
        r3.select("net", "eth:0")
        check("can't move traffic" in (r3.find("eth:0").error or ""), "choosing Ethernet on that firmware is refused")
    finally:
        wifi_manager._known = saved
        wifinet._provider[:] = []
        ethnet._provider[:] = []


def t_wifi():
    import wifi_manager
    from endpointkit.providers import wifi as wifinet

    store = [{"ssid": "Home", "password": "homepw"}]
    saved = (wifi_manager._known, wifi_manager._remember)
    wifi_manager._known = lambda: list(store)

    def remember(ssid, password, hidden=False):
        store[:] = [n for n in store if n["ssid"] != ssid]
        store.insert(0, {"ssid": ssid, "password": password})

    wifi_manager._remember = remember
    try:
        seen = {"Home": (-50, True), "Cafe": (-70, True), "Library": (-60, False), "Office": (-40, True)}
        radio = FakeStation(seen, {"Home": "homepw", "Cafe": "espresso", "Office": "officepw"}, on="Home")
        r = Registry()
        wifinet._provider[:] = []
        rescan, wifinet.RESCAN_MS = wifinet.RESCAN_MS, 0
        wifinet.register(r, radio)
        wifinet.RESCAN_MS = rescan
        check(r.selection("net") == ["wifi:Home"], "registering adopts the network the board is on")
        check(radio.surveys == 0, "registering doesn't scan: it holds the interpreter")
        check(ids(r.endpoints("net")) == ["wifi:Home"], "before a scan only the joined network shows")
        r.poll()
        check(radio.surveys == 0, "polling after registering doesn't scan: a board's start would wait for it")
        r.refresh("net")
        r.poll()
        check(radio.surveys == 1, "the first poll after a scan was asked for scans")
        check(ids(r.endpoints("net")) == ["wifi:Office", "wifi:Home", "wifi:Library", "wifi:Cafe"], "networks list strongest first")
        states = dict((ep.local_id, ep.state) for ep in r.endpoints("net"))
        check(states["Home"] == endpointkit.CONNECTED, "the joined network is connected")
        check(states["Library"] == endpointkit.AVAILABLE, "an open network needs no password")
        check(states["Cafe"] == endpointkit.NEEDS_PAIRING and r.find("wifi:Cafe").asks == endpointkit.PASSWORD, "a new secured network asks for its password")
        check(r.find("wifi:Home").caps["address"] == "10.0.0.7", "the joined network carries the board's address")
        r.poll()
        check(radio.surveys == 1, "polling doesn't scan again until asked")
        try:
            r.pair("wifi:Cafe", "latte")
            check(False, "a wrong password is refused")
        except ValueError as exc:
            check(str(exc) == "Wrong password for Cafe. Back on Home", "the refusal says the password was wrong: %s" % exc)
        check(radio.on == "Home" and radio.joins[-2:] == ["Cafe", "Home"], "a failed join goes back to the network the board was on")
        seen["Faraway"] = (-90, True)
        r.refresh("net")
        r.poll()
        del seen["Faraway"]
        try:
            r.pair("wifi:Faraway", "x")
            check(False, "a network gone from range is refused")
        except ValueError as exc:
            check(str(exc) == "Couldn't join Faraway: network not found. Back on Home", "the refusal says why and where the board is: %s" % exc)
        check(radio.on == "Home", "the board is back on its network after a network not found")
        radio.passwords["Home"] = "changed"
        try:
            r.pair("wifi:Cafe", "latte")
            check(False, "a wrong password is refused when the way back fails too")
        except ValueError as exc:
            check(str(exc) == "Wrong password for Cafe. Couldn't get back on Home: wrong password", "the refusal says the way back failed too: %s" % exc)
        radio.passwords["Home"] = "homepw"
        radio.join("Home", "homepw", 1)
        r.refresh("net")
        r.poll()
        check(r.find("wifi:Cafe").state == endpointkit.NEEDS_PAIRING and "Cafe" not in [n["ssid"] for n in store], "a failed join remembers nothing")
        ep = r.pair("wifi:Cafe", "espresso")
        check(ep.state == endpointkit.CONNECTED, "the right password joins")
        check(store[0] == {"ssid": "Cafe", "password": "espresso"}, "a joined network is remembered for the next boot")
        check(r.find("wifi:Home").state == endpointkit.AVAILABLE, "the network it left is still known")
        r.select("net", "wifi:Cafe")
        check(r.find("wifi:Cafe").error is None and radio.joins[-1] == "Cafe", "choosing the network it's on joins nothing more")
        net = r.providers("net")[0]
        net.rescan_ms = 60000
        r.poll()  # the scan pair() asked for
        r.select("net", "wifi:Home")
        check(radio.on == "Home" and r.find("wifi:Home").error is None, "choosing a known network joins it with its saved password")
        r.poll()
        check(r.find("wifi:Home").state == endpointkit.CONNECTED, "the next poll shows the network it joined, without waiting rescan_ms")
        net.rescan_ms = 0
        r.select("net", "wifi:Office")
        check(radio.on == "Home" and "join it first" in (r.find("wifi:Office").error or ""), "choosing an unknown secured network is refused")
        r.select("net", "wifi:Library")
        check(radio.on == "Library", "choosing an open network joins it")
        radio.on = None
        r.poll()
        check(all(ep.state != endpointkit.CONNECTED for ep in r.endpoints("net")), "a dropped link shows within a poll")
        r.refresh("net")
        del seen["Cafe"]
        r.poll()
        check("wifi:Cafe" not in ids(r.endpoints("net")), "a scan asked for by refresh drops networks out of range")
    finally:
        wifi_manager._known, wifi_manager._remember = saved
        wifinet._provider[:] = []


class GatedStation(FakeStation):
    """A station whose scan waits for *gate* (a held lock), as a real one
    waits a few seconds for the air."""

    def __init__(self, gate, *args, **kwargs):
        FakeStation.__init__(self, *args, **kwargs)
        self.gate = gate

    def survey(self):
        self.gate.acquire()
        self.gate.release()
        return FakeStation.survey(self)


def _until(cond, ms=2000):
    import time

    for _ in range(ms // 5):
        if cond():
            return True
        time.sleep(0.005)
    return cond()


def t_wifi_scan_off_the_poll():
    import _thread

    import wifi_manager
    from endpointkit.providers import wifi as wifinet

    reads = [0]
    store = [{"ssid": "Home", "password": "homepw"}]

    def known():
        reads[0] += 1
        return list(store)

    saved = (wifi_manager._known, wifi_manager._remember)
    wifi_manager._known = known
    wifi_manager._remember = lambda ssid, password, hidden=False: None
    try:
        gate = _thread.allocate_lock()
        gate.acquire()
        seen = {"Home": (-50, True), "Cafe": (-70, True), "Library": (-60, False)}
        radio = GatedStation(gate, seen, {"Home": "homepw"}, on="Home")
        r = Registry()
        net = r.register(wifinet.WifiNet(radio, rescan_ms=0, background=True))
        r.refresh("net")  # a picker's Scan button
        r.poll()  # starts the scan on its thread and returns at once: the gate is still shut
        check(ids(r.endpoints("net")) == ["wifi:Home"], "a poll doesn't wait for the scan")
        r.poll()
        check(radio.surveys == 0 and ids(r.endpoints("net")) == ["wifi:Home"], "nor does the next one")
        gate.release()
        check(_until(lambda: not net._surveying), "the scan ends on its thread")
        r.poll()
        check(ids(r.endpoints("net")) == ["wifi:Home", "wifi:Library", "wifi:Cafe"], "the poll after it lists what it found")
        check(radio.surveys == 1, "one scan for one ask")
        # Between scans a poll reads which network the board is on, not the saved ones.
        reads[0] = 0
        for _ in range(5):
            r.poll()
        check(reads[0] == 0, "polls on the same network read no saved networks: %d" % reads[0])
        radio.on = None
        r.poll()
        check(r.find("wifi:Home").state != endpointkit.CONNECTED, "a dropped link still shows within a poll")
        check(reads[0] == 1, "and its list reads the saved networks once, not once a network: %d" % reads[0])
        # A join waits for a scan under way, then joins.
        gate.acquire()
        r.refresh("net")
        r.poll()
        check(net._surveying, "a second scan is under way")

        def open_gate():
            import time

            time.sleep(0.05)
            gate.release()

        _thread.start_new_thread(open_gate, ())
        r.select("net", "wifi:Home")
        check(not net._surveying and radio.on == "Home", "choosing a network waits for the scan, then joins")
    finally:
        wifi_manager._known, wifi_manager._remember = saved


class BackgroundStation(FakeStation):
    """A station that can also join in the background (``start``), as
    MicroPython's can: the join lands when ``answering`` lets it."""

    def __init__(self, *args, **kwargs):
        FakeStation.__init__(self, *args, **kwargs)
        self.started = []
        self.answering = set()

    def start(self, ssid, password):
        self.started.append(ssid)
        self.on = None
        if ssid in self.answering and self.passwords.get(ssid, "") == password:
            self.on = ssid


def t_wifi_rejoin():
    import wifi_manager
    from endpointkit.providers import wifi as wifinet

    store = [{"ssid": "Home", "password": "homepw"}, {"ssid": "Upstairs", "password": "uppw"}]
    saved = (wifi_manager._known, wifi_manager._remember, wifinet._ticks_ms)
    clock = [0]
    wifi_manager._known = lambda: list(store)
    wifi_manager._remember = lambda ssid, password, hidden=False: None
    wifinet._ticks_ms = lambda: clock[0]
    try:
        seen = {"Home": (-50, True), "Upstairs": (-70, True), "Cafe": (-60, True)}
        radio = BackgroundStation(seen, {"Home": "homepw", "Upstairs": "uppw", "Cafe": "espresso"}, on="Home")
        r = Registry()
        wifinet._provider[:] = []
        net = wifinet.register(r, radio)
        net.rescan_ms = 600000
        net.timeout = 20
        r.refresh("net")
        r.poll()  # the first scan
        radio.passwords["Home"] = "refusing"  # the way back fails too
        try:
            r.pair("wifi:Cafe", "latte")
            check(False, "a wrong password is refused")
        except ValueError as exc:
            check(
                str(exc) == "Wrong password for Cafe. Couldn't get back on Home: wrong password; still trying in the background",
                "the refusal says the board keeps trying: %s" % exc,
            )
        check(radio.started == ["Home"], "the network it was on goes on joining in the background: %r" % radio.started)
        clock[0] += 5000
        r.poll()
        check(radio.started == ["Home"], "a background join gets a join's time before the next network")
        clock[0] += 20000
        r.poll()
        check(radio.started == ["Home", "Upstairs"], "then the next saved network: %r" % radio.started)
        radio.answering.add("Home")
        radio.passwords["Home"] = "homepw"
        clock[0] += 20000
        r.poll()
        check(radio.started[-1] == "Home" and radio.on == "Home", "and round again until one answers: %r" % radio.started)
        clock[0] += 60000
        r.poll()
        check(radio.started == ["Home", "Upstairs", "Home"], "once on a network it stops trying others")
        radio.passwords["Home"] = "refusing"
        try:
            r.pair("wifi:Cafe", "latte")
        except ValueError:
            pass
        r.select("net", "wifi:Upstairs")
        n = len(radio.started)
        clock[0] += 60000
        r.poll()
        check(radio.on == "Upstairs" and len(radio.started) == n, "choosing a network ends the background tries")
    finally:
        wifi_manager._known, wifi_manager._remember, wifinet._ticks_ms = saved
        wifinet._provider[:] = []


# -- ESP-NOW ---------------------------------------------------------------------


class FakeAir:
    """Radios in range of each other: what one sends, the others hear."""

    def __init__(self):
        self.radios = []


class FakeEspNow:
    """MicroPython's espnow.ESPNow in the air: a unicast needs its peer added
    first, a broadcast reaches every other radio, and recv is never asked
    to wait."""

    BROADCAST = b"\xff" * 6

    def __init__(self, air, mac):
        self.air = air
        self.mac = mac
        self.peers = []
        self.queue = []
        self.sent = []
        self.waits = []
        self.peers_table = {}
        air.radios.append(self)

    def add_peer(self, mac):
        if mac in self.peers:
            raise OSError(-12395, "ESP_ERR_ESPNOW_EXIST")
        self.peers.append(mac)

    def del_peer(self, mac):
        if mac not in self.peers:
            raise OSError(-12393, "ESP_ERR_ESPNOW_NOT_FOUND")
        self.peers.remove(mac)

    def send(self, mac, msg, sync=True):
        if mac not in self.peers:
            raise OSError(-12393, "ESP_ERR_ESPNOW_NOT_FOUND")
        self.sent.append((mac, bytes(msg), sync))
        for radio in self.air.radios:
            if radio is not self and mac in (self.BROADCAST, radio.mac):
                radio.queue.append((self.mac, bytes(msg)))
        return True

    def recv(self, timeout_ms=None):
        if timeout_ms != 0:
            self.waits.append(timeout_ms)
        if not self.queue:
            return None, None
        mac, msg = self.queue.pop(0)
        self.peers_table[mac] = [-42, 0]
        return mac, msg


def t_espnow_starts_on_scan():
    from endpointkit.providers import espnow as espnowpeers

    calls = []
    radio = FakeEspNow(FakeAir(), b"\xdc\xda\x0c\x00\x00\x0a")
    radio.active = lambda on: calls.append(("ESPNow.active", on))

    class Station:
        def active(self, on=None):
            calls.append(("WLAN.active", on))
            return False

    class Network:
        STA_IF = 0

        def WLAN(self, interface):
            calls.append(("WLAN", interface))
            return Station()

    class EspNow:
        def ESPNow(self):
            calls.append(("ESPNow",))
            return radio

    clock = [0]
    saved = espnowpeers.network, espnowpeers.espnow, espnowpeers._ticks_ms
    espnowpeers.network, espnowpeers.espnow = Network(), EspNow()
    espnowpeers._ticks_ms = lambda: clock[0]
    try:
        registry = Registry()
        espnowpeers.register(registry, name="kitchen")
        registry.refresh("serial")
        for _ in range(20):
            clock[0] += espnowpeers.BEACON_MS
            registry.poll()
        check(not calls and not radio.peers and not radio.sent,
              "ESP-NOW register and polls leave the station and radio untouched")
        registry.refresh("espnow.peer")
        check(("WLAN.active", True) in calls and ("ESPNow.active", True) in calls,
              "the first ESP-NOW scan activates the station and ESP-NOW")
        registry.poll()
        check(radio.sent and radio.sent[-1][0] == radio.BROADCAST, "ESP-NOW beacons after the first scan")
        registry.refresh("espnow.peer")
        check(calls.count(("ESPNow.active", True)) == 1, "later scans reuse ESP-NOW")
    finally:
        espnowpeers.network, espnowpeers.espnow, espnowpeers._ticks_ms = saved
        espnowpeers._provider[:] = []


def t_espnow():
    from endpointkit.providers import espnow as espnowpeers
    from endpointkit.fake import FakeProvider

    clock = [1000]
    saved = (espnowpeers._ticks_ms, espnowpeers._ticks_diff)
    espnowpeers._ticks_ms = lambda: clock[0]
    espnowpeers._ticks_diff = lambda a, b: a - b
    try:
        air = FakeAir()
        mac_a, mac_b, mac_c = b"\xdc\xda\x0c\x00\x00\x0a", b"\xdc\xda\x0c\x00\x00\x0b", b"\xdc\xda\x0c\x00\x00\x0c"
        ra, rb, rc = FakeEspNow(air, mac_a), FakeEspNow(air, mac_b), FakeEspNow(air, mac_c)
        stranger = FakeEspNow(air, b"\x12\x34\x56\x78\x9a\xbc")
        a, b, c = Registry(), Registry(), Registry()
        espnowpeers._provider[:] = []
        pa = espnowpeers.register(a, ra, "kitchen")
        check(endpointkit.KINDS["espnow.peer"] == endpointkit.MANY and endpointkit.title("espnow.peer") == "ESP-NOW peers", "registering makes the kind known")
        check(espnowpeers.register(a) is pa and len(a.providers("espnow.peer")) == 1, "registering again returns the same provider")
        pb = b.register(espnowpeers.EspNowPeers(rb, "desk"))
        pc = c.register(espnowpeers.EspNowPeers(rc, "porch"))
        check(a.endpoints("espnow.peer") == [], "nothing is listed before anything is heard")
        for registry in (a, b, c):
            registry.refresh("espnow.peer")
        a.poll()
        b.poll()
        c.poll()
        a.poll()
        desk, porch, kitchen = "espnow:dcda0c00000b", "espnow:dcda0c00000c", "espnow:dcda0c00000a"
        check(ids(a.endpoints("espnow.peer")) == [desk, porch], "boards are listed by name after one poll each: %r" % ids(a.endpoints("espnow.peer")))
        check([ep.label for ep in a.endpoints("espnow.peer")] == ["desk", "porch"], "labels are the boards' names")
        check(kitchen in ids(b.endpoints("espnow.peer")), "each board lists the others")
        ep = a.find(desk)
        check(ep.state == endpointkit.AVAILABLE and ep.caps["mac"] == "dc:da:0c:00:00:0b" and ep.caps["rssi"] == -42, "a peer carries its MAC and signal: %r" % (ep.caps,))
        sent = len(ra.sent)
        a.poll()
        check(len(ra.sent) == sent, "no beacon before beacon_ms")
        clock[0] += espnowpeers.BEACON_MS
        a.poll()
        check(len(ra.sent) == sent + 1 and ra.sent[-1][0] == FakeEspNow.BROADCAST and ra.sent[-1][2] is False, "a beacon every beacon_ms, broadcast, not waited on")
        check(ra.waits == [], "reads never wait: %r" % ra.waits)
        stranger.add_peer(FakeEspNow.BROADCAST)
        stranger.send(FakeEspNow.BROADCAST, b"another program's message")
        ignored = pa.ignored
        a.poll()
        check(ids(a.endpoints("espnow.peer")) == [desk, porch] and pa.ignored == ignored + 1, "another program's messages are passed by")
        wifi = FakeProvider("net", "wifi", [("Home", "Home")], ("radio.wifi",))
        a.register(wifi)
        a.select("net", "wifi:Home")
        check(a.conflicts("espnow.peer", [desk, porch]) == ([], []), "choosing peers stops neither each other nor Wi-Fi")
        b.select("espnow.peer", kitchen)
        check(mac_a in rb.peers, "choosing a board adds it as a peer")
        b.poll()
        check(b.find(kitchen).state == endpointkit.CONNECTED, "a chosen board shows as connected")
        check(pb.send(b"too early") == 1, "send goes to each chosen board")
        check(pa.recv() is None, "a board that isn't chosen is not heard")
        a.select("espnow.peer", [desk, porch])
        check(mac_b in ra.peers and mac_c in ra.peers, "every chosen board is added")
        check(pb.send(b"ping") == 1 and pa.recv() == (desk, b"ping") and pa.recv() is None, "a message from a chosen board arrives once")
        check(espnowpeers.send(b"pong") == 2, "the module sends through the registered provider")
        check(pb.recv() == (kitchen, b"pong") and pc.recv() is None, "a board that hasn't chosen back doesn't hear it")
        check(espnowpeers.send(b"just you", to=desk) == 1 and pb.recv() == (kitchen, b"just you"), "send to one chosen board")
        for bad in ((b"x" * (espnowpeers.MAX_DATA + 1), None), (b"x", "espnow:ffffffffffff")):
            try:
                pa.send(*bad)
                check(False, "send refuses %r" % (bad[1],))
            except ValueError:
                pass
        for i in range(espnowpeers.INBOX + 4):
            pb.send(b"%d" % i)
        a.poll()
        check(len(ra.queue) == 4, "a poll reads at most MAX_READS messages: %d left" % len(ra.queue))
        a.poll()
        check(pa.dropped == 4 and pa.recv() == (desk, b"4"), "a full inbox drops the oldest and counts them")
        while pa.recv():
            pass
        a.select("espnow.peer", porch)
        check(mac_b not in ra.peers and mac_c in ra.peers, "letting a board go removes the peer")
        a.poll()
        check(a.find(desk).state == endpointkit.AVAILABLE, "a board let go shows as available")
        pb.send(b"after")
        check(pa.recv() is None, "a board let go is not heard")
        a.select("espnow.peer", [desk, porch])
        step = espnowpeers.BEACON_MS
        quiet = 0
        while quiet <= espnowpeers.FORGET_MS:
            clock[0] += step
            quiet += step
            c.poll()
            a.poll()
            if quiet < espnowpeers.FORGET_MS:
                check(desk in ids(a.endpoints("espnow.peer")), "a board stays listed for forget_ms")
        check(ids(a.endpoints("espnow.peer")) == [porch], "a board that goes quiet drops out after forget_ms")
        check(mac_b not in ra.peers and desk in a.chosen("espnow.peer"), "its peer is removed and it stays chosen")
        sent = len(ra.sent)
        b.poll()
        a.poll()
        check(a.find(desk) is not None and mac_b in ra.peers, "a chosen board heard again is added again")
        check(len(ra.sent) == sent + 1, "a board that hears a new one answers at once, beacon due or not")
        a.poll()
        check(a.find(desk).state == endpointkit.CONNECTED, "and shows as connected on the next poll")
        a.unregister(pa)
        check(ra.peers == [], "unregistering removes every peer it added and the broadcast one")
        espnowpeers._provider[:] = []
        try:
            espnowpeers.register(Registry())
            check(False, "register without espnow raises")
        except ImportError:
            pass
    finally:
        espnowpeers._ticks_ms, espnowpeers._ticks_diff = saved
        espnowpeers._provider[:] = []


# -- Thread ----------------------------------------------------------------------


def _tlv(kind, value):
    return bytes((kind, len(value))) + bytes(value)


class FakeThreadAir:
    """802.15.4 radios in range of each other. Networks made anywhere are numbered
    in one sequence, so two airs never make the same one."""

    made = 0
    ups = 0

    def __init__(self):
        self.nodes = []


class FakeOpenThread:
    """The firmware's openthread module on one board: a node forms a network
    when nobody else is up on it, joins as a child when a node with the same
    network key is, and stays detached with the wrong key. A node is
    "detached" for one role() read after coming up, as a real one is while
    it attaches. A search reports on the second discovered() call."""

    def __init__(self, air):
        self.air = air
        self.tlvs = None
        self.on = False
        self.attaching = False
        self.searching = 0
        self.since = 0
        self.calls = []
        air.nodes.append(self)

    def _info(self):
        out = {}
        tlvs = self.tlvs or b""
        i = 0
        while i < len(tlvs):
            out[tlvs[i]] = bytes(tlvs[i + 2 : i + 2 + tlvs[i + 1]])
            i += 2 + tlvs[i + 1]
        return out

    def dataset_new(self, name=None, channel=None, panid=None):
        self.calls.append("dataset_new")
        FakeThreadAir.made += 1
        n = FakeThreadAir.made
        return b"".join((
            _tlv(14, b"\x00\x00\x00\x00\x00\x01\x00\x00"),  # active timestamp: passed by
            _tlv(0, bytes((0, 0, channel or 11 + n))),
            _tlv(1, bytes((0x12, n))),
            _tlv(2, bytes((0xDE, 0xAD, 0, 0, 0, 0, 0, n))),
            _tlv(3, (name or "net-%d" % n).encode()),
            _tlv(5, bytes((n,)) * 16),
            _tlv(7, b"\xfd\x00\x00\x00\x00\x00\x00\x01"),  # mesh-local prefix: passed by
        ))

    def dataset(self, tlvs=None):
        if tlvs is None:
            self.calls.append("dataset?")
            return self.tlvs
        self.calls.append("dataset!")
        info = self.tlvs, self.tlvs = self.tlvs, bytes(tlvs)
        got = self._info()
        if 5 not in got or 0 not in got or 1 not in got:
            self.tlvs = info[0]
            raise ValueError("a dataset needs at least a network key, a channel and a PAN ID")
        return None

    def up(self, on=None):
        if on is None:
            return self.on
        self.calls.append("up(%s)" % on)
        if on and self.tlvs is None:
            raise OSError("OpenThread: no dataset; set one with openthread.dataset()")
        self.on = bool(on)
        self.attaching = self.on
        FakeThreadAir.ups += 1
        self.since = FakeThreadAir.ups
        return None

    def _peers(self):
        mine = self._info()
        return [n for n in self.air.nodes if n is not self and n.on and n._info().get(2) == mine.get(2)]

    def role(self):
        self.calls.append("role")
        if not self.on:
            return "disabled"
        if self.attaching:
            self.attaching = False
            return "detached"
        key = self._info().get(5)
        mates = [p for p in self._peers() if p._info().get(5) == key]
        if self._peers() and not mates:
            return "detached"  # the network is there, but this key doesn't open it
        return "child" if any(p.since < self.since for p in mates) else "leader"

    def neighbors(self):
        key = self._info().get(5)
        return [("%016x" % i, 0x400 + i, -55, True) for i, p in enumerate(self._peers()) if p._info().get(5) == key]

    def discover(self):
        self.calls.append("discover")
        if self.searching:
            raise OSError("OpenThread: Busy")
        self.searching = 2

    def discovered(self):
        self.searching -= 1
        if self.searching:
            return None
        out, seen = [], []
        for n in self.air.nodes:
            info = n._info()
            if n is self or not n.on or info.get(2) in seen:
                continue
            seen.append(info[2])
            out.append((info[3].decode(), binascii.hexlify(info[2]).decode(), info[1][0] << 8 | info[1][1], info[0][2], -60 - len(out)))
        return out


def t_thread():
    from endpointkit.providers import thread as threadnet
    from endpointkit.fake import FakeProvider

    clock = [5000]
    saved = (threadnet._ticks_ms, threadnet._ticks_diff)
    threadnet._ticks_ms = lambda: clock[0]
    threadnet._ticks_diff = lambda a, b: a - b
    threadnet._provider[:] = []
    try:
        # The dataset helpers.
        ds = FakeOpenThread(FakeThreadAir()).dataset_new("garden", channel=20)
        info = threadnet.parse(ds)
        n = FakeThreadAir.made
        check(info == {"name": "garden", "extpanid": "dead0000000000%02x" % n, "panid": 0x1200 + n, "channel": 20, "key": "%02x" % n * 16}, "parse reads name, IDs, channel and key: %r" % (info,))
        check(threadnet.parse(binascii.hexlify(ds).decode()) == info, "parse takes hex too")
        built = threadnet.build("garden", "dead0000000000%02x" % n, 0x1200 + n, 20, "%02x" % n * 16)
        check(threadnet.parse(built) == info, "build makes what parse reads back")
        for bad in (ds[:-3], "zz", b"\x00"):
            try:
                threadnet.parse(bad)
                check(False, "parse refuses %r" % (bad,))
            except ValueError:
                pass
        for args in (("x", "dead", 1, 20, "01" * 16), ("x", "dead000000000001", 1, 27, "01" * 16), ("x", "dead000000000001", 1, 20, "01"), ("", "dead000000000001", 1, 20, "01" * 16)):
            try:
                threadnet.build(*args)
                check(False, "build refuses %r" % (args,))
            except ValueError:
                pass

        air = FakeThreadAir()
        oa, ob, oc, od = FakeOpenThread(air), FakeOpenThread(air), FakeOpenThread(air), FakeOpenThread(air)
        a, b, c, d = Registry(), Registry(), Registry(), Registry()
        pa = threadnet.register(a, oa)
        check(endpointkit.KINDS["thread.net"] == endpointkit.ONE and endpointkit.title("thread.net") == "Thread" and endpointkit.icon("thread.net") == "lan", "registering makes the kind known")
        check(threadnet.register(a) is pa and len(a.providers("thread.net")) == 1, "registering again returns the same provider")
        check(a.endpoints("thread.net") == [] and not oa.on, "a board with no dataset lists nothing and stays down")

        # The first board forms a network and leads it.
        a.refresh("thread.net")
        check(oa.calls.count("discover") == 1, "the first scan starts a search")
        a.poll()
        a.poll()
        shared = threadnet.form("bench", channel=15)
        ext = threadnet.extpanid(shared)
        net = "thread:" + ext
        check(oa.on and threadnet.parse(oa.dataset())["name"] == "bench", "form sets the new dataset and comes up")
        check(a.chosen("thread.net") == [net], "form chooses the new network: %r" % a.chosen("thread.net"))
        check(oa.calls.count("discover") == 1, "no search while the new network attaches")
        check(a.find(net).label == "bench", "the network is listed by its name")
        clock[0] += threadnet.RESCAN_MS
        a.poll()
        ep = a.find(net)
        check(ep.state == endpointkit.CONNECTED and ep.caps["role"] == "leader" and ep.caps["channel"] == 15, "the board leads its network: %r %r" % (ep.state, ep.caps))
        reads = len(oa.calls)
        a.poll()
        check(len(oa.calls) == reads, "poll reads nothing before rescan_ms")

        # The radio is Thread's own: Wi-Fi isn't stopped, another 802.15.4 user is.
        wifi = FakeProvider("net", "wifi", [("Home", "Home")], ("radio.wifi",))
        a.register(wifi)
        a.select("net", "wifi:Home")
        check(a.conflicts("thread.net", [net]) == ([], []), "choosing Thread stops nothing on Wi-Fi")
        endpointkit.add_kind("zigbee.net", endpointkit.ONE, "Zigbee", "lan")
        zig = FakeProvider("zigbee.net", "zigbee", [("hub", "Zigbee hub")], ("radio.15_4",))
        a.register(zig)
        a.select("zigbee.net", "zigbee:hub", confirm=True)
        check(a.chosen("thread.net") == [] and not oa.on, "another 802.15.4 choice stops Thread when confirmed")
        a.select("thread.net", net, confirm=True)
        check(oa.on and a.chosen("zigbee.net") == [], "and choosing Thread again stops it")
        a.unregister(zig)
        clock[0] += threadnet.RESCAN_MS
        a.poll()
        a.poll()

        # A second board finds the network and joins it with the network key.
        pb = b.register(threadnet.ThreadNet(ob))
        b.refresh("thread.net")
        check(ob.calls.count("discover") == 1 and b.endpoints("thread.net") == [], "a scan starts a search and lists nothing yet")
        b.refresh("thread.net")
        check(ob.calls.count("discover") == 1, "a scan during a search doesn't start another")
        b.poll()
        check(b.endpoints("thread.net") == [], "nothing is listed while the search runs")
        b.poll()
        ep = b.find(net)
        check(ep is not None and ep.state == endpointkit.NEEDS_PAIRING and ep.asks == endpointkit.PASSWORD and ep.label == "bench", "the search finds the network, which needs its key: %r" % (ep,))
        check(ep.caps["channel"] == 15 and ep.caps["rssi"] == -60, "a found network carries its channel and signal: %r" % (ep.caps,))
        b.select("thread.net", net)
        check(b.find(net).error and "join it first" in b.find(net).error and not ob.on, "choosing it before pairing is refused: %r" % b.find(net).error)
        for bad in ("nonsense", "00" * 15, FakeOpenThread(FakeThreadAir()).dataset_new("other").hex()):
            try:
                b.pair(net, bad)
                check(False, "pair refuses %r" % bad)
            except ValueError:
                pass
        check(b.find(net).state == endpointkit.NEEDS_PAIRING, "a refused secret leaves it unpaired")
        key = threadnet.parse(shared)["key"]
        b.pair(net, key)
        check(b.find(net).state == endpointkit.AVAILABLE and not ob.on, "the network key pairs it without joining")
        b.select("thread.net", net)
        got = threadnet.parse(ob.dataset())
        check(ob.on and got["key"] == key and got["channel"] == 15 and got["extpanid"] == ext, "choosing it joins with a dataset made from the search and the key: %r" % (got,))
        clock[0] += threadnet.RESCAN_MS
        b.poll()
        clock[0] += threadnet.RESCAN_MS
        b.poll()
        ep = b.find(net)
        check(ep.state == endpointkit.CONNECTED and ep.caps["role"] == "child" and ep.caps["neighbors"] == 1, "the second board is a child on the network: %r %r" % (ep.state, ep.caps))
        clock[0] += threadnet.RESCAN_MS
        a.poll()
        check(a.find(net).caps["neighbors"] == 1, "the leader hears the child: %r" % (a.find(net).caps,))

        # A third board joins with the whole dataset, a fourth with the wrong key.
        c.register(threadnet.ThreadNet(oc))
        c.refresh("thread.net")
        c.poll()
        c.poll()
        c.pair(net, shared)
        c.select("thread.net", net)
        clock[0] += threadnet.RESCAN_MS
        c.poll()
        clock[0] += threadnet.RESCAN_MS
        c.poll()
        check(c.find(net).state == endpointkit.CONNECTED and oc.dataset() == bytes(binascii.unhexlify(shared)), "the whole dataset joins as given")
        d.register(threadnet.ThreadNet(od))
        d.refresh("thread.net")
        d.poll()
        d.poll()
        d.pair(net, "ff" * 16)
        d.select("thread.net", net)
        clock[0] += threadnet.RESCAN_MS * 3
        d.poll()
        check(od.on and d.find(net).state == endpointkit.AVAILABLE and d.find(net).caps["role"] == "detached", "the wrong key stays detached, not connected: %r" % (d.find(net).caps,))

        # Letting go takes the interface down; unregistering does too.
        b.select("thread.net", [])
        check(not ob.on, "letting the network go takes the interface down")
        clock[0] += threadnet.RESCAN_MS
        b.poll()
        check(b.find(net).state == endpointkit.AVAILABLE and b.find(net).caps["role"] == "disabled", "a network let go shows as available")
        c.unregister(c.providers("thread.net")[0])
        check(not oc.on, "unregistering takes the interface down")

        # The first scan adopts the network the board is already on.
        threadnet._provider[:] = []
        oc.up(True)
        oc.role()
        e = Registry()
        threadnet.register(e, oc)
        check(e.chosen("thread.net") == [], "registration leaves the current network unchosen")
        e.refresh("thread.net")
        check(e.chosen("thread.net") == [net], "the first scan adopts the network the board is on: %r" % e.chosen("thread.net"))

        threadnet._provider[:] = []
        kept = Registry()
        kept.select("thread.net", "thread:another")
        threadnet.register(kept, oc)
        kept.refresh("thread.net")
        check(kept.chosen("thread.net") == ["thread:another"], "the current Thread network leaves a kept choice in place")

        threadnet._provider[:] = []
        try:
            threadnet.register(Registry())
            check(False, "register without openthread raises")
        except ImportError:
            pass
        try:
            threadnet.form("x")
            check(False, "form before register raises")
        except RuntimeError:
            pass
        del pb
    finally:
        threadnet._ticks_ms, threadnet._ticks_diff = saved
        threadnet._provider[:] = []


def t_thread_starts_on_scan():
    from endpointkit.providers import thread as threadnet

    radio = FakeOpenThread(FakeThreadAir())
    radio.start = lambda: radio.calls.append("start")
    clock = [0]
    saved = threadnet.openthread, threadnet._ticks_ms
    threadnet.openthread = radio
    threadnet._ticks_ms = lambda: clock[0]
    try:
        registry = Registry()
        threadnet.register(registry)
        registry.refresh("serial")
        for _ in range(20):
            clock[0] += threadnet.RESCAN_MS
            registry.poll()
        check(not radio.calls, "Thread register and polls leave OpenThread untouched")
        registry.refresh("thread.net")
        check(radio.calls and radio.calls[0] == "start" and radio.calls.count("discover") == 1,
              "the first Thread scan starts OpenThread and searches")
        registry.poll()
        registry.poll()
        registry.refresh("thread.net")
        check(radio.calls.count("start") == 1, "later polls and scans reuse OpenThread")
    finally:
        threadnet.openthread, threadnet._ticks_ms = saved
        threadnet._provider[:] = []


# -- Bluetooth tethering and the board as a Bluetooth HID device --------------------


class FakeBt:
    def __init__(self, paired):
        self._paired = paired

    def paired(self):
        return list(self._paired)


class FakeTether:
    made = []

    def __init__(self, bt):
        self.bt = bt
        self.peer = None
        self.address = None
        self.log = []
        FakeTether.made.append(self)

    def connect(self, addr=None, timeout=30000):
        self.peer = addr
        self.log.append(("connect", addr, timeout))

    def disconnect(self):
        self.peer = None
        self.address = None
        self.log.append(("disconnect",))

    def isconnected(self):
        return self.peer is not None and self.address is not None

    def ifconfig(self):
        return (self.address, "255.255.255.0", "192.168.44.1", "192.168.44.1")

    def deinit(self):
        self.log.append(("deinit",))


def t_bt_tether():
    from endpointkit.providers import bt as btnet

    phone = bytes([0xA1, 0xB2, 0xC3, 0xD4, 0xE5, 0xF6])
    r = Registry()
    p = r.register(btnet.BtNet(FakeBt([phone]), tether=FakeTether))
    eps = r.endpoints("net")
    check(ids(eps) == ["bt-tether:a1b2c3d4e5f6"], "a paired phone is listed under net: %r" % ids(eps))
    check(eps[0].label == "Bluetooth tethering (A1:B2:C3:D4:E5:F6)", "named for what it is: %r" % eps[0].label)
    check(not p.remember, "joining a phone's tethering isn't kept across a restart")
    r.select("net", eps[0].id)
    t = FakeTether.made[-1] if FakeTether.made else None
    check(t is not None and t.log == [("connect", phone, 0)], "choosing it joins the phone's tethering without waiting")
    check(r.find(eps[0].id).state == endpointkit.AVAILABLE, "not connected before the phone gives an address")
    t.address = "192.168.44.2"
    check(r.poll(), "the address arriving is a change")
    ep = r.find(eps[0].id)
    check(ep.state == endpointkit.CONNECTED and ep.caps["address"] == "192.168.44.2", "connected, with its address")
    r.select("net", [])
    check(t.log[-1] == ("disconnect",), "letting go leaves the tethering, so the route goes back")
    r.unregister(p)
    check(t.log[-1] == ("deinit",), "unregistering takes the interface down")


class FakeHid:
    KEYBOARD = b"kb"
    MOUSE = b"mouse"
    COMBO = b"kb+mouse+consumer"
    GAMEPAD = b"pad"
    made = []

    def __init__(self, bt, descriptor):
        self.descriptor = descriptor
        self.connected = False
        self.calls = []
        FakeHid.made.append(self)

    def connect(self, addr=None):
        self.calls.append("connect")
        raise OSError("no host yet")

    def deinit(self):
        self.calls.append("deinit")


def t_bt_device():
    from endpointkit.providers import btdevice
    from endpointkit.providers.bthid import ClassicLink

    btdevice._providers.clear()
    FakeHid.made[:] = []
    r = Registry()
    made = btdevice.register(r, bt=FakeBt([]), hid=FakeHid)
    check([p.name for p in made] == ["bt-device-keys-out", "bt-device-pointer-out", "bt-device-gamepad-out"],
          "device-side names: %r" % [p.name for p in made])
    ep = r.endpoints("keys.out")[0]
    check(ep.label == "Paired device over Bluetooth" and ep.caps["role"] == "device", "the endpoint is the other end")
    check(not FakeHid.made and btdevice.device("keys.out") is None, "listing leaves Classic HID off")
    r.select("keys.out", ep.id)
    kb = FakeHid.made[-1]
    check(btdevice.device("keys.out") is kb, "device() hands it back to type with")
    kb.connected = True
    check(r.poll() and r.find(ep.id).state == endpointkit.CONNECTED, "connected once a host is")
    mouse_id = "bt-device-pointer-out:0"
    try:
        r.select("pointer.out", mouse_id)
    except endpointkit.Conflict as exc:
        check(False, "Classic keyboard and mouse should coexist; got Conflict on %r" % exc.resources)
        return
    check(kb.descriptor == FakeHid.COMBO, "the first tick starts the keyboard, mouse and consumer descriptor")
    check(FakeHid.made == [kb] and kb.calls == ["connect"] and btdevice.device("pointer.out") is kb,
          "the second tick shares the device and its host connection")
    r.poll()
    check(r.find(mouse_id).state == endpointkit.CONNECTED, "the mouse sees the same host")

    link = ClassicLink(module=FakeBt)
    link.learn("010203040506", "Classic keyboard", ["keys"], paired=True)
    r.register(link.providers()[0])
    stops, resources = r.conflicts("keys", "bt-keys:010203040506")
    check(set(ids(stops)) == {ep.id, mouse_id} and resources == ["bt.hid"], "both ticks conflict with HID host mode")

    r.select("keys.out", [])
    check(btdevice.device("keys.out") is None and btdevice.device("pointer.out") is kb and kb.calls == ["connect"],
          "letting the keyboard go keeps the mouse connected")
    pad_id = "bt-device-gamepad-out:0"
    stops, resources = r.conflicts("gamepad.out", pad_id)
    check(ids(stops) == [mouse_id] and resources == ["bt.hid"], "the gamepad still needs its own HID role")
    r.select("gamepad.out", pad_id, confirm=True)
    pad = FakeHid.made[-1]
    check(kb.calls == ["connect", "deinit"] and btdevice.device("pointer.out") is None,
          "letting the last composite tick go closes the device")
    check(pad.descriptor == FakeHid.GAMEPAD and btdevice.device("gamepad.out") is pad, "the gamepad still works")
    r.select("gamepad.out", [])
    r.select("pointer.out", mouse_id)
    check(FakeHid.made[-1].descriptor == FakeHid.COMBO and FakeHid.made[-1] is not kb,
          "choosing the mouse first reopens the same composite descriptor")
    r.unregister(made[1])
    check(FakeHid.made[-1].calls == ["connect", "deinit"], "unregistering the last provider closes its device")
    btdevice._providers.clear()


class FakeLink:
    def __init__(self):
        self.up = True
        self.dropped = 0

    def is_connected(self):
        return self.up

    async def disconnect(self, timeout_ms=2000):
        self.up = False
        self.dropped += 1


class FakePeripheral:
    made = []

    def __init__(self, ble, **functions):
        self.ble = ble
        self.functions = functions
        self.connection = None
        self.serves = 0
        self.closed = False
        self.devices = ("kb", "mouse", "consumer", "pad")
        FakePeripheral.made.append(self)

    async def serve(self, timeout_ms=None):
        self.serves += 1
        self.connection = FakeLink()
        return self.connection

    def close(self):
        self.closed = True


def t_ble_device():
    from endpointkit.providers import btdevice

    btdevice._providers.clear()
    FakePeripheral.made[:] = []
    r = Registry()
    made = btdevice.register(r, ble="radio", peripheral=FakePeripheral)
    check([p.name for p in made] == ["ble-device-keys-out", "ble-device-pointer-out", "ble-device-gamepad-out"],
          "over Bluetooth LE, the same three kinds: %r" % [p.name for p in made])
    ep = r.endpoints("keys.out")[0]
    check(ep.label == "Paired device over Bluetooth" and ep.caps["role"] == "device", "the endpoint is the other end")
    check(not FakePeripheral.made and btdevice.device("keys.out") is None, "listing never touches the radio")
    r.select("keys.out", ep.id)
    per = FakePeripheral.made[-1] if FakePeripheral.made else None
    check(per is not None and per.functions == {"keyboard": True, "mouse": True, "consumer": True,
                                                  "gamepad": True, "encrypted": True},
          "one encrypted peripheral with every function, so a host sees the same device each time")
    check(btdevice.device("keys.out") is per, "device() hands back the peripheral to drive")
    check(btdevice.ble_in_use(), "and says it holds Bluetooth LE")
    r.select("gamepad.out", "ble-device-gamepad-out:0")
    check(len(FakePeripheral.made) == 1 and btdevice.device("gamepad.out") is per,
          "a second kind shares the peripheral, with no conflict between them")
    if sys.implementation.name == "micropython":
        r.poll()
        check(per.serves == 1, "polling runs asyncio, so the board advertises and a host connects")
        check(r.find(ep.id).state == endpointkit.CONNECTED, "connected once a host is")
        link = per.connection
        link.up = False
        r.poll()
        check(per.serves == 2, "the host leaving advertises again")
    r.select("keys.out", [])
    check(not per.closed and btdevice.device("keys.out") is None, "letting one kind go keeps the others")
    r.select("gamepad.out", [])
    check(per.closed and btdevice.device("gamepad.out") is None, "letting the last one go closes the peripheral")
    check(not btdevice.ble_in_use(), "and gives Bluetooth LE back")
    if sys.implementation.name == "micropython":
        check(per.connection.dropped == 1, "and drops the host")
    btdevice._providers.clear()


def t_bt_device_keep_on_start():
    from endpointkit.providers import btdevice

    base = getattr(os, "getenv", lambda key: None)("TMPDIR") or "/tmp"
    path = base + "/endpointkit-bt-device-start.json"
    for transport, options in (("bt", {"bt": FakeBt([]), "hid": FakeHid}),
                               ("ble", {"ble": "radio", "peripheral": FakePeripheral})):
        kind = "keys.out"
        endpoint_id = transport + "-device-keys-out:0"
        btdevice._providers.clear()
        try:
            try:
                os.remove(path)
            except OSError:
                pass
            live = Registry(path)
            providers = btdevice.register(live, **options)
            live.select(kind, endpoint_id)
            for keep in (None, True, False):
                if keep is not None:
                    live.set_device_setting("bt:local", "keep_on_start", keep)
                btdevice._providers.clear()
                fresh = Registry(path)
                restarted = btdevice.register(fresh, **options)
                expected = [endpoint_id] if keep else []
                check(fresh.chosen(kind) == expected and fresh.enabled(kind) == expected,
                      "%s keeps the saved choice and tick only when opted in (%r)" % (transport, keep))
                check((btdevice.device(kind) is not None) == bool(keep),
                      "%s starts the restored role only when opted in (%r)" % (transport, keep))
                for provider in restarted:
                    fresh.unregister(provider)
            check(providers[0].hid is not None, "%s turning startup off leaves the live role on" % transport)
            for provider in providers:
                live.unregister(provider)
        finally:
            btdevice._providers.clear()
            os.remove(path)


def t_ble_device_refused_while_repl_serves():
    from endpointkit.providers import btdevice

    class Repl:
        @staticmethod
        def is_running():
            return True

    btdevice._providers.clear()
    r = Registry()
    btdevice.register(r, ble="radio", peripheral=FakePeripheral)
    was = sys.modules.get("bledev.repl")
    sys.modules["bledev.repl"] = Repl
    try:
        r.select("keys.out", "ble-device-keys-out:0")
    finally:
        if was is None:
            del sys.modules["bledev.repl"]
        else:
            sys.modules["bledev.repl"] = was
    ep = r.find("ble-device-keys-out:0")
    check(ep.error and "REPL" in ep.error, "the REPL over Bluetooth holds the radio: said so: %r" % ep.error)
    btdevice._providers.clear()


# -- the real host ---------------------------------------------------------------


def t_host():
    import hostnet
    from displaydev.endpoints import joystick_names

    a = hostnet.default_address()
    check(a is None or a.count(".") == 3, "default_address is an address or None: %r" % (a,))
    import socket

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.bind(socket.getaddrinfo("127.0.0.1", 0)[0][-1])
        if not hasattr(s, "getsockname"):
            # The unix port: the address comes from the C library, through ffi.
            got = hostnet._ip(hostnet._getsockname(s))
            check(got == "127.0.0.1", "getsockname through ffi names the bound address: %r" % (got,))
    finally:
        s.close()
    check(isinstance(joystick_names(), list), "joystick_names lists")
    r = Registry()
    hostnet.register(r)
    check(r.selection("net") == ["host-net:default"], "registering adopts the host's network")
    try:
        from audiodev.endpoints import HostAudio

        p = r.register(HostAudio(False))
        check(r.endpoints("audio.out")[0].local_id == "default", "the host's audio lists: %r" % ids(r.endpoints("audio.out")))
        print("host audio outputs:", [ep.label for ep in r.endpoints("audio.out")])
        del p
    except ImportError as exc:
        print("no audio backend here:", exc)


def test_all():
    del FAILS[:]
    for name, fn in sorted(globals().items()):
        if name.startswith("t_"):
            fn()
    assert not FAILS, FAILS


if __name__ == "__main__":
    test_all()
    print("endpoint providers: all checks passed on", sys.implementation.name)
