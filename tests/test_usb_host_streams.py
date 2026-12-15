# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""usbdev.host.audio and usbdev.host.video on the isochronous host streams.

The class logic is Python now: the alternate setting (claimed on the host
and sent to the device as SET_INTERFACE), the sample rate, a 2.0 clock's
RANGE, the camera's PROBE and COMMIT. C only moves packets between the
endpoint and a ring. These tests run the real usb.core over a fake _usbhost
that answers control requests the way a device does and records the
streams opened, with a Python stand-in for _usbhost.Ring.
"""

import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

import _env  # noqa: E402, F401  (lib/ on the path, for audiodev)
from _usb_descriptors import _C920E, _CODEC, _USB_MIC, _uac2_blob  # noqa: E402

if not hasattr(__import__("time"), "sleep_ms"):
    import time as _time
    _time.sleep_ms = lambda ms: None
    _time.ticks_ms = lambda: int(_time.monotonic() * 1000)
    _time.ticks_add = lambda a, b: a + b
    _time.ticks_diff = lambda a, b: a - b


class Ring:
    """_usbhost.Ring's surface: a power-of-two byte ring."""

    def __init__(self, n):
        size = 2
        while size < n:
            size <<= 1
        self.size = size
        self.data = bytearray()

    def any(self):
        return len(self.data)

    def write(self, buf):
        if len(buf) > self.size - len(self.data):
            return 0
        self.data += bytes(buf)
        return len(buf)

    def readinto(self, buf, n=None):
        n = min(len(buf) if n is None else n, len(self.data))
        buf[:n] = self.data[:n]
        del self.data[:n]
        return n

    def stats(self):
        return (self.size, len(self.data), 0, 0)

    def put_frame(self, payload):
        self.data += len(payload).to_bytes(4, "little") + payload


class PumpRing:
    """Stands in for the audiodev.pump.Ring passed to Microphone.start."""


if "micropython" not in sys.modules:
    _mp = types.ModuleType("micropython")
    _mp.const = lambda x: x
    sys.modules["micropython"] = _mp


class FakeHost:
    """_usbhost's host surface, answering as a device would."""

    def __init__(self):
        self.reset(_CODEC)

    def reset(self, blob, ranges=(48000, 48000, 0), probe_payload=944, refuse_claim=False, controls=None):
        self.blob = blob
        # A feature unit's answers, by (request, wValue, wIndex); a SET_CUR
        # changes what its CUR answers.
        self.controls = dict(controls or {})
        self.ranges = ranges
        self.probe_payload = probe_payload
        self.refuse_claim = refuse_claim
        self.calls = []
        self.ctrl = []
        self.streams = {}
        self.probe = bytearray(34)
        self.report = None
        self.replies = []                   # scripted reads: bytes, or None for a timeout
        self.gone = None                    # an errno once the device is unplugged
        self.host_poll = self._host_poll    # absent on a firmware that predates it

    # -- usb.core's calls
    def host_start(self, classes, full_speed=False):
        self.calls.append(("start", classes))

    def host_stop(self):
        pass

    def host_devices(self):
        return [(7, 0x08BB, 0x2900, 0, 0, 0, "full")]

    def host_desc(self, dev_id):
        self.desc_reads = getattr(self, "desc_reads", 0) + 1
        return self.blob

    def host_stats(self):
        return (True, 3, 1, 0, 1, 1)

    def host_xfer(self, dev_id, ep, buf, timeout, raise_on_timeout=True):
        self.calls.append(("xfer", ep, timeout, raise_on_timeout))
        if self.replies:
            reply = self.replies.pop(0)
            if reply is None:
                if raise_on_timeout:
                    raise OSError(110, "ETIMEDOUT")
                return 0
            buf[:len(reply)] = reply
            return len(reply)
        if self.report is None:
            if raise_on_timeout:
                raise OSError(110, "ETIMEDOUT")
            return 0
        buf[:len(self.report)] = self.report
        return len(self.report)

    def _host_poll(self, dev_id, ep, buf):
        self.calls.append(("poll", ep))
        if self.report is None:
            return 0
        buf[:len(self.report)] = self.report
        return len(self.report)

    def host_claim(self, dev_id, itf, alt=0):
        if self.refuse_claim == "too big":
            raise OSError(7, "E2BIG")
        if self.refuse_claim == "no room":
            raise OSError(28, "ENOSPC")
        if self.refuse_claim:
            raise OSError(16, "EBUSY")
        self.calls.append(("claim", itf, alt))
        return True

    def host_release(self, dev_id, itf):
        self.calls.append(("release", itf))

    def host_ctrl(self, dev_id, setup, buf, timeout):
        rt, req = setup[0], setup[1]
        value = setup[2] | setup[3] << 8
        index = setup[4] | setup[5] << 8
        self.ctrl.append((rt, req, value, index, bytes(buf) if not rt & 0x80 else len(buf)))
        if rt == 0xA1 and (req, value, index) in self.controls:
            ans = self.controls[(req, value, index)]
            buf[:len(ans)] = ans
            return len(ans)
        if rt == 0x21 and req == 0x01:
            for cur in (0x81, 0x01):
                if (cur, value, index) in self.controls:
                    self.controls[(cur, value, index)] = bytes(buf)
        if rt == 0xA1 and req == 0x02:          # UAC2 RANGE
            if self.ranges is None:
                raise OSError(32, "EPIPE")
            n = len(self.ranges) // 3
            ans = n.to_bytes(2, "little") + b"".join(v.to_bytes(4, "little") for v in self.ranges)
            buf[:len(ans)] = ans
            return len(ans)
        if rt == 0x21 and req == 0x01 and value == 0x0100 and len(buf) == 34:   # PROBE
            self.probe[:] = buf
            return len(buf)
        if rt == 0xA1 and req == 0x81:          # GET_CUR PROBE
            ans = bytearray(self.probe)
            ans[18:22] = (320 * 240 * 2).to_bytes(4, "little")
            ans[22:26] = self.probe_payload.to_bytes(4, "little")
            buf[:34] = ans
            return 34
        if rt & 0x80:
            return 0
        return len(buf)

    # -- the streams
    def host_stream(self, dev_id, ep, ring, packet=0, **kw):
        if ring is None:
            self.calls.append(("stream_stop", ep))
            self.streams.pop(ep, None)
            return
        self.calls.append(("stream", ep, packet, kw))
        self.streams[ep] = ring

    def host_stream_stats(self, dev_id, ep):
        return (10, 1000, 1, 2, 3, 4, 5, 6, 7) if ep in self.streams else None

    def host_stream_write(self, dev_id, ep, buf):
        if self.gone:
            raise OSError(self.gone, "unplugged")
        ring = self.streams[ep]
        n = min(len(buf), ring.size - ring.any())
        n -= n % 4
        ring.write(buf[:n])
        return n

    def host_stream_space(self, dev_id, ep):
        if self.gone:
            raise OSError(self.gone, "unplugged")
        ring = self.streams[ep]
        return ring.size - ring.any()

    def host_stream_c_sink(self, dev_id, ep, channels, bits):
        self.calls.append(("c_sink", ep, channels, bits))
        return b"PCMS" + bytes(36)


host = FakeHost()
host.Ring = Ring
sys.modules["_usbhost"] = host

# Other test modules install fakes of their own under these names; this one
# runs the real packages, so it loads them afresh, and holds on to its own.
for _name in [m for m in sys.modules if m == "usb" or m.startswith("usb.")]:
    del sys.modules[_name]
usb = types.ModuleType("usb")
usb.__path__ = [str(ROOT  / "packages" / "usb" / "usb-core" / "usb")]
sys.modules["usb"] = usb
import usb.core  # noqa: E402
import usb.util  # noqa: E402

for _name in [m for m in sys.modules if m == "usbdev" or m.startswith("usbdev.")]:
    del sys.modules[_name]
usbdev = types.ModuleType("usbdev")
usbdev.__path__ = []
usb_host = types.ModuleType("usbdev.host")
usb_host.__path__ = [str(ROOT  / "packages" / "usb" / "usbdev-host-audio" / "usbdev" / "host"),
                     str(ROOT  / "packages" / "usb" / "usbdev-host-video" / "usbdev" / "host")]
usbdev.host = usb_host
sys.modules.update({"usbdev": usbdev, "usbdev.host": usb_host})

from usbdev.host import audio  # noqa: E402
from usbdev.host.audio import Microphone, Speaker  # noqa: E402
from usbdev.host.video import Camera  # noqa: E402

SET_INTERFACE = (0x01, 0x0B)


def device():
    usb.core.stop()
    return usb.core.find()


class TestSpeaker(unittest.TestCase):
    def test_a_2_0_speaker_asks_its_clock_then_streams_paced(self):
        host.reset(_uac2_blob())
        spk = Speaker(device(), rate=48000, channels=2, bits=16)
        self.assertIn((0xA1, 0x02, 0x0100, 0x0402, 98), host.ctrl)     # RANGE of clock 4, itf 2
        host.ctrl.clear()
        spk.start()
        self.assertIn(("claim", 3, 1), host.calls)
        self.assertEqual(host.ctrl[0][:4], SET_INTERFACE + (1, 3))
        self.assertEqual(host.ctrl[1], (0x21, 0x01, 0x0100, 0x0402, (48000).to_bytes(4, "little")))
        (stream,) = [c for c in host.calls if c[0] == "stream"]
        self.assertEqual(stream, ("stream", 0x03, 196, {"rate": 48000, "frame": 4}))
        self.assertIsInstance(host.streams[0x03], Ring)
        self.assertGreaterEqual(spk.capacity(), 8192)

    def test_write_space_queued_and_stats(self):
        host.reset(_uac2_blob())
        spk = Speaker(device(), rate=48000)
        with spk:
            self.assertEqual(spk.write(bytes(1002)), 1000)    # whole frames
            self.assertEqual(spk.queued(), 1000)
            self.assertEqual(spk.space(), spk.capacity() - 1000)
            self.assertEqual(spk.stats(), (10, 1000, 1, 2, 3, 4))
        self.assertEqual(spk.stats(), (10, 1000, 1, 2, 3, 4))   # the last, after stop
        self.assertEqual(spk.capacity(), 0)
        self.assertEqual(spk.queued(), 0)

    def test_an_unplugged_speaker_says_so_and_keeps_the_errno(self):
        host.reset(_uac2_blob())
        spk = Speaker(device(), rate=48000)
        spk.start()
        for errno in (2, 19):                  # ENOENT, then ENODEV
            host.gone = errno
            for call in (spk.space, lambda: spk.write(bytes(4))):
                with self.assertRaises(OSError) as cm:
                    call()
                self.assertEqual(cm.exception.errno, errno)
                self.assertIn("USB speaker was disconnected", str(cm.exception))
        host.gone = 5                          # any other error goes up as it came
        with self.assertRaises(OSError) as cm:
            spk.write(bytes(4))
        self.assertEqual((cm.exception.errno, cm.exception.strerror), (5, "unplugged"))

    def test_stop_parks_the_device_on_alt_0_and_lets_go(self):
        host.reset(_uac2_blob())
        spk = Speaker(device(), rate=48000)
        spk.start()
        host.ctrl.clear()
        spk.stop()
        self.assertIn(("stream_stop", 0x03), host.calls)
        self.assertEqual(host.ctrl[-1][:4], SET_INTERFACE + (0, 3))
        self.assertEqual(host.calls[-1], ("release", 3))
        self.assertNotIn(0x03, host.streams)

    def test_ring_ms_sizes_the_ring(self):
        host.reset(_uac2_blob())
        spk = Speaker(device(), rate=48000, ring_ms=200)
        spk.start()
        self.assertGreaterEqual(spk.capacity(), 48000 * 4 // 5)
        spk.stop()

    def test_a_1_0_device_takes_its_rate_on_the_endpoint(self):
        host.reset(_CODEC)
        spk = Speaker(device(), rate=48000, channels=2, bits=16)
        host.ctrl.clear()
        spk.start()
        ep = spk.stream.endpoint
        self.assertIn((0x22, 0x01, 0x0100, ep, (48000).to_bytes(3, "little")), host.ctrl)
        stream = [c for c in host.calls if c[0] == "stream"][0]
        self.assertEqual(stream[3], {"rate": 48000, "frame": 4})
        spk.stop()

    def test_a_clock_that_refuses_range_leaves_no_rates(self):
        host.reset(_uac2_blob(), ranges=None)
        with self.assertRaises(ValueError):
            Speaker(device(), rate=44100)

    def test_c_sink_starts_the_stream(self):
        host.reset(_uac2_blob())
        spk = Speaker(device(), rate=48000)
        blob = spk.c_sink()
        self.assertTrue(blob.startswith(b"PCMS"))
        self.assertIn(("c_sink", 0x03, 2, 16), host.calls)
        self.assertIn(0x03, host.streams)
        spk.stop()

    def test_a_refused_claim_names_the_fifo_split(self):
        host.reset(_uac2_blob(), refuse_claim=True)
        spk = Speaker(device(), rate=48000)
        with self.assertRaises(OSError) as e:
            spk.start()
        self.assertIn('classes=("uac",)', str(e.exception))

    def test_an_endpoint_too_big_for_the_fifo_says_its_size(self):
        host.reset(_uac2_blob(), refuse_claim="too big")
        spk = Speaker(device(), rate=48000)
        with self.assertRaises(OSError) as e:
            spk.start()
        self.assertEqual(7, e.exception.errno)
        self.assertIn("%d-byte packets" % (spk.stream.max_packet & 0x7FF), str(e.exception))
        self.assertNotIn("classes=", str(e.exception))


    def test_a_hub_with_no_bus_time_left_says_so(self):
        host.reset(_uac2_blob(), refuse_claim="no room")
        spk = Speaker(device(), rate=48000)
        with self.assertRaises(OSError) as e:
            spk.start()
        self.assertEqual(28, e.exception.errno)
        self.assertIn("no bus time left", str(e.exception))
        self.assertNotIn("classes=", str(e.exception))


class TestMicrophone(unittest.TestCase):
    def test_reads_whole_frames_from_the_ring(self):
        host.reset(_CODEC)
        mic = Microphone(device(), rate=48000)
        mic.start()
        ring = host.streams[mic.stream.endpoint]
        self.assertIsInstance(ring, Ring)
        stream = [c for c in host.calls if c[0] == "stream"][0]
        self.assertEqual(stream[3]["rate"], 0)          # capture is not paced
        ring.write(bytes(range(10)) * 10)
        buf = bytearray(64)
        n = mic.read(buf)
        self.assertEqual(n % mic.frame_bytes, 0)
        self.assertEqual(n, 64 - 64 % mic.frame_bytes)
        self.assertEqual(mic.queued(), 100 - n)
        mic.stop()
        self.assertEqual(mic.read(buf), 0)

    def test_a_stereo_only_mic_downmixes_to_mono_when_asked(self):
        host.reset(_uac2_blob(ep=0x83))           # a 2.0 capture stream, stereo only
        mic = Microphone(device(), rate=48000, channels=1)
        self.assertTrue(mic.downmix)
        self.assertEqual((mic.channels, mic.frame_bytes, mic.stream.channels), (1, 2, 2))
        mic.start()
        stream = [c for c in host.calls if c[0] == "stream"][0]
        self.assertEqual(stream[3], {"rate": 0, "frame": 2, "downmix": True})
        ring = host.streams[mic.stream.endpoint]
        ring.write(bytes(range(10)))                # mono frames, as C leaves them
        buf = bytearray(7)
        self.assertEqual(mic.read(buf), 6)         # whole 2-byte frames
        mic.stop()

    def test_stereo_asked_of_a_stereo_mic_is_not_downmixed(self):
        host.reset(_uac2_blob(ep=0x83))
        mic = Microphone(device(), rate=48000, channels=2)
        self.assertFalse(mic.downmix)
        mic.start()
        stream = [c for c in host.calls if c[0] == "stream"][0]
        self.assertNotIn("downmix", stream[3])
        mic.stop()

    def test_feeds_an_audiodev_ring_directly(self):
        host.reset(_CODEC)
        mic = Microphone(device(), rate=48000, bits=16)
        pump = PumpRing()
        mic.start(pump)
        self.assertIs(host.streams[mic.stream.endpoint], pump)
        self.assertEqual(mic.read(bytearray(16)), 0)
        self.assertEqual(mic.queued(), 0)
        mic.stop()


# The USB microphone's feature unit 10 on interface 0, as it answers: unmuted
# or not, 0 to 23.8 dB in 0.1875 dB steps, and at 0 dB.
MIC_FU = 0x0A00


def mic_controls(muted=False, volume=0):
    return {
        (0x81, 0x0100, MIC_FU): bytes([1 if muted else 0]),
        (0x81, 0x0200, MIC_FU): volume.to_bytes(2, "little"),
        (0x82, 0x0200, MIC_FU): (0).to_bytes(2, "little"),
        (0x83, 0x0200, MIC_FU): (6096).to_bytes(2, "little"),
        (0x84, 0x0200, MIC_FU): (48).to_bytes(2, "little"),
    }


class TestGainAndMute(unittest.TestCase):
    def test_a_microphone_that_arrives_muted_is_unmuted_before_it_streams(self):
        host.reset(_USB_MIC, controls=mic_controls(muted=True))
        mic = Microphone(device(), rate=48000)
        host.ctrl.clear()
        mic.start()
        unmute = host.ctrl.index((0x21, 0x01, 0x0100, MIC_FU, b"\x00"))
        self.assertLess(unmute, host.ctrl.index(next(c for c in host.ctrl if c[:2] == SET_INTERFACE)))
        self.assertFalse(mic.mute())
        mic.stop()

    def test_an_unmuted_microphone_is_only_asked(self):
        host.reset(_USB_MIC, controls=mic_controls())
        mic = Microphone(device(), rate=48000)
        host.ctrl.clear()
        mic.start()
        self.assertFalse([c for c in host.ctrl if c[0] == 0x21 and c[3] == MIC_FU])
        mic.stop()

    def test_volume_reads_and_sets_in_db_on_its_steps(self):
        host.reset(_USB_MIC, controls=mic_controls(volume=256))
        mic = Microphone(device(), rate=48000)
        self.assertEqual(mic.volume_range(), (0.0, 23.8125, 0.1875))
        self.assertEqual(mic.volume(), 1.0)
        self.assertEqual(mic.volume(10), 2544 / 256)          # 2560 down to a step
        self.assertEqual(host.ctrl[-2], (0x21, 0x01, 0x0200, MIC_FU, (2544).to_bytes(2, "little")))
        self.assertEqual(mic.volume(40), 23.8125)             # no higher than it goes
        self.assertEqual(mic.volume(-5), 0.0)
        mic.mute(True)
        self.assertTrue(mic.mute())

    def test_without_a_control_it_says_so(self):
        host.reset(_CODEC)
        mic = Microphone(device(), rate=48000)
        self.assertIsNone(mic.volume_range())
        with self.assertRaises(OSError) as raised:
            mic.volume(3)
        self.assertEqual(raised.exception.errno, 95)
        with self.assertRaises(OSError):
            mic.mute(False)
        mic.start()                                             # records as it is
        self.assertIn(mic.stream.endpoint, host.streams)
        mic.stop()

    def test_a_speaker_sets_each_side_without_a_master_volume(self):
        host.reset(_CODEC, controls={
            (0x81, 0x0201, 0x0300): (0).to_bytes(2, "little"),
            (0x81, 0x0202, 0x0300): (0).to_bytes(2, "little"),
            (0x82, 0x0201, 0x0300): (-0x2000 & 0xFFFF).to_bytes(2, "little"),
            (0x83, 0x0201, 0x0300): (0).to_bytes(2, "little"),
            (0x84, 0x0201, 0x0300): (256).to_bytes(2, "little"),
        })
        spk = Speaker(device(), rate=48000)
        self.assertEqual(spk.volume_range(), (-32.0, 0.0, 1.0))
        host.ctrl.clear()
        self.assertEqual(spk.volume(-6), -6.0)
        sets = [c for c in host.ctrl if c[0] == 0x21]
        self.assertEqual([c[2] for c in sets], [0x0201, 0x0202])
        self.assertEqual(sets[0][4], (-6 * 256 & 0xFFFF).to_bytes(2, "little"))

    def test_2_0_asks_cur_and_range(self):
        unit = 0x0502                                           # unit 5 on interface 2
        rng = (1).to_bytes(2, "little") + b"".join((v & 0xFFFF).to_bytes(2, "little") for v in (-0x3000, 0, 0x80))
        host.reset(_uac2_blob(feature=0x0F), controls={
            (0x01, 0x0200, unit): (-0x600 & 0xFFFF).to_bytes(2, "little"),
            (0x02, 0x0200, unit): rng,
            (0x01, 0x0100, unit): b"\x00",
        })
        spk = Speaker(device(), rate=48000)
        self.assertEqual(spk.volume_range(), (-48.0, 0.0, 0.5))
        self.assertEqual(spk.volume(), -6.0)
        self.assertEqual(spk.volume(-12.25), -12.5)
        self.assertEqual(host.ctrl[-2][:4], (0x21, 0x01, 0x0200, unit))
        self.assertFalse(spk.mute())


def _usb_mic_rates(*rates):
    # The USB microphone offering *rates* (two of them) in place of its 48 and 44.1 kHz.
    return _USB_MIC.replace(bytes.fromhex("0e2402010102100280bb0044ac00"),
                            bytes.fromhex("0e24020101021002") + b"".join(r.to_bytes(3, "little") for r in rates))


def _pcm16(*values):
    return b"".join((v & 0xFFFF).to_bytes(2, "little") for v in values)


def _values(buf):
    return [int.from_bytes(buf[i:i + 2], "little", signed=True) for i in range(0, len(buf), 2)]


class TestRatesTheMicDoesntOffer(unittest.TestCase):
    def test_16_khz_from_a_48_khz_mic_averages_each_three(self):
        host.reset(_USB_MIC)
        mic = Microphone(device(), rate=16000, channels=1, bits=16)
        self.assertEqual((mic.rate, mic.stream_rate, mic.converts), (16000, 48000, True))
        mic.start()
        self.assertIn((0x22, 0x01, 0x0100, mic.stream.endpoint, (48000).to_bytes(3, "little")), host.ctrl)
        ring = host.streams[mic.stream.endpoint]
        ring.write(_pcm16(3, 6, 9, -1, -2, -4, 100, 200, 300, 7))     # three runs and a frame
        self.assertEqual(mic.queued(), 6)
        buf = bytearray(8)
        self.assertEqual(mic.read(buf), 6)
        self.assertEqual(_values(buf[:6]), [6, -3, 200])               # -7 / 3 rounds down
        ring.write(_pcm16(8, 9))                                        # the odd frame's run, finished
        self.assertEqual(mic.read(buf), 2)
        self.assertEqual(_values(buf[:2]), [8])
        mic.stop()

    def test_a_short_buffer_takes_whole_frames_only(self):
        host.reset(_USB_MIC)
        mic = Microphone(device(), rate=16000, channels=1, bits=16)
        mic.start()
        host.streams[mic.stream.endpoint].write(_pcm16(*range(12)))
        buf = bytearray(3)
        self.assertEqual(mic.read(buf), 2)
        self.assertEqual(_values(buf[:2]), [1])
        mic.stop()

    def test_16_khz_from_a_44_1_khz_mic_averages_uneven_spans(self):
        host.reset(_usb_mic_rates(44100, 44100))
        mic = Microphone(device(), rate=16000, channels=1, bits=16)
        self.assertEqual((mic.stream_rate, mic.converts), (44100, True))
        mic.start()
        host.streams[mic.stream.endpoint].write(_pcm16(*([-1000] * 441)))   # 10 ms
        buf = bytearray(400)
        self.assertEqual(mic.read(buf), 320)                           # 160 frames: 10 ms at 16 kHz
        self.assertEqual(set(_values(buf[:320])), {-1000})
        mic.stop()

    def test_stereo_keeps_each_channel_apart(self):
        host.reset(_uac2_blob(ep=0x83))                              # 48 kHz stereo only
        mic = Microphone(device(), rate=24000, channels=2)
        self.assertEqual((mic.stream_rate, mic.downmix, mic.channels), (48000, False, 2))
        mic.start()
        host.streams[mic.stream.endpoint].write(_pcm16(10, -10, 20, -20))
        buf = bytearray(4)
        self.assertEqual(mic.read(buf), 4)
        self.assertEqual(_values(buf), [15, -15])
        mic.stop()

    def test_mono_from_a_stereo_mic_is_mixed_down_in_c_then_averaged(self):
        host.reset(_uac2_blob(ep=0x83))
        mic = Microphone(device(), rate=16000, channels=1)
        self.assertEqual((mic.stream_rate, mic.downmix, mic.frame_bytes), (48000, True, 2))
        mic.start()
        stream = [c for c in host.calls if c[0] == "stream"][0]
        self.assertEqual(stream[3], {"rate": 0, "frame": 2, "downmix": True})
        mic.stop()

    def test_the_ring_holds_ring_ms_at_the_mic_s_own_rate(self):
        host.reset(_USB_MIC)
        mic = Microphone(device(), rate=16000, channels=1, bits=16, ring_ms=1000)
        self.assertEqual(mic._ring_bytes, 48000 * 2)

    def test_a_mic_with_no_16_bit_stream_still_says_what_it_offers(self):
        host.reset(_uac2_blob(ep=0x83, bits=24))
        with self.assertRaises(ValueError) as raised:
            Microphone(device(), rate=16000, channels=1)
        self.assertIn("24bit", str(raised.exception))

    def test_an_audiodev_ring_needs_the_mic_s_own_rate(self):
        host.reset(_USB_MIC)
        mic = Microphone(device(), rate=16000, channels=1, bits=16)
        with self.assertRaisesRegex(ValueError, "audiodev.pump.Ring"):
            mic.start(PumpRing())

    def test_pcm_in_reports_the_rate_asked_for(self):
        from audiodev import AudioFormat

        host.reset(_usb_mic_rates(48000, 48000))
        pcm = audio.pcm_in(AudioFormat(16000, 1, 16), dev=device())
        self.assertEqual((pcm.format.rate, pcm.microphone.stream_rate), (16000, 48000))


class TestRatesTheSpeakerDoesntTake(unittest.TestCase):
    def test_22050_mono_on_a_stereo_speaker_plays_at_44_1_khz_on_both_sides(self):
        host.reset(_uac2_blob(), ranges=(44100, 44100, 0, 48000, 48000, 0))
        spk = Speaker(device(), rate=22050, channels=1, bits=16)
        self.assertEqual((spk.rate, spk.channels, spk.stream_rate, spk.converts), (22050, 1, 44100, True))
        spk.start()
        (stream,) = [c for c in host.calls if c[0] == "stream"]
        self.assertEqual(stream[3], {"rate": 44100, "frame": 4})
        self.assertIn((0x21, 0x01, 0x0100, 0x0402, (44100).to_bytes(4, "little")), host.ctrl)
        self.assertEqual(spk.write(_pcm16(100, 200, -300) + b"x"), 6)    # whole frames
        # Each frame, and one on the line halfway from the frame before it.
        self.assertEqual(_values(host.streams[0x03].data),
                         [0, 0, 50, 50, 100, 100, 150, 150, 200, 200, -50, -50])
        self.assertEqual(spk.queued(), 6)
        spk.stop()

    def test_space_and_a_full_ring_count_what_the_caller_writes(self):
        host.reset(_uac2_blob(), ranges=(48000, 48000, 0))
        spk = Speaker(device(), rate=24000, channels=2, bits=16)
        spk.start()
        room = host.streams[0x03].size
        self.assertEqual(spk.space(), room // 2)                      # half the frames, the same size
        took = spk.write(bytes(room))
        self.assertEqual(took, room // 2)
        self.assertEqual(host.streams[0x03].any(), room)
        self.assertEqual(spk.write(bytes(8)), 0)
        spk.stop()

    def test_a_rate_with_no_multiple_goes_up_to_the_next(self):
        host.reset(_uac2_blob(), ranges=(48000, 48000, 0))
        spk = Speaker(device(), rate=22050, channels=1, bits=16, ring_ms=200)
        self.assertEqual(spk.stream_rate, 48000)
        spk.start()
        took = spk.write(_pcm16(*([1000] * 2205)))                     # 100 ms
        self.assertEqual(took, 4410)
        played = _values(host.streams[0x03].data)
        self.assertEqual(len(played), 2 * 4800)                       # 100 ms at 48 kHz, stereo
        self.assertEqual(set(played[8:]), {1000})                     # after the first frame's ramp
        spk.stop()

    def test_the_audio_pump_isnt_used_on_a_converted_stream(self):
        from audiodev import AudioFormat

        host.reset(_uac2_blob(), ranges=(44100, 44100, 0))
        spk = Speaker(device(), rate=22050, channels=1, bits=16)
        with self.assertRaises(ValueError):
            spk.c_sink()
        saved = sys.modules.get("audiocore")
        sys.modules["audiocore"] = types.ModuleType("audiocore")
        try:
            converted = audio.audio_out(AudioFormat(22050, 1, 16), dev=device())
            as_it_is = audio.audio_out(AudioFormat(44100, 2, 16), dev=device())
        finally:
            if saved is None:
                del sys.modules["audiocore"]
            else:
                sys.modules["audiocore"] = saved
        self.assertEqual(converted.format.rate, 22050)
        self.assertFalse(converted._want_pump)
        self.assertTrue(as_it_is._want_pump)


class Clock:
    """ticks_ms that moves on each sleep, so a wait with a deadline ends."""

    def __init__(self, mod):
        self.mod, self.now = mod, 0
        self.saved = (mod.time.ticks_ms, mod.time.sleep_ms)

    def __enter__(self):
        self.mod.time.ticks_ms = lambda: self.now
        self.mod.time.sleep_ms = self.sleep
        return self

    def sleep(self, ms):
        self.now += ms

    def __exit__(self, *exc):
        self.mod.time.ticks_ms, self.mod.time.sleep_ms = self.saved


class TestAudiodev(unittest.TestCase):
    """pcm_out(), pcm_in() and audio_out(): the devices as audiodev outputs
    and inputs."""

    def speaker(self, **kw):
        from audiodev import AudioFormat

        host.reset(_uac2_blob())
        return audio.pcm_out(AudioFormat(48000, 2, 16), dev=device(), **kw)

    def test_a_speaker_is_a_pcm_output_in_the_format_asked(self):
        from audiodev import PCMOutput

        out = self.speaker()
        self.assertIsInstance(out, PCMOutput)
        self.assertEqual((out.format.rate, out.format.channels, out.format.bits), (48000, 2, 16))
        self.assertEqual(out.speaker.stream.endpoint, 0x03)
        self.assertNotIn(0x03, host.streams)           # nothing streams until it opens

    def test_pump_counts_the_speakers_padded_packets(self):
        out = self.speaker()
        out.open()
        self.addCleanup(out.close)
        self.assertEqual(out.stats(), (10, 1000, 1, 2, 3, 4))
        self.assertEqual(out.c_sink_starved_packets(), 2)

    def test_write_opens_the_stream_and_close_parks_it(self):
        out = self.speaker()
        pcm = (1000).to_bytes(2, "little", signed=True) * 200
        self.assertEqual(out.write(pcm), 400)
        self.assertIn(0x03, host.streams)
        self.assertEqual(bytes(host.streams[0x03].data), pcm)
        self.assertEqual(out.queued_size(), 400)
        self.assertTrue(out.is_active())
        self.assertEqual(out.space(), out.capacity() - 400)
        host.ctrl.clear()
        out.close()
        self.assertNotIn(0x03, host.streams)
        self.assertEqual(host.ctrl[-1][:4], SET_INTERFACE + (0, 3))
        self.assertEqual((out.queued_size(), out.space()), (0, 0))

    def test_volume_is_applied_in_software(self):
        out = self.speaker()
        out.set_volume(50)
        out.write((1000).to_bytes(2, "little", signed=True) * 2)
        got = bytes(host.streams[0x03].data)
        self.assertEqual(int.from_bytes(got[:2], "little", signed=True), 500)
        out.mute()
        host.streams[0x03].data.clear()
        out.write((1000).to_bytes(2, "little", signed=True) * 2)
        self.assertEqual(bytes(host.streams[0x03].data), bytes(4))
        out.close()

    def test_try_write_takes_what_fits_and_never_waits(self):
        out = self.speaker(ring_ms=10)
        out.open()
        room = out.space()
        self.assertEqual(out.try_write(bytes(room + 400)), room)
        self.assertEqual(out.try_write(bytes(400)), 0)
        out.close()

    def test_a_ring_that_stays_full_is_a_stopped_stream(self):
        from usbdev.host import _pcm

        out = self.speaker(ring_ms=10)
        out.open()
        out.try_write(bytes(out.space()))
        with Clock(_pcm) as clock, self.assertRaises(OSError):
            out.write(bytes(400))
        self.assertGreaterEqual(clock.now, _pcm._FULL_WAIT_MS)
        out.close()

    def test_without_a_device_it_starts_the_host_for_audio_and_finds_one(self):
        from audiodev import AudioFormat

        host.reset(_uac2_blob())
        usb.core.stop()
        out = audio.pcm_out(AudioFormat(48000, 2, 16))
        self.assertEqual(host.calls[0], ("start", ("uac", "other")))
        self.assertEqual(out.speaker.dev.idVendor, 0x08BB)

    def test_no_speaker_raises_after_the_wait(self):
        host.reset(_uac2_blob(ep=0x83))             # a microphone only
        usb.core.stop()
        with Clock(audio) as clock, self.assertRaises(OSError) as e:
            audio.pcm_out(wait_ms=300)
        self.assertIn("no USB speaker", str(e.exception))
        self.assertGreaterEqual(clock.now, 300)

    def test_a_microphone_is_a_pcm_input_mixed_to_mono_when_asked(self):
        from audiodev import AudioFormat, PCMInput

        host.reset(_uac2_blob(ep=0x83))
        mic = audio.pcm_in(AudioFormat(48000, 1, 16), dev=device())
        self.assertIsInstance(mic, PCMInput)
        self.assertTrue(mic.microphone.downmix)
        self.assertEqual((mic.format.channels, mic.format.frame_size), (1, 2))
        self.assertEqual(mic.available(), 0)
        buf = bytearray(8)
        self.assertEqual(mic.readinto(buf), 0)           # opened, nothing yet
        ring = host.streams[0x83]
        ring.write((800).to_bytes(2, "little", signed=True) * 3)
        self.assertEqual(mic.available(), 6)
        mic.set_gain(50)
        self.assertEqual(mic.readinto(buf), 6)
        self.assertEqual(int.from_bytes(buf[:2], "little", signed=True), 400)
        mic.close()
        self.assertNotIn(0x83, host.streams)
        self.assertEqual(mic.available(), 0)

    def test_an_unplugged_speaker_fails_the_write_loudly(self):
        out = self.speaker()
        out.write(bytes(400))
        host.gone = 2
        for call in (lambda: out.write(bytes(400)), lambda: out.try_write(bytes(400)), out.space):
            with self.assertRaises(OSError) as cm:
                call()
            self.assertEqual(cm.exception.errno, 2)
            self.assertIn("USB speaker was disconnected", str(cm.exception))
        host.gone = None
        out.close()

    def test_audio_out_wraps_the_speaker_in_a_player(self):
        fake = types.ModuleType("audiocore")
        saved = sys.modules.get("audiocore")
        sys.modules["audiocore"] = fake
        try:
            from audiodev.sample_out import AudioOut

            host.reset(_uac2_blob())
            out = audio.audio_out(dev=device())
            host.reset(_uac2_blob())
            off_pump = audio.audio_out(dev=device(), pump=False)
            host.reset(_uac2_blob())
            buffered = audio.audio_out(dev=device(), latency="buffered")
            host.reset(_uac2_blob())
            with self.assertRaises(ValueError):
                audio.audio_out(dev=device(), latency="lo")
        finally:
            if saved is None:
                del sys.modules["audiocore"]
            else:
                sys.modules["audiocore"] = saved
        self.assertIsInstance(out, AudioOut)
        self.assertEqual(out.format.rate, 48000)
        # The pump plays to the speaker where the firmware's can; pump=False keeps it off.
        self.assertTrue(out._want_pump)
        self.assertFalse(off_pump._want_pump)
        self.assertEqual(out.transport.speaker.dev.idVendor, 0x08BB)
        # Off the pump, the default keeps 80 ms queued, for an instrument.
        self.assertEqual(out.chunk_ms * out._lookahead_chunks, 80)
        # "buffered" queues past a collection, and its ring holds that and the catch-up.
        self.assertGreaterEqual(buffered.chunk_ms * buffered._lookahead_chunks, 300)
        self.assertGreaterEqual(buffered.transport.speaker._ring_bytes,
                                buffered.format.rate * 4 * 600 // 1000)


class TestCamera(unittest.TestCase):
    def camera(self, **kw):
        host.reset(_C920E)
        return Camera(device(), **kw)

    def test_negotiates_probe_get_commit(self):
        cam = self.camera(max_size=(320, 240), encoding="mjpeg")
        probes = [c for c in host.ctrl if c[2] in (0x0100, 0x0200)]
        set_probe, get_probe, commit = probes[:3]
        self.assertEqual(set_probe[:3], (0x21, 0x01, 0x0100))
        self.assertEqual(set_probe[4][2:4], bytes((cam._fmt.index, set_probe[4][3])))
        self.assertEqual(get_probe[:3], (0xA1, 0x81, 0x0100))
        self.assertEqual(commit[:3], (0x21, 0x01, 0x0200))
        self.assertEqual(commit[4][22:26], (944).to_bytes(4, "little"))  # the answer, verbatim
        self.assertEqual((cam.encoding, cam.width, cam.height), ("mjpeg", 320, 240))
        self.assertEqual(cam.payload, 944)
        self.assertEqual(cam.frame_bytes, 320 * 240 * 2)

    def test_encoding_matches_whatever_its_case(self):
        cam = self.camera(max_size=(320, 240), encoding="yuy2")
        self.assertEqual(cam.encoding.lower(), "yuy2")
        cam = self.camera(max_size=(320, 240), encoding="YUY2")
        self.assertEqual(cam.encoding.lower(), "yuy2")

    def test_in_limit_skips_modes_too_big_for_the_fifo(self):
        host.reset(_C920E, probe_payload=640)
        with self.assertRaises(ValueError) as e:
            Camera(device(), max_size=(320, 240), in_limit=600)
        self.assertIn("640-byte packets, over in_limit=600", str(e.exception))

    def test_mjpeg_the_host_cannot_carry_in_full_streams_on_the_largest_single_alt(self):
        # A camera reserves for its worst MJPEG frame: 2688 bytes a microframe
        # is three transactions, which the host does not take. It streams on
        # the largest one-transaction alternate setting, and says so.
        host.reset(_C920E, probe_payload=2688)
        cam = Camera(device(), encoding="mjpeg", max_size=(320, 240))
        self.assertEqual((cam._alt.max_packet, cam._alt.per_frame), (944, 1))
        self.assertTrue(cam.best_effort)
        cam.start()
        stream = [c for c in host.calls if c[0] == "stream"][0]
        self.assertEqual(stream[2], 944)
        cam.stop()

    def test_a_mode_that_fits_is_not_best_effort(self):
        cam = self.camera(max_size=(320, 240), encoding="mjpeg")
        self.assertFalse(cam.best_effort)

    def test_uncompressed_the_host_cannot_carry_is_refused(self):
        # Uncompressed bandwidth is what the camera says it is: no best effort.
        host.reset(_C920E, probe_payload=2688)
        with self.assertRaises(ValueError):
            Camera(device(), encoding="yuy2", max_size=(320, 240))

    def test_in_limit_still_skips_a_mode_over_it_instead_of_best_effort(self):
        host.reset(_C920E, probe_payload=2688)
        with self.assertRaises(ValueError):
            Camera(device(), encoding="mjpeg", max_size=(320, 240), in_limit=1024)

    def test_hold_frame_rate_turns_off_exposure_priority(self):
        cam = self.camera(max_size=(320, 240))
        host.ctrl.clear()
        self.assertTrue(cam.hold_frame_rate())
        # The camera terminal is entity 1 on video control interface 0.
        self.assertEqual(host.ctrl, [(0x21, 0x01, 0x0300, 0x0100, b"\x00")])
        host.ctrl.clear()
        self.assertTrue(cam.hold_frame_rate(False))
        self.assertEqual(host.ctrl[0][4], b"\x01")

    def test_start_claims_the_alt_and_opens_a_video_stream(self):
        cam = self.camera(max_size=(320, 240))
        host.ctrl.clear()
        cam.start()
        a = cam._alt
        self.assertIn(("claim", cam._fmt.interface, a.alt), host.calls)
        # start() first lets go of a stream an earlier program left open (alt 0).
        self.assertEqual(host.ctrl[0][:4], SET_INTERFACE + (0, cam._fmt.interface))
        self.assertEqual(host.ctrl[-1][:4], SET_INTERFACE + (a.alt, cam._fmt.interface))
        stream = [c for c in host.calls if c[0] == "stream"][0]
        self.assertEqual(stream, ("stream", a.endpoint, a.max_packet,
                                  {"video": True, "max_frame": cam.frame_bytes}))
        self.assertGreaterEqual(host.streams[a.endpoint].size, 2 * (cam.frame_bytes + 4))
        cam.stop()

    def test_every_start_commits_the_mode_again_before_the_alt(self):
        # A camera parked on alt 0 after streaming forgets its COMMIT, and
        # restarted without one sends only empty packets.
        cam = self.camera(max_size=(320, 240))
        made = [c for c in host.ctrl if c[2] == 0x0200][-1]
        for _ in range(2):
            host.ctrl.clear()
            cam.start()
            commits = [i for i, c in enumerate(host.ctrl) if c[:3] == (0x21, 0x01, 0x0200)]
            self.assertEqual(len(commits), 1)
            self.assertEqual(host.ctrl[commits[0]], made)
            # After the park on alt 0, before the streaming alt.
            self.assertEqual(host.ctrl[0][:4], SET_INTERFACE + (0, cam._fmt.interface))
            self.assertLess(commits[0], len(host.ctrl) - 1)
            self.assertEqual(host.ctrl[-1][:4], SET_INTERFACE + (cam._alt.alt, cam._fmt.interface))
            cam.stop()

    def test_read_gives_the_newest_whole_frame(self):
        cam = self.camera(max_size=(320, 240))
        buf = bytearray(16)
        self.assertEqual(cam.read(buf), 0)          # not started
        cam.start()
        ring = host.streams[cam._alt.endpoint]
        self.assertEqual(cam.read(buf), 0)
        ring.put_frame(b"old frame")
        ring.put_frame(b"newest")
        self.assertEqual(cam.read(buf), 6)
        self.assertEqual(bytes(buf[:6]), b"newest")
        self.assertEqual(ring.any(), 0)
        # A frame bigger than the buffer is skipped whole, not cut.
        ring.put_frame(b"ok")
        ring.put_frame(b"x" * 600)
        self.assertEqual(cam.read(buf), 2)
        self.assertEqual(bytes(buf[:2]), b"ok")
        self.assertEqual(ring.any(), 0)
        cam.stop()

    def test_stats_keep_stage_1s_order(self):
        cam = self.camera(max_size=(320, 240))
        cam.start()
        # C's (packets, bytes, dropped, starved, errors, empty, frames, torn, big)
        self.assertEqual(cam.stats(), (5, 10, 1000, 1, 6, 7, 3, 4))
        cam.stop()
        self.assertEqual(cam.stats(), (5, 10, 1000, 1, 6, 7, 3, 4))
        self.assertIn(("stream_stop", cam._alt.endpoint), host.calls)
        self.assertEqual(host.ctrl[-1][:4], SET_INTERFACE + (0, cam._fmt.interface))


class TestCoreForPolling(unittest.TestCase):
    """What a no-allocation loop needs from usb.core: a read that answers 0
    on nothing, a descriptor not re-read each call, and the host's state."""

    def setUp(self):
        host.reset(_CODEC)
        self.dev = device()
        self.ep = Microphone(self.dev).stream.endpoint   # any IN endpoint of the device

    def test_raise_on_timeout_false_returns_0_and_keeps_the_transfer(self):
        buf = bytearray(8)
        self.assertEqual(self.dev.read(self.ep, buf, timeout=1, raise_on_timeout=False), 0)
        self.assertEqual(host.calls[-1], ("xfer", self.ep, 1, False))
        host.report = b"\x01\x02"
        self.assertEqual(self.dev.read(self.ep, buf, timeout=1, raise_on_timeout=False), 2)

    def test_a_negative_timeout_polls_without_waiting(self):
        buf = bytearray(8)
        self.assertEqual(self.dev.read(self.ep, buf, timeout=-1, raise_on_timeout=False), 0)
        self.assertEqual(host.calls[-1], ("poll", self.ep))
        host.report = b"\x01\x02"
        self.assertEqual(self.dev.read(self.ep, buf, timeout=-1, raise_on_timeout=False), 2)
        self.assertEqual(buf[:2], b"\x01\x02")

    def test_a_negative_timeout_on_an_older_firmware_waits_1_ms(self):
        del host.host_poll
        self.assertEqual(self.dev.read(self.ep, bytearray(8), timeout=-1, raise_on_timeout=False), 0)
        self.assertEqual(host.calls[-1], ("xfer", self.ep, 1, False))

    def test_a_negative_timeout_that_would_raise_is_refused(self):
        with self.assertRaises(ValueError):
            self.dev.read(self.ep, bytearray(8), timeout=-1)

    def test_the_default_still_raises(self):
        with self.assertRaises(usb.core.USBTimeoutError):
            self.dev.read(self.ep, bytearray(8), timeout=5)

    def test_a_read_without_a_timeout_waits_through_quarter_seconds(self):
        host.replies = [None, None, b"\x05\x06\x07"]
        buf = bytearray(8)
        self.assertEqual(self.dev.read(self.ep, buf), 3)
        self.assertEqual(buf[:3], b"\x05\x06\x07")
        steps = [c for c in host.calls if c[0] == "xfer"]
        self.assertEqual(steps, [("xfer", self.ep, 250, True)] * 3)

    def test_a_zero_length_packet_ends_a_read_without_a_timeout(self):
        # The host raises on a timeout and leaves the transfer armed, so a
        # zero-length packet is told apart from "nothing yet" and returned.
        host.replies = [None, b"", b"\x01"]
        self.assertEqual(self.dev.read(self.ep, bytearray(8)), 0)
        self.assertEqual(host.replies, [b"\x01"])

    def test_the_descriptor_is_read_once_not_per_read(self):
        buf = bytearray(8)
        self.dev.read(self.ep, buf, timeout=1, raise_on_timeout=False)
        before = host.desc_reads
        for _ in range(20):
            self.dev.read(self.ep, buf, timeout=1, raise_on_timeout=False)
        self.assertEqual(host.desc_reads, before)

    def test_running_and_stats(self):
        self.assertTrue(usb.core.running())
        st = usb.core.stats()
        self.assertEqual((st["running"], st["attaches"], st["detaches"], st["devices"]), (True, 3, 1, 1))
        usb.core.stop()
        self.assertFalse(usb.core.running())
        self.assertFalse(usb.core.stats()["running"])


if __name__ == "__main__":
    unittest.main()
