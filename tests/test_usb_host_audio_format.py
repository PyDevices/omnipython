# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""usbdev.host.audio must open a 16-bit stream when no format is given and the
device has one, since audiodev's formats are 8, 16 or 32 bits.

The descriptor is a USB-C hub's audio function (001f:0b21, "AB13X USB
Audio"), USB Audio 2.0: its speaker offers 24-bit (alt 1) and 16-bit (alt 2) stereo, its
microphone 16-bit (alt 1) and 24-bit (alt 2) mono, all at 44.1 and 48 kHz.
"""

import importlib.util
import pathlib
import sys
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]

_usbhost = types.ModuleType("_usbhost")
_usbhost.Ring = bytearray
sys.modules["_usbhost"] = _usbhost
# Other test modules install their own usb packages under these names.
for _name in [m for m in sys.modules if m == "usb" or m.startswith("usb.")]:
    del sys.modules[_name]
usb = types.ModuleType("usb")
usb.__path__ = []
sys.modules["usb"] = usb
for _name in [m for m in sys.modules if m == "usbdev" or m.startswith("usbdev.")]:
    del sys.modules[_name]
usbdev = types.ModuleType("usbdev")
usbdev.__path__ = []
usbdev_host = types.ModuleType("usbdev.host")
usbdev_host.__path__ = [str(ROOT / "packages" / "usb" / "usbdev-host-audio" / "usbdev" / "host")]
usbdev.host = usbdev_host
sys.modules.update({"usbdev": usbdev, "usbdev.host": usbdev_host})

from usbdev.host import audio  # noqa: E402

HUB = bytes.fromhex(
    "0902a701050100a096080b000301002000090400000001012000092401000204"
    "91000011240201010100090203000000000000001224060208030000000c0000"
    "000c000000000c2403030204040209000000112402040204030a010400000000"
    "0000000e24060504030000000c000000000c240306010100050a0000000e2406"
    "0704030000000c000000001024040802010702030000000000000008240a0907"
    "07000008240a0a07070000090401000001022004090401010101022004102401"
    "010501010000000203000000000624020103180705030d200101082501000001"
    "6400090401020101022004102401010501010000000203000000000624020102"
    "100705030dc00001082501000001640009040200000102200509040201010102"
    "2005102401060501010000000104000000000624020102100705830d60000108"
    "2501000001640009040202010102200510240106050101000000010400000000"
    "0624020103180705830d90000108250100000164000904030001030000000921"
    "1101000122380007058103400001090404000103000000092111010001222a00"
    "07058203400001"
)


class Dev:
    _id = 1

    def __init__(self, blob):
        self.blob = blob

    def configuration_descriptor(self):
        return self.blob

    def ctrl_transfer(self, request_type, request, value, index, buf, timeout):
        # A USB Audio 2.0 clock's RANGE answer: 44.1 and 48 kHz.
        answer = (2).to_bytes(2, "little")
        for rate in (44100, 48000):
            answer += rate.to_bytes(4, "little") * 2 + bytes(4)
        buf[:len(answer)] = answer
        return len(answer)


class DefaultFormatTests(unittest.TestCase):
    def test_a_speaker_whose_best_offer_is_24_bit_opens_at_16(self):
        self.assertEqual(audio._format(None, audio.Speaker, Dev(HUB)), {"bits": 16})

    def test_a_microphone_with_a_16_bit_stream_opens_at_16(self):
        self.assertEqual(audio._format(None, audio.Microphone, Dev(HUB)), {"bits": 16})

    def test_the_16_bit_stream_is_the_one_chosen(self):
        found = audio._streams(Dev(HUB))
        s = audio._uac.choose(found, audio.Speaker._direction, None, None, 16)
        self.assertEqual((s.bits, s.channels), (16, 2))

    def test_a_device_with_no_16_bit_stream_keeps_its_best_offer(self):
        streams = audio._streams
        try:
            audio._streams = lambda dev: [s for s in streams(dev) if s.bits != 16]
            self.assertEqual(audio._format(None, audio.Speaker, Dev(HUB)), {})
        finally:
            audio._streams = streams

    def test_a_format_given_is_used_as_it_is(self):
        fmt = types.SimpleNamespace(rate=44100, channels=2, bits=16)
        self.assertEqual(audio._format(fmt, audio.Speaker, Dev(HUB)), {"rate": 44100, "channels": 2, "bits": 16})


# USB Audio 1.0 adapter with a single 48 kHz stereo microphone on 0x83.
ADAPTER = bytes.fromhex(
    "0902eb0004010080320904000000010100000a2401000155000201020c240201"
    "01010002030000000d2404060205050203000000000a24060201010102020009"
    "24030301030002000c24020401020002030000000a2406050401030000000924"
    "0306010100050009040100000102000009040101010102000007240101010100"
    "0e24020102021002401f0080bb000905030d8001010000072501010101000904"
    "02000001020000090402010101020000072401060101000b2402010202100180"
    "bb000905830dd000010000072501010000000904030001030000000921010200"
    "0122360007058203100001"
)


class MicrophoneStartTests(unittest.TestCase):
    def setUp(self):
        dev = Dev(ADAPTER)
        dev.idVendor, dev.idProduct = 0x1620, 0x0B21
        self.events = []
        dev.set_interface_altsetting = lambda i, alt: self.events.append(("alt", i, alt))
        dev._release = lambda i: self.events.append(("release", i))

        def control(bm, req, value, index, data, timeout):
            self.events.append(("control", bm, req, value, index, bytes(data)))
            return len(data)

        def stream(device, ep, ring, *args, **kw):
            self.events.append(("stop" if ring is None else "start", ep))

        dev.ctrl_transfer = control
        self.dev = dev
        self.stats = (8, 1536, 0, 0, 0, 0)
        host = types.SimpleNamespace(host_stream=stream, host_stream_stats=lambda *a: self.stats)
        timer = types.SimpleNamespace(sleep_ms=lambda ms: self.events.append(("wait", ms)))
        patch = mock.patch.multiple(audio, _usbhost=host, time=timer)
        patch.start()
        self.addCleanup(patch.stop)

    def test_waits_after_setting_rate_before_the_first_transfer(self):
        mic = audio.Microphone(self.dev)
        mic.start()
        self.assertEqual(self.events[:5], [
            ("control", 0xa1, 0x81, 0x100, 0x500, bytes(1)),
            ("alt", 2, 1),
            ("control", 0x22, 1, 0x100, 0x83, bytes((128, 187, 0))),
            ("wait", 15),
            ("start", 0x83),
        ])
        mic.stop()

    def test_empty_packets_fail_and_release_the_interface_without_retry(self):
        self.stats = (0, 0, 0, 0, 0, 64)
        mic = audio.Microphone(self.dev)
        with self.assertRaisesRegex(OSError, "no audio data"):
            mic.start()
        self.assertEqual(self.events.count(("start", 0x83)), 1)
        self.assertEqual(self.events[-3:], [("stop", 0x83), ("alt", 2, 0), ("release", 2)])

    def test_other_devices_start_immediately(self):
        self.dev.idVendor = 1
        mic = audio.Microphone(self.dev)
        mic.start()
        self.assertFalse(any(e[0] == "wait" for e in self.events))
        mic.stop()


class ConverterFallbackTests(unittest.TestCase):
    def test_python_converter_when_viper_runs_out_of_memory(self):
        # Compiling the viper converter needs executable internal RAM, which
        # Bluetooth Classic can use up: the import must still succeed.
        path = pathlib.Path(audio.__file__)
        spec = importlib.util.spec_from_file_location("usbdev.host._audio_oom", path)
        fresh = importlib.util.module_from_spec(spec)

        real_exec = exec

        def no_room(source, *args):
            # The import system runs the module's code object through exec
            # too: only the converter's source text runs out of room.
            if isinstance(source, str):
                raise MemoryError("memory allocation failed, allocating 1624 bytes")
            return real_exec(source, *args)

        with mock.patch("builtins.exec", no_room):
            spec.loader.exec_module(fresh)
        self.assertIs(fresh._convert, fresh._convert_py)


if __name__ == "__main__":
    unittest.main()
