# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""A board's audio_out following the ``audio.out`` choice, runnable on MicroPython and CPython.

    python tests/board_audio_checks.py        # from the repo root, or
    micropython tests/board_audio_checks.py

The board, its codec, a USB sound card and btclassic are stand-ins:
`audiodev.endpoints.route` and `audiodev.bt_audio` run on top of them as
they would on a board. BOARD_AUDIO_PLANT names a fault to plant; each one
fails these checks. test_board_audio.py runs this under both interpreters,
and every plant.
"""

import os
import sys

_root = os.getcwd()
for _p in ("lib", "utils", "packages/endpointkit"):
    sys.path.insert(0, _root + "/" + _p)

FAILS = []


def check(cond, what):
    if cond:
        print("ok   ", what)
    else:
        FAILS.append(what)
        print("FAIL ", what)


# -- a stand-in btclassic -----------------------------------------------------------


class Radio:
    """btclassic.Bluetooth: one radio, off until something turns it on."""

    made = 0

    def __init__(self):
        Radio.made += 1
        self.on = False
        self.inquiries = []
        self.answers = []
        self.looking = False

    def active(self, on=None):
        if on is not None:
            self.on = bool(on)
        return self.on

    def inquiry(self, duration_ms=10240):
        if not self.on:
            raise OSError("the radio is off")
        self.inquiries.append(duration_ms)
        self.looking = True

    def inquiring(self):
        return self.looking

    def found(self):
        return list(self.answers)


class Source:
    """btclassic.AudioSource: connects later, takes PCM while it streams."""

    sink_running = False
    made = []

    def __init__(self, bt, rate=44100, channels=2, buffer_ms=None):
        if Source.sink_running:
            raise OSError("an AudioSink is running")
        bt.active(True)
        Source.made.append(self)
        self.bt = bt
        self.rate = rate
        self.channels = channels
        self.connected = False
        self.streaming = False
        self.peer = None
        self.peer_name = ""
        self.status = None
        self.volume = 64
        self.asked = None
        self.capacity = 4096
        self.buffered = b""
        self.sent = b""
        self.closed = False

    def connect(self, addr=None):
        self.asked = addr

    def link_up(self, name):
        self.connected = True
        self.streaming = True
        self.peer = self.asked
        self.peer_name = name

    def link_down(self):
        self.connected = self.streaming = False
        self.peer = None

    def write(self, buf):
        if self.streaming:
            self.sent += bytes(buf)
            return len(buf)
        room = self.capacity - len(self.buffered)
        take = bytes(buf[:room]) if room > 0 else b""
        self.buffered += take
        return len(take)

    def stats(self):
        return {"buffered": len(self.buffered) // 4, "capacity": self.capacity // 4, "underruns": 0}

    def deinit(self):
        self.closed = True
        self.link_down()


class Sink:
    """btclassic.AudioSink: a phone connects later and plays."""

    made = []

    def __init__(self, bt, buffer_ms=None, reconnect=True):
        bt.active(True)
        Sink.made.append(self)
        self.buffer_ms = buffer_ms
        self.connected = False
        self.peer = None
        self.peer_name = ""
        self.sample_rate = 0
        self.closed = False
        self.reads = 0
        self.title = self.artist = self.album = ""
        self.duration = self.position = None
        self.playing = False
        self.status = None
        self.volume = 64
        self.keys = []

    def link_up(self, addr, name, rate=44100):
        self.connected = True
        self.peer = addr
        self.peer_name = name
        self.sample_rate = rate

    def plays(self, title, artist="", album="", duration=None):
        self.title, self.artist, self.album, self.duration = title, artist, album, duration
        self.playing = True
        self.status = "playing"

    def play(self):
        self.keys.append("play")

    def pause(self):
        self.keys.append("pause")

    def next(self):
        self.keys.append("next")

    def previous(self):
        self.keys.append("previous")

    def link_down(self):
        self.connected = False
        self.peer = None

    def readinto(self, buf):
        self.reads += 1
        for i in range(len(buf)):
            buf[i] = 0x11
        return len(buf) // 4

    def stats(self):
        return {"buffered": 0, "overruns": 0}

    def deinit(self):
        self.closed = True
        self.link_down()


class Unit:
    """btclassic.HandsFree and AudioGateway: one hands-free role at a time."""

    running = None

    def __init__(self, bt, buffer_ms=400, channels=1):
        if Unit.running is not None and Unit.running.__class__ is not self.__class__:
            raise OSError("the board runs one hands-free role at a time")
        bt.active(True)
        Unit.running = self
        self.channel_count = channels
        self.connected = False
        self.peer = None
        self.audio = False
        self.sample_rate = 0
        self.asked = []
        self.audio_asked = 0
        self.sent = b""
        self.room = 1 << 20
        self.closed = False

    def connect(self, addr=None):
        self.asked.append(addr)

    def link_up(self, addr):
        self.connected = True
        self.peer = addr

    def audio_up(self, rate=16000):
        self.audio = True
        self.sample_rate = rate

    def audio_down(self):
        self.audio = False
        self.sample_rate = 0

    def connect_audio(self):
        self.audio_asked += 1

    def readinto(self, buf):
        for i in range(len(buf)):
            buf[i] = 0x22
        return len(buf) // 2

    def write(self, buf):
        if not self.audio:
            return 0
        take = bytes(buf[:self.room])
        self.sent += take
        return len(take)

    def deinit(self):
        self.closed = True
        self.connected = self.audio = False
        if Unit.running is self:
            Unit.running = None


class HandsFree(Unit):
    call_audio = True


class Gateway(Unit):
    pass


class Btclassic:
    Bluetooth = Radio
    AudioSource = Source
    AudioSink = Sink
    HandsFree = HandsFree
    AudioGateway = Gateway


sys.modules["btclassic"] = Btclassic

try:
    import audiocore  # noqa: F401
except ImportError:
    # AudioOut only loads audiocore here; nothing is pulled through it. CI's
    # CPython has no audiodsp installed.
    class _Audiocore:
        pass

    sys.modules["audiocore"] = _Audiocore

import endpointkit  # noqa: E402
from endpointkit.fake import FakeProvider  # noqa: E402

from audiodev import AudioCapability, AudioFactory, AudioFormat, I2SWire  # noqa: E402
from audiodev import bt_audio, endpoints  # noqa: E402
from audiodev.sample_out import AudioOut  # noqa: E402

PLANT = os.getenv("BOARD_AUDIO_PLANT")
if PLANT == "route_ignores_choice":
    endpoints.RoutedAudioOut.__call__ = lambda self, *a, **k: self.board.factory(*a, **k)
elif PLANT == "plays_before_link":
    def _any_chosen(registry=None):
        for ep in (registry or endpointkit.registry).selected("audio.out"):
            if hasattr(ep.provider, "open_out"):
                return ep
        return None
    endpoints.playing_on = _any_chosen
elif PLANT == "radio_at_register":
    _scan = bt_audio.BluetoothOut.scan

    def _always_looks(self):
        self._scans = max(self._scans, 1)
        return _scan(self)
    bt_audio.BluetoothOut.scan = _always_looks
elif PLANT == "no_drop_before_stream":
    bt_audio.SourceOutput._write = lambda self, buf: self.source.write(buf)
elif PLANT == "mic_ignores_choice":
    endpoints.RoutedPCMIn.__call__ = lambda self, *a, **k: self.board.factory(*a, **k)
elif PLANT == "sink_needs_no_a2dp":
    _sink_init = bt_audio.BluetoothIn.__init__

    def _no_a2dp(self, *a, **k):
        _sink_init(self, *a, **k)
        self.resources = ()
    bt_audio.BluetoothIn.__init__ = _no_a2dp
elif PLANT == "reads_run_ahead":
    bt_audio._Clock.wait = lambda self, nbytes: None
elif PLANT == "calls_at_once":
    _start = bt_audio._Role.start

    def _start_and_call(self, kind, local_id):
        unit = _start(self, kind, local_id)
        if not self.called:
            self.called = True
            unit.connect()
        return unit
    bt_audio._Role.start = _start_and_call
elif PLANT == "call_without_audio":
    bt_audio._Role.live = lambda self: self.unit if self.unit is not None and self.unit.connected else None
elif PLANT == "headset_never_asks_audio":
    _hs_poll = bt_audio._HeadsetProvider.poll

    def _no_ask(self):
        self._asked = True
        return _hs_poll(self)
    bt_audio._HeadsetProvider.poll = _no_ask
elif PLANT == "remote_stops_sink":
    bt_audio.BluetoothRemote.apply = lambda self, endpoint, chosen: (
        self.sink.start(self.kind) if chosen else self.sink.stop())
elif PLANT == "headless_unrouted":
    _route = endpoints.route

    def _needs_own(peripherals, registry=None, *args, **kwargs):
        if getattr(peripherals, "audio_out", None) is None:
            raise ValueError("this board has no audio_out to route")
        return _route(peripherals, registry, *args, **kwargs)
    endpoints.route = _needs_own
elif PLANT == "headless_plays_nowhere":
    _call = endpoints.RoutedAudioOut.__call__

    def _own_only(self, *args, **kwargs):
        if self.board is None:
            raise OSError(endpoints.NOWHERE)
        return _call(self, *args, **kwargs)
    endpoints.RoutedAudioOut.__call__ = _own_only
elif PLANT == "caps_go_stale":
    bt_audio.BluetoothRemote._key = lambda self, found: [(ep.id, ep.label, ep.state) for ep in found]
elif PLANT == "track_change_unheard":
    _remote_eps = bt_audio.BluetoothRemote._endpoints

    def _no_title(self):
        found = _remote_eps(self)
        for ep in found:
            if ep.state == endpointkit.CONNECTED:
                ep.label = "Playing on %s" % self.sink.sink.peer_name
        return found
    bt_audio.BluetoothRemote._endpoints = _no_title
elif PLANT == "capability_lost":
    _init = endpoints.RoutedAudioOut.__init__

    def _no_cap(self, board, registry, capability=None):
        _init(self, board, registry, None)
    endpoints.RoutedAudioOut.__init__ = _no_cap

FMT = AudioFormat(44100, 2, 16)
SPEAKER = b"\xaa\xbb\xcc\x00\x11\x22"
PHONE = b"\x10\x20\x30\x40\x50\x60"


class Board:
    """A board_peripherals module: an I2S codec's audio_out, as a factory role."""

    def __init__(self):
        self.CAP = AudioCapability(FMT, wire=I2SWire(0, sck=1, ws=2, sd=3))
        self.opened = []

        def opens(format=None, **kwargs):
            self.opened.append((format, kwargs))
            return ("codec", format)

        self.audio_out = AudioFactory(opens, self.CAP)
        self.PERIPHERALS = frozenset({"audio_out"})
        self.FACTORY_ROLES = frozenset({"audio_out"})


class MicBoard(Board):
    """A board with microphones too: its pcm_in, as a factory role."""

    def __init__(self):
        Board.__init__(self)
        self.MIC_CAP = AudioCapability(AudioFormat(48000, 2, 16))
        self.recorded = []

        def records(format=None, **kwargs):
            self.recorded.append((format, kwargs))
            return ("mics", format)

        self.pcm_in = AudioFactory(records, self.MIC_CAP)
        self.PERIPHERALS = frozenset({"audio_out", "pcm_in"})
        self.FACTORY_ROLES = frozenset({"audio_out", "pcm_in"})


class UsbMic(FakeProvider):
    """A microphone on the host port: connected while chosen, opened by open_in."""

    def __init__(self):
        FakeProvider.__init__(self, "audio.in", "usb-audio-in", [("0d8c-0014-i2", "USB Microphone")])
        self.opened = []

    def apply(self, endpoint, chosen):
        FakeProvider.apply(self, endpoint, chosen)
        endpoint.state = endpointkit.CONNECTED if chosen else endpointkit.AVAILABLE

    def open_in(self, endpoint, format=None, **kwargs):
        self.opened.append((endpoint.id, format, kwargs))
        return ("usb", format)


class UsbCard(FakeProvider):
    """A sound card on the host port: connected while chosen, opened by open_out."""

    def __init__(self):
        FakeProvider.__init__(self, "audio.out", "usb-audio-out", [("0d8c-0014-i1", "USB Audio Device")])
        self.opened = []

    def apply(self, endpoint, chosen):
        FakeProvider.apply(self, endpoint, chosen)
        endpoint.state = endpointkit.CONNECTED if chosen else endpointkit.AVAILABLE

    def open_out(self, endpoint, format=None, **kwargs):
        self.opened.append((endpoint.id, format, kwargs))
        return ("usb", format)


def t_route():
    bp = Board()
    own = bp.audio_out
    reg = endpointkit.Registry()
    board = endpoints.route(bp, reg)
    check(isinstance(bp.audio_out, endpoints.RoutedAudioOut), "route puts a routed audio_out in the board's place")
    check(bp.audio_out.capability is bp.CAP, "it keeps the codec's capability")
    check(endpoints.route(bp, reg) is board, "routing again returns the same provider")
    eps = reg.endpoints("audio.out")
    check([e.id for e in eps] == ["board-out:main"], "the board's own output is listed: %r" % [e.id for e in eps])
    check(eps and eps[0].resources == ("i2s.0",), "it takes the codec's I2S port")
    check("device" not in eps[0].caps, "it names no device, so an app passes no device= to a board")

    got = bp.audio_out(FMT, latency="buffered")
    check(got == ("codec", FMT) and bp.opened[-1][1] == {"latency": "buffered"},
          "nothing chosen: audio_out opens the codec, with its arguments")

    usb = UsbCard()
    reg.register(usb)
    opens = []

    def follow(event, kind):
        # What mp3 and midiEngine do when audio.out moves: open audio_out again.
        if event in (endpointkit.SELECTION, endpointkit.STATE):
            opens.append(bp.audio_out(FMT, latency="buffered"))

    reg.subscribe("audio.out", follow)
    reg.select("audio.out", "usb-audio-out:0d8c-0014-i1")
    check(opens and opens[-1] == ("usb", FMT), "choosing the USB card: the app's reopen plays there (%r)" % opens[-1:])
    check(usb.opened and usb.opened[-1][2] == {"latency": "buffered"}, "with the app's keywords")
    check(bp.audio_out(FMT) == ("usb", FMT), "board_peripherals.audio_out opens the USB card now")

    reg.select("audio.out", ["board-out:main", "usb-audio-out:0d8c-0014-i1"])
    check(bp.audio_out(FMT) == ("codec", FMT), "the first chosen endpoint that's connected plays")
    reg.select("audio.out", "board-out:main")
    check(reg.find("board-out:main").state == endpointkit.CONNECTED, "the board's output, chosen, is connected")
    check(bp.audio_out(FMT) == ("codec", FMT), "choosing the board's own output plays on the codec")
    check(own is board.factory, "the board's own factory is the one it opens")

    fake = FakeProvider("audio.out", "fake", [("x", "Stand-in")])
    reg.register(fake)
    fake_ep = reg.find("fake:x")
    reg.select("audio.out", "fake:x")
    fake_ep.state = endpointkit.CONNECTED
    try:
        bp.audio_out(FMT)
        raised = None
    except ValueError as exc:
        raised = str(exc)
    check(raised and "can't open" in raised, "a chosen output a board can't open says so (%r)" % raised)
    reg.select("audio.out", None)

    flat = Board()
    flat.FACTORY_ROLES = frozenset()
    try:
        endpoints.route(flat, endpointkit.Registry())
        raised = None
    except ValueError as exc:
        raised = str(exc)
    check(raised and "factory" in raised, "a board whose audio_out isn't a factory can't be routed (%r)" % raised)
    return bp, reg


def _opened(bp):
    """What audio_out opens now, or the error it raised."""
    try:
        return bp.audio_out(FMT)
    except Exception as exc:  # noqa: BLE001 - a check reports it
        return repr(exc)


def t_bluetooth(bp, reg):
    Radio.made = 0
    bt = bt_audio.BluetoothOut()
    reg.register(bt)
    check(Radio.made == 0 and bt.bt is None, "registering touches no radio")
    check(not reg.endpoints("audio.out")[-1:] or reg.endpoints("audio.out")[-1].provider is not bt,
          "and lists no speaker before a scan")

    reg.refresh("audio.out")
    check(bt.bt is not None and bt.bt.on and bt.bt.inquiries == [bt_audio.INQUIRY_MS], "a scan turns the radio on and looks")
    bt.bt.answers = [(SPEAKER, "Desk speaker", 0x240414, -50), (PHONE, "Phone", 0x5A020C, -60)]
    bt.bt.looking = False
    reg.poll()
    found = [e for e in reg.endpoints("audio.out") if e.provider is bt]
    check([e.label for e in found] == ["Desk speaker"], "a scan lists speakers and leaves phones out: %r" % [e.label for e in found])
    sid = "bt-out:aabbcc001122"
    check(found and found[0].id == sid and found[0].resources == ("bt.a2dp",), "its id is its address; it takes A2DP")

    heard = []
    reg.subscribe("audio.out", lambda event, kind: heard.append(event))
    reg.select("audio.out", sid)
    src = bt.source
    check(src is not None and src.asked == SPEAKER, "choosing it connects to that speaker")
    check(reg.find(sid).state == endpointkit.AVAILABLE, "it isn't connected until the link is up")
    check(_opened(bp) == ("codec", FMT), "until then the codec plays: %r" % (_opened(bp),))

    src.link_up("Desk speaker")
    del heard[:]
    reg.poll()
    check(reg.find(sid).state == endpointkit.CONNECTED and endpointkit.STATE in heard,
          "the link coming up is a state change a following app hears")
    out = bp.audio_out(FMT, latency="buffered")
    check(isinstance(out, AudioOut) and isinstance(out.transport, bt_audio.SourceOutput),
          "once connected, audio_out is an AudioOut on the speaker")
    check(out.transport.source is src and out.chunk_ms == 40, "on the provider's source")

    pcm = out.transport
    tone = bytes([0x00, 0x40] * 64)  # 16384 in every sample
    pcm.write(tone)
    check(src.sent == tone and src.status == "playing", "PCM reaches the speaker as written")
    pcm.set_volume(50)
    pcm.write(tone)
    half = src.sent[len(tone):len(tone) + 2]
    check(len(half) == 2 and abs((half[0] | half[1] << 8) - 8192) <= 1, "volume is applied in software: %r" % half)
    check(src.volume == 64, "and leaves the speaker's own volume alone")

    src.link_down()
    reg.poll()
    check(reg.find(sid).state == endpointkit.AVAILABLE, "a dropped link is AVAILABLE again")
    check(_opened(bp) == ("codec", FMT), "and the codec plays until it's back: %r" % (_opened(bp),))
    try:
        bt.open_out(reg.find(sid), FMT)
        raised = None
    except OSError as exc:
        raised = str(exc)
    check(raised and "isn't connected" in raised, "opening a speaker that isn't connected says so (%r)" % raised)

    waiting = bt_audio.SourceOutput(src, FMT)
    try:
        waiting.write(bytes(4096 + 1024))
        failed = None
    except OSError as exc:
        failed = str(exc)
    check(failed is None and waiting.dropped == 1024 and len(src.buffered) == 4096,
          "before the stream runs, the source holds what fits and the rest is dropped and counted (%r, %d)"
          % (failed, waiting.dropped))
    check(waiting.stats()["dropped"] == 1024, "stats() counts what was dropped")
    try:
        bt_audio.SourceOutput(src, AudioFormat(44100, 2, 32))
        raised = None
    except ValueError as exc:
        raised = str(exc)
    check(raised and "16-bit" in raised, "a speaker takes 16-bit PCM only (%r)" % raised)

    reg.select("audio.out", None)
    check(src.closed and bt.source is None, "letting the speaker go stops the source")

    Source.sink_running = True
    del heard[:]
    reg.select("audio.out", sid)
    check(reg.find(sid).error and endpointkit.ERROR in heard,
          "while the board is a Bluetooth speaker, choosing one fails with the reason on it: %r" % reg.find(sid).error)
    Source.sink_running = False
    reg.select("audio.out", None)

    bt.bt.answers.append((b"\x01\x02\x03\x04\x05\x06", "Headphones", 0x240404, -40))
    reg.refresh("audio.out")
    bt.bt.looking = False
    reg.poll()
    try:
        reg.select("audio.out", [sid, "bt-out:010203040506"])
        raised = None
    except endpointkit.Conflict as exc:
        raised = exc
    check(raised is not None and "bt.a2dp" in raised.resources, "two speakers at once conflict over A2DP")
    reg.unregister(bt)


def _ids(reg, kind, name):
    return [e.id for e in reg.endpoints(kind) if e.provider.name == name]


def t_sink():
    mic = MicBoard()
    reg = endpointkit.Registry()
    endpoints.route(mic, reg)
    Radio.made = 0
    del Sink.made[:]
    finder = bt_audio._Finder(Btclassic)
    out = bt_audio.BluetoothOut(Btclassic, finder=finder)
    sink = bt_audio.BluetoothIn(Btclassic, finder)
    reg.register(out)
    reg.register(sink)
    check(Radio.made == 0 and not Sink.made, "registering the sink touches no radio")
    sid = "bt-in:sink"
    ep = reg.find(sid)
    check(ep is not None and ep.state == endpointkit.AVAILABLE and ep.resources == ("bt.a2dp",),
          "the board as a speaker is listed under audio.in, taking A2DP: %r" % (ep,))

    reg.select("audio.in", sid)
    check(len(Sink.made) == 1 and sink.sink is Sink.made[0] and sink.sink.buffer_ms == bt_audio.SINK_BUFFER_MS,
          "choosing it starts the sink")
    check(reg.find(sid).state == endpointkit.AVAILABLE, "it isn't connected until a phone is")
    mono = AudioFormat(16000, 1, 16)
    check(mic.pcm_in(mono) == ("mics", mono), "until then pcm_in records the board's microphones")

    heard = []
    reg.subscribe("audio.in", lambda event, kind: heard.append(event))
    sink.sink.link_up(PHONE, "Galaxy S21")
    reg.poll()
    ep = reg.find(sid)
    check(ep.state == endpointkit.CONNECTED and ep.label == "Bluetooth: Galaxy S21" and endpointkit.STATE in heard,
          "a phone connecting is a state change, and the label names it: %r" % (ep,))
    got = mic.pcm_in()
    check(isinstance(got, bt_audio.SinkInput) and got.format == AudioFormat(44100, 2, 16),
          "pcm_in now records what the phone plays, 16-bit stereo at its rate: %r" % (got,))
    buf = bytearray(64)
    n = got.readinto(buf) if isinstance(got, bt_audio.SinkInput) else 0
    check(n == 64 and buf[0] == 0x11 and sink.sink.reads == 1, "read through the sink, the whole buffer each time")
    tenth = bytearray(4410 * 4)
    began = bt_audio._ticks_ms()
    for _ in range(3):
        got.readinto(tenth)
    took = bt_audio._ticks_diff(bt_audio._ticks_ms(), began)
    check(150 <= took < 600, "reads keep time as a microphone's: three tenths of a second took %d ms" % took)
    try:
        mic.pcm_in(mono)
        raised = None
    except ValueError as exc:
        raised = str(exc)
    check(raised and "stereo" in raised, "a format the sink can't give says so (%r)" % raised)

    reg.refresh("audio.out")
    out.bt.answers = [(SPEAKER, "Desk speaker", 0x240414, -50)]
    out.bt.looking = False
    reg.poll()
    try:
        reg.select("audio.out", "bt-out:aabbcc001122")
        raised = None
    except endpointkit.Conflict as exc:
        raised = exc
    check(raised is not None and "bt.a2dp" in raised.resources, "choosing a speaker asks to stop the sink")
    reg.select("audio.out", "bt-out:aabbcc001122", confirm=True)
    check(Sink.made[0].closed and sink.sink is None and reg.chosen("audio.in") == [],
          "and going ahead stops it")
    reg.select("audio.out", None)


def t_remote():
    reg = endpointkit.Registry()
    del Sink.made[:]
    endpointkit.add_kind(bt_audio.MEDIA, endpointkit.ONE, bt_audio.MEDIA_TITLE, bt_audio.MEDIA_ICON)
    finder = bt_audio._Finder(Btclassic)
    sink = bt_audio.BluetoothIn(Btclassic, finder)
    remote = bt_audio.BluetoothRemote(sink)
    reg.register(sink)
    reg.register(remote)
    rid = "bt-remote:sink"
    ep = reg.find(rid)
    check(ep is not None and ep.kind == "media" and ep.state == endpointkit.AVAILABLE and not Sink.made,
          "the phone's remote control is listed under media, with no radio touched: %r" % (ep,))
    check(endpointkit.title("media") == "Now playing", "the kind is called Now playing")

    reg.select("audio.in", "bt-in:sink")
    reg.select("media", rid)
    check(len(Sink.made) == 1 and sink.users == ["audio.in", "media"] and reg.chosen("audio.in") == ["bt-in:sink"],
          "choosing it shares the running sink, and the sink stays chosen: %r" % (sink.users,))
    try:
        bt_audio.open_remote(reg.find(rid))
        raised = None
    except OSError as exc:
        raised = str(exc)
    check(raised and "no phone" in raised, "with no phone there's nothing to steer (%r)" % raised)

    heard = []
    reg.subscribe("media", lambda event, kind: heard.append(event))
    sink.sink.link_up(PHONE, "Galaxy S21")
    sink.sink.plays("Clair de lune", "Debussy", duration=300000)
    reg.poll()
    ep = reg.find(rid)
    check(ep.state == endpointkit.CONNECTED and ep.label == "Clair de lune on Galaxy S21"
          and ep.caps.get("artist") == "Debussy" and ep.caps.get("playing") is True,
          "a phone playing: connected, the label names the track, caps carry it: %r %r" % (ep, ep.caps))
    del heard[:]
    sink.sink.plays("Gymnopedie No. 1", "Satie")
    reg.poll()
    check(endpointkit.ENDPOINTS in heard and reg.find(rid).label == "Gymnopedie No. 1 on Galaxy S21",
          "a new track reaches subscribers: %r" % (heard,))

    r = bt_audio.open_remote(reg.find(rid))
    r.next()
    r.toggle()
    sink.sink.playing = False
    r.toggle()
    r.previous()
    check(sink.sink.keys == ["next", "pause", "play", "previous"], "the controls reach the phone: %r" % (sink.sink.keys,))
    check(r.volume == 50 and r.title == "Gymnopedie No. 1", "volume reads in percent: %d" % r.volume)
    r.volume = 100
    check(sink.sink.volume == 127, "and sets AVRCP's 0 to 127: %d" % sink.sink.volume)
    try:
        r.volume = 101
        raised = None
    except ValueError as exc:
        raised = str(exc)
    check(raised and "percentage" in raised, "a volume past 100 says so (%r)" % raised)
    reg.poll()
    caps = reg.find(rid).caps
    check(caps.get("playing") is False and caps.get("volume") == 100 and "position" not in caps,
          "caps follow a pause and a new volume, with no stale position: %r" % (caps,))

    reg.select("media", None)
    check(sink.sink is Sink.made[0] and not Sink.made[0].closed, "letting the remote go keeps the sink for audio.in")
    reg.select("media", rid)
    reg.select("audio.in", None)
    check(sink.sink is Sink.made[0] and not Sink.made[0].closed, "letting the sink's input go keeps it for the remote")
    reg.select("media", None)
    check(Sink.made[0].closed and sink.sink is None, "letting both go stops the sink")
    try:
        bt_audio.open_remote(reg.find("bt-in:sink"))
        raised = None
    except ValueError as exc:
        raised = str(exc)
    check(raised and "remote" in raised, "open_remote refuses another provider's endpoint (%r)" % raised)


def t_calls():
    mic = MicBoard()
    reg = endpointkit.Registry()
    endpoints.route(mic, reg)
    Unit.running = None
    finder = bt_audio._Finder(Btclassic)
    sink = bt_audio.BluetoothIn(Btclassic, finder)
    role = bt_audio._Role(Btclassic, finder, "HandsFree")
    call_in, call_out = bt_audio.CallIn(role, sink), bt_audio.CallOut(role, sink)
    for p in (sink, call_in, call_out):
        reg.register(p)
    check(Unit.running is None and _ids(reg, "audio.in", "bt-call-in") == ["bt-call-in:phone"]
          and _ids(reg, "audio.out", "bt-call-out") == ["bt-call-out:phone"],
          "a phone's calls are listed both ways, with no radio touched")

    reg.select("audio.in", "bt-in:sink")
    sink.sink.link_up(PHONE, "Galaxy S21")
    reg.poll()
    reg.select("audio.out", "bt-call-out:phone")
    unit = role.unit
    check(isinstance(unit, HandsFree) and unit.asked == [], "choosing calls starts the unit, which doesn't call yet: it isn't listening")
    bt_audio._sleep_ms(bt_audio.FOLLOW_MS + 20)
    reg.poll()
    reg.poll()
    check(unit.asked == [None], "once it has started, it calls the sink's phone, once: %r" % (unit.asked,))
    reg.select("audio.in", "bt-call-in:phone")
    check(role.unit is unit and len(role.users) == 2, "both directions share one unit")
    check(sink.sink is None, "the call taking audio.in lets the sink go, as any other input would")

    unit.link_up(PHONE)
    reg.poll()
    ep = reg.find("bt-call-in:phone")
    check(ep.state == endpointkit.AVAILABLE and ep.label == "Calls on Galaxy S21",
          "linked with no call's audio: listed by the phone's name, not connected: %r" % (ep,))
    mono = AudioFormat(16000, 1, 16)
    check(mic.pcm_in(mono) == ("mics", mono) and _opened(mic) == ("codec", FMT),
          "so audio_out and pcm_in stay on the board's own")

    unit.audio_up(16000)
    reg.poll()
    check(reg.find("bt-call-in:phone").state == endpointkit.CONNECTED
          and reg.find("bt-call-out:phone").state == endpointkit.CONNECTED, "a call's audio up connects both")
    got = mic.pcm_in()
    check(isinstance(got, bt_audio.CallInput) and got.format == mono, "pcm_in records the caller, 16 kHz mono: %r" % (got,))
    buf = bytearray(32)
    check(got.readinto(buf) == 32 and buf[0] == 0x22, "read through the unit")
    try:
        mic.pcm_in(AudioFormat(44100, 2, 16))
        raised = None
    except ValueError as exc:
        raised = str(exc)
    check(raised and "16000" in raised, "another format says what a call takes (%r)" % raised)
    played = mic.audio_out(mono)
    check(isinstance(played, AudioOut) and isinstance(played.transport, bt_audio.CallOutput),
          "audio_out plays to the caller: %r" % (played,))
    pcm = played.transport
    pcm.write(bytes(64))
    unit.room = 0
    pcm.write(bytes(32))
    check(len(unit.sent) == 64 and pcm.dropped == 32, "what the call can't take is dropped and counted")

    unit.audio_down()
    reg.poll()
    check(reg.find("bt-call-out:phone").state == endpointkit.AVAILABLE and _opened(mic) == ("codec", FMT),
          "the call's audio ending puts audio_out back on the codec")

    reg.select("audio.in", None)
    check(not unit.closed, "letting one direction go keeps the unit for the other")
    reg.select("audio.out", None)
    check(unit.closed and role.unit is None, "letting both go stops it")

    HandsFree.call_audio = False
    reg.select("audio.in", "bt-call-in:phone")
    check(reg.find("bt-call-in:phone").error and "can't carry" in reg.find("bt-call-in:phone").error and role.unit is None,
          "a controller that can't carry calls' audio says so on the endpoint: %r" % reg.find("bt-call-in:phone").error)
    HandsFree.call_audio = True
    reg.select("audio.in", None)


def t_headsets():
    mic = MicBoard()
    reg = endpointkit.Registry()
    endpoints.route(mic, reg)
    Unit.running = None
    finder = bt_audio._Finder(Btclassic)
    out = bt_audio.BluetoothOut(Btclassic, finder=finder)
    role = bt_audio._Role(Btclassic, finder, "AudioGateway")
    hs_in, hs_out = bt_audio.HeadsetIn(role), bt_audio.HeadsetOut(role)
    for p in (out, hs_in, hs_out):
        reg.register(p)
    check(not _ids(reg, "audio.in", "bt-headset-in") and finder.bt is None, "no headsets before a scan, and no radio")

    reg.refresh("audio.out")
    check(finder.bt.inquiries == [bt_audio.INQUIRY_MS], "one scan for the speakers and the headsets: %r" % finder.bt.inquiries)
    finder.bt.answers = [(SPEAKER, "Desk speaker", 0x240414, -50), (PHONE, "Phone", 0x5A020C, -60)]
    finder.bt.looking = False
    reg.poll()
    hid = "bt-headset-in:aabbcc001122"
    check(_ids(reg, "audio.in", "bt-headset-in") == [hid] and _ids(reg, "audio.out", "bt-headset-out") == ["bt-headset-out:aabbcc001122"],
          "the audio devices it found are listed as headsets both ways, phones left out")
    check(reg.find(hid).label == "Desk speaker, as a headset", "named as the scan found them: %r" % reg.find(hid).label)

    reg.select("audio.in", hid)
    unit = role.unit
    check(isinstance(unit, Gateway) and unit.asked == [SPEAKER], "choosing one starts the gateway and calls the headset")
    unit.link_up(SPEAKER)
    reg.poll()
    check(unit.audio_asked == 1, "once linked, the board opens the headset's audio")
    reg.poll()
    check(unit.audio_asked == 1, "and asks once")
    unit.audio_up(16000)
    reg.poll()
    check(reg.find(hid).state == endpointkit.CONNECTED, "the headset's audio up connects it")
    got = mic.pcm_in()
    check(isinstance(got, bt_audio.CallInput) and got.format == AudioFormat(16000, 1, 16),
          "pcm_in records the headset's microphone: %r" % (got,))

    reg.select("audio.out", "bt-headset-out:aabbcc001122")
    check(role.unit is unit and unit.asked == [SPEAKER], "its earpiece, chosen too, shares the gateway and its link")
    played = mic.audio_out(AudioFormat(16000, 1, 16))
    check(isinstance(played, AudioOut) and isinstance(played.transport, bt_audio.CallOutput),
          "audio_out plays to the earpiece: %r" % (played,))
    phone_role = bt_audio._Role(Btclassic, finder, "HandsFree")
    calls = bt_audio.CallIn(phone_role)
    reg.register(calls)
    reg.select("audio.in", "bt-call-in:phone")
    err = reg.find("bt-call-in:phone").error
    check(err and "one hands-free role" in err and not unit.closed,
          "a phone's calls while the earpiece runs: the reason is on the endpoint, the headset plays on (%r)" % err)
    reg.select("audio.in", None)
    reg.select("audio.out", None)
    check(unit.closed and role.unit is None, "letting the headset go stops the gateway")


def t_register():
    reg = endpointkit.Registry()
    bt_audio._registered[:] = []
    made = bt_audio.register(reg)
    names = [p.name for p in made]
    check(names == ["bt-out", "bt-in", "bt-remote", "bt-call-in", "bt-call-out", "bt-headset-in", "bt-headset-out"]
          and [p.name for p in bt_audio.register(reg)] == names,
          "register makes a provider for each role, once: %r" % names)
    source, sink, remote = made[:3]
    finders = [source.finder, sink.finder, remote.sink.finder]
    finders.extend(p._unit_role.finder for p in made[3:])
    check(all(finder is source.finder for finder in finders), "and they share one radio and one scan")
    for p in made:
        reg.unregister(p)
    bt_audio._registered[:] = []
    saved = [(n, getattr(Btclassic, n)) for n in ("AudioSource", "HandsFree", "AudioGateway")]
    for n, _ in saved:
        delattr(Btclassic, n)
    made = bt_audio.register(endpointkit.Registry())
    check([p.name for p in made] == ["bt-in", "bt-remote"],
          "a btclassic with only a sink registers the sink and its remote: %r" % [p.name for p in made])
    bt_audio._registered[:] = []
    sink = Btclassic.AudioSink
    del Btclassic.AudioSink
    try:
        bt_audio.register(endpointkit.Registry())
        raised = None
    except OSError as exc:
        raised = str(exc)
    Btclassic.AudioSink = sink
    for n, v in saved:
        setattr(Btclassic, n, v)
    bt_audio._registered[:] = []
    check(raised and "no Bluetooth audio" in raised, "btclassic with no audio role: register says so (%r)" % raised)


def t_route_in():
    mono = AudioFormat(16000, 1, 16)
    bp = MicBoard()
    reg = endpointkit.Registry()
    endpoints.route(bp, reg)
    check(isinstance(bp.pcm_in, endpoints.RoutedPCMIn), "route puts a routed pcm_in in the board's place")
    check(bp.pcm_in.capability is bp.MIC_CAP, "it keeps the microphones' capability")
    eps = reg.endpoints("audio.in")
    check([e.id for e in eps] == ["board-in:main"], "the board's own microphones are listed: %r" % [e.id for e in eps])
    check(bp.pcm_in(mono, queue_ms=100) == ("mics", mono) and bp.recorded[-1][1] == {"queue_ms": 100},
          "nothing chosen: pcm_in records from the board's microphones, with its arguments")

    usb = UsbMic()
    reg.register(usb)
    reg.select("audio.in", "usb-audio-in:0d8c-0014-i2")
    check(bp.pcm_in(mono) == ("usb", mono), "choosing the USB microphone: pcm_in records from it")
    reg.select("audio.in", "board-in:main")
    check(bp.pcm_in(mono) == ("mics", mono), "choosing the board's own: pcm_in records from them again")

    fake = FakeProvider("audio.in", "fake", [("x", "Stand-in")])
    reg.register(fake)
    reg.select("audio.in", "fake:x")
    reg.find("fake:x").state = endpointkit.CONNECTED
    try:
        bp.pcm_in(mono)
        raised = None
    except ValueError as exc:
        raised = str(exc)
    check(raised and "can't open" in raised, "a chosen input a board can't open says so (%r)" % raised)

    plain = Board()
    endpoints.route(plain, endpointkit.Registry())
    check(not hasattr(plain, "pcm_in"), "a board with no microphones gets no pcm_in")


class Headless:
    """A board_peripherals module with no audio of its own, as on a headless board."""

    def __init__(self):
        self.PERIPHERALS = frozenset()
        self.FACTORY_ROLES = frozenset()


def t_headless():
    bp = Headless()
    reg = endpointkit.Registry()
    try:
        board = endpoints.route(bp, reg)
        raised = None
    except ValueError as exc:
        board, raised = None, str(exc)
    check(raised is None, "a board with no output of its own can be routed (%r)" % raised)
    check(board is None and isinstance(getattr(bp, "audio_out", None), endpoints.RoutedAudioOut),
          "it gets a routed audio_out, and no provider of its own")
    check("audio_out" in bp.FACTORY_ROLES, "audio_out is a factory role now, as an app looks for it")
    if raised is not None:
        return
    check(endpoints.route(bp, reg) is None and reg.endpoints("audio.out") == [], "routing again lists nothing of the board's")
    try:
        bp.audio_out(FMT)
        said = None
    except OSError as exc:
        said = str(exc)
    check(said == endpoints.NOWHERE, "nothing chosen: opening it says there's nowhere to play (%r)" % said)
    usb = UsbCard()
    reg.register(usb)
    reg.select("audio.out", "usb-audio-out:0d8c-0014-i1")
    check(_opened(bp) == ("usb", FMT), "a chosen sound card plays")
    reg.select("audio.out", None)
    check("nowhere" in _opened(bp) or "Audio out" in _opened(bp), "and once it's let go, there's nowhere again")


bp, reg = t_route()
t_headless()
t_route_in()
t_bluetooth(bp, reg)
t_sink()
t_remote()
t_calls()
t_headsets()
t_register()

if FAILS:
    print("%d failed" % len(FAILS))
    sys.exit(1)
print("all checks passed on %s" % sys.implementation.name)
