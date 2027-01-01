# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check that a Bluetooth speaker chosen before a restart connects again without
a scan, and that a chosen speaker that doesn't answer is called again."""

from pathlib import Path
import sys
import types
import unittest
import unittest.mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401

_ENDPOINTKIT = str(_TESTS.parent / "packages" / "endpointkit")
if _ENDPOINTKIT not in sys.path:
    sys.path.insert(0, _ENDPOINTKIT)

sys.modules.setdefault("btclassic", types.ModuleType("btclassic"))

import endpointkit  # noqa: E402
from audiodev import bt_audio  # noqa: E402
from audiodev.bt_audio import BluetoothOut  # noqa: E402

SPEAKER = bytes.fromhex("2cfdb4db4863")
PHONE = bytes.fromhex("704bca25432e")


def _module(paired, unanswered=0):
    """A btclassic paired with *paired*, whose scans find nothing and whose
    source connects to whatever it's called to, after *unanswered* calls
    that fail without a word."""
    bc = types.SimpleNamespace(calls=[], inquiries=0, unanswered=unanswered)

    class Bluetooth:
        def active(self, on=None):
            return True

        def paired(self):
            return list(paired)

        def inquiry(self, ms):
            bc.inquiries += 1

        def inquiring(self):
            return False

        def found(self):
            return []

    class AudioSource:
        running = staticmethod(lambda: False)

        def __init__(self, bt):
            self.connected = False
            self.peer = None
            self.peer_name = ""

        def connect(self, addr):
            bc.calls.append(bytes(addr))
            if bc.unanswered:
                bc.unanswered -= 1
                return
            self.connected = True
            self.peer = bytes(addr)
            self.peer_name = "JBL GO 2"

    bc.Bluetooth = Bluetooth
    bc.AudioSource = AudioSource
    return bc


def _restart(bc, kept):
    """A registry as a board has after a restart: the choice kept, the provider new."""
    registry = endpointkit.Registry()
    registry.select("audio.out", kept)
    registry.register(BluetoothOut(module=bc))
    return registry


class Recall(unittest.TestCase):
    def test_a_linked_speaker_with_a_memoryview_peer_is_not_called_again(self):
        class BoardPeer:
            # Model a board peer that compares unequal to bytes.
            def __init__(self, view):
                self.view = view

            def __bytes__(self):
                return bytes(self.view)

        view = memoryview(SPEAKER)
        for peer in (view, BoardPeer(view)):
            with self.subTest(peer_type=type(peer)):
                bc = _module([SPEAKER])
                registry = endpointkit.Registry()
                provider = registry.register(BluetoothOut(module=bc))
                provider.source = bc.AudioSource(provider.finder.radio())
                provider.source.connected = True
                provider.source.peer = peer

                registry.poll()

                self.assertEqual(registry.chosen("audio.out"), ["bt-out:" + SPEAKER.hex()])
                self.assertEqual(bc.calls, [])

    def test_a_connected_source_without_a_peer_calls_the_chosen_speaker(self):
        bc = _module([SPEAKER])
        provider = BluetoothOut(module=bc)
        provider.source = bc.AudioSource(provider.finder.radio())
        provider.source.connected = True

        provider.apply(provider.recall(SPEAKER.hex()), True)

        self.assertEqual(bc.calls, [SPEAKER])

    def test_kept_paired_speaker_connects_without_a_scan(self):
        bc = _module([PHONE, SPEAKER])
        registry = _restart(bc, "bt-out:2cfdb4db4863")
        self.assertEqual(bc.calls, [SPEAKER])
        self.assertEqual(bc.inquiries, 0)
        registry.poll()
        ep = registry.find("bt-out:2cfdb4db4863")
        self.assertEqual((ep.label, ep.state), ("JBL GO 2", endpointkit.CONNECTED))

    def test_unpaired_speaker_waits_for_a_scan(self):
        bc = _module([PHONE])
        registry = _restart(bc, "bt-out:2cfdb4db4863")
        self.assertEqual(bc.calls, [])
        self.assertIsNone(registry.find("bt-out:2cfdb4db4863"))
        self.assertEqual(registry.chosen("audio.out"), ["bt-out:2cfdb4db4863"])

    def test_auto_chooses_a_speaker_once_connected_and_bonded(self):
        bc = _module([SPEAKER])
        registry = endpointkit.Registry()
        provider = registry.register(BluetoothOut(module=bc))
        provider.finder.radio()
        provider.finder.learn(PHONE, "Unpaired phone")
        provider.finder.learn(SPEAKER, "Paired speaker")
        registry.poll()
        self.assertEqual(registry.chosen("audio.out"), [])
        self.assertEqual(bc.calls, [])
        provider.source = bc.AudioSource(provider.bt)
        provider.source.connect(PHONE)
        registry.poll()
        self.assertEqual(registry.chosen("audio.out"), [])
        provider.source.connect(SPEAKER)
        registry.poll()
        self.assertEqual(registry.chosen("audio.out"), ["bt-out:" + SPEAKER.hex()])
        self.assertEqual(bc.calls, [PHONE, SPEAKER])

    def test_paired_devices_not_chosen_stay_unlisted(self):
        bc = _module([PHONE, SPEAKER])
        registry = endpointkit.Registry()
        registry.register(BluetoothOut(module=bc))
        self.assertEqual(registry.endpoints("audio.out"), [])


class CallAgain(unittest.TestCase):
    """A speaker still holding the link from before the board restarted, or
    switched on after it, doesn't answer the first call."""

    def setUp(self):
        self.now = 0
        patcher = unittest.mock.patch.object(bt_audio, "_ticks_ms", lambda: self.now)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _poll_for(self, registry, ms, step=1000):
        end = self.now + ms
        while self.now < end:
            self.now += step
            registry.poll()

    def test_a_chosen_speaker_is_called_until_it_connects(self):
        bc = _module([SPEAKER], unanswered=2)
        registry = _restart(bc, "bt-out:2cfdb4db4863")
        self.assertEqual(len(bc.calls), 1)
        self._poll_for(registry, bt_audio.RECALL_MS)
        self.assertEqual(len(bc.calls), 2, "the speaker wasn't called again")
        self._poll_for(registry, 2 * bt_audio.RECALL_MS)
        self.assertEqual(len(bc.calls), 3)
        ep = registry.find("bt-out:2cfdb4db4863")
        self.assertEqual(ep.state, endpointkit.CONNECTED)
        self._poll_for(registry, bt_audio.RECALL_MAX_MS)
        self.assertEqual(len(bc.calls), 3, "a connected speaker was called again")

    def test_the_wait_doubles_up_to_the_longest(self):
        bc = _module([SPEAKER], unanswered=100)
        registry = _restart(bc, "bt-out:2cfdb4db4863")
        times = []
        for _ in range(400):
            self.now += 1000
            before = len(bc.calls)
            registry.poll()
            if len(bc.calls) > before:
                times.append(self.now)
        gaps = [b - a for a, b in zip([0] + times, times)]
        self.assertEqual(gaps[:4], [5000, 10000, 20000, 40000])
        self.assertEqual(set(gaps[4:]), {bt_audio.RECALL_MAX_MS})

    def test_a_speaker_no_longer_chosen_is_not_called(self):
        bc = _module([SPEAKER], unanswered=100)
        registry = _restart(bc, "bt-out:2cfdb4db4863")
        registry.select("audio.out", None)
        calls = len(bc.calls)
        self._poll_for(registry, bt_audio.RECALL_MAX_MS * 2)
        self.assertEqual(len(bc.calls), calls)


if __name__ == "__main__":
    unittest.main()
