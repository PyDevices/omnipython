# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Make the board a keyboard, a mouse, a shared folder, a network adapter or a webcam to a computer, from a picker.

Register once, and what this board can be over its USB port is listed as
endpointkit endpoints. Each is the computer at the other end, "Computer over
USB", under the kind of what the board offers (the files it shares are
listed by how they're shared)::

    import endpointkit
    from usb.device import endpoints

    endpoints.register()
    endpointkit.select("keys.out", "usb-device-keys-out:0")   # the board types into the computer
    import usb_hid
    from adafruit_hid.keyboard import Keyboard
    Keyboard(usb_hid.devices).send(4)                           # "a"

========================  ==================================================
``keys.out``                 a keyboard with media keys (``usb_hid``)
``pointer.out``              a mouse (``usb_hid``)
``gamepad.out``              a gamepad (``usb_hid``)
``storage.out``              the board's files (``usb.device.mtp``), or its SD card as a drive (``usb.device.msc``)
``net.out``                  a network adapter (``usb.device.net``)
``camera.out``               the board's camera, as a webcam (``usb.device.video``)
========================  ==================================================

A kind is listed only where its package is installed and the board has what
it needs: the SD card as a drive needs a card in the board config, a
network adapter needs firmware with ``network.USBD_NCM``, and a webcam needs
a ``camera`` role in the board config, with cameraif and jpegio in the
firmware (an ESP32-P4).

Every role chosen runs at once, beside the board's serial port, as one USB
device: choosing or letting go of one starts the port again with the rest,
so the computer sees the board leave and come back, and a terminal on the
serial port reconnects. An endpoint is connected once the computer has set
the function up. Letting go of the last role leaves the serial port alone.

The keyboard, mouse and gamepad share one HID interface, as on
CircuitPython, so ``usb_hid.devices`` holds the ones chosen and adafruit_hid
drives them.

``storage.out`` offers the board's files two ways, and one is chosen at a
time. "Files, as a portable device" (MTP) shows the computer the board's
flash and, while they're mounted, its SD card and USB drive, while the
board's programs keep using them: the computer asks for files, never blocks.
"SD card, as a drive" (MSC) hands the card itself to the computer, which
mounts it like a USB stick: choosing it is refused while the board has the
card mounted, and the endpoint takes the resource ``"sd.0"``, as a board's
own use of the card does, so a picker asks first.

The webcam sends the camera's picture as MJPEG, 640x480 or 320x240 as the
computer asks, at up to 30 frames a second. A full-speed USB port carries
about 500 KB a second, so 320x240 keeps up and a lit 640x480 picture comes
to about 8 frames a second. The webcam holds the board's camera while it's
on, so an app that opens the camera is refused until the webcam is turned
off, and the webcam is refused while an app has the camera.

None of these choices is kept across a restart: a board that came back as a
keyboard or a drive by itself would surprise the computer it's plugged into.

Another USB function can join the port with `Port.add` and leave with
`Port.remove`, under a key of its own, so it runs beside these rather than
replacing them::

    endpoints.port.add("midi", midi_interface)

A program that starts the port itself instead, with
``usb.device.get().init()``, takes it over: the roles chosen here let go,
the picker shows them off (``storage.out`` as "Not shared"), and choosing
one again starts the port with the picker's roles once more.

On an ESP32-S2 or S3 the board's USB host is the same port. While a program
runs the host there (``usb.core``, for a keyboard or a MIDI device plugged
into the board), choosing a role here is refused with the reason: a device
started then wouldn't reach the computer until the board resets. The other
way round, ``usb.core.start()`` refuses while a role here is on.
"""

import os
import sys
import time

import endpointkit
from endpointkit import device as devside
import usb.device

#: The HID devices each kind serves, by the names ``usb_hid.Device`` gives them.
HID_KINDS = {
    "keys.out": ("KEYBOARD", "CONSUMER_CONTROL"),
    "pointer.out": ("MOUSE",),
    "gamepad.out": ("GAMEPAD",),
}

# The order the HID devices sit in their one interface, whichever are chosen.
_HID_ORDER = ("KEYBOARD", "MOUSE", "CONSUMER_CONTROL", "GAMEPAD")

#: Where the board mounts its SD card; a card mounted there isn't offered as a drive.
SD = "/sd"

#: What a person calls each function on the port, by its key.
NAMES = {"hid": "keyboard, mouse or gamepad", "mtp": "shared files", "msc": "drive", "ncm": "network adapter",
         "uvc": "webcam", "midi": "MIDI"}

#: Why a role can't start while the USB host has the port.
HOST_BUSY = ("the USB host is running on this board's one USB port: close the app that uses it "
             "(for a keyboard or a MIDI device plugged into the board), then choose this again")


def _host_has_port():
    """True while the USB host runs on the port the USB device needs (an
    ESP32-S2's or S3's one port), as ``usb.core`` says when a program has
    imported it: nothing else starts the host."""
    core = sys.modules.get("usb.core")
    if core is None or not core.running():
        return False
    shares = getattr(core, "shares_port", None)
    # A usb.core from before shares_port() can't say which port its host
    # takes, so the device is started as it was before.
    return shares is not None and shares()


def _product():
    """The name the computer lists the board under: the board's own name."""
    try:
        import boarddev
    except ImportError:
        return None
    return boarddev.name()


class Port:
    """The board's USB device port, shared by every function chosen on it.

    Args:
        start (callable): starts the port with the interfaces it's given;
            ``usb.device.get().init`` with the serial port kept when None.
    """

    def __init__(self, start=None):
        self._start = start
        self.functions = {}   # key -> interface
        self.order = []
        self._itfs = None     # the device's interfaces as this port last started them
        #: How many times a program has taken the port over (`displaced`).
        self.lost = 0

    def add(self, key, interface):
        """Run *interface* on the port under *key*, beside the others.

        Raises:
            ValueError: the port has too few endpoints left for it (the
                message says how many); the others keep running.
            OSError: the USB host has this board's one USB port (`HOST_BUSY`);
                nothing changes.
        """
        if _host_has_port():
            raise OSError(HOST_BUSY)
        before = (dict(self.functions), list(self.order))
        if key not in self.order:
            self.order.append(key)
        self.functions[key] = interface
        try:
            self.restart()
        except Exception:
            self.functions, self.order = before
            self.restart()
            raise

    def remove(self, key):
        """Take *key*'s interface off the port; the others keep running."""
        if key not in self.functions:
            return
        del self.functions[key]
        self.order.remove(key)
        self.restart()

    def names(self):
        """What the port offers the computer now, as a person calls each (`NAMES`)."""
        return [NAMES.get(k, k) for k in self.order]

    def interfaces(self):
        """The interfaces on the port, in the order they were added."""
        return [self.functions[k] for k in self.order]

    def restart(self):
        """Start the port again with every interface added."""
        itfs = self.interfaces()
        if self._start is not None:
            self._start(*itfs)
        else:
            usb.device.get().init(*itfs, builtin_driver=True, product_str=_product())
        self._itfs = _device_itfs()

    def displaced(self):
        """True when a program has started the USB device itself since this
        port did, taking it over. The port's interfaces are told the computer
        has gone, the port forgets them, and `lost` counts up, so each role
        can let go."""
        if not self.functions or self._itfs is None:
            return False
        now = _device_itfs()
        if now is None or now is self._itfs:
            return False
        for itf in self.interfaces():
            try:
                itf.on_reset()
            except Exception:  # noqa: BLE001 - each one is told, whatever another does
                pass
        self.functions = {}
        self.order = []
        self._itfs = now
        self.lost += 1
        return True


def _device_itfs():
    """The USB device's interfaces as last started, which a new start
    replaces; None where the device doesn't say."""
    try:
        return getattr(usb.device.get(), "_itfs", None)
    except Exception:  # noqa: BLE001 - a device that can't say is never displaced
        return None


#: The port every provider here shares.
port = Port()


class DeviceProvider(endpointkit.Provider):
    """One thing the board can be over USB, as one endpoint: the computer.

    Subclasses write `turn_on` and `turn_off`, and `interface` for what
    tells when the computer has set the function up.
    """

    remember = False

    def __init__(self, kind, port):
        devside.add(kind)
        endpointkit.Provider.__init__(self, kind, devside.provider_name("usb", kind))
        self.port = port
        self.on = False
        self._seen = None
        self._epoch = 0
        #: The registry `register` added this to, told when a program takes the port.
        self.registry = None

    def interface(self):
        """The interface whose ``is_open`` says the computer uses it, or None."""
        return None

    def open(self):
        """True once the computer has set the function up."""
        itf = self.interface()
        if not self.on or itf is None:
            return False
        try:
            return bool(itf.is_open())
        except (AttributeError, OSError):
            return False

    def scan(self):
        self._seen = self.open()
        state = endpointkit.CONNECTED if self._seen else endpointkit.AVAILABLE
        return [self.endpoint("0", devside.USB_LABEL, state, {"role": devside.ROLE})]

    def poll(self):
        if self.displaced():
            return self.scan()
        if self.open() == self._seen:
            return None
        return self.scan()

    def displaced(self):
        """True, once, when a program has taken the port over since this role
        went on: the role lets go and the registry's choice goes to `off_id`."""
        self.port.displaced()
        if not self.on or self._epoch == self.port.lost:
            return False
        self.on = False
        self.let_go()
        self._seen = None
        if self.registry is not None:
            try:
                self.registry.select(self.kind, self.off_id())
            except Exception as exc:  # noqa: BLE001 - the role is off either way
                print("usb.device.endpoints: %s: %s" % (self.kind, exc))
        return True

    def off_id(self):
        """The endpoint chosen when the role is off; None for nothing."""
        return None

    def let_go(self):
        """Forget the function, which a program's own start of the port took off it."""

    def apply(self, endpoint, chosen):
        if chosen and not self.on:
            self.turn_on()
            self.on = True
            self._epoch = self.port.lost
        elif not chosen and self.on:
            self.on = False
            self.turn_off()
        self._seen = None  # the next poll shows the state

    def turn_on(self):
        """Put the function on the port."""
        raise NotImplementedError

    def turn_off(self):
        """Take the function off the port."""


class Hid:
    """The one HID interface the keyboard, mouse and gamepad share."""

    def __init__(self, port, usb_hid):
        self.port = port
        self.usb_hid = usb_hid
        self.kinds = []
        self.itf = None

    def set(self, kind, on):
        if on and kind not in self.kinds:
            self.kinds.append(kind)
        elif not on and kind in self.kinds:
            self.kinds.remove(kind)
        names = []
        for k in self.kinds:
            names.extend(HID_KINDS[k])
        if not names:
            self.itf = None
            self.port.remove("hid")
            return
        devs = [getattr(self.usb_hid.Device, n) for n in _HID_ORDER if n in names]
        itf = self.usb_hid.interface(devs)
        try:
            self.port.add("hid", itf)
        except Exception:
            # The port runs what it ran before, so the kinds go back too.
            if on:
                self.kinds.remove(kind)
            raise
        self.itf = itf


class HidOut(DeviceProvider):
    """The board as a keyboard, a mouse or a gamepad to the computer."""

    def __init__(self, kind, port, hid):
        DeviceProvider.__init__(self, kind, port)
        self.hid = hid

    def interface(self):
        return self.hid.itf

    def turn_on(self):
        self.hid.set(self.kind, True)

    def turn_off(self):
        self.hid.set(self.kind, False)

    def let_go(self):
        if self.kind in self.hid.kinds:
            self.hid.kinds.remove(self.kind)
        if not self.hid.kinds:
            self.hid.itf = None


class StorageOut(DeviceProvider):
    """The board's files on the computer: as a portable device (MTP), or the
    SD card as a drive (MSC).

    Its endpoints are the two ways, ``"files"`` and ``"0"`` (the card), each
    listed where it can work, and ``"off"``, which stops sharing: the kind
    takes one choice at a time, so turning it off is a choice too.

    Args:
        card (callable): makes the card's block device;
            ``board_peripherals.sdcard`` when None.
        files (bool): offer the board's files as a portable device.
        drive (bool): offer the SD card as a drive.
    """

    FILES = "files"
    DRIVE = "0"
    OFF = "off"

    #: How long, in milliseconds, each poll may spend looking for the board's
    #: own changes to its files while the computer browses them. Listing a
    #: folder on flash is slow, so the look carries on over several polls,
    #: the folder the computer listed last first, and the program on the
    #: board keeps its pace.
    REFRESH_MS = 50

    def __init__(self, port, card=None, files=True, drive=True):
        DeviceProvider.__init__(self, "storage.out", port)
        self.card = card
        self.files = files
        self.drive = drive
        self.mode = None
        self.bdev = None
        self.itf = None

    def interface(self):
        return self.itf

    def scan(self):
        self._seen = self.open()
        found = []
        if self.files:
            found.append(self._endpoint(self.FILES, "Files, as a portable device", "mtp", ()))
        if self.drive:
            found.append(self._endpoint(self.DRIVE, "SD card, as a drive", "msc", ("sd.0",)))
        if found:
            found.append(self.endpoint(self.OFF, "Not shared", endpointkit.AVAILABLE, {"role": devside.ROLE}))
        return found

    def _endpoint(self, local_id, label, protocol, resources):
        state = endpointkit.CONNECTED if self._seen and self.mode == local_id else endpointkit.AVAILABLE
        return self.endpoint(local_id, label, state, {"role": devside.ROLE, "protocol": protocol}, resources)

    def poll(self):
        if self.displaced():
            return self.scan()
        if self.mode == self.FILES and self.itf is not None:
            try:
                self.itf.refresh(self.REFRESH_MS)
            except OSError:
                pass  # a folder that went mid-listing is caught next time
        return DeviceProvider.poll(self)

    def off_id(self):
        return self.name + ":" + self.OFF

    def let_go(self):
        self.mode = None
        self._release()

    def apply(self, endpoint, chosen):
        if endpoint.local_id == self.OFF:
            if chosen and self.mode is not None:
                self.on = False
                self.turn_off()
        elif chosen and self.mode != endpoint.local_id:
            if self.mode is not None:
                self.turn_off()
            if endpoint.local_id == self.FILES:
                self._share_files()
            else:
                self._share_card()
            self.mode = endpoint.local_id
            self.on = True
            self._epoch = self.port.lost
        elif not chosen and self.mode == endpoint.local_id:
            self.on = False
            self.turn_off()
        self._seen = None  # the next poll shows the state

    def _share_files(self):
        from usb.device.mtp import MTPInterface

        self.itf = MTPInterface(name=_product())
        try:
            self.port.add("mtp", self.itf)
        except Exception:
            self.itf = None
            raise

    def _share_card(self):
        from usb.device.msc import MSCInterface

        if self.mounted():
            raise OSError("the SD card is mounted at %s on the board: unmount it first" % SD)
        make = self.card
        if make is None:
            import board_peripherals

            make = board_peripherals.sdcard
        self.bdev = make()
        self.itf = MSCInterface(self.bdev, product="SD card")
        try:
            self.port.add("msc", self.itf)
        except Exception:
            self._release()
            raise

    def mounted(self):
        """True when the board has the card mounted at `SD`."""
        try:
            os.stat(SD)
        except OSError:
            return False
        return True

    def turn_off(self):
        mode, self.mode = self.mode, None
        try:
            self.port.remove("mtp" if mode == self.FILES else "msc")
        finally:
            self._release()

    def _release(self):
        bdev, self.bdev, self.itf = self.bdev, None, None
        deinit = getattr(bdev, "deinit", None)
        if deinit is not None:
            deinit()


class NetOut(DeviceProvider):
    """A network link from the computer to the board (CDC-NCM).

    The computer gets an address from the board, and the endpoint's caps
    give the board's own (``address``) once the link is up.
    """

    def __init__(self, port):
        DeviceProvider.__init__(self, "net.out", port)
        self.itf = None

    def interface(self):
        return self.itf

    def open(self):
        # The firmware moves this function's frames, so the interface's own
        # is_open never turns True: the link being up says the computer has it.
        if not self.on or self.itf is None:
            return False
        try:
            return bool(self.itf.nic.isconnected())
        except (AttributeError, OSError):
            return False

    def scan(self):
        found = DeviceProvider.scan(self)
        if self._seen and self.itf is not None:
            try:
                found[0].caps["address"] = self.itf.nic.ipconfig("addr4")[0]
            except (AttributeError, OSError, ValueError):
                pass
        return found

    def turn_on(self):
        from usb.device.net import NCMInterface

        self.itf = NCMInterface()
        self.port.add("ncm", self.itf)

    def turn_off(self):
        self.itf = None
        self.port.remove("ncm")

    def let_go(self):
        self.itf = None


class CameraOut(DeviceProvider):
    """The board's camera as a webcam to the computer (UVC, MJPEG).

    Its endpoints are the computer, ``"0"``, and ``"off"``: the kind takes
    one choice at a time, so turning the webcam off is a choice too.

    While it's on, a thread takes the camera's frames, scales each to the
    size the computer chose on the chip's scaler, encodes it as a JPEG on
    the chip's encoder and queues it for the port, which sends it from C.
    The camera opens in its landscape mode nearest 4:3, and the frame is cut
    to 4:3 from its middle.

    Args:
        port (Port): the USB device port.
        camera (callable): opens the camera, taking cameraif's keywords;
            ``board_peripherals.camera`` when None.
    """

    ON = "0"
    OFF = "off"
    #: The sizes the computer can choose from, the largest first, as it's offered.
    SIZES = ((640, 480), (320, 240))
    FPS = 30
    QUALITY = 80

    def __init__(self, port, camera=None):
        DeviceProvider.__init__(self, "camera.out", port)
        self.camera = camera
        self.cam = None
        self.itf = None
        self.encoder = None
        self.crop = None
        #: Frames sent since the webcam went on.
        self.frames = 0
        self._bufs = {}
        self._running = False
        self._alive = False

    def interface(self):
        return self.itf

    def scan(self):
        self._seen = self.open()
        state = endpointkit.CONNECTED if self._seen else endpointkit.AVAILABLE
        return [self.endpoint(self.ON, devside.USB_LABEL, state, {"role": devside.ROLE, "protocol": "uvc"}),
                self.endpoint(self.OFF, "Off", endpointkit.AVAILABLE, {"role": devside.ROLE})]

    def off_id(self):
        return self.name + ":" + self.OFF

    def apply(self, endpoint, chosen):
        if endpoint.local_id == self.OFF:
            if chosen and self.on:
                self.on = False
                self.turn_off()
            self._seen = None
            return
        DeviceProvider.apply(self, endpoint, chosen)

    def turn_on(self):
        from usb.device.video import CameraInterface
        import jpegio

        self.cam = self._open()
        try:
            w, h = self.cam.size()[:2]
            self.crop = _four_three(w, h)
            name = _product()
            self.itf = CameraInterface(sizes=self.SIZES, fps=self.FPS, format="mjpeg",
                                       interface_str=(name + " camera") if name else "Camera")
            # exact=False hands the scaler's RGB565 to the engine as it is:
            # a few levels off in red and blue, and five times faster.
            self.encoder = jpegio.JpegEncoder(self.QUALITY, exact=False)
            self.port.add("uvc", self.itf)
        except Exception:
            self._release()
            raise
        self.frames = 0
        self._running = True
        self._alive = True
        self._spawn()

    def _open(self):
        """The camera, in its landscape mode nearest 4:3: a sensor opens in
        its first mode, which can be a tall one."""
        make = self.camera
        if make is None:
            import board_peripherals

            make = board_peripherals.camera
        cam = make()
        best = _landscape(cam.formats())
        if best is None or tuple(cam.size()[:2]) == best[1:]:
            return cam
        cam.deinit()
        return make(format=best[0])

    def _spawn(self):
        import _thread

        # The pump is shallow; on CPython a stack this small would be far too small.
        if sys.implementation.name != "cpython":
            try:
                _thread.stack_size(16 * 1024)
            except Exception:  # noqa: BLE001 - a port without it keeps its default
                pass
        _thread.start_new_thread(self._run, ())

    def _run(self):
        period = 1000 // self.FPS
        last = time.ticks_ms()
        try:
            while self._running:
                itf = self.itf
                if itf is None or not itf.streaming or not itf.wants_frame():
                    time.sleep_ms(5)
                    continue
                # Waiting for a frame holds the interpreter, so sleep through
                # most of the frame first: the camera's next one is then
                # ready, or nearly.
                wait = period - time.ticks_diff(time.ticks_ms(), last)
                if wait > 0:
                    time.sleep_ms(wait)
                last = time.ticks_ms()
                self.step()
        except Exception as exc:  # noqa: BLE001 - said, and the webcam stops sending
            print("usb.device.endpoints: webcam: %s" % exc)
        finally:
            self._alive = False

    def step(self):
        """Send the camera's next frame at the size the computer chose; False
        when the computer isn't watching, the port has no room, or no frame
        came."""
        itf = self.itf
        if itf is None or not itf.streaming or not itf.wants_frame():
            return False
        w, h = itf.width, itf.height
        buf = self._bufs.get((w, h))
        if buf is None:
            buf = self._bufs[(w, h)] = _aligned(w * h * 2)
        if self.cam.capture_scaled(buf, w, h, src_rect=self.crop, timeout=200) is None:
            return False
        jpeg = self.encoder.encode(buf, w, h)
        # A busy picture can come out over the size the computer was told a
        # frame can be: that one is left out, rather than stopping the webcam.
        if len(jpeg) > itf.frame_bytes or not itf.write_frame(jpeg):
            return False
        self.frames += 1
        return True

    def _stop(self):
        self._running = False
        for _ in range(100):
            if not self._alive:
                break
            time.sleep_ms(10)

    def turn_off(self):
        self._stop()
        try:
            self.port.remove("uvc")
        finally:
            self._release()

    def let_go(self):
        self._stop()
        self._release()

    def _release(self):
        cam, self.cam, self.itf, self.encoder = self.cam, None, None, None
        self._bufs = {}
        if cam is not None:
            cam.deinit()


def _landscape(formats):
    """The ``(name, width, height)`` in *formats* that's wider than tall and
    nearest 4:3, the larger of two as near; None when none is wider."""
    best = None
    for name, w, h in formats:
        if w <= h:
            continue
        key = (abs(w * 3 - h * 4) / h, -w * h)
        if best is None or key < best[0]:
            best = (key, (name, w, h))
    return best[1] if best else None


def _four_three(w, h):
    """The block from the middle of a *w* x *h* frame that's 4:3, as
    ``capture_scaled``'s ``src_rect``; None when the frame is 4:3 already."""
    if w * 3 == h * 4:
        return None
    if w * 3 > h * 4:
        cw = (h * 4 // 3) & ~1
        return ((w - cw) // 2 & ~1, 0, cw, h)
    ch = (w * 3 // 4) & ~1
    return (0, (h - ch) // 2 & ~1, w, ch)


def _aligned(n):
    """A writable *n*-byte memoryview that starts on a 64-byte boundary, as
    the scaler writes by DMA."""
    raw = bytearray(n + 64)
    try:
        import uctypes
    except ImportError:  # CPython, in the checks: nothing writes by DMA
        return memoryview(raw)[:n]
    off = (-uctypes.addressof(raw)) % 64
    return memoryview(raw)[off : off + n]


def _can_be_device():
    try:
        import machine
    except ImportError:
        return False
    return hasattr(machine, "USBDevice")


def _has_card():
    try:
        import board_peripherals
    except ImportError:
        return False
    return hasattr(board_peripherals, "sdcard")


def _has_ncm():
    try:
        import network
    except ImportError:
        return False
    return hasattr(network, "USBD_NCM")


def _has_camera():
    """True when the board config has a camera and the firmware can run it."""
    try:
        import cameraif
        import board_peripherals
    except ImportError:
        return False
    if not hasattr(board_peripherals, "camera"):
        return False
    available = getattr(cameraif, "available", None)
    return available is None or bool(available())


def _has(module):
    """True when *module* (a USB function's package) is installed."""
    try:
        __import__(module)
    except ImportError:
        return False
    return True


_registered = []


def register(registry=None, card=None, camera=None):
    """Register a provider for each thing this board can be over USB.

    Args:
        registry (endpointkit.Registry): where to register; endpointkit's own
            when None.
        card (callable): makes the SD card's block device, for a board config
            without ``sdcard``; the card as a drive is listed only with one
            or the other.
        camera (callable): opens the camera, for a board config without
            ``camera``; the webcam is listed only with one or the other.

    Returns:
        list: the providers registered; empty when no package for a USB
        function is installed.

    Raises:
        OSError: this firmware can't be a USB device.
    """
    if not _can_be_device():
        raise OSError("this firmware can't be a USB device")
    reg = registry if registry is not None else endpointkit
    made = []
    try:
        import usb_hid
    except ImportError:
        usb_hid = None
    if usb_hid is not None and getattr(usb_hid, "HIDInterface", None) is not None:
        hid = Hid(port, usb_hid)
        made.extend(HidOut(kind, port, hid) for kind in ("keys.out", "pointer.out", "gamepad.out"))
    files = _has("usb.device.mtp")
    drive = _has("usb.device.msc") and (card is not None or _has_card())
    if files or drive:
        made.append(StorageOut(port, card, files, drive))
    if _has("usb.device.net") and _has_ncm():
        made.append(NetOut(port))
    if _has("usb.device.video") and _has("jpegio") and (camera is not None or _has_camera()):
        made.append(CameraOut(port, camera))
    for provider in made:
        provider.registry = reg
        reg.register(provider)
    if registry is None:
        _registered.extend(made)
    return made


def unregister(registry=None, providers=None):
    """Remove the providers `register` made; roles still on are left running."""
    reg = registry if registry is not None else endpointkit
    for provider in providers if providers is not None else list(_registered):
        reg.unregister(provider)
        if provider in _registered:
            _registered.remove(provider)
