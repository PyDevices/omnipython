# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""usb.device.endpoints against a stand-in USB device port, runnable on MicroPython and CPython.

    python tests/usb_device_endpoints_checks.py        # from the repo root, or
    micropython tests/usb_device_endpoints_checks.py

The port, usb_hid, the shared files, the drive, the network function and the webcam are stand-ins that
record what they were asked, so the checks see which interfaces the port
runs as roles are chosen and let go. test_usb_device_endpoints.py runs this
under both interpreters.
"""

import os
import sys

_root = os.getcwd()
sys.path.insert(0, _root + "/packages/endpointkit")

import endpointkit  # noqa: E402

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
    """``cameraif.Camera`` as the board config opens it: a tall first mode."""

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


class FakeBoarddev:
    @staticmethod
    def name():
        return "Test Board"


FakeUsbDevice.msc = FakeMsc
FakeUsbDevice.mtp = FakeMtp
FakeUsbDevice.net = FakeNet
FakeUsbDevice.video = FakeVideo
sys.modules["usb"] = FakeUsb
sys.modules["usb.device"] = FakeUsbDevice
sys.modules["usb.device.msc"] = FakeMsc
sys.modules["usb.device.mtp"] = FakeMtp
sys.modules["usb.device.net"] = FakeNet
sys.modules["usb.device.video"] = FakeVideo
sys.modules["jpegio"] = FakeJpegio
sys.modules["cameraif"] = FakeCameraif
sys.modules["usb_hid"] = FakeUsbHid
sys.modules["machine"] = FakeMachine
sys.modules["network"] = FakeNetwork
sys.modules["board_peripherals"] = FakeBoard
sys.modules["boarddev"] = FakeBoarddev

# usb.device is a stand-in here, so the module is run from its file.
endpoints = {"__name__": "usb_device_endpoints"}
with open(_root + "/packages/usb/usb-device-endpoints/usb/device/endpoints.py") as _f:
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
    check(kinds == ["keys.out", "pointer.out", "gamepad.out", "storage.out", "net.out", "camera.out"],
          "every role is listed: %r" % kinds)
    check([p.name for p in made][0] == "usb-device-keys-out", "providers carry the device-side name")
    ep = reg.endpoints("keys.out")[0]
    check(ep.id == "usb-device-keys-out:0" and ep.label == "Computer over USB", "the endpoint is the computer: %r" % ep)
    check(ep.caps.get("role") == "device" and ep.state == endpointkit.AVAILABLE, "a device role, not on yet")
    check(len(FakeUsbd.starts) == before, "registering leaves the port alone")
    check(not [p for p in made if p.remember], "no device-side choice is kept across a restart")
    endpoints["unregister"](reg, made)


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
    cam_out._spawn = lambda: spawned.append(1) or setattr(cam_out, "_alive", False)
    ways = [(ep.local_id, ep.label) for ep in reg.endpoints("camera.out")]
    check(ways == [("0", "Computer over USB"), ("off", "Off")], "the webcam is on for the computer, or off: %r" % ways)
    check(endpointkit.title("camera.out") == "Webcam to", "under Webcam to")

    reg.select("keys.out", "usb-device-keys-out:0")
    reg.select("camera.out", "usb-device-camera-out:0")
    check(names(last()) == ["hid:KEYBOARD+CONSUMER_CONTROL", "uvc"], "the webcam runs beside the keyboard: %r" % names(last()))
    itf = FakeVideo.made[-1]
    check(itf.format == "mjpeg" and itf.sizes == ((640, 480), (320, 240)) and itf.fps == 30,
          "MJPEG at 640x480 or 320x240, 30 a second")
    check(itf.interface_str == "Test Board camera", "named for the board: %r" % itf.interface_str)
    check(spawned == [1], "a thread feeds it")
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


if __name__ == "__main__":
    for name in sorted(k for k in globals() if k.startswith("t_")):
        globals()[name]()
    if FAILS:
        print("%d checks failed" % len(FAILS))
        sys.exit(1)
    print("all checks passed on", sys.implementation.name)
