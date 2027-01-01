# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Bluetooth audio as a board's audio outputs and inputs: speakers, a phone, a headset.

On firmware with btclassic, `register` lists what the board's Bluetooth
can do, each where the firmware has it:

- Under ``audio.out``, the speakers and headphones a scan finds
  (``bt-out:``, through ``btclassic.AudioSource``). Choosing one connects to
  it, and once its link is up, a routed ``audio_out`` plays there (see
  `audiodev.endpoints.route`).
- Under ``audio.in``, the board as a Bluetooth speaker (``bt-in:sink``,
  through ``btclassic.AudioSink``). Choosing it lets a phone or computer
  connect and play, and a routed ``pcm_in`` records what it plays.
- Under ``media``, what that phone plays, with its controls
  (``bt-remote:sink``, the sink's AVRCP remote control): the track and
  whether it plays, and `Remote` to play, pause, skip and set its volume.
- Under both, a phone's calls (``bt-call-in:phone`` and
  ``bt-call-out:phone``, through ``btclassic.HandsFree``): the caller's
  voice in, and what the board sends the caller out.
- Under both, a headset's microphone and earpiece (``bt-headset-in:`` and
  ``bt-headset-out:``, through ``btclassic.AudioGateway``), with the board
  as the headset's phone. Headsets are the devices the ``audio.out`` scan
  finds.

::

    import board_peripherals
    import endpointkit
    from audiodev import bt_audio, endpoints

    endpoints.route(board_peripherals)
    bt_audio.register()
    endpointkit.refresh("audio.out")    # turns the radio on and looks
    # ... endpointkit.poll() until the speaker is listed ...
    endpointkit.select("audio.out", "bt-out:a1b2c3d4e5f6")

    endpointkit.select("audio.in", "bt-in:sink")
    # ... a phone connects and plays ...
    mic = board_peripherals.pcm_in()    # what the phone plays, 16-bit stereo

Nothing touches the radio until something asks for a scan (a picker's Scan
button, or `endpointkit.refresh`) or chooses an endpoint: registering lists
what's already known and nothing more. A speaker found once is listed until
the board restarts. A soft reset leaves the source and its link up, so on
firmware that can say so, registering takes the running source back and
lists its speaker as connected.

A board runs one A2DP role at a time, so the speakers and the sink take the
resource ``"bt.a2dp"``, and choosing one asks to stop the other. It runs one
hands-free role at a time too: while a phone's calls are chosen, choosing a
headset fails with the reason on the endpoint, and the other way round.

A phone's calls and a headset are connected only while their audio is up:
until then a routed ``audio_out`` and ``pcm_in`` stay on what the board had.
Their audio is 16-bit mono at 8 or 16 kHz, the rate the phone or headset
chose, and opening them in another format raises ``ValueError``.

A phone that plays to the board can be steered from it too::

    endpointkit.select("media", "bt-remote:sink")
    # ... a phone connects and plays; its label names the track ...
    remote = bt_audio.open_remote(endpointkit.selected("media")[0])
    print(remote.title, remote.artist, remote.playing)
    remote.next()
    remote.volume = 40                  # percent: the phone's own volume

`SourceOutput` is the same source as an audiodev ``PCMOutput``, for a
program that writes PCM itself; `SinkInput`, `CallInput` and `CallOutput`
are the sink and the calls the same way.
"""
try:
    import btclassic
except ImportError:
    raise ImportError("audiodev.bt_audio needs firmware built with the btclassic module") from None
import time

import endpointkit
from audiodev import AudioFormat, PCMInput, PCMOutput, check_latency
from audiodev.sample_out import AudioOut

_ticks_ms = getattr(time, "ticks_ms", None)
if _ticks_ms is None:

    def _ticks_ms():
        return int(time.monotonic() * 1000)

    def _ticks_diff(a, b):
        return a - b

    def _ticks_add(a, b):
        return a + b

    def _sleep_ms(ms):
        time.sleep(ms / 1000)

else:
    _ticks_diff = time.ticks_diff
    _ticks_add = time.ticks_add
    _sleep_ms = time.sleep_ms

#: How long a scan looks for speakers, in milliseconds (1280 to 61440, in steps of 1280).
INQUIRY_MS = 10240
#: How long a chosen speaker that isn't connected waits before the board
#: calls it again, in milliseconds. The wait doubles after each call that
#: fails, up to `RECALL_MAX_MS`.
RECALL_MS = 5000
#: The longest wait between two calls to a chosen speaker, in milliseconds.
RECALL_MAX_MS = 60000
#: How much of a phone's music the sink holds, in milliseconds. A phone
#: starting a stream sends about twice as fast for a second or two, and less
#: than this overflows on a classic ESP32.
SINK_BUFFER_MS = 1000
#: How much of a call the hands-free unit and the gateway hold each way, in milliseconds.
CALL_BUFFER_MS = 400

#: The kind that lists what plays on the board with its controls, and what a
#: picker calls it.
MEDIA = "media"
MEDIA_TITLE = "Now playing"
MEDIA_ICON = "play_circle"

# The sink and the remote share one A2DP role, even as senders change.
_SINK_GROUP = "bt-sink"
_LOCAL_DEVICE = "bt:local"

# The major device class of headphones, speakers and car stereos (bits 8 to 12).
_AUDIO_VIDEO = 4

_CHUNK_MS = 40
# What open_out() keeps queued for each latency profile, as usbdev.host.audio does.
_LOOKAHEAD_MS = {None: 80, "low": 80, "buffered": 300}


def _hex(addr):
    return "".join("%02x" % b for b in addr)


def _colons(addr):
    return ":".join("%02x" % b for b in addr)


class SourceOutput(PCMOutput):
    """A Bluetooth A2DP source as an audiodev ``PCMOutput``.

    It writes 16-bit PCM at *format*'s rate and channels, which the source
    converts to the stream's own. Volume is the source's ``gain``, which
    scales the samples in C and leaves the speaker's own volume where it
    was. Firmware whose source has no ``gain`` scales them here instead,
    which a board can't do at the stream's rate.

    On firmware whose source has a C sink (``c_sink``), so does this
    output, and a player's audio pump writes the graph into the source
    from its own task, with no Python between. A classic ESP32 can't pull a
    44.1 kHz graph through the interpreter while Bluetooth streams.

    Until the speaker's stream runs, the source holds what fits in its
    buffer and plays it first when the stream starts. What doesn't fit is
    dropped and counted in ``dropped``: a speaker that isn't listening yet
    plays nothing, as a radio does. So is what's written after another
    output is chosen and the source stops, until the player moves there,
    and closing the output then raises nothing.

    Args:
        source: a ``btclassic.AudioSource``, connected or connecting.
        format (AudioFormat): what will be written: 16-bit, 1 or 2
            channels, 8000 to 48000 Hz.

    Raises:
        ValueError: *format* isn't 16-bit, or has more than two channels.
    """

    def __init__(self, source, format, **kwargs):
        if format.bits != 16:
            raise ValueError("a Bluetooth speaker takes 16-bit PCM, not %d-bit" % format.bits)
        if format.channels not in (1, 2):
            raise ValueError("a Bluetooth speaker takes 1 or 2 channels, not %d" % format.channels)
        if hasattr(source, "gain"):
            kwargs.setdefault("set_hardware_volume", self._set_gain)
            kwargs.setdefault("set_hardware_mute", self._set_gain_mute)
        PCMOutput.__init__(self, format, **kwargs)
        self.source = source
        self.dropped = 0
        if hasattr(source, "c_sink"):
            # The pump looks for the method on the output, so it exists only
            # where the firmware can take it.
            self.c_sink = self._c_sink

    #: What the pump keeps queued in the source when it writes there: more
    #: than the source holds, so the pump writes whenever a block fits. The
    #: source starts playing only once it is half full and steers itself to
    #: that level, which is most of what it lets a writer have.
    c_sink_ahead_ms = 1000
    #: The pump's priority while it writes there. It spends most of its time
    #: waiting for room, and on an ESP32 a wait that short holds the core, so
    #: it runs below the network and Bluetooth tasks that share that core.
    c_sink_prio = 6
    #: The pump's stack goes in PSRAM. On an ESP32 with Bluetooth audio on,
    #: internal RAM is too short for it to start at all.
    c_sink_psram = True
    #: The source plays from its own buffer, so while it holds more than
    #: this the pump waits for a dry ring to refill rather than sending
    #: silence: a decoder held up by a garbage collection costs nothing
    #: heard.
    c_sink_lead_ms = 150

    def _c_sink(self):
        # The pump never opens this output itself, and volume changes reach
        # the source only while it's open.
        self.open()
        return self.source.c_sink()

    def capacity(self):
        """The most the source can queue, in bytes."""
        return self.source.stats()["writable"] * self.format.frame_size

    def _set_gain(self, percent):
        if not self.muted:
            self.source.gain = percent

    def _set_gain_mute(self, muted):
        self.source.gain = 0 if muted else self.volume

    def _open(self):
        self.source.rate = self.format.rate
        self.source.channels = self.format.channels
        if hasattr(self.source, "gain"):
            self.source.gain = 0 if self.muted else self.volume
        self.source.status = "playing"

    def _close(self):
        try:
            self.source.status = "stopped"
        except OSError:  # another output was chosen and the source stopped
            pass

    def _write(self, buf):
        try:
            taken = self.source.write(buf)
        except OSError:  # the source stopped: another output was chosen
            self.dropped += len(buf)
            return len(buf)
        if taken == 0 and not self.source.streaming:
            self.dropped += len(buf)
            return len(buf)
        return taken

    def stats(self):
        """The source's counters (``buffered``, ``capacity``, ``underruns``
        and the rest, in frames) and ``dropped``, in bytes."""
        out = dict(self.source.stats())
        out["dropped"] = self.dropped
        return out


class _Finder:
    """The radio, and the speakers and headsets a scan has found, shared by
    the providers that list them, so one scan feeds every list.

    Args:
        module: what stands for ``btclassic``.
        inquiry_ms (int): how long a scan looks.
    """

    def __init__(self, module, inquiry_ms=INQUIRY_MS):
        self.bc = module
        self.inquiry_ms = inquiry_ms
        self.bt = None
        self.known = []          # [address, name] of each device found, in the order found
        self.looking = False

    def radio(self):
        if self.bt is None:
            self.bt = self.bc.Bluetooth()
        if not self.bt.active():
            self.bt.active(True)
        return self.bt

    def _paired(self, local_id):
        paired = getattr(self.bt, "paired", None)
        try:
            return paired is not None and any(_hex(addr) == local_id for addr in paired())
        except OSError as exc:
            boarddev.log("audiodev.bt_audio", "Bluetooth bonds can't be listed.", exc)
            return False

    def look(self):
        """Start a scan, unless one is running."""
        if not self.looking:
            self.radio().inquiry(self.inquiry_ms)
            self.looking = True

    def poll(self):
        """Learn what the running scan has found."""
        if self.looking:
            for addr, name, cod, _rssi in self.bt.found():
                if (cod >> 8) & 0x1F == _AUDIO_VIDEO:
                    self.learn(bytes(addr), name)
            self.looking = self.bt.inquiring()

    def learn(self, addr, name):
        for row in self.known:
            if row[0] == addr:
                if name and row[1] != name:
                    row[1] = name
                return
        self.known.append([addr, name])

    def label(self, addr):
        for row in self.known:
            if row[0] == addr and row[1]:
                return row[1]
        return "Bluetooth audio " + _colons(addr)


class BluetoothOut(endpointkit.Provider):
    """Bluetooth headphones and speakers, under ``audio.out``.

    Each endpoint's id is ``bt-out:`` and the speaker's address in hex. It
    is connected while its link is up. Every endpoint takes the resource
    ``"bt.a2dp"``: one speaker plays at a time. A speaker chosen before a
    restart is listed again without a scan while the board is still paired
    with it, so the choice connects to it by itself.

    While a chosen speaker isn't connected, `poll` calls it again: after
    `RECALL_MS`, then twice as long after each call that fails, up to
    `RECALL_MAX_MS`. A speaker switched on after the board, or one still
    holding the link from before the board restarted, connects without
    being chosen again.

    Args:
        module: what stands for ``btclassic``; btclassic itself when None.
        inquiry_ms (int): how long a scan looks.
        finder: the scan it shares with the other providers; its own when None.
    """

    transport = "bt"
    role = endpointkit.USE

    def __init__(self, module=None, inquiry_ms=INQUIRY_MS, finder=None):
        endpointkit.Provider.__init__(self, "audio.out", "bt-out", ("bt.a2dp",))
        self.bc = module or btclassic
        self.finder = finder or _Finder(self.bc, inquiry_ms)
        self.inquiry_ms = self.finder.inquiry_ms
        self.source = None
        self._scans = 0
        self._seen = None
        self._calling = None     # the chosen speaker's address, while it is chosen
        self._called_at = 0
        self._wait_ms = RECALL_MS

    @property
    def bt(self):
        """The radio, once something has needed it; None before."""
        return self.finder.bt

    @property
    def known(self):
        """[address, name] of each speaker found, in the order found."""
        return self.finder.known

    def _radio(self):
        return self.finder.radio()

    def _endpoints(self):
        src = self.source
        peer = bytes(src.peer) if src is not None and src.connected and src.peer else None
        if peer is not None:
            self.finder.learn(peer, src.peer_name)
        found = []
        for addr, _name in self.known:
            state = endpointkit.CONNECTED if peer == addr else endpointkit.AVAILABLE
            label = self.finder.label(addr)
            caps = {"address": _colons(addr), "device_name": label}
            found.append(self.endpoint(_hex(addr), label, state, caps=caps, device="bt:" + _hex(addr)))
        self._seen = [(ep.id, ep.label, ep.state, ep.device) for ep in found]
        return found

    def _adopt(self):
        # A source left running by the program before a soft reset is still
        # linked, and a linked speaker doesn't answer a scan. running() asks
        # without starting a source, which making one would.
        running = getattr(self.bc.AudioSource, "running", None)
        if self.source is None and running is not None and running():
            self.source = self.bc.AudioSource(self._radio())

    def _auto_bonded(self, endpoint):
        return self.finder._paired(endpoint.local_id)

    def scan(self):
        # The first scan is the one register() makes: it lists what's known,
        # with a running source's speaker, and leaves the radio as it is.
        # Every later one looks.
        self._scans += 1
        if self._scans == 1:
            self._adopt()
        else:
            self.finder.look()
        return self._endpoints()

    def poll(self):
        self.finder.poll()
        self._call_again()
        before = self._seen
        found = self._endpoints()
        return found if self._seen != before else None

    def _call_again(self):
        # A call to a speaker that doesn't answer fails without a word, so
        # the chosen one is called again until its link is up.
        src = self.source
        if self._calling is None or src is None:
            return
        if src.connected:
            self._wait_ms = RECALL_MS
            return
        now = _ticks_ms()
        if self.finder.looking or _ticks_diff(now, self._called_at) < self._wait_ms:
            return
        self._called_at = now
        self._wait_ms = min(self._wait_ms * 2, RECALL_MAX_MS)
        try:
            src.connect(self._calling)
        except OSError:
            pass  # the radio is busy; the next poll's wait tries again

    def recall(self, local_id):
        # A speaker chosen before a restart isn't in pairing mode any more,
        # so a scan won't find it, but one the board is paired with answers
        # a call by its address: list it, and the kept choice connects.
        try:
            addr = bytes.fromhex(local_id)
        except ValueError:
            return None
        paired = getattr(self._radio(), "paired", None)
        if paired is None or addr not in [bytes(a) for a in paired()]:
            return None
        self.finder.learn(addr, None)
        return self.endpoint(local_id, self.finder.label(addr), caps={"address": _colons(addr)},
                             device="bt:" + _hex(addr))

    def apply(self, endpoint, chosen):
        if chosen:
            if self.source is None:
                self.source = self.bc.AudioSource(self._radio())
            self._calling = bytes.fromhex(endpoint.local_id)
            self._called_at = _ticks_ms()
            self._wait_ms = RECALL_MS
            peer = self.source.peer if self.source.connected else None
            if peer is None or bytes(peer) != self._calling:
                self.source.connect(self._calling)
            return
        self._calling = None
        if self.source is not None:
            self.source.deinit()
            self.source = None
        endpoint.state = endpointkit.AVAILABLE

    def open_out(self, endpoint, format=None, *, latency=None, **kwargs):
        """The chosen speaker as an ``audiodev.AudioOut``, the player a
        board's ``audio_out`` returns.

        *format* defaults to 44.1 kHz stereo, the stream's own rate. The
        graph is rendered by the audio pump straight into the source where
        the firmware can (see `SourceOutput`), and pulled on the interpreter
        thread otherwise. There, ``latency="buffered"`` keeps 300 ms queued,
        which carries a song through a garbage collection; the source's own
        buffer holds more again. ``chunk_ms``,
        ``lookahead_chunks`` and ``max_catchup_chunks`` go to ``AudioOut``.

        Raises:
            OSError: the speaker's link isn't up.
        """
        check_latency(latency)
        src = self.source
        if src is None or not src.connected or not src.peer or _hex(src.peer) != endpoint.local_id:
            raise OSError("%s isn't connected" % endpoint.label)
        pcm = SourceOutput(src, format or AudioFormat(44100, 2, 16), **_pcm_kwargs(kwargs))
        return _player(pcm, latency, kwargs)

    def stop(self):
        self._calling = None
        if self.source is not None:
            self.source.deinit()
            self.source = None


def _pcm_kwargs(kwargs):
    """*kwargs* without the ones `_player` takes for ``AudioOut``."""
    return {k: v for k, v in kwargs.items() if k not in ("chunk_ms", "lookahead_chunks", "max_catchup_chunks")}


def _player(pcm, latency, kwargs):
    """*pcm* in an ``AudioOut``, queueing what *latency* asks for."""
    chunk_ms = kwargs.get("chunk_ms", _CHUNK_MS)
    lookahead = kwargs.get("lookahead_chunks", max(1, -(-_LOOKAHEAD_MS[latency] // chunk_ms)))
    catchup = kwargs.get("max_catchup_chunks", 5)
    return AudioOut(pcm, chunk_ms=chunk_ms, lookahead_chunks=lookahead, max_catchup_chunks=catchup)


def _changed(provider, found):
    """*found* when its ids, labels or states differ from what *provider* last listed, else None."""
    seen = [(ep.id, ep.label, ep.state, ep.device) for ep in found]
    if seen == provider._seen:
        return None
    provider._seen = seen
    return found


# -- the board as a speaker ------------------------------------------------------------


class SinkInput(PCMInput):
    """A Bluetooth A2DP sink as an audiodev ``PCMInput``: what a phone or
    computer plays to the board, as 16-bit stereo at the stream's rate.

    Reads keep time as a microphone's do: each returns once the block before
    it has played, and silence fills what the stream hasn't delivered. The sink
    is also an audiosample in a firmware with audiodsp; ``sink`` is there to
    hand to the audio pump instead. Read it one way or the other, not both.

    Args:
        sink: a ``btclassic.AudioSink``.
        format (AudioFormat): 16-bit, 2 channels, at the sink's
            ``sample_rate``.

    Raises:
        ValueError: *format* isn't what the sink gives.
    """

    def __init__(self, sink, format, **kwargs):
        rate = sink.sample_rate
        if format.bits != 16 or format.channels != 2 or (rate and format.rate != rate):
            raise ValueError("a Bluetooth sink gives 16-bit stereo at %d Hz, not %r" % (rate or 44100, format))
        PCMInput.__init__(self, format, **kwargs)
        self.sink = sink
        self.clock = _Clock(format.rate, 4)

    def _readinto(self, buf):
        self.clock.wait(len(buf))
        self.sink.readinto(buf)
        return len(buf)

    def stats(self):
        """The sink's counters, in frames (``buffered``, ``overruns`` and the rest)."""
        return dict(self.sink.stats())


class BluetoothIn(endpointkit.Provider):
    """The board as a Bluetooth speaker, under ``audio.in``: what a phone or
    computer plays to it.

    Its one endpoint, ``bt-in:sink``, starts the sink when chosen, so other
    devices can find the board and play to it; it calls the last phone back
    if it's still paired. It's connected while a sender is, and its label
    then names the sender. It takes the resource ``"bt.a2dp"``: the board
    can't be a speaker and play to one at once.

    Args:
        module: what stands for ``btclassic``; btclassic itself when None.
        finder: the radio it shares with the other providers.
        buffer_ms (int): how much music the sink holds.
    """

    transport = "bt"
    role = endpointkit.OFFER
    resource_group = _SINK_GROUP

    def __init__(self, module=None, finder=None, buffer_ms=SINK_BUFFER_MS):
        endpointkit.Provider.__init__(self, "audio.in", "bt-in", ("bt.a2dp",))
        self.bc = module or btclassic
        self.finder = finder or _Finder(self.bc)
        self.buffer_ms = buffer_ms
        self.sink = None
        self.users = []          # the kinds that chose the sink: audio.in, media
        self.names = {}          # address -> name, of each sender seen since the board started
        self._seen = None

    def start(self, user):
        """Start the sink for *user* (a kind) if it isn't running; returns it."""
        if self.sink is None:
            self.sink = self.bc.AudioSink(self.finder.radio(), buffer_ms=self.buffer_ms)
        if user not in self.users:
            self.users.append(user)
        return self.sink

    def release(self, user):
        """Let the sink go for *user*; it stops once nothing else uses it."""
        self.users = [u for u in self.users if u != user]
        if not self.users:
            self.stop()

    def peer_name(self, addr):
        """The name of the sender at *addr*, if one has played here; None otherwise."""
        return self.names.get(bytes(addr))

    def _endpoints(self):
        sink = self.sink
        if sink is not None and sink.connected and sink.peer:
            peer = bytes(sink.peer)
            if sink.peer_name:
                self.names[peer] = sink.peer_name
            label = "Bluetooth: %s" % (sink.peer_name or _colons(peer))
            caps = {"address": _colons(peer), "rate": sink.sample_rate, "channels": 2,
                    "device_name": sink.peer_name or _colons(peer)}
            return [self.endpoint("sink", label, endpointkit.CONNECTED, caps=caps, device="bt:" + _hex(peer))]
        return [self.endpoint("sink", "Bluetooth: a phone plays here",
                              caps={"device_name": "This board over Bluetooth"}, device=_LOCAL_DEVICE)]

    def scan(self):
        found = self._endpoints()
        self._seen = [(ep.id, ep.label, ep.state, ep.device) for ep in found]
        return found

    def poll(self):
        return _changed(self, self._endpoints())

    def apply(self, endpoint, chosen):
        if chosen:
            self.start(self.kind)
            return
        self.release(self.kind)
        endpoint.state = endpointkit.AVAILABLE

    def open_in(self, endpoint, format=None, **kwargs):
        """What the sender plays, as a `SinkInput`: 16-bit stereo at the
        stream's rate, which *format* may give or leave out.

        Raises:
            OSError: no sender is connected.
            ValueError: *format* isn't what the sink gives.
        """
        sink = self.sink
        if sink is None or not sink.connected:
            raise OSError("no phone is playing to %s" % endpoint.label)
        return SinkInput(sink, format or AudioFormat(sink.sample_rate or 44100, 2, 16), **kwargs)

    def stop(self):
        self.users = []
        if self.sink is not None:
            self.sink.deinit()
            self.sink = None


# -- the phone's remote control (AVRCP) ---------------------------------------------


#: AVRCP's absolute volume runs 0 to 127.
_AVRCP_MAX = 127


class Remote:
    """What a phone plays to the board, and its controls: Bluetooth's AVRCP
    remote control, which a car stereo's buttons and screen use.

    The track's details are as the phone reports them, and empty (or None)
    until it does. The controls ask the phone; whatever it does shows in
    `playing` and the track a moment later. With no phone connected they
    raise ``OSError``.

    Args:
        sink: a ``btclassic.AudioSink``.
    """

    def __init__(self, sink):
        self.sink = sink

    @property
    def connected(self):
        """True while a phone is connected to the sink."""
        return bool(self.sink.connected)

    @property
    def peer_name(self):
        """The phone's name, or an empty string."""
        return self.sink.peer_name or ""

    @property
    def playing(self):
        """True while the phone says it plays."""
        return bool(self.sink.playing)

    @property
    def status(self):
        """The player's state as the phone reports it: ``"playing"``,
        ``"paused"``, ``"stopped"``, ``"seeking forward"``, ``"seeking back"``
        or ``"error"``; None before it says."""
        return self.sink.status

    @property
    def title(self):
        """The track's title."""
        return self.sink.title

    @property
    def artist(self):
        """The track's artist."""
        return self.sink.artist

    @property
    def album(self):
        """The track's album."""
        return self.sink.album

    @property
    def duration(self):
        """The track's length in milliseconds, or None."""
        return self.sink.duration

    @property
    def position(self):
        """How far into the track it is, in milliseconds, or None."""
        return self.sink.position

    def track(self):
        """The track's details as a dict: ``title``, ``artist``, ``album``,
        ``duration`` and ``position``."""
        s = self.sink
        return {"title": s.title, "artist": s.artist, "album": s.album,
                "duration": s.duration, "position": s.position}

    @property
    def volume(self):
        """The phone's volume for the board, in percent. Setting it tells the
        phone, which moves its own volume to match."""
        return (self.sink.volume * 100 + _AVRCP_MAX // 2) // _AVRCP_MAX

    @volume.setter
    def volume(self, percent):
        percent = int(percent)
        if percent < 0 or percent > 100:
            raise ValueError("volume is a percentage, 0 to 100, not %d" % percent)
        self.sink.volume = (percent * _AVRCP_MAX + 50) // 100

    def _ready(self):
        if not self.sink.connected:
            raise OSError("no phone is playing to the board")
        return self.sink

    def play(self):
        """Ask the phone to play."""
        self._ready().play()

    def pause(self):
        """Ask the phone to pause."""
        self._ready().pause()

    def toggle(self):
        """Pause while playing, play otherwise."""
        sink = self._ready()
        if sink.playing:
            sink.pause()
        else:
            sink.play()

    def next(self):
        """Skip to the next track."""
        self._ready().next()

    def previous(self):
        """Go back a track (most players restart the track first)."""
        self._ready().previous()


class BluetoothRemote(endpointkit.Provider):
    """What a phone plays to the board, under ``media``, with its controls.

    Its one endpoint, ``bt-remote:sink``, is the board's Bluetooth sink seen
    as a player: choosing it starts the sink, as choosing ``bt-in:sink``
    does, and the two share it. It's connected while a phone is, and its
    label then names the track and the phone, so a track change reaches
    subscribers as a new label. ``caps`` carries the track's details,
    ``playing`` and ``volume``. `open` gives the `Remote` that steers it.

    Args:
        sink (BluetoothIn): the sink it shares.
    """

    transport = "bt"
    role = endpointkit.USE
    resource_group = _SINK_GROUP

    def __init__(self, sink):
        endpointkit.Provider.__init__(self, MEDIA, "bt-remote", ("bt.a2dp",))
        self.sink = sink
        self._seen = None

    def _endpoints(self):
        s = self.sink.sink
        if s is not None and s.connected and s.peer:
            peer = bytes(s.peer)
            who = s.peer_name or _colons(peer)
            title = s.title
            label = "%s on %s" % (title, who) if title else "Playing on %s" % who
            remote = Remote(s)
            caps = remote.track()
            del caps["position"]  # read it live from the Remote: it moves every second
            caps["address"] = _colons(peer)
            caps["device_name"] = who
            caps["playing"] = remote.playing
            caps["volume"] = remote.volume
            return [self.endpoint("sink", label, endpointkit.CONNECTED, caps=caps, device="bt:" + _hex(peer))]
        return [self.endpoint("sink", "Bluetooth: a phone plays here")]

    def _key(self, found):
        # Pausing or a new volume changes caps but not the label.
        return [(ep.id, ep.label, ep.state, ep.device, ep.caps.get("playing"), ep.caps.get("volume")) for ep in found]

    def scan(self):
        found = self._endpoints()
        self._seen = self._key(found)
        return found

    def poll(self):
        found = self._endpoints()
        seen = self._key(found)
        if seen == self._seen:
            return None
        self._seen = seen
        return found

    def apply(self, endpoint, chosen):
        if chosen:
            self.sink.start(self.kind)
            return
        self.sink.release(self.kind)
        endpoint.state = endpointkit.AVAILABLE

    def open(self, endpoint):
        """The `Remote` for the phone playing now.

        Raises:
            OSError: no phone is connected.
        """
        sink = self.sink.sink
        if sink is None or not sink.connected:
            raise OSError("no phone is playing to %s" % endpoint.label)
        return Remote(sink)

    def stop(self):
        self.sink.release(self.kind)


def open_remote(endpoint):
    """The `Remote` behind a chosen ``media`` endpoint of this module.

    Raises:
        ValueError: *endpoint* isn't a Bluetooth remote's.
        OSError: no phone is connected.
    """
    if not isinstance(endpoint.provider, BluetoothRemote):
        raise ValueError("%s isn't a Bluetooth remote control" % endpoint.id)
    return endpoint.provider.open(endpoint)


# -- calls: a phone's (HandsFree) and a headset's (AudioGateway) ------------------------


#: How far, in milliseconds, a reader may fall behind the clock before it
#: starts over from now rather than catching up at once.
LATE_MS = 500
#: How long, in milliseconds, a new hands-free unit gets to start before it
#: calls the phone: a call asked for sooner is lost.
FOLLOW_MS = 500


class _Clock:
    """Paces reads (or writes) of a stream at its rate, as a microphone or a
    speaker would: the sink and the calls never wait themselves, and a reader
    that runs ahead empties their buffers and hears silence."""

    def __init__(self, rate, frame_bytes):
        self.rate = rate
        self.frame_bytes = frame_bytes
        self.start = None
        self.frames = 0          # since start

    def wait(self, nbytes):
        """Wait until the frames already passed have played, then count *nbytes* more."""
        now = _ticks_ms()
        if self.start is None or _ticks_diff(now, self.start) - self.frames * 1000 // self.rate > LATE_MS:
            self.start = now
            self.frames = 0
        ahead = self.frames * 1000 // self.rate - _ticks_diff(now, self.start)
        if ahead > 0:
            _sleep_ms(ahead)
        self.frames += nbytes // self.frame_bytes
        while self.frames >= self.rate:  # keep ticks_diff far from its wrap
            self.frames -= self.rate
            self.start = _ticks_add(self.start, 1000)


def _call_format(unit, format, channels):
    rate = unit.sample_rate
    want = AudioFormat(rate, channels, 16)
    if format is None:
        return want
    if format.bits != 16 or format.channels != channels or format.rate != rate:
        raise ValueError("a call's audio is 16-bit, %d channel%s, at %d Hz, not %r"
                         % (channels, "" if channels == 1 else "s", rate, format))
    return format


class CallInput(PCMInput):
    """A call's incoming audio as an audiodev ``PCMInput``: the caller's
    voice from a phone (``btclassic.HandsFree``), or a headset's microphone
    (``btclassic.AudioGateway``). 16-bit, at the call's rate.

    Reads keep time as a microphone's do, and silence fills what the call
    hasn't delivered.

    Args:
        unit: the ``HandsFree`` or ``AudioGateway``, with its audio up.
        format (AudioFormat): what it reads; the unit's own when None.

    Raises:
        OSError: the call's audio isn't up.
        ValueError: *format* isn't the call's.
    """

    def __init__(self, unit, format=None, **kwargs):
        if not unit.audio:
            raise OSError("the call's audio isn't up")
        format = _call_format(unit, format, getattr(unit, "channel_count", 1))
        PCMInput.__init__(self, format, **kwargs)
        self.unit = unit
        self.clock = _Clock(format.rate, 2 * format.channels)

    def _readinto(self, buf):
        self.clock.wait(len(buf))
        self.unit.readinto(buf)
        return len(buf)


class CallOutput(PCMOutput):
    """A call's outgoing audio as an audiodev ``PCMOutput``: what the board
    sends the caller (``btclassic.HandsFree``), or a headset's earpiece
    (``btclassic.AudioGateway``). 16-bit mono, at the call's rate.

    Writes keep time as a speaker's do. The unit queues half a second; what
    doesn't fit, or arrives after the call's audio ends, is dropped and
    counted in ``dropped``, in bytes.

    Args:
        unit: the ``HandsFree`` or ``AudioGateway``, with its audio up.
        format (AudioFormat): what will be written; the unit's own when None.

    Raises:
        OSError: the call's audio isn't up.
        ValueError: *format* isn't the call's.
    """

    def __init__(self, unit, format=None, **kwargs):
        if not unit.audio:
            raise OSError("the call's audio isn't up")
        format = _call_format(unit, format, 1)
        PCMOutput.__init__(self, format, **kwargs)
        self.unit = unit
        self.dropped = 0
        self.clock = _Clock(format.rate, 2)

    def _write(self, buf):
        self.clock.wait(len(buf))
        taken = self.unit.write(buf)
        if taken == 0:
            self.dropped += len(buf)
            return len(buf)
        return taken


class _Role:
    """One hands-free role, ``HandsFree`` or ``AudioGateway``, shared by the
    ``audio.in`` and ``audio.out`` providers that use it, and running while
    either has an endpoint chosen, or a `share` holds it."""

    def __init__(self, module, finder, cls):
        self.bc = module
        self.finder = finder
        self.cls = cls
        self.unit = None
        self.users = []          # (kind, local id) chosen
        self.started = 0
        self.called = False

    def _make(self, channels):
        if self.unit is None:
            kwargs = {"channels": channels} if channels != 1 else {}
            self.unit = getattr(self.bc, self.cls)(self.finder.radio(), buffer_ms=CALL_BUFFER_MS, **kwargs)
            self.started = _ticks_ms()
            self.called = False
        return self.unit

    def start(self, kind, local_id):
        unit = self._make(1)
        if not getattr(unit, "call_audio", True):
            if not self.users:
                self.unit = None
                unit.deinit()
            raise OSError("this board's Bluetooth controller can't carry a call's audio")
        if (kind, local_id) not in self.users:
            self.users.append((kind, local_id))
        return unit

    def share(self, user, channels=2):
        """The unit for *user* outside Connections, such as applibs.app's
        Bluetooth speaker, which takes battery, signal and calls even where
        the controller can't carry a call's audio. The board has one unit, so
        sharing it keeps one user's ``deinit`` from stopping it under the
        other; `stop` with *user* lets it go.

        Args:
            user (str): the name `stop` takes.
            channels (int): the unit's channels, if this starts it; a unit
                already running keeps its own (``channel_count``).

        Returns:
            The ``HandsFree`` or ``AudioGateway``.
        """
        new = self.unit is None
        unit = self._make(channels)
        if new:
            self.called = True  # the user calls the phone itself
        if (user, None) not in self.users:
            self.users.append((user, None))
        return unit

    def stop(self, kind, local_id=None):
        self.users = [u for u in self.users if not (u[0] == kind and (local_id is None or u[1] == local_id))]
        if not self.users and self.unit is not None:
            self.unit.deinit()
            self.unit = None

    def follow(self, sink):
        """Call the phone playing to *sink*, once, when the unit has started:
        the unit follows a sender that connects later on its own."""
        unit = self.unit
        if (unit is None or self.called or unit.connected or sink is None or sink.sink is None
                or not sink.sink.connected or _ticks_diff(_ticks_ms(), self.started) < FOLLOW_MS):
            return
        self.called = True
        unit.connect()

    def live(self):
        """The unit while its audio is up, else None."""
        unit = self.unit
        return unit if unit is not None and unit.connected and unit.audio else None


class _CallProvider(endpointkit.Provider):
    """A phone's calls under one kind, through the board's ``HandsFree``."""

    transport = "bt"
    role = endpointkit.USE

    def __init__(self, kind, name, role, sink=None):
        endpointkit.Provider.__init__(self, kind, name)
        self._unit_role = role
        self.sink = sink         # the BluetoothIn whose sender names the phone
        self._seen = None

    def _endpoints(self):
        unit = self._unit_role.unit
        if unit is None or not unit.connected or not unit.peer:
            return [self.endpoint("phone", "Phone calls over Bluetooth")]
        peer = bytes(unit.peer)
        name = (self.sink.peer_name(peer) if self.sink is not None else None) or _colons(peer)
        live = self._unit_role.live()
        caps = {"address": _colons(peer), "device_name": name}
        if live is not None:
            caps["rate"] = live.sample_rate
        return [self.endpoint("phone", "Calls on %s" % name,
                              endpointkit.CONNECTED if live is not None else endpointkit.AVAILABLE,
                              caps=caps, device="bt:" + _hex(peer))]

    def _auto_bonded(self, endpoint):
        return self._unit_role.finder._paired(endpoint.device.split(":", 1)[1])

    def scan(self):
        found = self._endpoints()
        self._seen = [(ep.id, ep.label, ep.state, ep.device) for ep in found]
        return found

    def poll(self):
        self._unit_role.follow(self.sink)
        return _changed(self, self._endpoints())

    def apply(self, endpoint, chosen):
        if chosen:
            self._unit_role.start(self.kind, endpoint.local_id)
            return
        self._unit_role.stop(self.kind, endpoint.local_id)
        endpoint.state = endpointkit.AVAILABLE

    def stop(self):
        self._unit_role.stop(self.kind)


class CallIn(_CallProvider):
    """A phone's calls under ``audio.in``: the caller's voice, through
    ``btclassic.HandsFree``.

    Its one endpoint, ``bt-call-in:phone``, starts the hands-free unit when
    chosen. The phone connects to it as to a car kit, and the unit follows a
    phone already playing to the board's sink. It's connected while a call's
    audio is up at the board, so a routed ``pcm_in`` then records the
    caller, and the board's own microphones the rest of the time.

    Args:
        role: the hands-free unit it shares with `CallOut`.
        sink (BluetoothIn): the sink, for the phone's name and to follow its sender.
    """

    def __init__(self, role, sink=None):
        _CallProvider.__init__(self, "audio.in", "bt-call-in", role, sink)

    def open_in(self, endpoint, format=None, **kwargs):
        """The caller's voice as a `CallInput`.

        Raises:
            OSError: the call's audio isn't up.
            ValueError: *format* isn't the call's.
        """
        live = self._unit_role.live()
        if live is None:
            raise OSError("%s has no call's audio up" % endpoint.label)
        return CallInput(live, format, **kwargs)


class CallOut(_CallProvider):
    """A phone's calls under ``audio.out``: what the board sends the
    caller, through ``btclassic.HandsFree``.

    Its one endpoint, ``bt-call-out:phone``, is `CallIn`'s phone the other
    way: connected while a call's audio is up, when a routed ``audio_out``
    plays to the caller.

    Args:
        role: the hands-free unit it shares with `CallIn`.
        sink (BluetoothIn): the sink, for the phone's name and to follow its sender.
    """

    def __init__(self, role, sink=None):
        _CallProvider.__init__(self, "audio.out", "bt-call-out", role, sink)

    def open_out(self, endpoint, format=None, *, latency=None, **kwargs):
        """What the board sends the caller, as an ``audiodev.AudioOut`` on a
        `CallOutput`: 16-bit mono at the call's rate. ``latency``,
        ``chunk_ms``, ``lookahead_chunks`` and ``max_catchup_chunks`` work
        as for a speaker.

        Raises:
            OSError: the call's audio isn't up.
            ValueError: *format* isn't the call's.
        """
        check_latency(latency)
        live = self._unit_role.live()
        if live is None:
            raise OSError("%s has no call's audio up" % endpoint.label)
        return _player(CallOutput(live, format, **_pcm_kwargs(kwargs)), latency, kwargs)


class _HeadsetProvider(endpointkit.Provider):
    """Headsets under one kind, through the board's ``AudioGateway``: the
    audio devices a scan finds, as the board's own phone would list them."""

    transport = "bt"
    role = endpointkit.USE

    def __init__(self, kind, name, role):
        endpointkit.Provider.__init__(self, kind, name)
        self._unit_role = role
        self.want = None         # the headset chosen, in hex
        self._asked = False      # audio asked for on this link
        self._scans = 0
        self._seen = None

    def _peer(self):
        unit = self._unit_role.unit
        return _hex(unit.peer) if unit is not None and unit.connected and unit.peer else None

    def _endpoints(self):
        peer = self._peer()
        live = self._unit_role.live()
        found = []
        for addr, _name in self._unit_role.finder.known:
            local = _hex(addr)
            on = live is not None and local == peer
            caps = {"address": _colons(addr), "device_name": self._unit_role.finder.label(addr)}
            if on:
                caps["rate"] = live.sample_rate
            found.append(self.endpoint(local, "%s, as a headset" % caps["device_name"],
                                       endpointkit.CONNECTED if on else endpointkit.AVAILABLE,
                                       caps=caps, device="bt:" + local))
        return found

    def _auto_bonded(self, endpoint):
        return self._unit_role.finder._paired(endpoint.local_id)

    def scan(self):
        # As the speakers' scan: the first, from register(), only lists.
        self._scans += 1
        if self._scans > 1:
            self._unit_role.finder.look()
        found = self._endpoints()
        self._seen = [(ep.id, ep.label, ep.state, ep.device) for ep in found]
        return found

    def poll(self):
        self._unit_role.finder.poll()
        unit = self._unit_role.unit
        if unit is None or not unit.connected:
            self._asked = False
        elif self.want is not None and self._peer() == self.want and not unit.audio and not self._asked:
            # A headset brings no audio up by itself outside a call.
            unit.connect_audio()
            self._asked = True
        return _changed(self, self._endpoints())

    def apply(self, endpoint, chosen):
        if chosen:
            unit = self._unit_role.start(self.kind, endpoint.local_id)
            if self._peer() != endpoint.local_id:
                unit.connect(bytes.fromhex(endpoint.local_id))
            self.want = endpoint.local_id
            return
        if self.want == endpoint.local_id:
            self.want = None
        self._unit_role.stop(self.kind, endpoint.local_id)
        endpoint.state = endpointkit.AVAILABLE

    def stop(self):
        self.want = None
        self._unit_role.stop(self.kind)

    def _live(self, endpoint):
        live = self._unit_role.live()
        if live is None or self._peer() != endpoint.local_id:
            raise OSError("%s has no audio up" % endpoint.label)
        return live


class HeadsetIn(_HeadsetProvider):
    """Headsets' microphones under ``audio.in``, with the board as their
    phone (``btclassic.AudioGateway``).

    Each endpoint's id is ``bt-headset-in:`` and the headset's address in
    hex; they are the audio devices the ``audio.out`` scan finds. Choosing
    one connects to it and opens its audio, and it's connected once that's
    up, when a routed ``pcm_in`` records from it.

    Args:
        role: the gateway it shares with `HeadsetOut`.
    """

    def __init__(self, role):
        _HeadsetProvider.__init__(self, "audio.in", "bt-headset-in", role)

    def open_in(self, endpoint, format=None, **kwargs):
        """The headset's microphone as a `CallInput`.

        Raises:
            OSError: the headset's audio isn't up.
            ValueError: *format* isn't the headset's.
        """
        return CallInput(self._live(endpoint), format, **kwargs)


class HeadsetOut(_HeadsetProvider):
    """Headsets' earpieces under ``audio.out``, with the board as their
    phone (``btclassic.AudioGateway``). As `HeadsetIn`, the other way.

    Args:
        role: the gateway it shares with `HeadsetIn`.
    """

    def __init__(self, role):
        _HeadsetProvider.__init__(self, "audio.out", "bt-headset-out", role)

    def open_out(self, endpoint, format=None, *, latency=None, **kwargs):
        """The headset's earpiece as an ``audiodev.AudioOut`` on a
        `CallOutput`: 16-bit mono at the headset's rate.

        Raises:
            OSError: the headset's audio isn't up.
            ValueError: *format* isn't the headset's.
        """
        check_latency(latency)
        return _player(CallOutput(self._live(endpoint), format, **_pcm_kwargs(kwargs)), latency, kwargs)


_registered = []


def register(registry=None):
    """Register a provider for each Bluetooth audio role this firmware's
    btclassic has, once; returns them.

    ``AudioSource`` gives `BluetoothOut`, ``AudioSink`` `BluetoothIn` and
    `BluetoothRemote` (adding the ``media`` kind), ``HandsFree`` `CallIn`
    and `CallOut`, and ``AudioGateway`` `HeadsetIn` and `HeadsetOut`.

    Raises:
        OSError: this firmware's btclassic has none of them.
    """
    if _registered:
        return list(_registered)
    bc = btclassic
    finder = _Finder(bc)
    made = []
    if hasattr(bc, "AudioSource"):
        made.append(BluetoothOut(bc, finder=finder))
    sink = None
    if hasattr(bc, "AudioSink"):
        sink = BluetoothIn(bc, finder)
        endpointkit.add_kind(MEDIA, endpointkit.ONE, MEDIA_TITLE, MEDIA_ICON)
        made.extend((sink, BluetoothRemote(sink)))
    if hasattr(bc, "HandsFree"):
        role = _Role(bc, finder, "HandsFree")
        made.extend((CallIn(role, sink), CallOut(role, sink)))
    if hasattr(bc, "AudioGateway"):
        role = _Role(bc, finder, "AudioGateway")
        made.extend((HeadsetIn(role), HeadsetOut(role)))
    if not made:
        raise OSError("this firmware's btclassic has no Bluetooth audio (no AudioSource, AudioSink, HandsFree or AudioGateway)")
    reg = registry or endpointkit.registry
    for provider in made:
        reg.register(provider)
    _registered.extend(made)
    return made
