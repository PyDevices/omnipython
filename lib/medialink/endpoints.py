# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Choose a medialink peer from a picker: its speaker, its microphone or its camera.

Register the providers and every medialink peer on the network is listed
three times: under ``audio.out`` to talk to it, under ``audio.in`` to listen
to it, and under ``camera`` to watch it. Choosing one says hello to the peer;
letting it go says goodbye::

    import endpointkit
    from medialink import endpoints

    peers = endpoints.register()
    peers.look()                                          # a picker does this while it shows the list
    endpointkit.poll()                                    # from a timer: finds the peers
    endpointkit.select("audio.out", "medialink-audio-out:kitchen")
    sink = endpoints.open_sink()
    sink.write(pcm)                                       # 16 kHz mono 16-bit sound goes to the kitchen
    sink.close()

``open_source()`` reads the sound a peer sends and ``open_camera().take()``
is the peer's latest JPEG, the way ``hostcamera`` takes a computer's.

Discovery says who is there, not what they have, so every peer is listed
under all three kinds; a peer with no camera sends no pictures. Finding
peers waits up to ``find_s`` seconds for each way of finding them, so it
happens only from `endpointkit.poll` while a person is looking: whatever shows
the list calls a provider's ``look()`` each time it polls, at most every
``every_ms`` searches. A status bar's poll alone never searches. Where the
device has threads the waiting is on a second one, so the screen keeps
drawing while the search listens; the list changes on the poll after it ends.

The peers are the ones the Link apps and `medialink.Intercom` make: a board
and a computer are the same kind of peer.
"""

import boarddev
import endpointkit

try:
    import _thread
except ImportError:  # CircuitPython has no threads
    _thread = None

from medialink import codec as _codec
from medialink import packet as _p
from medialink._compat import sleep_ms, ticks_diff, ticks_ms
from medialink.discovery import Network
from medialink.link import TALKING, Link, PeerUnreachable
from medialink.transport import UDPTransport
from medialink.video import Video

#: How the peer-finding sound kinds are named, in the order they're registered.
AUDIO_OUT = "audio.out"
AUDIO_IN = "audio.in"
CAMERA = "camera"


class Peers:
    """The medialink peers on the network, and the links open to them.

    Args:
        discovery: what finds peers: `medialink.Network` when None, made when the
            first search needs it, so registering opens no socket.
        find_s (float): how long a search waits for answers.
        every_ms (int): how often `refresh` searches again.
        skip (str or None): this device's own name, so it never lists itself.
        make_transport: makes the transport for a link; a UDP socket on any port when None.
        hello_tries (int): how many times choosing a peer says hello before it
            gives up. Each try waits the link's ``ack_timeout_ms`` (300 ms) for
            an answer, and on Wi-Fi a board's first answer after a quiet spell
            can take longer than that.
        background (bool or None): search on a second thread, so `refresh`
            returns at once and the program keeps drawing while it waits for
            answers. None (the default) does that where there are threads and
            searches in `refresh` where there aren't.
    """

    def __init__(self, discovery=None, find_s=1, every_ms=10000, skip=None, make_transport=None, hello_tries=3, background=None):
        self.discovery = discovery
        self.hello_tries = hello_tries
        self._failed = False
        self.find_s = find_s
        self.every_ms = every_ms
        self.skip = skip
        self._make_transport = make_transport or (lambda: UDPTransport(0))
        self.found = {}
        self.version = 0
        self._searched = None
        self._looked = None
        self._links = {}  # name -> [link, how many endpoints hold it]
        self._background = _thread is not None if background is None else bool(background)
        self._job = None  # [finished, found or the error] of a search on its thread

    def look(self):
        """Say a person is looking at the list: `refresh` searches only for the next two seconds after this."""
        self._looked = ticks_ms()

    def refresh(self, force=False):
        """Search for peers when someone `look`ed in the last two seconds and ``every_ms`` have passed since the last search; True when the list changed.

        A search waits for answers, about two seconds with both ways of
        finding peers. With ``background`` it waits on a second thread: this
        starts it and returns False, and the call after it ends takes the
        answers and returns True if the list changed. Without, it waits here,
        so one nobody asked for would stall a status bar that polls every
        second, and one a person did ask for stalls whatever else the program
        draws.
        """
        job = self._job
        if job is not None:
            if not job[0]:
                return False
            self._job = None
            return self._adopt(job[1])
        now = ticks_ms()
        if not force:
            if self._looked is None or ticks_diff(now, self._looked) > 2000:
                return False
            if self._searched is not None and ticks_diff(now, self._searched) < self.every_ms:
                return False
        self._searched = now
        if self.discovery is None:
            if self._failed:
                return False
            try:
                self.discovery = Network()
            except OSError:
                self._failed = True  # reported once, not on every poll
                raise
        if self._background:
            job = [False, None]
            try:
                _thread.start_new_thread(self._search, (job,))
            except (OSError, RuntimeError, MemoryError) as error:
                self._background = False  # no thread to spare: wait here from now on
                boarddev.log(
                    "medialink.endpoints",
                    "No thread for finding peers: each search now holds up the screen while it waits.",
                    error,
                )
            else:
                self._job = job
                return False
        return self._adopt(self._find())

    def _find(self):
        found = {}
        for name, address in self.discovery.find(timeout=self.find_s):
            if name != self.skip:
                found[name] = address
        return found

    def _search(self, job):
        try:
            job[1] = self._find()
        except Exception as error:  # raised again from `refresh`, where the caller handles it
            job[1] = error
        finally:
            job[0] = True

    def _adopt(self, found):
        if isinstance(found, Exception):
            raise found
        if found == self.found:
            return False
        self.found = found
        self.version += 1
        return True

    def names(self):
        """Every peer to list: those found, and any held that has gone quiet."""
        names = list(self.found)
        for name in self._links:
            if name not in names:
                names.append(name)
        return sorted(names)

    def connected(self, name):
        entry = self._links.get(name)
        return entry is not None and entry[0].alive

    def acquire(self, name):
        """The `medialink.Link` to *name*, said hello to once however many endpoints hold it.

        Raises:
            OSError: the peer isn't known, or didn't answer.
        """
        entry = self._links.get(name)
        if entry is None:
            address = self.found.get(name)
            if address is None:
                raise OSError("no medialink peer called %r here" % name)
            link = Link(self._make_transport())
            try:
                link.connect(address, retries=self.hello_tries - 1)
            except PeerUnreachable as exc:
                link.close()
                raise OSError("%s didn't answer: %s" % (name, exc)) from None
            entry = self._links[name] = [link, 0]
        entry[1] += 1
        self.version += 1
        return entry[0]

    def release(self, name):
        """Let go of one hold on *name*'s link; the last one says goodbye."""
        entry = self._links.get(name)
        if entry is None:
            return
        entry[1] -= 1
        if entry[1] <= 0:
            del self._links[name]
            entry[0].close()
        self.version += 1

    def link(self, name):
        """The link held to *name*, or None."""
        entry = self._links.get(name)
        return entry[0] if entry is not None else None

    def close(self):
        job = self._job
        if job is not None:
            # The search is using the discovery: let it finish before closing that.
            while not job[0]:
                sleep_ms(20)
            self._job = None
        for name in list(self._links):
            self._links[name][0].close()
        self._links = {}
        if self.discovery is not None:
            self.discovery.deinit()
            self.discovery = None


class AudioSink:
    """Sound sent to a peer: `write` 16-bit PCM and the peer plays it.

    It takes the floor on the first write, so a peer running `medialink.Intercom`
    plays it, and gives the floor up on `close`.

    Args:
        link (medialink.Link): the link to the peer.
        codec: what encodes the sound; plain 16-bit PCM when None.
    """

    def __init__(self, link, codec=None):
        self.link = link
        self.codec = (codec or _codec.PCM16).__class__()
        self.closed = False
        self._first = True

    def write(self, pcm):
        """Send *pcm*; its length, or None while the peer holds the floor."""
        if self.closed:
            return None
        link = self.link
        link.poll()
        if link.floor != TALKING and not link.request_floor():
            return None
        flags = _p.START if self._first else 0
        self._first = False
        link.send_audio(self.codec.encode(bytes(pcm)), self.codec.id, flags)
        return len(pcm)

    def close(self):
        if not self.closed:
            self.closed = True
            self.link.release_floor()

    deinit = close

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class AudioSource:
    """Sound a peer sends: `read` hands out what has arrived as 16-bit PCM."""

    def __init__(self, link):
        self.link = link
        self.closed = False

    def read(self):
        """The sound that has arrived, as ``bytes``, or None when none has."""
        if self.closed:
            return None
        frames = self.link.frames(_p.AUDIO)
        if not frames:
            return None
        return b"".join(_codec.by_id(f.codec).decode(f.payload) for f in frames)

    def close(self):
        self.closed = True

    deinit = close

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class PeerCamera:
    """A peer's camera: `take` is the newest whole JPEG it has sent."""

    def __init__(self, link):
        self.video = Video(link)
        self.closed = False

    def take(self):
        """The newest picture as JPEG ``bytes``, or None when none has arrived since the last."""
        if self.closed:
            return None
        self.video.link.poll()
        frame = self.video.receive()
        return None if frame is None else frame.payload

    def close(self):
        self.closed = True

    deinit = close

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class _PeerKind(endpointkit.Provider):
    """One kind's view of the peers: an endpoint per peer, its id the peer's name."""

    label = "%s"
    opens = None

    def __init__(self, peers):
        endpointkit.Provider.__init__(self)
        self.peers = peers
        self._version = None
        self.held = set()

    def _endpoints(self):
        peers = self.peers
        return [
            self.endpoint(
                name,
                self.label % name,
                endpointkit.CONNECTED if peers.connected(name) else endpointkit.AVAILABLE,
                caps={"address": peers.found.get(name)},
            )
            for name in peers.names()
        ]

    def scan(self):
        found = self._endpoints()
        self._version = self.peers.version
        return found

    def look(self):
        """Say a person is looking at the list, so the next `poll` searches for peers."""
        self.peers.look()

    def poll(self):
        self.peers.refresh()
        if self._version == self.peers.version:
            return None
        return self.scan()

    def apply(self, endpoint, chosen):
        held = self.held
        name = endpoint.local_id
        if chosen and name not in held:
            self.peers.acquire(name)
            held.add(name)
        elif not chosen and name in held:
            held.discard(name)
            self.peers.release(name)
        endpoint.state = endpointkit.CONNECTED if chosen else endpointkit.AVAILABLE

    def open(self, endpoint):
        """The chosen peer as this kind's object: `AudioSink`, `AudioSource` or `PeerCamera`.

        Raises:
            OSError: the peer isn't chosen, so no link is open to it, or it
                didn't answer when it was chosen.
        """
        link = self.peers.link(endpoint.local_id) if endpoint.local_id in self.held else None
        if link is None:
            error = getattr(endpoint, "error", None)
            if error:
                raise OSError(error)  # chosen, but it didn't answer then
            raise OSError("%s isn't chosen, so no link is open to it" % endpoint.label)
        return self.opens(link)

    def stop(self):
        for name in list(self.held):
            self.peers.release(name)
        self.held.clear()


class PeerSpeakers(_PeerKind):
    """The peers' speakers under ``audio.out``: ``medialink-audio-out:<name>``."""

    kind = AUDIO_OUT
    name = "medialink-audio-out"
    label = "%s (speaker over Wi-Fi)"
    opens = AudioSink


class PeerMicrophones(_PeerKind):
    """The peers' microphones under ``audio.in``: ``medialink-audio-in:<name>``."""

    kind = AUDIO_IN
    name = "medialink-audio-in"
    label = "%s (microphone over Wi-Fi)"
    opens = AudioSource


class PeerCameras(_PeerKind):
    """The peers' cameras under ``camera``: ``medialink-camera:<name>``."""

    kind = CAMERA
    name = "medialink-camera"
    label = "%s (camera over Wi-Fi)"
    opens = PeerCamera


_peers = []


def register(registry=None, discovery=None, skip=None, **settings):
    """Register the peers' speakers, microphones and cameras once; returns the `Peers`.

    Registering again returns the peers already registered. Nothing is
    searched for until `endpointkit.poll`.

    Args:
        registry (endpointkit.Registry): where to register; endpointkit's own when None.
        discovery: what finds peers; `medialink.Network` when None.
        skip (str or None): this device's own name, left out of the lists; ``boarddev.name()`` when None.
        **settings: ``find_s``, ``every_ms``, ``make_transport`` and ``hello_tries`` of `Peers`.

    """
    if _peers and registry is None:
        return _peers[0]
    if skip is None:
        skip = boarddev.name()
    peers = Peers(discovery, skip=skip, **settings)
    target = registry if registry is not None else endpointkit.registry
    for provider in (PeerSpeakers(peers), PeerMicrophones(peers), PeerCameras(peers)):
        target.register(provider)
    if registry is None:
        _peers.append(peers)
    return peers


def _open(kind, registry):
    registry = registry if registry is not None else endpointkit.registry
    chosen = registry.selected(kind)
    if not chosen:
        raise OSError("no medialink peer is chosen under %s" % kind)
    return chosen[0].provider.open(chosen[0])


def open_sink(registry=None):
    """The sound to the chosen peer's speaker, as an `AudioSink`."""
    return _open(AUDIO_OUT, registry)


def open_source(registry=None):
    """The sound from the chosen peer's microphone, as an `AudioSource`."""
    return _open(AUDIO_IN, registry)


def open_camera(registry=None):
    """The chosen peer's camera, as a `PeerCamera`."""
    return _open(CAMERA, registry)
