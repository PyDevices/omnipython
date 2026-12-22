# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Pick what the board offers to a USB host.

Register once, and what this board can be over its USB port is listed as
endpointkit endpoints. Each represents the other end, "Connected USB host",
under the kind of what the board offers. Shared files are listed by how
they're shared::

    import endpointkit
    from usbdev.device import endpoints

    endpoints.register()
    # The board types into the host.
    endpointkit.select("keys.out", "usb-device-keys-out:0")
    import usb_hid
    from adafruit_hid.keyboard import Keyboard
    Keyboard(usb_hid.devices).send(4)                           # "a"

========================  ==================================================
``keys.out``                 a keyboard with media keys (``usb_hid``)
``pointer.out``              a mouse (``usb_hid``)
``gamepad.out``              a gamepad (``usb_hid``)
``storage.out``              the board's files (``usbdev.device.mtp``), or its SD card as a drive (``usbdev.device.msc``)
``net.out``                  a network adapter (``usbdev.device.net``)
``camera.out``               the board's camera, as a webcam (``usbdev.device.video``)
``soundcard.out``            a speaker, a microphone or a headset (``usbdev.device.audio``)
========================  ==================================================

A kind is listed only where its package is installed and the board has what
it needs: the SD card as a drive needs a card in the board config, a
network adapter needs firmware with ``network.USBD_NCM``, and a webcam needs
a ``camera`` role in the board config, with cameraio and jpegio in the
firmware (an ESP32-P4). The sound card offers a speaker where the board
config has an ``audio_out`` and the firmware has audiodsp's pump, a
microphone where it has a ``pcm_in``, and a headset where it has both.

Every role chosen runs at once, beside the board's serial port, as one USB
device: choosing or letting go of one starts the port again with the rest,
so the host sees the board leave and come back, and a terminal on the
serial port reconnects. An endpoint is connected once the host sets up
the function. Letting go of the last role leaves the serial port alone.

The keyboard, mouse and gamepad share one HID interface, as on
CircuitPython, so ``usb_hid.devices`` holds the ones chosen and adafruit_hid
drives them.

``storage.out`` offers the board's files two ways, and one is chosen at a
time. "Files, as a portable device" (MTP) shows the host the board's
flash and any mounted SD card or USB drive. The board's programs keep
using them while the host asks for files.
"SD card, as a drive" (MSC) hands the card itself to the host, which
mounts it like a USB stick: choosing it is refused while the board has the
card mounted, and the endpoint takes the resource ``"sd.0"``, as a board's
own use of the card does, so a picker asks first.

The webcam sends the camera's picture as MJPEG at the size the host
chooses, 640x480 or 320x240, at up to 30 frames a second. A full-speed
USB port carries about 500 KB a second, so 320x240 keeps up and a lit
640x480 picture comes to about 8 frames a second. The webcam holds the
board's camera while it's on. An app can open the camera once you turn
off the webcam, and you can turn the webcam on once the app lets go.

The sound card is one of three at a time: "Speaker", "Microphone", or
"Headset", which is both as one device, so a call app on the computer finds
the pair together. The board mixes what the host plays with whatever
else the board plays. The host's volume and mute set the board's volume
and its microphone's gain. 48 kHz stereo, 16-bit, both ways.

USB roles start off by default. A program that wants its active roles
saved across starts can set `port.keep_on_start` once the registry store
is configured.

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
started then wouldn't reach the connected USB host until the board resets.
The other way round, ``usb.core.start()`` refuses while a role here is on.
"""

import boarddev

import os
import sys

import endpointkit
from endpointkit import device as devside

import multimer
from multimer import asleep_ms, background, hold, sleep_ms, ticks_add, ticks_diff, ticks_ms
import usb.device

#: The HID devices each kind serves, by the names ``usb_hid.Device`` gives them.
HID_KINDS = {
    "keys.out": ("KEYBOARD", "CONSUMER_CONTROL"),
    "pointer.out": ("MOUSE",),
    "gamepad.out": ("GAMEPAD",),
}

# The order the HID devices sit in their one interface, whichever are chosen.
_HID_ORDER = ("KEYBOARD", "MOUSE", "CONSUMER_CONTROL", "GAMEPAD")

_LOCAL_DEVICE = "usb:local"
_KEEP_ON_START = "keep_on_start"

#: Where the board mounts its SD card; a card mounted there isn't offered as a drive.
SD = "/sd"

#: What a person calls each function on the port, by its key.
NAMES = {"hid": "keyboard, mouse or gamepad", "mtp": "shared files", "msc": "drive", "ncm": "network adapter",
         "uvc": "webcam", "uac": "sound card", "midi": "MIDI"}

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
    """The name the host lists the board under: the board's own name."""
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
        self._staging = False
        self._before = None   # active functions before the first staged change
        self._release_after = []
        self._failure = None
        self._registry = None
        self._keep_on_start = False
        #: How many times a program has taken the port over (`displaced`).
        self.lost = 0

    def bind_registry(self, registry):
        """Use the same registry as the providers that share this port.

        Call this before registering providers directly so startup choices
        can read the setting from the correct store.

        Args:
            registry (endpointkit.Registry): the registry that owns the choices.
        """
        self._registry = registry

    @property
    def keep_on_start(self):
        """Whether the registry store restores active USB roles on later starts."""
        if self._registry is None:
            return self._keep_on_start
        return self._registry.device_setting(_LOCAL_DEVICE, _KEEP_ON_START) is True

    @keep_on_start.setter
    def keep_on_start(self, enabled):
        enabled = bool(enabled)
        if self._registry is None:
            self._keep_on_start = enabled
        elif enabled != self.keep_on_start:
            self._registry.set_device_setting(_LOCAL_DEVICE, _KEEP_ON_START, enabled)

    @property
    def last_failure(self):
        """The latest staged restart's failure as a one-item tuple, or None."""
        return self._failure

    def add(self, key, interface, *, defer=False):
        """Run *interface* on the port under *key*, beside the others.

        Registry providers stage changes until `settled`. A restart failure
        then reaches the affected endpoint as its error.

        Args:
            key (str): the function's key on the port.
            interface: the USB interface to add.
            defer (bool): stage the change for a provider's `settled` call.

        Raises:
            ValueError: an immediate restart has too few endpoints left.
                The previous interfaces keep running.
            OSError: the USB host has this board's one port (`HOST_BUSY`).
        """
        if _host_has_port():
            raise OSError(HOST_BUSY)
        staged = self._staging or defer
        if staged:
            self._mark_dirty()
        else:
            before = (dict(self.functions), list(self.order))
        if key not in self.functions:
            self.order.append(key)
        self.functions[key] = interface
        if staged:
            return
        try:
            self.restart()
        except Exception:
            self.functions, self.order = before
            self.restart()
            raise

    def remove(self, key, *, defer=False):
        """Take *key*'s interface off the port.

        Registry providers stage changes until `settled`, which reports
        restart failures on the affected endpoints.

        Args:
            key (str): the function to remove.
            defer (bool): stage the change for a provider's `settled` call.
        """
        if key not in self.functions:
            return
        staged = self._staging or defer
        if staged:
            self._mark_dirty()
        del self.functions[key]
        self.order.remove(key)
        if not staged:
            self.restart()

    def _mark_dirty(self):
        if self._before is None:
            self._before = dict(self.functions)

    def settled(self):
        """Restart once with the staged functions, if any changed."""
        before, self._before = self._before, None
        if before is None:
            return
        self._failure = None
        try:
            self.restart()
        except Exception as exc:  # noqa: BLE001 - keep the unaffected functions
            self._failure = (str(exc) or exc.__class__.__name__,)
            boarddev.log("usbdev.device.endpoints", "Starting the combined USB functions failed.", exc)
            self.order = [k for k in self.order if before.get(k) is self.functions[k]]
            self.functions = {k: self.functions[k] for k in self.order}
            try:
                self.restart()
            except Exception as restore:  # noqa: BLE001 - fall back to the builtin serial port
                boarddev.log("usbdev.device.endpoints", "Restoring the USB functions failed.", restore)
                self.functions.clear()
                self.order[:] = []
                try:
                    self.restart()
                except Exception as serial:  # noqa: BLE001 - let every affected provider report the failure
                    boarddev.log("usbdev.device.endpoints", "Restoring the USB serial port failed.", serial)
        callbacks, self._release_after = self._release_after, []
        for release in callbacks:
            try:
                release()
            except Exception as exc:  # noqa: BLE001 - the other resources still need releasing
                boarddev.log("usbdev.device.endpoints", "Releasing a USB function failed.", exc)

    def names(self):
        """What the port offers the host now, as a person calls each (`NAMES`)."""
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
        port did, taking it over. The port's interfaces are told the host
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
            except Exception as exc:  # noqa: BLE001 - each one is told, whatever another does
                boarddev.log("usbdev.device.endpoints", "Resetting the displaced USB interface failed.", exc, quiet=True)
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
port.bind_registry(endpointkit.registry)


class DeviceProvider(endpointkit.Provider):
    """One thing the board can be over USB, as one endpoint: the host.

    Subclasses write `turn_on` and `turn_off`, and `interface` for what
    tells when the host has set the function up.
    """

    remember = False
    transport = "usb"
    role = endpointkit.OFFER

    def __init__(self, kind, port):
        devside.add(kind)
        endpointkit.Provider.__init__(self, kind, devside.provider_name("usb", kind))
        self.port = port
        self.on = False
        self._seen = None
        self._epoch = 0
        self._port_failure = None
        #: The registry `register` added this to, told when a program takes the port.
        self.registry = None

    def keeps(self, local_id):
        """Keep active modes only when the port is set to restore them."""
        return self.port.keep_on_start and self.name + ":" + local_id != self.off_id()

    def settled(self):
        self.port.settled()
        failure = self.port.last_failure
        if failure is None or failure is self._port_failure:
            return
        self._port_failure = failure
        if self.on and self.interface() not in self.port.interfaces():
            self.on = False
            self._seen = None
            self.let_go()
            raise OSError(failure[0])

    def interface(self):
        """The interface whose ``is_open`` says the host uses it, or None."""
        return None

    def open(self):
        """True once the host has set the function up."""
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
        return [self._offer("0", devside.USB_LABEL, state)]

    def _offer(self, local_id, label, state, protocol=None, resources=None):
        caps = {"role": devside.ROLE, "device_name": "USB port"}
        if protocol is not None:
            caps["protocol"] = protocol
        return self.endpoint(local_id, label, state, caps, resources, device=_LOCAL_DEVICE)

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
                boarddev.log("usbdev.device.endpoints", "Turning off the %s role failed." % self.kind, exc)
        return True

    def off_id(self):
        """The endpoint chosen when the role is off; None for nothing."""
        return None

    def let_go(self):
        """Forget the function, which a program's own start of the port took off it."""

    def apply(self, endpoint, chosen):
        staging, self.port._staging = self.port._staging, True
        try:
            self._apply_selection(endpoint, chosen)
        finally:
            self.port._staging = staging

    def _apply_selection(self, endpoint, chosen):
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
    """The board as a keyboard, a mouse or a gamepad to the host."""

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
    """The board's files on the host: as a portable device (MTP), or the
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
    #: own changes to its files while the host browses them. Listing a
    #: folder on flash is slow, so the look carries on over several polls,
    #: the folder the host listed last first, and the program on the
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
        return self._offer(local_id, label, state, protocol, resources)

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

    def _apply_selection(self, endpoint, chosen):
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
        from usbdev.device.mtp import MTPInterface

        self.itf = MTPInterface(name=_product())
        try:
            self.port.add("mtp", self.itf)
        except Exception:
            self.itf = None
            raise

    def _share_card(self):
        from usbdev.device.msc import MSCInterface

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
            if self.port._before is None:
                deinit()
            else:
                self.port._release_after.append(deinit)


class NetOut(DeviceProvider):
    """A network link from the host to the board (CDC-NCM).

    The host gets an address from the board, and the endpoint's caps
    give the board's own (``address``) once the link is up.
    """

    def __init__(self, port):
        DeviceProvider.__init__(self, "net.out", port)
        self.itf = None

    def interface(self):
        return self.itf

    def open(self):
        # The firmware moves this function's frames, so the interface's own
        # is_open never turns True: the link being up says the host has it.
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
        from usbdev.device.net import NCMInterface

        self.itf = NCMInterface()
        self.port.add("ncm", self.itf)

    def turn_off(self):
        self.itf = None
        self.port.remove("ncm")

    def let_go(self):
        self.itf = None


class _TaskOut(DeviceProvider):
    """A USB role with a task that belongs to one activation."""

    def __init__(self, kind, port):
        DeviceProvider.__init__(self, kind, port)
        self._token = None
        self._task = None

    def _spawn(self):
        token = object()
        with hold():
            self._token = token
            self._task = background(self._run(token))

    async def _run(self, token):
        try:
            await self._loop(token)
        except Exception as exc:  # noqa: BLE001 - report the stopped stream
            boarddev.log("usbdev.device.endpoints", self._stopped_message, exc)
        finally:
            with hold():
                if self._token is token:
                    self._token = self._task = None

    def _stop(self):
        with hold():
            task = self._task
            # Invalidate before cancelling. A suspended task may unwind after
            # the role has released its hardware or opened it again.
            self._token = self._task = None
            if task is None:
                return
            if sys.implementation.name == "micropython":
                aio = multimer.asyncio
                try:
                    current = aio.current_task()
                except RuntimeError:
                    current = None
                if task is current:
                    # A timer callback can interrupt this task. MicroPython
                    # requires another task to cancel it.
                    aio.create_task(_cancel(task))
                    return
            task.cancel()

    def turn_off(self):
        with hold():
            self._stop()
            try:
                self.port.remove(self._function)
            finally:
                self._release()

    def let_go(self):
        with hold():
            self._stop()
            self._release()


async def _cancel(task):
    task.cancel()


class _MicRead:
    """Hold multimer delivery during each synchronous part of an async read."""

    def __init__(self, card, token, read):
        self.card = card
        self.token = token
        self.read = read

    def __iter__(self):
        value = None
        try:
            while True:
                with hold():
                    if self.card._token is not self.token:
                        return 0
                    try:
                        pending = self.read.send(value)
                    except StopIteration as done:
                        return done.value
                value = yield pending
        finally:
            self.read.close()

    __await__ = __iter__


class CameraOut(_TaskOut):
    """The board's camera as a webcam to the host (UVC, MJPEG).

    Its endpoints are ``"0"`` for the USB host and ``"off"``. The kind takes
    one choice at a time, so turning the webcam off is a choice too.

    While it's on, a background task scales the camera's frames to the
    size the host chose, encodes them as JPEG and queues them for the
    port. The scaler, encoder and port send path run on the chip.
    The camera opens in its landscape mode nearest 4:3, and the frame is cut
    to 4:3 from its middle.

    Args:
        port (Port): the USB device port.
        camera (callable): opens the camera, taking cameraio's keywords;
            ``board_peripherals.camera`` when None.
    """

    ON = "0"
    OFF = "off"
    #: The sizes the host can choose from, the largest first, as it's offered.
    SIZES = ((640, 480), (320, 240))
    FPS = 30
    QUALITY = 80
    _function = "uvc"
    _stopped_message = "The USB webcam stopped."

    def __init__(self, port, camera=None):
        _TaskOut.__init__(self, "camera.out", port)
        self.camera = camera
        self.cam = None
        self.itf = None
        self.encoder = None
        self.crop = None
        #: Frames sent since the webcam went on.
        self.frames = 0
        self._bufs = {}

    def interface(self):
        return self.itf

    def scan(self):
        self._seen = self.open()
        state = endpointkit.CONNECTED if self._seen else endpointkit.AVAILABLE
        return [self._offer(self.ON, devside.USB_LABEL, state, "uvc"),
                self.endpoint(self.OFF, "Off", endpointkit.AVAILABLE, {"role": devside.ROLE})]

    def off_id(self):
        return self.name + ":" + self.OFF

    def _apply_selection(self, endpoint, chosen):
        if endpoint.local_id == self.OFF:
            if chosen and self.on:
                self.on = False
                self.turn_off()
            self._seen = None
            return
        DeviceProvider._apply_selection(self, endpoint, chosen)

    def turn_on(self):
        from usbdev.device.video import CameraInterface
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
        try:
            self._spawn()
        except Exception:
            self.turn_off()
            raise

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

    async def _loop(self, token):
        period = 1000 // self.FPS
        last = ticks_add(ticks_ms(), -period)
        while self._token is token:
            wait = period - ticks_diff(ticks_ms(), last)
            if wait <= 0:
                wait = 5
                # multimer callbacks can turn the webcam off between bytecodes.
                with hold():
                    if self._token is not token:
                        return
                    started = ticks_ms()
                    if self.step():
                        last = started
                        wait = max(0, period - ticks_diff(ticks_ms(), last))
            await asleep_ms(wait)

    def step(self):
        """Send the camera's next frame at the size the host chose; False
        when the host isn't watching, the port has no room, or no frame
        came."""
        itf = self.itf
        if itf is None or not itf.streaming or not itf.wants_frame():
            return False
        w, h = itf.width, itf.height
        buf = self._bufs.get((w, h))
        if buf is None:
            buf = self._bufs[(w, h)] = _aligned(w * h * 2)
        if self.cam.capture_scaled(buf, w, h, src_rect=self.crop, timeout=0) is None:
            return False
        jpeg = self.encoder.encode(buf, w, h)
        # A busy picture can come out over the size the host was told a
        # frame can be: that one is left out, rather than stopping the webcam.
        if len(jpeg) > itf.frame_bytes or not itf.write_frame(jpeg):
            return False
        self.frames += 1
        return True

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


class SoundCardOut(_TaskOut):
    """The board as a sound card to the host (UAC2): a speaker it plays
    to, a microphone it records from, or a headset that is both at once.

    Its endpoints are the three, ``"speaker"``, ``"mic"`` and ``"headset"``,
    each listed where the board has what it needs, and ``"off"``. One is
    chosen at a time: a headset is the speaker and the microphone as one
    device, which is how a call app on the computer finds the pair, and the
    board has one output and one microphone to give.

    What the host plays goes from the USB interrupt into a ring that the
    board's audio pump plays through ``audio_out``, mixed with whatever else
    the board is playing. What the host records comes from ``pcm_in``: a
    background task keeps `QUEUE_MS` of it waiting in the port's ring, so
    the host still has sound during garbage collection or a redraw.
    A pause that nearly empties the ring
    deepens the queue for the rest of the recording, up to `QUEUE_MAX_MS`,
    and the queue is kept at its depth by sending one sample more or fewer
    now and then, never by dropping a piece of sound. `dropped`,
    `underruns` and `slipped` count what a recording lost, the gaps it got
    and the samples stepped. The host's volume and mute set the board's
    output volume and its microphone's gain, at each poll.

    Args:
        port (Port): the USB device port.
        audio_out (callable): opens the board's output, taking an
            ``AudioFormat``; ``board_peripherals.audio_out`` when None.
        pcm_in (callable): opens the board's microphone, taking an
            ``AudioFormat``; ``board_peripherals.pcm_in`` when None.
        speaker (bool): offer the speaker.
        microphone (bool): offer the microphone; with both, the headset too.
    """

    SPEAKER = "speaker"
    MIC = "mic"
    HEADSET = "headset"
    OFF = "off"
    LABELS = {SPEAKER: "Speaker", MIC: "Microphone", HEADSET: "Headset"}
    RATE = 48000
    CHANNELS = 2
    #: The board's output volume, 0 to 100, at the host's full volume.
    VOLUME = 85
    #: How much of the microphone's sound waits for the host, in milliseconds,
    #: when a recording starts.
    QUEUE_MS = 100
    #: The deepest the queue grows to ride out the board's pauses, in milliseconds.
    #: Sound arriving while this much waits (the host reads too slowly) is dropped.
    QUEUE_MAX_MS = 160
    #: How much sound is left waiting after the longest pause, once the queue has deepened for it.
    MARGIN_MS = 20
    #: Chunks between two one-sample steps that keep the queue at its depth.
    SLIP_EVERY = 4
    #: The longest gap between two reads, in milliseconds, that isn't one of the
    #: board's pauses: the task wakes every 10 ms and reads what has arrived.
    PAUSE_MS = 24
    #: Chunks after one of the board's pauses before the queue's depth is judged again.
    SETTLE = 32
    #: How often, in milliseconds, the host's clock is steered to the speaker's ring.
    SERVICE_MS = 5
    #: How much of the microphone's sound moves at a time, in milliseconds.
    CHUNK_MS = 4
    _function = "uac"
    _stopped_message = "The USB sound card stopped."

    def __init__(self, port, audio_out=None, pcm_in=None, speaker=True, microphone=True):
        _TaskOut.__init__(self, "soundcard.out", port)
        self.audio_out = audio_out
        self.pcm_in = pcm_in
        self.speaker = speaker
        self.microphone = microphone
        self.mode = None
        self.itf = None
        self.out = None
        self.pcm = None
        self.ring = None
        self._gain = None
        self._levels = (None, None)
        self._chunk = None
        self._ms_bytes = 0
        self._target = 0
        self._level = 0
        self._read_at = 0
        self._sent = -1
        self._took_at = 0
        self._taking = False
        self._since_slip = 0
        #: Bytes of the microphone's sound dropped while the host recorded,
        #: because `QUEUE_MAX_MS` was already waiting: sound the recording lost.
        self.dropped = 0
        #: Bytes let go while the host had the stream open but wasn't
        #: taking packets (as a recording starts): none of it was due in the
        #: recording.
        self.skipped = 0
        #: Times the queue ran dry while the host recorded (it got short
        #: packets: a gap in the recording).
        self.underruns = 0
        #: Sample frames sent more (positive) or fewer (negative) to keep the queue's depth.
        self.slipped = 0
        self._recording = False

    def interface(self):
        return self.itf

    def ways(self):
        """The local ids of what this board can be, in the order they're listed."""
        found = []
        if self.speaker:
            found.append(self.SPEAKER)
        if self.microphone:
            found.append(self.MIC)
        if self.speaker and self.microphone:
            found.append(self.HEADSET)
        return found

    def scan(self):
        self._seen = self.open()
        found = []
        for way in self.ways():
            state = endpointkit.CONNECTED if self._seen and self.mode == way else endpointkit.AVAILABLE
            found.append(self._offer(way, self.LABELS[way], state, "uac"))
        found.append(self.endpoint(self.OFF, "Off", endpointkit.AVAILABLE, {"role": devside.ROLE}))
        return found

    def off_id(self):
        return self.name + ":" + self.OFF

    def poll(self):
        if self.on and self.itf is not None:
            self._follow()
            if self.out is not None:
                self.out.service()
        return DeviceProvider.poll(self)

    def _apply_selection(self, endpoint, chosen):
        way = endpoint.local_id
        if way == self.OFF:
            if chosen and self.on:
                self.on = False
                self.turn_off()
        elif chosen and self.mode != way:
            if self.on:
                self.on = False
                self.turn_off()
            self._start(way)
            self.on = True
            self._epoch = self.port.lost
        elif not chosen and self.mode == way and self.on:
            self.on = False
            self.turn_off()
        self._seen = None  # the next poll shows the state

    def _start(self, way):
        from audiodev import AudioFormat
        from usbdev.device import audio

        fmt = AudioFormat(self.RATE, self.CHANNELS, 16)
        ms_bytes = self.RATE // 1000 * self.CHANNELS * 2
        plays = way != self.MIC
        records = way != self.SPEAKER
        try:
            if plays:
                from audiodev import pump

                self.ring = pump.Ring(sample_rate=self.RATE, channel_count=self.CHANNELS, frames=480, capacity=8)
                self.out = _role("audio_out", self.audio_out)(fmt)
            if records:
                self.pcm = _role("pcm_in", self.pcm_in)(fmt)
                self.pcm.open()
                self._gain = getattr(self.pcm, "gain", None)
            # Use one name for all three. A USB host can keep the first
            # name it sees for a device, whichever role you choose later.
            name = _product()
            label = (name + " sound card") if name else "Sound card"
            mic_bytes = (self.QUEUE_MAX_MS + 2 * self.CHUNK_MS) * ms_bytes
            if way == self.HEADSET:
                itf = audio.HeadsetInterface(sink=self.ring, mic_ring_bytes=mic_bytes, interface_str=label)
            elif plays:
                itf = audio.SpeakerInterface(sink=self.ring, interface_str=label)
            else:
                itf = audio.MicrophoneInterface(mic_ring_bytes=mic_bytes, interface_str=label)
            self.itf = itf
            self.port.add("uac", itf)
            if plays:
                self.out.play(self.ring)
        except Exception:
            self._release()
            raise
        self.mode = way
        self._levels = (None, None)
        self._follow()
        self._chunk = bytearray(self.CHUNK_MS * ms_bytes)
        self._ms_bytes = ms_bytes
        self.dropped = self.skipped = self.underruns = self.slipped = 0
        self._recording = False
        try:
            self._spawn()
        except Exception:
            self.turn_off()
            raise

    def _follow(self):
        """Set the board's volume and gain to what the host chose."""
        itf = self.itf
        out = mic = None
        if self.out is not None:
            out = _level(itf.mute, itf.volume, self.VOLUME)
        if self.pcm is not None and self._gain is not None:
            mic = _level(itf.mic_mute, itf.mic_volume, self._gain)
        if out is not None and out != self._levels[0]:
            self.out.set_volume(out)
        if mic is not None and mic != self._levels[1]:
            self.pcm.set_gain(mic)
        self._levels = (out, mic)

    async def _loop(self, token):
        with hold():
            if self._token is not token:
                return
            pcm, chunk = self.pcm, self._chunk
            aread = getattr(pcm, "areadinto", None)
        while self._token is token:
            with hold():
                if self._token is not token:
                    return
                itf = self.itf
                if self.ring is not None:
                    itf.service()
                if aread is not None:
                    read = aread(chunk)
                elif pcm is not None:
                    n = pcm.readinto(chunk)
            if pcm is None:
                await asleep_ms(self.SERVICE_MS)
                continue
            if aread is not None:
                n = await _MicRead(self, token, read)
            with hold():
                if self._token is not token:
                    return
                if n:
                    self._queue_chunk(itf, n)
            # A pump read waits only on an empty ring, so successive reads
            # drain the backlog after a pause. A synchronous source still
            # needs an opportunity to give the loop back.
            if aread is None or not n:
                await asleep_ms(0 if n else self.CHUNK_MS)

    def step(self):
        """Steer the host's clock to the speaker's ring, then move the
        microphone's next chunk to the host.

        The microphone is read all the time, which paces the loop. While
        the host isn't recording, the chunk and anything left waiting
        are let go, so a recording starts with now. While the host has
        the stream open but takes no packets (Windows opens it a moment
        before it reads), the queue waits at its depth in silence and the
        sound is counted in `skipped`. So the recording starts with
        `QUEUE_MS` of silence, then the microphone, unbroken.

        While the host takes packets, every chunk goes to it. When the
        board paused for so long that the queue nearly ran dry, the queue
        deepens to ride out that pause with `MARGIN_MS` to spare, up to
        `QUEUE_MAX_MS`; a pause that did run it dry is counted in
        `underruns`. The queue is held at its depth by sending one sample
        frame more or fewer every `SLIP_EVERY` chunks while it's off by more
        than two chunks, which also keeps the board's microphone clock and
        the host's in step. Only a chunk that finds `QUEUE_MAX_MS`
        already waiting is dropped, and counted in `dropped`."""
        itf = self.itf
        if self.ring is not None:
            itf.service()
        if self.pcm is None:
            sleep_ms(self.SERVICE_MS)
            return
        self._queue_chunk(itf, self.pcm.readinto(self._chunk))

    def _queue_chunk(self, itf, n):
        now = ticks_ms()
        gap = ticks_diff(now, self._read_at)
        self._read_at = now
        mic = itf.mic
        if not itf.recording:
            self._recording = False
            while mic.any():
                mic.readinto(self._chunk)
            return
        ms = self._ms_bytes
        stream = itf.mic_stats()[0]
        sent = stream[0] if stream else 0
        if not self._recording:
            self._recording = True
            self._target = self.QUEUE_MS * ms
            self._fill(mic, self._target)
            self._level = self._target
            self._sent = sent
            self._took_at = ticks_add(now, -1000)
            self._taking = False
            self._since_slip = 0
        if sent != self._sent:
            self._sent = sent
            self._took_at = now
        waiting = mic.any()
        if ticks_diff(now, self._took_at) > 2 * self.CHUNK_MS:
            # The host has the stream open but isn't taking packets (as
            # a recording starts): the sound was never due in the recording.
            # Keep the queue at its depth in silence, so the recording starts
            # with silence and then the sound, unbroken.
            self._taking = False
            self.skipped += n
            self._fill(mic, self._target)
            return
        elif not self._taking:
            # It started taking packets from a queue at its depth. What it
            # took since the last chunk is made up by the sound read from
            # now on, so there's nothing to top up: silence added here would
            # stay in the queue as extra depth.
            self._taking = True
            self._level = self._target
        if waiting + n > self.QUEUE_MAX_MS * ms:
            self.dropped += n
            return
        if waiting < self.MARGIN_MS * ms:
            # A pause nearly emptied the queue: deepen it to ride out the
            # next one with MARGIN_MS to spare. If it ran dry, the host
            # already got a gap; the silence goes into that same gap, and the
            # sound the pause held back, read now, makes up the rest.
            want = (gap + self.MARGIN_MS) * ms
            top = (self.QUEUE_MAX_MS - 2 * self.CHUNK_MS) * ms
            self._target = min(top, max(self._target, want))
            if waiting == 0:
                self.underruns += 1
                self._fill(mic, self.MARGIN_MS * ms)
                waiting = mic.any()
        chunk = memoryview(self._chunk)[:n]
        level = waiting + n
        if gap > self.PAUSE_MS:
            # The board paused: the sound it held back comes now, in a rush.
            # Let the queue settle before judging its depth.
            self._since_slip = -self.SETTLE
        self._since_slip += 1
        if self._since_slip <= 0:
            self._level = level
        else:
            self._level += (level - self._level) // 16
        frame = self.CHANNELS * 2
        if self._since_slip >= self.SLIP_EVERY and n > frame:
            if self._level > self._target + 2 * self.CHUNK_MS * ms:
                chunk = chunk[: n - frame]
                self.slipped -= 1
                self._since_slip = 0
            elif self._level < self._target - 2 * self.CHUNK_MS * ms:
                mic.write(chunk[:frame])
                self.slipped += 1
                self._since_slip = 0
        mic.write(chunk)

    def _fill(self, mic, depth):
        """Top the queue up with silence to *depth* bytes."""
        silence = bytes(len(self._chunk))
        while mic.any() + len(silence) <= depth and mic.write(silence):
            pass

    def _release(self):
        out, pcm = self.out, self.pcm
        self.out = self.pcm = self.ring = self.itf = self.mode = None
        try:
            if out is not None:
                out.stop()
                out.close()
        finally:
            if pcm is not None:
                pcm.close()


def _role(name, given):
    """*given*, or the board config's *name* when it's None."""
    if given is not None:
        return given
    import board_peripherals

    return getattr(board_peripherals, name)


def _level(mute, volume, top):
    """*top* scaled by the host's *volume* (1/256 dB, -50 dB to 0) and
    *mute*: a 0 to 100 level for the board's output or microphone."""
    if mute:
        return 0
    db = max(-50 * 256, min(0, volume))
    return round(top * (1 + db / (50 * 256)))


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
        import cameraio
        import board_peripherals
    except ImportError:
        return False
    if not hasattr(board_peripherals, "camera"):
        return False
    available = getattr(cameraio, "available", None)
    return available is None or bool(available())


def _has_role(name):
    """True when the board config has *name*."""
    try:
        import board_peripherals
    except ImportError:
        return False
    return hasattr(board_peripherals, name)


def _has(module):
    """True when *module* (a USB function's package) is installed."""
    try:
        __import__(module)
    except ImportError:
        return False
    return True


_registered = []


def register(registry=None, card=None, camera=None, audio_out=None, pcm_in=None):
    """Register a provider for each thing this board can be over USB.

    Args:
        registry (endpointkit.Registry): where to register; endpointkit's own
            when None.
        card (callable): makes the SD card's block device, for a board config
            without ``sdcard``; the card as a drive is listed only with one
            or the other.
        camera (callable): opens the camera, for a board config without
            ``camera``; the webcam is listed only with one or the other.
        audio_out (callable): opens the board's output, for a board config
            without ``audio_out``; the speaker is listed only with one or
            the other.
        pcm_in (callable): opens the board's microphone, for a board config
            without ``pcm_in``; the microphone is listed only with one or
            the other.

    Returns:
        list: the providers registered; empty when no package for a USB
        function is installed.

    Raises:
        OSError: this firmware can't be a USB device.
    """
    if not _can_be_device():
        raise OSError("this firmware can't be a USB device")
    reg = registry if registry is not None else endpointkit.registry
    port.bind_registry(reg)
    made = []
    try:
        import usb_hid
    except ImportError:
        usb_hid = None
    if usb_hid is not None and getattr(usb_hid, "HIDInterface", None) is not None:
        hid = Hid(port, usb_hid)
        made.extend(HidOut(kind, port, hid) for kind in ("keys.out", "pointer.out", "gamepad.out"))
    files = _has("usbdev.device.mtp")
    drive = _has("usbdev.device.msc") and (card is not None or _has_card())
    if files or drive:
        made.append(StorageOut(port, card, files, drive))
    if _has("usbdev.device.net") and _has_ncm():
        made.append(NetOut(port))
    if _has("usbdev.device.video") and _has("jpegio") and (camera is not None or _has_camera()):
        made.append(CameraOut(port, camera))
    if _has("usbdev.device.audio") and _has("audiodev"):
        try:
            from audiodev import pump
        except ImportError:
            speaker = False
        else:
            # Older frozen audiodev builds have only the no-argument probe.
            speaker = (hasattr(pump, "Ring") and pump.available("Ring")
                       and (audio_out is not None or _has_role("audio_out")))
        microphone = pcm_in is not None or _has_role("pcm_in")
        if speaker or microphone:
            made.append(SoundCardOut(port, audio_out, pcm_in, speaker, microphone))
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
