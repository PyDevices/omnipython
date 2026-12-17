# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""medialink's peers as endpointkit endpoints, over real UDP on localhost.

The far peer is a `medialink.Link` on a thread, found through a stand-in for
discovery, so the near side chooses it from a registry as a picker would.
"""

import os
import struct
import sys
import threading
import time
import unittest

import _env  # noqa: F401  (puts lib/ on sys.path)

sys.path.insert(0, os.path.join(_env.ROOT, "packages", "endpointkit"))

import endpointkit

from medialink import endpoints, packet
from medialink.link import Link
from medialink.transport import UDPTransport
from medialink.video import Video

JPEG = b"\xff\xd8" + bytes(range(256)) * 12 + b"\xff\xd9"
PCM = struct.pack("<320h", *range(320))


class FakeDiscovery:
    def __init__(self, found):
        self.found = found

    def find(self, name=None, timeout=2):
        return list(self.found)

    def deinit(self):
        pass


class Far(threading.Thread):
    """A peer: answers hellos, counts the sound sent to it, sends its own sound and a picture."""

    def __init__(self, port, deaf_s=0):
        threading.Thread.__init__(self, daemon=True)
        self.link = Link(UDPTransport(port))
        self.deaf_s = deaf_s  # how long it leaves a hello unanswered, as a slow Wi-Fi link does
        self.heard = 0
        self.floor_taken = False
        self.running = True

    def run(self):
        video = Video(self.link)
        last = 0
        time.sleep(self.deaf_s)
        while self.running:
            for frame in self.link.frames(packet.AUDIO):
                self.heard += len(frame.payload)
            self.floor_taken = self.floor_taken or self.link.floor == 2
            self.link.poll()
            if self.link.peer is not None and time.time() - last > 0.05:
                last = time.time()
                self.link.send_audio(PCM, 0)
                if video.ready:
                    video.send(JPEG)
            video.service()
            time.sleep(0.002)
        self.link.close()


def wait_for(check, seconds=3):
    end = time.time() + seconds
    while time.time() < end:
        result = check()
        if result:
            return result
        time.sleep(0.01)
    return None


def without_threads(make, *args, **kw):
    """Make peers that search inline in `refresh`, as on a port without threads."""
    original = endpoints._thread
    endpoints._thread = None
    try:
        return make(*args, **kw)
    finally:
        endpoints._thread = original


class PeerEndpoints(unittest.TestCase):
    def setUp(self):
        self.far = Far(0)
        self.port = self.far.link.transport._sock.getsockname()[1]
        self.far.start()
        self.registry = endpointkit.Registry()
        self.peers = without_threads(
            endpoints.register,
            self.registry,
            discovery=FakeDiscovery([("kitchen", ("127.0.0.1", self.port)), ("me", ("127.0.0.1", 1))]),
            skip="me",
            every_ms=0,
        )
        self.peers.look()
        self.registry.poll()

    def tearDown(self):
        self.far.running = False
        self.far.join(2)
        self.peers.close()

    def test_every_peer_is_listed_under_the_three_kinds_without_itself(self):
        for kind, name in (("audio.out", "audio-out"), ("audio.in", "audio-in"), ("camera", "camera")):
            ids = [ep.id for ep in self.registry.endpoints(kind)]
            self.assertEqual(ids, ["medialink-%s:kitchen" % name])

    def test_nothing_is_opened_until_a_peer_is_chosen(self):
        self.assertEqual(self.peers._links, {})
        self.assertFalse(self.far.link.alive)

    def test_choosing_sound_out_plays_it_at_the_peer_and_letting_go_hangs_up(self):
        self.registry.select("audio.out", "medialink-audio-out:kitchen")
        self.assertEqual(self.registry.selected("audio.out")[0].state, endpointkit.CONNECTED)
        sink = endpoints.open_sink(self.registry)
        self.assertTrue(wait_for(lambda: sink.write(PCM)))
        self.assertTrue(wait_for(lambda: self.far.heard >= len(PCM)))
        self.assertTrue(self.far.floor_taken)
        sink.close()
        self.registry.select("audio.out", [])
        self.assertEqual(self.peers._links, {})

    def test_the_peers_sound_and_pictures_arrive(self):
        self.registry.select("audio.in", "medialink-audio-in:kitchen")
        self.registry.select("camera", "medialink-camera:kitchen")
        source = endpoints.open_source(self.registry)
        camera = endpoints.open_camera(self.registry)
        self.assertEqual(wait_for(source.read), PCM)
        self.assertEqual(wait_for(camera.take), JPEG)
        self.assertEqual(len(self.peers._links), 1)  # one link serves both kinds
        self.registry.select("audio.in", [])
        self.assertEqual(len(self.peers._links), 1)  # the camera still holds it
        self.registry.select("camera", [])
        self.assertEqual(self.peers._links, {})

    def test_a_peer_that_does_not_answer_is_refused_with_a_message(self):
        self.peers.discovery.found.append(("gone", ("127.0.0.1", 9)))
        self.peers.look()
        self.registry.poll()
        self.registry.select("audio.out", "medialink-audio-out:gone")
        ep = [e for e in self.registry.endpoints("audio.out") if e.local_id == "gone"][0]
        self.assertIn("didn't answer", ep.error)
        self.assertNotEqual(ep.state, endpointkit.CONNECTED)

    def test_a_peer_slow_to_answer_its_first_hello_is_still_chosen(self):
        slow = Far(0, deaf_s=0.45)  # longer than one hello's 300 ms wait
        slow.start()
        try:
            self.peers.discovery.found.append(("porch", ("127.0.0.1", slow.link.transport._sock.getsockname()[1])))
            self.peers.look()
            self.registry.poll()
            self.registry.select("camera", "medialink-camera:porch")
            ep = self.registry.selected("camera")[0]
            self.assertIsNone(ep.error)
            self.assertEqual(ep.state, endpointkit.CONNECTED)
            self.registry.select("camera", [])
        finally:
            slow.running = False
            slow.join(2)

    def test_opening_a_chosen_peer_that_did_not_answer_says_so(self):
        self.peers.discovery.found.append(("gone", ("127.0.0.1", 9)))
        self.peers.look()
        self.registry.poll()
        self.registry.select("camera", "medialink-camera:gone")
        with self.assertRaises(OSError) as caught:
            endpoints.open_camera(self.registry)
        self.assertIn("didn't answer", str(caught.exception))

    def test_a_poll_nobody_looked_at_never_searches(self):
        far = Far(0)
        found = FakeDiscovery([("kitchen", ("127.0.0.1", 1))])
        registry = endpointkit.Registry()
        peers = without_threads(endpoints.register, registry, discovery=found, skip="me", every_ms=0)
        registry.poll()
        self.assertEqual(peers.found, {})
        peers.close()
        far.link.close()

    def test_opening_an_unchosen_peer_fails_loudly(self):
        with self.assertRaises(OSError):
            endpoints.open_sink(self.registry)


class SlowDiscovery(FakeDiscovery):
    def __init__(self, found, wait_s):
        FakeDiscovery.__init__(self, found)
        self.wait_s = wait_s

    def find(self, name=None, timeout=2):
        time.sleep(self.wait_s)
        return list(self.found)


class SearchInTheBackground(unittest.TestCase):
    def test_a_slow_search_does_not_hold_up_the_poll_that_starts_it(self):
        found = SlowDiscovery([("kitchen", ("127.0.0.1", 1))], 0.4)
        registry = endpointkit.Registry()
        peers = endpoints.register(registry, discovery=found, skip="me", every_ms=0)
        peers.look()
        started = time.time()
        registry.poll()
        self.assertLess(time.time() - started, 0.2)
        self.assertEqual(peers.found, {})
        deadline = time.time() + 3
        while time.time() < deadline and not peers.found:
            time.sleep(0.05)
            peers.look()
            registry.poll()
        self.assertEqual(list(peers.found), ["kitchen"])
        self.assertEqual(registry.endpoints("audio.out")[0].local_id, "kitchen")
        peers.close()

    def test_a_search_that_failed_raises_from_the_poll_that_takes_its_answer(self):
        class Broken(FakeDiscovery):
            def find(self, name=None, timeout=2):
                raise OSError("no network")

        peers = endpoints.Peers(Broken([]), skip="me", every_ms=0)
        peers.look()
        self.assertFalse(peers.refresh())
        deadline = time.time() + 3
        with self.assertRaises(OSError):
            while time.time() < deadline:
                time.sleep(0.02)
                peers.refresh()
        peers.close()

    def test_close_waits_for_a_search_in_flight_however_long_it_takes(self):
        class Closing(SlowDiscovery):
            closed_while_finding = False
            finding = False

            def find(self, name=None, timeout=2):
                self.finding = True
                try:
                    return SlowDiscovery.find(self, name, timeout)
                finally:
                    self.finding = False

            def deinit(self):
                Closing.closed_while_finding = self.finding

        # Longer than any bound worked out from find_s.
        found = Closing([("kitchen", ("127.0.0.1", 1))], 3.3)
        peers = endpoints.Peers(found, find_s=0, skip="me", every_ms=0)
        peers.look()
        self.assertFalse(peers.refresh())
        peers.close()
        self.assertFalse(Closing.closed_while_finding)

    def test_a_thread_that_will_not_start_is_reported_and_the_search_runs_here(self):
        class NoThreads:
            @staticmethod
            def start_new_thread(*args):
                raise RuntimeError("can't create thread")

        logged = []
        original_thread, original_log = endpoints._thread, endpoints.boarddev.log
        endpoints._thread = NoThreads
        endpoints.boarddev.log = lambda source, message, exc=None, **kw: logged.append((source, exc))
        try:
            peers = endpoints.Peers(FakeDiscovery([("kitchen", ("127.0.0.1", 1))]), skip="me", every_ms=0)
            peers.look()
            self.assertTrue(peers.refresh())
        finally:
            endpoints._thread, endpoints.boarddev.log = original_thread, original_log
        self.assertEqual(list(peers.found), ["kitchen"])
        self.assertEqual(len(logged), 1)
        self.assertIsInstance(logged[0][1], RuntimeError)
        peers.close()


class NoWayToFindPeers(unittest.TestCase):
    def test_the_failure_is_raised_once_and_then_the_list_stays_empty(self):
        def no_discovery(*args):
            raise OSError("no way to find peers here")

        registry = endpointkit.Registry()
        original = endpoints.Network
        endpoints.Network = no_discovery
        try:
            peers = without_threads(endpoints.register, registry, skip="me", every_ms=0)
            provider = registry.providers("camera")[0]
            self.assertEqual(registry.endpoints("camera"), [])  # registering opened nothing
            provider.look()
            with self.assertRaises(OSError):
                provider.poll()
            self.assertIsNone(provider.poll())
        finally:
            endpoints.Network = original
            peers.close()


if __name__ == "__main__":
    unittest.main()
