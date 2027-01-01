# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Group Bluetooth audio profiles by the peer's address."""

from types import SimpleNamespace
import unittest

from test_bt_audio_recall import PHONE, SPEAKER, _module, bt_audio, endpointkit


class TestBluetoothDevices(unittest.TestCase):
    def setUp(self):
        self.registry = endpointkit.Registry()
        endpointkit.add_kind("media", endpointkit.ONE, "Now playing", "play_circle")
        self.bc = _module([])
        self.sink = SimpleNamespace(
            connected=False, peer=None, peer_name="Phone", sample_rate=44100,
            title="", artist="", album="", duration=None, position=None,
            playing=False, volume=0,
        )
        self.bc.AudioSink = lambda bt, buffer_ms: self.sink
        self.receiver = self.registry.register(bt_audio.BluetoothIn(self.bc))
        self.registry.register(bt_audio.BluetoothRemote(self.receiver))

    def test_sink_and_remote_follow_the_peer_address(self):
        reg = self.registry
        idle = reg.find_device("bt:local")
        self.assertEqual(idle.name, "This board over Bluetooth")
        self.assertEqual([s.role for s in idle.services], [endpointkit.OFFER])
        reg.select("media", "bt-remote:sink")
        for addr in (PHONE, SPEAKER):
            self.sink.connected = True
            self.sink.peer = addr
            reg.poll()
            device = "bt:" + addr.hex()
            self.assertEqual({s.role for s in reg.services(device)}, {endpointkit.USE, endpointkit.OFFER})
            self.assertEqual(reg.find("bt-remote:sink").device, device)
        self.sink.connected = False
        self.sink.peer = None
        reg.poll()
        self.assertIsNone(reg.find_device(device))
        self.assertIsNone(reg.find("bt-remote:sink").device)

    def test_speaker_and_headset_profiles_share_a_device(self):
        out = bt_audio.BluetoothOut(self.bc)
        out.finder.learn(SPEAKER, "Headset")
        gateway = bt_audio._Role(self.bc, out.finder, "AudioGateway")
        for provider in (out, bt_audio.HeadsetIn(gateway), bt_audio.HeadsetOut(gateway)):
            self.registry.register(provider)
        device = self.registry.find_device("bt:" + SPEAKER.hex())
        self.assertEqual(device.name, "Headset")
        services = device.services
        self.assertEqual({s.endpoint.provider.name for s in services},
                         {"bt-out", "bt-headset-in", "bt-headset-out"})
        self.assertEqual({s.role for s in services}, {endpointkit.USE})
        self.assertEqual([s.endpoint.caps.get("device_name") for s in services], ["Headset"] * 3)

    def test_source_and_sink_conflict_even_for_the_same_peer(self):
        reg = self.registry
        out = bt_audio.BluetoothOut(self.bc)
        out.finder.learn(PHONE, "Phone")
        reg.register(out)
        reg.select("audio.in", "bt-in:sink")
        self.sink.connected = True
        self.sink.peer = PHONE
        reg.poll()
        self.assertEqual(reg.conflicts("media", "bt-remote:sink"), ([], []))
        self.assertEqual(reg.conflicts("audio.out", "bt-out:" + PHONE.hex())[1], ["bt.a2dp"])

    def test_auto_skips_a_bonded_speaker_when_the_sink_uses_a2dp(self):
        reg = self.registry
        reg.select("audio.in", "bt-in:sink")
        bc = _module([SPEAKER])
        out = reg.register(bt_audio.BluetoothOut(bc))
        out.source = bc.AudioSource(out.finder.radio())
        out.source.connect(SPEAKER)
        events = []
        reg.subscribe(None, lambda event, kind: events.append((event, kind)))
        reg.poll()
        self.assertEqual(reg.chosen("audio.in"), ["bt-in:sink"])
        self.assertEqual(reg.chosen("audio.out"), [])
        self.assertIs(self.receiver.sink, self.sink)
        self.assertNotIn((endpointkit.AUTO, "audio.out"), events)

    def test_phone_calls_group_with_avrcp(self):
        reg = self.registry
        calls = bt_audio._Role(self.bc, self.receiver.finder, "HandsFree")
        calls.unit = SimpleNamespace(connected=True, peer=PHONE, audio=False)
        reg.register(bt_audio.CallIn(calls, self.receiver))
        reg.register(bt_audio.CallOut(calls, self.receiver))
        reg.select("media", "bt-remote:sink")
        self.sink.connected = True
        self.sink.peer = PHONE
        reg.poll()
        services = reg.services("bt:" + PHONE.hex())
        self.assertEqual({s.endpoint.provider.name for s in services},
                         {"bt-in", "bt-remote", "bt-call-in", "bt-call-out"})
        self.assertEqual([s.role for s in services if s.key == "Audio"].count(endpointkit.USE), 2)
