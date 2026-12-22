# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""usbdev.device.endpoints against a stand-in USB device port, runnable on MicroPython and CPython.

    python tests/usb_device_endpoints_checks.py        # from the repo root, or
    micropython tests/usb_device_endpoints_checks.py

The port, usb_hid, the shared files, the drive, the network function, the webcam and the sound card are stand-ins that
record what they were asked, so the checks see which interfaces the port
runs as roles are chosen and let go. test_usb_device_endpoints.py runs this
under both interpreters.
"""

import asyncio
import os
import sys

_root = os.getcwd()
sys.path.insert(0, _root + "/packages/endpointkit")
sys.path.insert(0, _root + "/packages/midiports")
sys.path.insert(0, _root + "/lib")

import endpointkit  # noqa: E402
import multimer  # noqa: E402

FAILS = []


def check(cond, what):
    if cond:
        print("ok   ", what)
    else:
        FAILS.append(what)
        print("FAIL ", what)


# -- stand-ins --------------------------------------------------------------------


class Itf:
    def __init__(self, name):
        self.name = name
        self.opened = False

    def is_open(self):
        return self.opened

    def on_reset(self):
        self.opened = False

    def __repr__(self):
        return "<%s>" % self.name


class FakeUsbd:
    """``usb.device.get()``: records each start of the port, and like the
    real one makes a new table of interfaces each time."""

    starts = []

    def init(self, *itfs, **kwargs):
        FakeUsbd.starts.append((list(itfs), kwargs))
        self._itfs = {}


class FakeUsbDevice:
    _one = FakeUsbd()

    @staticmethod
    def get():
        return FakeUsbDevice._one


class FakeUsb:
    device = FakeUsbDevice


class HidDevice:
    def __init__(self, name):
        self.name = name


class FakeUsbHid:
    HIDInterface = object

    class Device:
        KEYBOARD = HidDevice("KEYBOARD")
        MOUSE = HidDevice("MOUSE")
        CONSUMER_CONTROL = HidDevice("CONSUMER_CONTROL")
        GAMEPAD = HidDevice("GAMEPAD")

    devices = ()

    @staticmethod
    def interface(devs):
        FakeUsbHid.devices = tuple(devs)
        return Itf("hid:" + "+".join(d.name for d in devs))


class Card:
    deinits = 0

    def deinit(self):
        Card.deinits += 1


class FakeMsc:
    made = []

    class MSCInterface(Itf):
        def __init__(self, bdev, product=None):
            Itf.__init__(self, "msc")
            self.bdev = bdev
            FakeMsc.made.append(self)


class FakeMtp:
    made = []

    class MTPInterface(Itf):
        def __init__(self, name=None):
            Itf.__init__(self, "mtp")
            self.device_name = name
            self.refreshes = 0
            self.budgets = []
            FakeMtp.made.append(self)

        def refresh(self, budget_ms=None):
            self.refreshes += 1
            self.budgets.append(budget_ms)
            return 0


class Nic:
    up = False

    def isconnected(self):
        return self.up

    def ipconfig(self, what):
        return ("192.168.7.1", "255.255.255.0")


class FakeNet:
    class NCMInterface(Itf):
        def __init__(self):
            Itf.__init__(self, "ncm")
            self.nic = Nic()


class FakeVideo:
    made = []

    class CameraInterface(Itf):
        def __init__(self, sizes=None, fps=10, format="yuy2", interface_str=None, **kwargs):
            Itf.__init__(self, "uvc")
            self.sizes, self.fps, self.format, self.interface_str = sizes, fps, format, interface_str
            self.width, self.height = sizes[0]
            self.frame_bytes = 60_000
            self.streaming = False
            self.room = True
            self.written = []
            FakeVideo.made.append(self)

        def wants_frame(self):
            return self.room

        def write_frame(self, frame):
            self.written.append(frame)
            return True


class Camera:
    """``cameraio.Camera`` as the board config opens it: a tall first mode."""

    FORMATS = [("tall", 800, 1280), ("square", 800, 800), ("wide", 1920, 1080), ("binned", 1280, 960)]
    opened = []

    def __init__(self, format=None):
        self.format = format or "tall"
        self.open = True
        self.scaled = []
        self.frame = True
        Camera.opened.append(self)

    def formats(self):
        return list(self.FORMATS)

    def size(self):
        for name, w, h in self.FORMATS:
            if name == self.format:
                return (w, h, w * h * 2)

    def capture_scaled(self, dst, w, h, src_rect=None, timeout=1000):
        assert timeout == 0 and self.open
        self.scaled.append((len(dst), w, h, src_rect))
        return (w, h) if self.frame else None

    def deinit(self):
        self.open = False


class FakeJpegio:
    class JpegEncoder:
        def __init__(self, quality=80, exact=True):
            self.quality, self.exact = quality, exact

        def encode(self, buf, w, h):
            return b"J" * (w // 10)


class FakeCameraif:
    @staticmethod
    def available():
        return True


class Format:
    def __init__(self, rate, channels, bits):
        self.rate, self.channels, self.bits = rate, channels, bits


class PumpRing:
    """``audiodev.pump.Ring`` receives what the computer plays."""

    def __init__(self, sample_rate=0, channel_count=0, frames=0, capacity=0):
        self.rate, self.channels = sample_rate, channel_count


class FakePump:
    Ring = PumpRing

    @staticmethod
    def available(feature):
        return feature == "Ring" and FakePump.Ring is not None


class FakeAudiodev:
    AudioFormat = Format
    pump = FakePump


class MicRing:
    """``machine.USBDevice.Ring``: takes all of a write or none."""

    def __init__(self, size):
        self.size = size
        self.data = bytearray()

    def any(self):
        return len(self.data)

    def readinto(self, buf):
        n = min(len(buf), len(self.data))
        buf[:n] = self.data[:n]
        self.data = self.data[n:]
        return n

    def write(self, buf):
        if len(self.data) + len(buf) > self.size:
            return 0
        self.data += bytes(buf)
        return len(buf)


class FakeAudio:
    made = []

    class SpeakerInterface(Itf):
        def __init__(self, sink=None, interface_str=None, **kwargs):
            Itf.__init__(self, "uac:" + type(self).__name__[:-9].lower())
            self.sink, self.interface_str = sink, interface_str
            self.mute, self.volume = False, 0
            self.serviced = 0
            FakeAudio.made.append(self)

        def service(self):
            self.serviced += 1

    class HeadsetInterface(SpeakerInterface):
        def __init__(self, mic_ring_bytes=4096, **kwargs):
            FakeAudio.SpeakerInterface.__init__(self, **kwargs)
            self.mic = MicRing(mic_ring_bytes)
            self.mic_mute, self.mic_volume = False, 0
            self.recording = False
            self.packets = None  # the stream's packet count, once the computer opens it

        def mic_stats(self):
            stream = None if self.packets is None else (self.packets, 0, 0)
            return stream, (self.mic.size, self.mic.any(), 0, 0)

        def take(self, ms):
            """The computer takes *ms* packets, short ones when the queue is dry."""
            got = bytearray()
            for _ in range(ms):
                packet = bytearray(192)
                got += packet[: self.mic.readinto(packet)]
                self.packets = (self.packets or 0) + 1
            return got

    class MicrophoneInterface(HeadsetInterface):
        pass


class Output:
    """The board's ``audio_out``: an AudioOut over the pump."""

    opened = []

    def __init__(self, fmt):
        self.fmt = fmt
        self.playing = None
        self.volumes = []
        self.closed = False
        Output.opened.append(self)

    def play(self, sample):
        self.playing = sample

    def set_volume(self, percent):
        self.volumes.append(percent)

    def service(self):
        pass

    def stop(self):
        self.playing = None

    def close(self):
        self.closed = True


class Input:
    """The board's ``pcm_in``: the microphone, a counting ramp of bytes."""

    opened = []

    def __init__(self, fmt):
        self.fmt = fmt
        self.gain = 70
        self.gains = []
        self.is_open = False
        self.read = 0
        Input.opened.append(self)

    def open(self):
        self.is_open = True
        return self

    def set_gain(self, percent):
        self.gains.append(percent)
        self.gain = percent

    def readinto(self, buf):
        for i in range(len(buf)):
            buf[i] = (self.read + i) & 0xFF
        self.read += len(buf)
        return len(buf)

    def close(self):
        self.is_open = False


class FakeMachine:
    USBDevice = object


class FakeNetwork:
    USBD_NCM = object


class FakeBoard:
    @staticmethod
    def sdcard():
        return Card()

    @staticmethod
    def camera(format=None):
        return Camera(format)

    audio_out = Output
    pcm_in = Input


class FakeBoarddev:
    logs = []

    @staticmethod
    def log(module, message, exc):
        FakeBoarddev.logs.append((module, message, exc))

    @staticmethod
    def name():
        return "Test Board"


FakeUsbDevice.msc = FakeMsc
FakeUsbDevice.mtp = FakeMtp
FakeUsbDevice.net = FakeNet
FakeUsbDevice.video = FakeVideo
FakeUsbDevice.audio = FakeAudio
sys.modules["usb"] = FakeUsb
sys.modules["usb.device"] = FakeUsbDevice


class FakeUsbdev:
    # usbdev.device holds the functions; the same stand-in serves for both.
    device = FakeUsbDevice


sys.modules["usbdev"] = FakeUsbdev
sys.modules["usbdev.device"] = FakeUsbDevice
sys.modules["usbdev.device.msc"] = FakeMsc
sys.modules["usbdev.device.mtp"] = FakeMtp
sys.modules["usbdev.device.net"] = FakeNet
sys.modules["usbdev.device.video"] = FakeVideo
sys.modules["usbdev.device.audio"] = FakeAudio
sys.modules["audiodev"] = FakeAudiodev
sys.modules["jpegio"] = FakeJpegio
sys.modules["cameraio"] = FakeCameraif
sys.modules["usb_hid"] = FakeUsbHid
sys.modules["machine"] = FakeMachine
sys.modules["network"] = FakeNetwork
sys.modules["board_peripherals"] = FakeBoard
sys.modules["boarddev"] = FakeBoarddev

# usb.device is a stand-in here, so the module is run from its file.
endpoints = {"__name__": "usb_device_endpoints"}
with open(_root + "/packages/usb/usbdev-device-endpoints/usbdev/device/endpoints.py") as _f:
    exec(_f.read(), endpoints)


def last():
    return FakeUsbd.starts[-1][0] if FakeUsbd.starts else None


def names(itfs):
    return [i.name for i in itfs]


# -- checks -----------------------------------------------------------------------


def t_names():
    from endpointkit import device

    check(device.provider_name("usb", "keys.out") == "usb-device-keys-out", "a device-side provider's name")
    check(device.provider_name("ble", "midi.in") == "ble-device-midi-in", "MIDI keeps its kind, the name says device")
    device.add("storage.out")
    check(endpointkit.title("storage.out") == "Share over USB" and endpointkit.icon("storage.out") == "save",
          "a device-side kind has its title and icon")


def t_register():
    reg = endpointkit.Registry()
    before = len(FakeUsbd.starts)
    made = endpoints["register"](reg)
    kinds = [p.kind for p in made]
    check(kinds == ["keys.out", "pointer.out", "gamepad.out", "storage.out", "net.out", "camera.out",
                     "soundcard.out"],
          "every role is listed: %r" % kinds)
    check([p.name for p in made][0] == "usb-device-keys-out", "providers carry the device-side name")
    ep = reg.endpoints("keys.out")[0]
    check(ep.id == "usb-device-keys-out:0" and ep.label == "Connected USB host", "the endpoint is the connected USB host: %r" % ep)
    check(ep.caps.get("role") == "device" and ep.state == endpointkit.AVAILABLE, "a device role, not on yet")
    check(len(FakeUsbd.starts) == before, "registering leaves the port alone")
    devices = reg.devices("usb")
    check([(d.id, d.name) for d in devices] == [("usb:local", "USB port")], "the board offers one USB port")
    services = reg.services("usb:local")
    check({s.kind for s in services} == set(kinds), "every offered kind is on the USB port")
    check(all(s.role == endpointkit.OFFER and s.endpoint.label not in ("Off", "Not shared") for s in services),
          "the port offers USB roles and omits their off choices")

    kept = [ep.id for p in made for ep in reg.endpoints(p.kind) if p.keeps(ep.local_id)]
    check(not kept, "USB roles are off at start by default: %r" % kept)
    endpoints["unregister"](reg, made)


def t_batch_port():
    reg = endpointkit.Registry()
    made = endpoints["register"](reg)
    port = endpoints["port"]
    try:
        before = len(FakeUsbd.starts)
        with reg.batch():
            reg.select("keys.out", "usb-device-keys-out:0")
            reg.select("pointer.out", "usb-device-pointer-out:0")
            reg.select("net.out", "usb-device-net-out:0")
        check(len(FakeUsbd.starts) == before + 1, "three USB choices restart the port once")
        check(names(last()) == ["hid:KEYBOARD+MOUSE+CONSUMER_CONTROL", "ncm"],
              "the one restart carries all the chosen USB roles")
        check(FakeUsbd.starts[-1][1]["builtin_driver"], "the batched restart keeps serial")
    finally:
        endpoints["unregister"](reg, made)


def t_batch_midi():
    import json
    import midiports
    from midiports import IN, OUT, onboard
    from midiports.endpoints import HostMidi

    port = endpoints["port"]
    FakeUsbDevice.endpoints = type("Endpoints", (), {"port": port})

    class Midi(Itf):
        ports = (None, None)

        def __init__(self):
            Itf.__init__(self, "midi")

    class FakeMidiDevice:
        MIDIPortsInterface = Midi

    midiports.usb_device = FakeMidiDevice
    sys.modules["midiports.usb_device"] = FakeMidiDevice
    store = _root + "/.usb-midi-endpoints-checks.json"
    reg = endpointkit.Registry(store)
    made = endpoints["register"](reg)
    link = onboard._UsbLink(reg)
    midi_in = reg.register(HostMidi(IN, link))
    midi_out = reg.register(HostMidi(OUT, link))
    before = len(FakeUsbd.starts)
    try:
        with reg.batch():
            reg.select("keys.out", "usb-device-keys-out:0")
            reg.select(midi_in.kind, midi_in.name + ":0")
            reg.select(midi_out.kind, midi_out.name + ":0")
        check(len(FakeUsbd.starts) == before + 1 and port.order == ["hid", "midi"],
              "the two MIDI directions share one USB reconnect with the keyboard")
        check(not midi_in.keeps("0"), "USB MIDI is off at start by default")
        port.keep_on_start = True
        check(midi_in.keeps("0") and midi_out.keeps("0"), "the startup setting also keeps USB MIDI")
        with open(store) as f:
            saved = json.load(f)["selection"]
        check(saved["midi.in"] == [midi_in.name + ":0"] and saved["midi.out"] == [midi_out.name + ":0"],
              "both USB MIDI directions are saved when the switch is enabled")

        def reject_midi(*itfs):
            if "midi" in names(itfs):
                raise ValueError("no room for MIDI")

        with reg.batch():
            reg.select(midi_in.kind, [])
            reg.select(midi_out.kind, [])
        check(port.order == ["hid"] and names(last()) == ["hid:KEYBOARD+CONSUMER_CONTROL"],
              "closing both MIDI directions settles the port without MIDI")
        port._start = reject_midi
        with reg.batch():
            reg.select(midi_in.kind, midi_in.name + ":0")
        check(not midi_in.open and reg.find(midi_in.name + ":0").error == "no room for MIDI",
              "a rejected USB MIDI function releases its link and reports the error")
    finally:
        port.keep_on_start = False
        port._start = None
        reg.unregister(midi_in)
        reg.unregister(midi_out)
        endpoints["unregister"](reg, made)
        del FakeUsbDevice.endpoints
        del midiports.usb_device
        del sys.modules["midiports.usb_device"]
        os.remove(store)


def t_midi_only_binds_registry():
    from midiports import IN, onboard
    from midiports.endpoints import HostMidi

    store = _root + "/.usb-midi-only-checks.json"
    with open(store, "w") as f:
        f.write('{"devices":{"usb:local":{"keep_on_start":true}}}')
    port = endpoints["Port"]()
    FakeUsbDevice.endpoints = type("Endpoints", (), {"port": port})
    try:
        reg = endpointkit.Registry(store)
        port.bind_registry(reg)
        # Only the MIDI provider is added. Its caller has already bound the port.
        check(port.keep_on_start, "a MIDI-only caller reads its bound store")
        port.bind_registry(endpointkit.Registry())
        midi = reg.register(HostMidi(IN, onboard._UsbLink(reg)))
        check(midi.keeps("0"), "MIDI registration binds the registry before reading startup settings")
        port.keep_on_start = False
        fresh = endpointkit.Registry(store)
        check(fresh.device_setting("usb:local", "keep_on_start") is False,
              "a MIDI-only caller saves to its bound store")
    finally:
        del FakeUsbDevice.endpoints
        os.remove(store)


def t_batch_port_failure():
    port = endpoints["Port"]()
    starts = []

    def start(*itfs):
        if "ncm" in names(itfs):
            raise ValueError("no room for the network function")
        starts.append(names(itfs))

    port._start = start
    port.add("midi", Itf("midi"))
    reg = endpointkit.Registry()
    net = reg.register(endpoints["NetOut"](port))
    with reg.batch():
        reg.select(net.kind, net.name + ":0")
    ep = reg.find(net.name + ":0")
    check(ep.error == "no room for the network function" and not net.on and net.itf is None,
          "a failed combined configuration releases the rejected role and reports why")
    check(starts[-1] == ["midi"] and port.order == ["midi"], "a failed batch keeps the existing interface")
    port._start = lambda *itfs: starts.append(names(itfs))
    with reg.batch():
        reg.select(net.kind, ep.id)
    check(net.on and ep.error is None and starts[-1] == ["midi", "ncm"], "a failed USB role can be retried")
    reg.unregister(net)


def t_hid():
    port = endpoints["port"]
    reg = endpointkit.Registry()
    made = endpoints["register"](reg)
    reg.select("keys.out", "usb-device-keys-out:0")
    check(names(last()) == ["hid:KEYBOARD+CONSUMER_CONTROL"], "choosing a keyboard starts the port with it: %r" % names(last()))
    check(FakeUsbd.starts[-1][1].get("builtin_driver") is True, "beside the board's serial port")
    check(FakeUsbd.starts[-1][1].get("product_str") == "Test Board", "under the board's name")
    check(reg.find("usb-device-keys-out:0").state == endpointkit.AVAILABLE, "not connected until the computer sets it up")
    last()[0].opened = True
    check(reg.poll(), "the computer setting it up is a change")
    check(reg.find("usb-device-keys-out:0").state == endpointkit.CONNECTED, "then it's connected")
    reg.select("pointer.out", "usb-device-pointer-out:0")
    check(names(last()) == ["hid:KEYBOARD+MOUSE+CONSUMER_CONTROL"], "a mouse joins the keyboard in one interface: %r" % names(last()))
    check(len(FakeUsbHid.devices) == 3, "usb_hid.devices holds the three")
    reg.select("keys.out", [])
    check(names(last()) == ["hid:MOUSE"], "letting the keyboard go leaves the mouse: %r" % names(last()))
    reg.select("pointer.out", [])
    check(last() == [], "letting the last one go leaves the serial port alone")
    check(port.functions == {}, "and the port holds nothing")
    endpoints["unregister"](reg, made)


def t_storage():
    reg = endpointkit.Registry()
    made = endpoints["register"](reg)
    drive = reg.find("usb-device-storage-out:0")
    check(drive.label == "SD card, as a drive" and drive.resources == ("sd.0",), "the drive takes the SD card: %r" % drive)
    deinits = Card.deinits
    reg.select("keys.out", "usb-device-keys-out:0")
    reg.select("storage.out", drive.id)
    check(names(last()) == ["hid:KEYBOARD+CONSUMER_CONTROL", "msc"], "the drive runs beside the keyboard: %r" % names(last()))
    check(isinstance(FakeMsc.made[-1].bdev, Card), "on the board config's card")
    reg.select("storage.out", [])
    check(names(last()) == ["hid:KEYBOARD+CONSUMER_CONTROL"], "letting it go keeps the keyboard")
    check(Card.deinits == deinits + 1, "and lets go of the card")
    reg.select("keys.out", [])

    # A card the board has mounted isn't handed to the computer as well.
    drive.provider.mounted = lambda: True
    try:
        reg.select("storage.out", drive.id)
    finally:
        del drive.provider.mounted
    err = reg.find(drive.id).error
    check(err and "mounted" in err, "a mounted card is refused: %r" % err)

    # A board use of the card that names sd.0 is asked about first.
    from endpointkit.fake import FakeProvider

    reg.select("storage.out", [])
    endpointkit.add_kind("storage", endpointkit.MANY, "Storage", "sd_card")
    reg.register(FakeProvider("storage", "place", [("card", "SD card")], ("sd.0",)))
    reg.select("storage", "place:card")
    try:
        reg.select("storage.out", drive.id)
        conflict = None
    except endpointkit.Conflict as exc:
        conflict = exc
    check(conflict is not None and conflict.resources == ["sd.0"], "the card mounted on the board conflicts with the drive")
    endpoints["unregister"](reg, made)


def t_drive_kept_across_a_restart():
    import json

    store = _root + "/.usb-endpoints-checks.json"

    def saved():
        with open(store) as f:
            return json.load(f)["selection"]

    original = port = endpoints["port"]
    keys = "usb-device-keys-out:0"
    drive = "usb-device-storage-out:0"
    files = "usb-device-storage-out:files"
    try:
        reg = endpointkit.Registry(store)
        made = endpoints["register"](reg)
        reg.select("keys.out", keys)
        reg.select("storage.out", drive)
        check(saved().get("storage.out") == [] and saved().get("keys.out") == [],
              "both USB roles are transient until the port opts in: %r" % saved())
        port.keep_on_start = True
        check(saved().get("keys.out") == [keys] and saved().get("storage.out") == [drive],
              "with the port opted in, both active USB roles are saved: %r" % saved())
        endpoints["unregister"](reg, made)

        endpoints["port"] = port = endpoints["Port"]()
        made_before = len(FakeMsc.made)
        del endpointkit.KINDS["keys.out"], endpointkit.KINDS["storage.out"]
        reg = endpointkit.Registry(store)
        reg.select("keys", [])
        made = endpoints["register"](reg)
        reg.poll()
        check(len(FakeMsc.made) == made_before + 1 and "msc" in names(last()),
              "after a restart the card goes back to being a drive")
        check("hid:KEYBOARD+CONSUMER_CONTROL" in names(last()), "the opted-in keyboard also comes back")

        reg.select("keys", [])
        check(saved().get("keys.out") == [keys] and saved().get("storage.out") == [drive],
              "a fresh port keeps the USB roles when another kind is saved: %r" % saved())

        deinits = Card.deinits
        released_at_start = []
        port._start = lambda *itfs: released_at_start.append(Card.deinits)
        try:
            with reg.batch():
                reg.select("storage.out", files)
                reg.select("keys.out", [])
        finally:
            port._start = None
        check(released_at_start == [deinits] and Card.deinits == deinits + 1,
              "a batched drive removal releases the card after the port restarts")
        check(saved().get("storage.out") == [files], "files as a portable device can be kept")
        reg.select("storage.out", "usb-device-storage-out:off")
        check(saved().get("storage.out") == [], "turning sharing off clears it: %r" % saved())
        reg.select("storage.out", files)
        reg.select("keys.out", keys)
        port.keep_on_start = False
        check(saved().get("keys.out") == [] and saved().get("storage.out") == [],
              "switching off immediately clears saved USB roles")
        endpoints["unregister"](reg, made)
        # An older store can still contain role ids with the switch off.
        with open(store, "w") as f:
            json.dump({"devices": {"usb:local": {"keep_on_start": False}},
                       "selection": {"keys.out": [keys], "storage.out": [files]}}, f)
        endpoints["port"] = port = endpoints["Port"]()
        reg = endpointkit.Registry(store)
        made = endpoints["register"](reg)
        check(not port.keep_on_start and not port.interfaces(), "USB roles stay off on the next start")
        check(not reg.chosen("keys.out") and not reg.enabled("storage.out"),
              "late USB providers drop stale saved role ids with the switch off")
        endpoints["unregister"](reg, made)
    finally:
        endpoints["port"] = original
        original.keep_on_start = False
        for path in (store, store + ".tmp"):
            try:
                os.remove(path)
            except OSError:
                pass


def t_files():
    reg = endpointkit.Registry()
    made = endpoints["register"](reg)
    ways = [(ep.local_id, ep.label, ep.caps.get("protocol")) for ep in reg.endpoints("storage.out")]
    check(ways == [("files", "Files, as a portable device", "mtp"), ("0", "SD card, as a drive", "msc"),
                   ("off", "Not shared", None)],
          "the files are shared two ways, or not: %r" % ways)
    files = reg.find("usb-device-storage-out:files")
    check(files.resources == (), "sharing the files takes nothing from the board")
    reg.select("keys.out", "usb-device-keys-out:0")
    reg.select("storage.out", files.id)
    check(names(last()) == ["hid:KEYBOARD+CONSUMER_CONTROL", "mtp"], "the files are shared beside the keyboard: %r" % names(last()))
    itf = FakeMtp.made[-1]
    check(itf.device_name == "Test Board", "under the board's name")
    itf.opened = True
    reg.poll()
    check(reg.find(files.id).state == endpointkit.CONNECTED, "connected once the computer opens it")
    check(reg.find("usb-device-storage-out:0").state == endpointkit.AVAILABLE, "the other way isn't")
    check(itf.refreshes == 1, "a poll sends the board's changes: %d" % itf.refreshes)
    check(itf.budgets == [50], "in a slice of time, so the program keeps its pace: %r" % itf.budgets)

    # Switching to the card as a drive takes the files off first.
    reg.select("storage.out", "usb-device-storage-out:0")
    check(names(last()) == ["hid:KEYBOARD+CONSUMER_CONTROL", "msc"], "one way at a time: %r" % names(last()))

    # "Not shared" is how the picker stops it, since the kind takes one choice.
    reg.select("storage.out", "usb-device-storage-out:off")
    check(names(last()) == ["hid:KEYBOARD+CONSUMER_CONTROL"], "not shared takes it off: %r" % names(last()))
    reg.select("storage.out", files.id)
    check(names(last()) == ["hid:KEYBOARD+CONSUMER_CONTROL", "mtp"], "and sharing again puts it back: %r" % names(last()))
    reg.select("storage.out", [])
    reg.select("keys.out", [])
    check(last() == [], "letting both go leaves the serial port alone")

    # Without an SD card the files are still shared.
    saved = sys.modules["board_peripherals"]
    sys.modules["board_peripherals"] = object()
    try:
        endpoints["unregister"](reg, made)
        reg = endpointkit.Registry()
        made = endpoints["register"](reg)
        ways = [ep.local_id for ep in reg.endpoints("storage.out")]
    finally:
        sys.modules["board_peripherals"] = saved
    check(ways == ["files", "off"], "a board without a card shares its files: %r" % ways)
    endpoints["unregister"](reg, made)


def t_net():
    reg = endpointkit.Registry()
    made = endpoints["register"](reg)
    reg.select("net.out", "usb-device-net-out:0")
    check(names(last()) == ["ncm"], "choosing the network adapter starts it")
    last()[0].opened = True
    reg.poll()
    check(reg.find("usb-device-net-out:0").state == endpointkit.AVAILABLE, "not connected until the link is up")
    last()[0].nic.up = True
    reg.poll()
    ep = reg.find("usb-device-net-out:0")
    check(ep.state == endpointkit.CONNECTED and ep.caps.get("address") == "192.168.7.1", "connected, with the board's address: %r" % ep.caps)
    reg.select("net.out", [])
    check(last() == [], "letting go takes it off")
    endpoints["unregister"](reg, made)


def t_webcam():
    reg = endpointkit.Registry()
    made = endpoints["register"](reg)
    cam_out = [p for p in made if p.kind == "camera.out"][0]
    spawned = []
    cam_out._spawn = lambda: spawned.append(1)
    ways = [(ep.local_id, ep.label) for ep in reg.endpoints("camera.out")]
    check(ways == [("0", "Connected USB host"), ("off", "Off")], "the webcam is on for the USB host, or off: %r" % ways)
    check(endpointkit.title("camera.out") == "Webcam to", "under Webcam to")

    reg.select("keys.out", "usb-device-keys-out:0")
    reg.select("camera.out", "usb-device-camera-out:0")
    check(names(last()) == ["hid:KEYBOARD+CONSUMER_CONTROL", "uvc"], "the webcam runs beside the keyboard: %r" % names(last()))
    itf = FakeVideo.made[-1]
    check(itf.format == "mjpeg" and itf.sizes == ((640, 480), (320, 240)) and itf.fps == 30,
          "MJPEG at 640x480 or 320x240, 30 a second")
    check(itf.interface_str == "Test Board camera", "named for the board: %r" % itf.interface_str)
    check(spawned == [1], "a task feeds it")
    cam = cam_out.cam
    check([c.format for c in Camera.opened[-2:]] == ["tall", "binned"] and not Camera.opened[-2].open and cam.open,
          "a tall first mode gives way to the landscape one nearest 4:3")
    check(cam_out.crop is None, "a 4:3 frame is sent whole")

    check(not cam_out.step(), "nothing is sent before the computer watches")
    itf.streaming = True
    check(cam_out.step() and itf.written == [b"J" * 64], "then a frame goes at the size it chose")
    check(cam.scaled[-1][1:] == (640, 480, None), "scaled to that size: %r" % (cam.scaled[-1],))
    itf.width, itf.height = 320, 240
    cam_out.step()
    check(cam.scaled[-1][:3] == (320 * 240 * 2, 320, 240), "the computer's other size has its own buffer")
    itf.room = False
    check(not cam_out.step(), "a full port waits")
    itf.room = True
    cam.frame = False
    check(not cam_out.step(), "no frame from the camera sends nothing")
    cam.frame = True
    itf.frame_bytes = 10
    check(not cam_out.step() and len(itf.written) == 2, "a frame too big for what the computer was told is left out")
    check(cam_out.frames == 2, "frames are counted: %d" % cam_out.frames)

    itf.opened = True
    reg.poll()
    check(reg.find("usb-device-camera-out:0").state == endpointkit.CONNECTED, "connected once the computer opens it")

    reg.select("camera.out", "usb-device-camera-out:off")
    check(names(last()) == ["hid:KEYBOARD+CONSUMER_CONTROL"], "off takes it off the port: %r" % names(last()))
    check(not cam.open and cam_out.cam is None, "and lets the camera go")
    check(reg.selection("camera.out") == ["usb-device-camera-out:off"], "the picker shows it off")
    reg.select("keys.out", [])

    # A wide frame is cut to 4:3 from its middle.
    check(endpoints["_four_three"](1920, 1080) == (240, 0, 1440, 1080), "a wide frame loses its sides")
    check(endpoints["_four_three"](800, 800) == (0, 100, 800, 600), "a square one its top and bottom")
    check(endpoints["_landscape"]([("t", 480, 640)]) is None, "a sensor with only tall modes keeps its own")

    # A camera that won't open is said in the picker, and the port is left alone.
    def busy(format=None):
        raise OSError("only one Camera can exist at a time")

    endpoints["unregister"](reg, made)
    reg = endpointkit.Registry()
    made = endpoints["register"](reg, camera=busy)
    before = len(FakeUsbd.starts)
    reg.select("camera.out", "usb-device-camera-out:0")
    err = reg.find("usb-device-camera-out:0").error
    check(err and "only one Camera" in err, "a camera in use is refused, saying why: %r" % err)
    check(len(FakeUsbd.starts) == before, "and the port isn't started")
    endpoints["unregister"](reg, made)

    # A board config without a camera lists no webcam.
    saved = sys.modules["board_peripherals"]
    sys.modules["board_peripherals"] = FakeNetwork
    try:
        made = endpoints["register"](reg)
    finally:
        sys.modules["board_peripherals"] = saved
    check("camera.out" not in [p.kind for p in made], "no camera, no webcam")
    endpoints["unregister"](reg, made)


def t_no_device():
    saved = sys.modules["machine"]

    class Plain:
        pass

    sys.modules["machine"] = Plain
    try:
        endpoints["register"](endpointkit.Registry())
        raised = None
    except OSError as exc:
        raised = str(exc)
    finally:
        sys.modules["machine"] = saved
    check(raised and "USB device" in raised, "firmware that can't be a USB device says so: %r" % raised)


def t_other_function():
    port = endpoints["Port"]()
    started = []
    port._start = lambda *itfs: started.append(names(itfs))
    port.add("midi", Itf("midi"))
    port.add("hid", Itf("hid"))
    port.remove("midi")
    check(started == [["midi"], ["midi", "hid"], ["hid"]], "another function joins and leaves the port: %r" % started)

    def full(*itfs):
        if len(itfs) > 1:
            raise ValueError("1 IN endpoint left")
        started.append(names(itfs))

    port._start = full
    try:
        port.add("ncm", Itf("ncm"))
        raised = None
    except ValueError as exc:
        raised = str(exc)
    check(raised == "1 IN endpoint left", "a function that doesn't fit is refused with the port's reason")
    check(started[-1] == ["hid"] and port.order == ["hid"], "and the port runs what it ran before: %r" % started[-1])


class FakeCore:
    """``usb.core`` as a program that started the host left it."""

    on = True
    shared = True

    @staticmethod
    def running():
        return FakeCore.on

    @staticmethod
    def shares_port():
        return FakeCore.shared


def t_host_has_port():
    # On an ESP32-S2 or S3 a running USB host has the one port: a role chosen
    # then is refused, saying why, and the port isn't started.
    reg = endpointkit.Registry()
    made = endpoints["register"](reg)
    port = endpoints["port"]
    before = len(FakeUsbd.starts)
    sys.modules["usb.core"] = FakeCore
    try:
        reg.select("keys.out", "usb-device-keys-out:0")
        err = reg.find("usb-device-keys-out:0").error
        check(err == endpoints["HOST_BUSY"], "a role is refused while the host has the port: %r" % err)
        check(len(FakeUsbd.starts) == before and port.order == [], "and the port isn't started")
        reg.select("keys.out", [])
        try:
            port.add("midi", Itf("midi"))
            raised = None
        except OSError as exc:
            raised = str(exc)
        check(raised == endpoints["HOST_BUSY"], "another function is refused the same way: %r" % raised)
        FakeCore.shared = False
        reg.select("keys.out", "usb-device-keys-out:0")
        check(names(last()) == ["hid:KEYBOARD+CONSUMER_CONTROL"], "a host with a port of its own leaves the device alone")
        check(port.names() == ["keyboard, mouse or gamepad"], "the port names what it offers: %r" % port.names())
        reg.select("keys.out", [])
        FakeCore.shared, FakeCore.on = True, False
        reg.select("keys.out", "usb-device-keys-out:0")
        check(names(last()) == ["hid:KEYBOARD+CONSUMER_CONTROL"], "once the host stops, the role starts")
        reg.select("keys.out", [])
    finally:
        del sys.modules["usb.core"]
        FakeCore.shared, FakeCore.on = True, True
    endpoints["unregister"](reg, made)


class Clock:
    """``time`` with MicroPython's ticks and sleep_ms, on a clock the checks move."""

    now = 0

    @staticmethod
    def sleep_ms(ms):
        Clock.now += ms

    @staticmethod
    def ticks_ms():
        return Clock.now

    @staticmethod
    def ticks_diff(a, b):
        return a - b

    @staticmethod
    def ticks_add(a, b):
        return a + b


def unbroken(sound):
    """True when *sound*, after any leading silence, is the microphone's ramp
    with no byte missing or repeated."""
    i = 0
    while i < len(sound) and sound[i] == 0:
        i += 1
    return all((sound[k + 1] - sound[k]) & 0xFF == 1 for k in range(i, len(sound) - 1))


def t_soundcard_without_ring():
    reg = endpointkit.Registry()
    FakePump.Ring = None
    try:
        made = endpoints["register"](reg)
        ways = [ep.local_id for ep in reg.endpoints("soundcard.out")]
        check(ways == ["mic", "off"], "without a ring only the microphone is offered")
        endpoints["unregister"](reg, made)
    finally:
        FakePump.Ring = PumpRing


def t_soundcard():
    reg = endpointkit.Registry()
    made = endpoints["register"](reg)
    card = [p for p in made if p.kind == "soundcard.out"][0]
    spawned = []
    card._spawn = lambda: spawned.append(1)
    ways = [(ep.local_id, ep.label) for ep in reg.endpoints("soundcard.out")]
    check(ways == [("speaker", "Speaker"), ("mic", "Microphone"), ("headset", "Headset"), ("off", "Off")],
          "a speaker, a microphone, a headset or off: %r" % ways)
    check(endpointkit.title("soundcard.out") == "Sound card to" and endpointkit.group("soundcard.out") == "Settings",
          "under Sound card to, on the Settings side")
    check(reg.endpoints("soundcard.out")[0].caps.get("protocol") == "uac", "it says it's USB audio")

    clock_names = ("sleep_ms", "ticks_ms", "ticks_diff", "ticks_add")
    saved_clock = {name: endpoints[name] for name in clock_names}
    for name in clock_names:
        endpoints[name] = getattr(Clock, name)
    try:
        # The speaker: the computer's sound goes to the pump's ring, played on the board's output.
        reg.select("keys.out", "usb-device-keys-out:0")
        reg.select("soundcard.out", "usb-device-soundcard-out:speaker")
        check(names(last()) == ["hid:KEYBOARD+CONSUMER_CONTROL", "uac:speaker"],
              "the speaker runs beside the keyboard: %r" % names(last()))
        spk = FakeAudio.made[-1]
        out = Output.opened[-1]
        check(isinstance(spk.sink, PumpRing) and out.playing is spk.sink, "the output plays the ring the computer fills")
        check(out.fmt.rate == 48000 and out.fmt.channels == 2 and out.fmt.bits == 16, "48 kHz stereo, 16-bit")
        check(spk.interface_str == "Test Board sound card", "named for the board: %r" % spk.interface_str)
        check(card.pcm is None and spawned == [1], "no microphone opened, and a task keeps the clock")
        check(out.volumes == [85], "at the board's listening level: %r" % out.volumes)
        card.step()
        check(spk.serviced == 1, "the task steers the computer's clock")
        spk.volume = -20 * 256
        spk.opened = True
        reg.poll()
        check(out.volumes[-1] == 51, "the computer's volume follows: %r" % out.volumes)
        check(reg.find("usb-device-soundcard-out:speaker").state == endpointkit.CONNECTED,
              "connected once the computer opens it")
        spk.mute = True
        reg.poll()
        check(out.volumes[-1] == 0, "and its mute")

        # The headset: both ways at once, as one device.
        reg.select("soundcard.out", "usb-device-soundcard-out:headset")
        check(out.closed and out.playing is None, "the speaker lets the output go")
        check(names(last()) == ["hid:KEYBOARD+CONSUMER_CONTROL", "uac:headset"],
              "the headset replaces it on the port: %r" % names(last()))
        hs = FakeAudio.made[-1]
        mic = Input.opened[-1]
        check(mic.is_open and mic.fmt.channels == 2, "the board's microphone opens, in stereo")
        check(Output.opened[-1].playing is hs.sink, "and the output plays what the computer sends")
        check(hs.interface_str == "Test Board sound card", "named for the board: %r" % hs.interface_str)
        card.step()
        check(hs.mic.any() == 0 and mic.read == 768, "the microphone drains while nothing records")
        ms = 192
        queue = card.QUEUE_MS * ms

        def run(steps, take=4):
            """Steps of the loop, the computer taking *take* ms between them."""
            got = bytearray()
            for _ in range(steps):
                Clock.now += 4
                got += hs.take(take)
                card.step()
            return got

        # The computer opens the stream and takes nothing for a while.
        hs.recording = True
        hs.packets = 0
        run(10, take=0)
        check(hs.mic.any() == queue and not any(hs.mic.data),
              "while the computer takes nothing, the queue waits in silence: %d" % hs.mic.any())
        check(card.skipped == 10 * 768 and card.dropped == 0, "the sound it wasn't taking is skipped, not dropped")

        # It starts taking while the board is held up: the sound read once
        # the board is back makes up what it took. The queue's silence, then
        # the sound, unbroken, at the queue's depth.
        Clock.now += 40
        got = hs.take(40)
        for _ in range(10):
            card.step()
        got += run(200)
        check(card.dropped == card.underruns == card.slipped == 0, "nothing lost, short or stepped")
        check(not any(got[: queue - 768]) and unbroken(got), "silence, then the microphone, unbroken")
        check(abs(hs.mic.any() - queue) <= 768, "the queue holds its depth: %d" % hs.mic.any())
        check(hs.serviced > 200, "and the clock still moves")

        # The board pauses for most of the queue: the computer keeps taking.
        Clock.now += 90
        got = hs.take(90)
        card.step()
        while hs.mic.any() < queue - 768:  # the held-back sound, read in a rush
            card.step()
        check(card.dropped == card.underruns == card.slipped == 0 and unbroken(got),
              "a pause the queue covers loses nothing")
        check(card._target == (90 + card.MARGIN_MS) * ms, "and deepens it for the next: %d" % card._target)
        got = run(2000)
        check(card.slipped > 0 and abs(hs.mic.any() - card._target) <= 2 * 768,
              "one-sample steps bring the queue to its new depth: %d %d" % (card.slipped, hs.mic.any()))

        # A pause longer than the queue: the computer gets short packets.
        target = card._target
        Clock.now += 200
        got = hs.take(200)
        card.step()
        check(card.underruns == 1 and card.dropped == 0, "the queue ran dry once, and nothing was dropped")
        check(card._target == min((card.QUEUE_MAX_MS - 2 * card.CHUNK_MS) * ms, (204 + card.MARGIN_MS) * ms) > target,
              "it deepens as far as it goes: %d" % card._target)

        # The computer takes packets but reads slower than the board: the queue tops out.
        steps = 0
        while card.dropped == 0 and steps < 1000:
            Clock.now += 4
            hs.take(1)
            card.step()
            steps += 1
        check(card.dropped == 768 and hs.mic.any() + 768 > card.QUEUE_MAX_MS * ms,
              "a chunk that finds the deepest queue waiting is dropped and counted")

        # A task wakes every 10 ms or so and reads what has arrived in a
        # rush. That isn't a pause: the queue still comes down by steps.
        card._target = queue
        dropped = card.dropped
        card.slipped = 0
        for _ in range(3000):
            Clock.now += 12
            hs.take(12)
            for _ in range(3):
                card.step()
        check(card.slipped < 0 and card.dropped == dropped and abs(hs.mic.any() - queue) <= 4 * 768,
              "read three chunks at a time, the queue keeps its depth: %d %d" % (card.slipped, hs.mic.any()))
        hs.recording = False
        card.step()
        check(hs.mic.any() == 0, "what waited is let go once the computer stops recording")
        hs.mic_volume = -50 * 256
        reg.poll()
        check(mic.gains[-1] == 0, "the computer's input level sets the board's gain: %r" % mic.gains)
        hs.mic_volume = 0
        hs.mic_mute = True
        reg.poll()
        check(mic.gains[-1] == 0, "and its mute")
        hs.mic_mute = False
        reg.poll()
        check(mic.gains[-1] == 70, "unmuted, back to the board's own gain")

        # The microphone alone.
        reg.select("soundcard.out", "usb-device-soundcard-out:mic")
        check(not mic.is_open, "the headset lets the microphone go")
        check(names(last())[-1] == "uac:microphone", "a microphone alone: %r" % names(last()))
        check(card.out is None and card.ring is None, "with no output opened")

        reg.select("soundcard.out", "usb-device-soundcard-out:off")
        check(names(last()) == ["hid:KEYBOARD+CONSUMER_CONTROL"], "off takes it off the port: %r" % names(last()))
        check(not Input.opened[-1].is_open, "and lets the microphone go")
        check(reg.selection("soundcard.out") == ["usb-device-soundcard-out:off"], "the picker shows it off")
        reg.select("keys.out", [])
    finally:
        endpoints.update(saved_clock)
    endpoints["unregister"](reg, made)

    # An output that won't open is said in the picker, and the port is left alone.
    def busy(fmt):
        raise OSError("the codec is in use")

    reg = endpointkit.Registry()
    made = endpoints["register"](reg, audio_out=busy)
    before = len(FakeUsbd.starts)
    reg.select("soundcard.out", "usb-device-soundcard-out:speaker")
    err = reg.find("usb-device-soundcard-out:speaker").error
    check(err and "in use" in err, "an output in use is refused, saying why: %r" % err)
    check(len(FakeUsbd.starts) == before, "and the port isn't started")
    endpoints["unregister"](reg, made)

    # A board with a microphone and no output is a microphone only.
    class MicOnly:
        pcm_in = Input

    saved = sys.modules["board_peripherals"]
    sys.modules["board_peripherals"] = MicOnly
    try:
        made = endpoints["register"](reg)
        ways = [ep.local_id for ep in reg.endpoints("soundcard.out")]
        check(ways == ["mic", "off"], "a microphone and no output: %r" % ways)
        endpoints["unregister"](reg, made)
        sys.modules["board_peripherals"] = FakeNetwork
        made = endpoints["register"](reg)
    finally:
        sys.modules["board_peripherals"] = saved
    check("soundcard.out" not in [p.kind for p in made], "neither, no sound card")
    endpoints["unregister"](reg, made)


def t_program_takes_the_port():
    port = endpoints["port"]
    reg = endpointkit.Registry()
    made = endpoints["register"](reg)
    reg.select("keys.out", "usb-device-keys-out:0")
    reg.select("storage.out", "usb-device-storage-out:files")
    hid, mtp = last()
    hid.opened = mtp.opened = True
    reg.poll()
    refreshes = mtp.refreshes

    # A program starts the port itself, with interfaces of its own.
    FakeUsbDevice.get().init(Itf("program's own"))
    reg.poll()
    check(port.functions == {}, "the port knows a program took it")
    check(not mtp.opened and not hid.opened, "the interfaces it ran are told the computer went")
    check(reg.selection("storage.out") == ["usb-device-storage-out:off"], "the picker shows the files not shared: %r"
          % reg.selection("storage.out"))
    check(reg.selection("keys.out") == [], "and the keyboard off")
    check(reg.find("usb-device-storage-out:files").state == endpointkit.AVAILABLE, "nothing shows as connected")
    starts = len(FakeUsbd.starts)
    reg.poll()
    reg.poll()
    check(mtp.refreshes == refreshes, "the old interface isn't refreshed again")
    check(len(FakeUsbd.starts) == starts, "and the program keeps the port")

    # Choosing a role again takes the port back for the picker's roles.
    reg.select("storage.out", "usb-device-storage-out:files")
    check(names(last()) == ["mtp"], "sharing again starts the port with the picker's roles: %r" % names(last()))
    reg.poll()
    check(reg.selection("storage.out") == ["usb-device-storage-out:files"], "and stays chosen")
    reg.select("storage.out", [])
    check(last() == [], "letting go leaves the serial port alone")
    endpoints["unregister"](reg, made)


class BufferedInput(Input):
    """A clocked microphone whose next read waits only if its ring is empty."""

    def __init__(self, fmt):
        super().__init__(fmt)
        self.ready = asyncio.Event()
        self.chunks = 0
        self.waiting = False

    def readinto(self, buf):
        raise AssertionError("the task used a blocking microphone read")

    async def areadinto(self, buf):
        self.waiting = True
        while not self.chunks:
            self.ready.clear()
            await self.ready.wait()
        self.waiting = False
        assert self.is_open
        self.chunks -= 1
        return super().readinto(buf)


async def until(check_ready):
    for _ in range(100):
        if check_ready():
            return
        await multimer.asleep_ms(1)
    raise AssertionError("the task did not reach the expected state")


async def t_background_restart():
    webcam = endpoints["CameraOut"](endpoints["Port"](), camera=Camera)
    webcam.turn_on()
    webcam.itf.streaming = True
    old_task = webcam._task
    old_cam, old_itf = webcam.cam, webcam.itf
    try:
        await until(lambda: webcam.frames == 1)
        webcam.turn_off()
        check(not old_cam.open and not old_task.done(), "off releases the camera before the old task unwinds")
        webcam.turn_on()
        webcam.itf.streaming = True
        new_task = webcam._task
        await until(lambda: old_task.done() and (webcam.frames or webcam._task is not new_task))
        check(webcam._task is new_task and not new_task.done() and len(old_itf.written) == 1
              and webcam.frames == 1, "a retiring webcam task leaves the new activation alone")
    finally:
        webcam.turn_off()
        await multimer.asleep_ms(0)


async def t_background_stop():
    card = endpoints["SoundCardOut"](endpoints["Port"](), pcm_in=BufferedInput)
    card._start(card.MIC)
    mic, task = card.pcm, card._task
    try:
        await until(lambda: mic.waiting)

        async def stop():
            started = multimer.ticks_ms()
            card.turn_off()
            return task.done(), multimer.ticks_diff(multimer.ticks_ms(), started)

        done_in_stop, elapsed = await asyncio.create_task(stop())
        check(not done_in_stop and not mic.is_open and card.itf is None and elapsed < 500,
              "another task can turn off the card without waiting for its worker (%d ms)" % elapsed)
        await until(task.done)
    finally:
        card.turn_off()
        await multimer.asleep_ms(0)


async def t_background_catch_up():
    card = endpoints["SoundCardOut"](endpoints["Port"](), pcm_in=BufferedInput, audio_out=Output)
    card._start(card.HEADSET)
    mic, itf = card.pcm, card.itf
    saved_ticks = endpoints["ticks_ms"]
    endpoints["ticks_ms"] = Clock.ticks_ms
    Clock.now = 0
    try:
        await until(lambda: mic.waiting)
        itf.recording = True
        mic.chunks = 1
        mic.ready.set()
        await until(lambda: card.skipped > 0 and mic.waiting)
        chunk = len(card._chunk)
        held = 12
        Clock.now += held * card.CHUNK_MS
        itf.take(held * card.CHUNK_MS)
        mic.chunks = held
        mic.ready.set()
        # This task goes back on the queue just behind the woken reader.
        await multimer.asleep_ms(0)
        check(mic.read == (held + 1) * chunk and mic.waiting, "a late wake drains every complete chunk")
        check(itf.mic.any() == card.QUEUE_MS * card._ms_bytes and card.underruns == 0 and card.dropped == 0,
              "the queued sound makes up what the host took during the pause")
    finally:
        endpoints["ticks_ms"] = saved_ticks
        card.turn_off()
        await multimer.asleep_ms(0)


async def t_background_timer_stop():
    def turn_off(_):
        card.turn_off()
        stopped.append(True)

    class TimerInput(Input):
        async def areadinto(self, buf):
            multimer.after(1, turn_off)
            started = multimer.ticks_ms()
            while multimer.ticks_diff(multimer.ticks_ms(), started) < 5:
                pass
            multimer.pump()
            assert self.is_open, "a timer closed the microphone in the middle of a read"
            return super().readinto(buf)

    stopped = []
    card = endpoints["SoundCardOut"](endpoints["Port"](), pcm_in=TimerInput)
    before = len(FakeBoarddev.logs)
    card._start(card.MIC)
    task = card._task
    try:
        await until(task.done)
        check(stopped == [True] and card.pcm is None and len(FakeBoarddev.logs) == before,
              "timer stop waits for a synchronous read slice and retires the task")
    finally:
        card.turn_off()


async def t_background_failure():
    class FailingInput(Input):
        async def areadinto(self, buf):
            raise OSError("capture failed")

    card = endpoints["SoundCardOut"](endpoints["Port"](), pcm_in=FailingInput)
    card._start(card.MIC)
    task = card._task
    try:
        await until(task.done)
        module, message, exc = FakeBoarddev.logs[-1] if FakeBoarddev.logs else (None, None, None)
        check((module, message, str(exc)) == ("usbdev.device.endpoints", "The USB sound card stopped.", "capture failed"),
              "a failed loop reports its exception through boarddev")
        check(card._task is None, "a failed loop clears its own task")
    finally:
        card.turn_off()


async def background_checks():
    await t_background_restart()
    await t_background_stop()
    await t_background_catch_up()
    await t_background_timer_stop()
    await t_background_failure()


if __name__ == "__main__":
    if sys.argv[1:] == ["background"]:
        asyncio.run(background_checks())
        multimer.stop_background()
    else:
        for name in sorted(k for k in globals() if k.startswith("t_") and not k.startswith("t_background_")):
            globals()[name]()
    if FAILS:
        print("%d checks failed" % len(FAILS))
        sys.exit(1)
    print("all checks passed on", sys.implementation.name)
