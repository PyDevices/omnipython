# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Follow USB and Bluetooth mice, keyboards and gamepads on a board.

An `App <appdev.App>` made from a board config follows them for you: plug a
mouse or a keyboard into the host port, or choose a Bluetooth one, and the
App gains a `Mouse <appdev.Mouse>` or a `Keyboard <appdev.Keyboard>`. Its
program gets ``MOUSEMOTION``, ``MOUSEBUTTONDOWN``/``UP``, ``MOUSEWHEEL`` and
``KEYDOWN``/``KEYUP`` events the way it gets a touch, and ``appdev.lvgl``
gives LVGL a pointer with a cursor and a keypad. Pull the last one out and
the device goes again.

Every mouse in use moves the one `Mouse`, and every keyboard types on the
one `Keyboard`. The ones in use are those chosen under endpointkit's
``pointer`` and ``keys`` kinds, or every one plugged into the host port
when automatic following is on and none is chosen. A Bluetooth one is read while it's chosen,
once ``endpointkit.providers.bthid`` is registered (applibs.app's Shell registers it, with the devices
paired before).

Gamepads send joystick events, and also move and click the mouse while
``App.gamepad_pointer`` is True. USB devices are followed automatically
while none is chosen and the kind's automatic selection is on.

The host port is followed on boards in `USB_HOST_APART`, where
``board_config.usb_host_port`` enables it, or where it is already running.
If a USB host is using the same controller, startup waits and tries again on
the next look. Finding a
device is a look at the host's plug counters once a second, and nothing is
read until an input is in use. A computer's mouse and keyboard
come through its window (``HOST``) instead, and nothing here runs there.
"""

import boarddev

import errno
import sys

import inputevents
import multimer

from .devices import Keyboard, Mouse, _HidPad

#: How often to look for an input plugged in, pulled out or chosen, in ms.
LOOK_MS = 1000

#: Chips eligible for automatic USB host startup and whether to use full speed.
#: A USB host using the same controller can defer automatic startup.
#: On an ESP32-S2 or S3 the host and the REPL share the one port, so the
#: host port is used there only once something else has started it.
USB_HOST_APART = {"ESP32P4": False, "ESP32S31": False, "STM32H747": True}

_HOSTS = ("linux", "win32", "darwin", "webassembly", "emscripten")
_EBUSY = getattr(errno, "EBUSY", 16)
_ENODEV = getattr(errno, "ENODEV", 19)
_LED_CAPS = 0x02  # in a HID keyboard's LED output report
# Event button numbers (1 left, 2 middle, 3 right) as HID report bits.
_BUTTON_BITS = {1: 0x01, 2: 0x04, 3: 0x02}
_KINDS = ("keys", "pointer", "gamepad")

_follower = []


def on_board():
    """True on a board running MicroPython: a computer's or a browser's
    mouse and keyboard come through its window instead."""
    return sys.platform not in _HOSTS and sys.implementation.name == "micropython"


def _machine():
    return getattr(sys.implementation, "_machine", "").replace("-", "").upper()


def usb_host_start():
    """How to start this board's USB host port: ``{"full_speed": ...}``,
    ``{}`` when it's running already, or None to leave it alone (no host
    in this firmware, a desktop or browser, or no automatic startup)."""
    return _usb_host_start(None)


def _usb_host_start(board_config):
    if not on_board():
        return None
    try:
        import usb.core
    except ImportError:
        return None
    if usb.core.stats() is None:
        return None
    if board_config is None:
        board_config = sys.modules.get("board_config")
    try:
        port = board_config.usb_host_port
    except AttributeError:
        port = None
    else:
        if not (isinstance(port, bool) or (isinstance(port, str) and port == "full_speed")):
            raise ValueError('usb_host_port must be True, False or "full_speed"')
    if usb.core.running():
        return {}
    if port is False:
        return None
    if port is not None:
        return {"full_speed": port == "full_speed"}
    machine = _machine()
    for chip, full_speed in USB_HOST_APART.items():
        if chip in machine:
            return {"full_speed": full_speed}
    return None


def register_usb(registry=None):
    """Register what's plugged into the USB host port (``usbdev.host.endpoints``)
    in *registry*, unless it is already, starting the port where
    `usb_host_start` says to.

    Args:
        registry (endpointkit.Registry): endpointkit's own when None.

    Returns:
        bool: True when it's registered. False where there's no host port
        to follow, while a USB host is using the port, or when endpointkit
        or usbdev-host-endpoints isn't installed.
    """
    return bool(_register_usb(registry))


def _register_usb(registry, board_config=None):
    # register_usb's answer, or None while a USB host has the port.
    if _usb_host_start(board_config) is None:
        return False
    try:
        import endpointkit
        from usbdev.host import endpoints
    except ImportError:
        boarddev.log("appdev.hid", "Install endpointkit and usbdev-host-endpoints to use USB host mice and keyboards.")
        return False
    reg = registry if registry is not None else endpointkit.registry
    if usb_registered(reg):
        return True
    # Join the host if something started it while the imports ran.
    plan = _usb_host_start(board_config)
    if plan is None:
        return False
    if plan:
        import usb.core

        try:
            usb.core.start(**plan)
        except OSError as e:
            if (getattr(e, "errno", None) or (e.args and e.args[0])) == _EBUSY:
                return None
            raise
    endpoints.register(reg, start=False)
    return True


def _import_usb():
    """Import what following the USB host port takes, where it's installed."""
    try:
        import endpointkit  # noqa: F401
        from usbdev.host import endpoints, hid  # noqa: F401
    except ImportError:
        pass  # register_usb says what's missing at the first look


def usb_registered(registry):
    """True when *registry* has the USB host port's providers already."""
    endpoints = sys.modules.get("usbdev.host.endpoints")
    provider = getattr(endpoints, "UsbProvider", None)
    return provider is not None and any(isinstance(p, provider) for p in registry.providers())


def follow(app):
    """Follow the board's HID inputs for *app*: the one `Follower`,
    made the first time and handed to each App after. None on a computer
    or in a browser."""
    if not on_board():
        return None
    if _follower:
        _follower[0].bind(app)
    else:
        _follower.append(Follower(app))
    return _follower[0]


def follower():
    """The `Follower` `follow` made, or None."""
    return _follower[0] if _follower else None


class Follower:
    """Add active mice, keyboards and gamepads to an App.

    Args:
        app (appdev.App): the App the devices are registered with.
        registry (endpointkit.Registry): where the USB and Bluetooth
            providers are; endpointkit's own when None.
        look_ms (int): how often to look for changes.
    """

    def __init__(self, app, registry=None, look_ms=LOOK_MS):
        self.app = None
        self.registry = registry
        #: The one mouse every mouse in use moves.
        self.mouse = None
        #: The one keyboard every keyboard in use types on.
        self.keyboard = None
        #: endpoint id -> (``usbdev.host.hid.Device``, kind), for each USB one open.
        self.open = {}
        self._gone = {}  # endpoint id -> the usb.core.Device that went away under it
        self._usb = False
        self._core = self._endpoints = self._hid = None
        self._bthid = self._generic = None
        self._bt_kinds = ()
        self._pads = {}
        self._pad_events = []
        self._next_pad = -1
        self._pad_click = self._usb_buttons = 0
        self._pointer_at = None
        self._counters = None
        self._bt_buttons = 0
        self._listening = self._changed  # kept: endpointkit unsubscribes by identity
        self._subscribed = False
        self._timer = None
        self._later = None
        self._waiting = False  # an update is due on self._later
        self._board_config = None
        self._enabled = boarddev.env_int("PLUG_AND_PLAY", 1) != 0
        self._started = False
        self.bind(app)
        if not self._enabled:
            return
        # The host port starts at the first look, not here: the App's first
        # frame doesn't wait for it. What that look runs is imported here,
        # though: on a board the look is a scheduled callback, which can run
        # in the middle of an import this thread has started (of endpointkit,
        # say), and an import from the callback would get that module half made.
        if _usb_host_start(self._board_config) is not None:
            _import_usb()
        self._timer = multimer.every(look_ms, self._look, name="appdev.hid")

    def _start(self):
        self._started = True  # first: a look can run in the middle of this one
        registered = _register_usb(self.registry, self._board_config)
        if registered is None:
            self._started = False  # a USB host has the port, so the next look tries again
        elif registered:
            import usb.core
            from usbdev.host import endpoints, hid

            self._core = usb.core
            self._endpoints = endpoints
            self._hid = hid
            self._usb = True
            self._subscribe()

    def bind(self, app):
        """Register the devices in use with *app* instead of the App before
        it; None leaves them with no App until the next one."""
        old = self.app
        if old is not app:
            for ep_id in list(self._pads):
                if ep_id is not None:
                    self._close(ep_id)
            self._pads.clear()
            self._pad_events.clear()
            self._sync_click()
            self._pointer_at = None
        for dev in (self.mouse, self.keyboard):
            if dev is not None and old is not None and dev in old.devices:
                old.unregister(dev)
        self.app = app
        if app is not None:
            self._board_config = getattr(app, "_board_config", None)
            if self._timer is not None:
                self.update()

    def _reg(self):
        if self.registry is None:
            import endpointkit

            self.registry = endpointkit.registry
        return self.registry

    def _subscribe(self):
        if not self._subscribed:
            reg = self._reg()
            for kind in _KINDS:
                reg.subscribe(kind, self._listening)
            self._subscribed = True

    def _changed(self, event, kind):
        # Heard from inside a read (a Bluetooth link pumped by LVGL's pointer
        # read): adding or removing a device there would delete the input
        # LVGL is reading, so the change waits for a timer of its own. A
        # board can fire it before after() returns, so the flag is set first.
        if not self._waiting:
            self._waiting = True
            self._later = multimer.after(1, self._update_later, name="appdev.hid.update")

    def _update_later(self, timer):
        self._waiting = False
        self.update()

    def _look(self, timer=None):
        if not self._enabled:
            return
        if not self._started:
            self._start()
        if self._bthid is None:
            # bthid is in sys.modules from the moment its import starts, and
            # this look can run in the middle of it: until registered() is
            # defined, leave it to the next look.
            bthid = sys.modules.get("endpointkit.providers.bthid")
            registered = getattr(bthid, "registered", None)
            if registered is not None and registered():
                self._bthid = bthid
                self._subscribe()
                self.update()
        moved = False
        if self._usb:
            counters = self._core.counters()
            moved = counters != self._counters
            self._counters = counters
        # The registry's poll lists a USB device that came or went, and keeps
        # a chosen Bluetooth one connected.
        if moved or self._bt_kinds:
            self._reg().poll()
        if moved:
            self.update()

    # -- what's in use ----------------------------------------------------------

    def usb_in_use(self, kind):
        """The USB endpoints chosen for *kind*, or every one plugged in
        while none is chosen and the kind allows automatic following."""
        if not self._usb:
            return []
        reg = self._reg()
        auto = getattr(reg, "auto", None)
        if reg.selection(kind) or (auto is not None and not auto(kind)):
            found = reg.selected(kind)
        else:
            found = reg.endpoints(kind)
        return [ep for ep in found if self._endpoints.device(ep) is not None]

    def _bt_in_use(self, kind):
        return kind in self._bt_kinds

    def update(self):
        """Open and close USB inputs and update the App's devices to match."""
        if not self._enabled:
            return
        if self._usb:
            self._update_usb()
        bthid = self._bthid
        if bthid is not None:
            links = bthid.links()
            self._bt_kinds = tuple(kind for kind in _KINDS if any(link.chosen.get(kind) for link in links))
        self._fit_mouse()
        self.keyboard = self._fit(self.keyboard, self._in_use("keys"), self._make_keyboard)

    def _in_use(self, kind):
        return self._bt_in_use(kind) or any(k == kind for _, k in self.open.values())

    def _fit_mouse(self):
        self._sync_click()
        pointer = self._pads and self.app is not None and self.app.gamepad_pointer
        if not pointer:
            self._pointer_at = None
        self.mouse = self._fit(self.mouse, pointer or self._in_use("pointer"), self._make_mouse)

    def _update_usb(self):
        hid = self._hid
        want = {}
        for kind in _KINDS:
            if kind == "gamepad" and self.app is None:
                continue
            for ep in self.usb_in_use(kind):
                want[ep.id] = (ep, kind)
        for ep_id in list(self._gone):
            got = want.get(ep_id)
            if got is None or self._endpoints.device(got[0]) is not self._gone[ep_id]:
                del self._gone[ep_id]
        for ep_id in list(self.open):
            got = want.get(ep_id)
            # A device of its own, until the host lists it again after a replug.
            if got is None or self._endpoints.device(got[0]) is not self.open[ep_id][0].dev:
                self._close(ep_id)
        for ep_id, (ep, kind) in want.items():
            if ep_id in self.open or ep_id in self._gone:
                continue
            dev = self._endpoints.device(ep)
            interface = self._endpoints.interface(ep)
            try:
                if kind == "gamepad":
                    if self._generic is None:
                        from usbdev.host import hid_generic

                        self._generic = hid_generic
                    device = self._generic.Gamepad(dev, interface=interface)
                    self._add_pad(ep_id, device)
                else:
                    protocol = hid.MOUSE if kind == "pointer" else hid.KEYBOARD
                    device = hid.Device(dev, protocol, interface=interface)
                self.open[ep_id] = (device, kind)
            except OSError as e:  # usb.core's USBError, or the host's own for a device gone
                if e.errno != _ENODEV:
                    boarddev.log("appdev.hid", "%s won't start." % ep.label, e)
                self._gone[ep_id] = dev
            except ValueError as e:
                boarddev.log("appdev.hid", "%s can't be read." % ep.label, e)
                self._gone[ep_id] = dev

    def _fit(self, dev, wanted, make):
        app = self.app
        if wanted:
            if dev is None and app is not None:
                dev = make()
            if app is not None and dev not in app.devices:
                app.register(dev)
        elif dev is not None and app is not None and dev in app.devices:
            app.unregister(dev)
        return dev

    def _make_mouse(self):
        return Mouse(self.app.primary, read=self._read_mice)

    def release(self, app):
        """*app* is ending: take the devices off it, and keep following for the next App."""
        if self.app is app:
            self.bind(None)

    def _make_keyboard(self):
        return Keyboard(read=self._read_keyboards, on_caps=self._caps)

    def _add_pad(self, ep_id, source):
        pad = _HidPad(source, self._next_pad)
        self._next_pad -= 1
        self._pad_events.append(inputevents.JoyDeviceAdded(
            inputevents.JOYDEVICEADDED, len(self._pads), pad.instance_id))
        self._pads[ep_id] = pad
        return pad

    def _remove_pad(self, ep_id):
        pad = self._pads.pop(ep_id)
        self._pad_events.append(inputevents.JoyDeviceRemoved(inputevents.JOYDEVICEREMOVED, pad.instance_id))

    def _poll_pads(self):
        if not (self._pads or self._pad_events or self._bt_in_use("gamepad")):
            return None
        if self._bt_in_use("gamepad"):
            source = self._bthid.pad()
        else:
            source = None
        bt = self._pads.get(None)
        if source is not (bt.source if bt is not None else None):
            if bt is not None:
                self._remove_pad(None)
            bt = self._add_pad(None, source) if source is not None else None
            self._fit_mouse()
        if bt is not None:
            bt.snapshot(self._pad_events)
        if self._pads:
            for ep_id in list(self._pads):
                if ep_id is not None:
                    self._read_pad(ep_id)
            self._sync_click()
        events, self._pad_events = self._pad_events, []
        return events

    def _read_pad(self, ep_id):
        pad = self._pads.get(ep_id)
        if pad is None:
            return
        generic = self._generic
        try:
            # Read at most a batch so a busy pad leaves time for the rest of the App.
            for _ in range(32):
                event = pad.source.read(-1)
                if event is None:
                    break
                kind, index, value = event
                if kind == generic.AXIS:
                    pad.axis(index, pad.source.scaled(index), self._pad_events)
                elif kind == generic.HAT:
                    pad.hat(index, value, self._pad_events)
                else:
                    pad.button(index, kind == generic.BUTTON_DOWN, self._pad_events)
                    self._sync_click()
        except OSError as e:
            self._usb_lost(ep_id, pad.source, e)

    def _sync_click(self):
        click = 0
        if self._pads and self.app is not None and self.app.gamepad_pointer:
            click = int(any(pad.clicking() for pad in self._pads.values()))
        if click != self._pad_click:
            self._pad_click = click
            if self.mouse is not None:
                self.mouse.feed(self._usb_buttons | self._bt_buttons | click)

    # -- reading ------------------------------------------------------------------

    def _read_usb(self, kind, take):
        for ep_id in list(self.open):
            dev, k = self.open[ep_id]
            if k != kind:
                continue
            try:
                while True:
                    ev = dev.read(-1)  # what has come in, without waiting
                    if ev is None:
                        break
                    take(ev)
            except OSError as e:  # usb.core's USBError, or the host's own for a device gone
                self._usb_lost(ep_id, dev, e)

    def _usb_lost(self, ep_id, dev, error):
        self._gone[ep_id] = dev.dev
        self._close(ep_id)
        self._changed(None, None)
        if error.errno != _ENODEV:
            boarddev.log("appdev.hid", "The USB input stopped.", error)

    def _take_mouse(self, ev):
        if ev[0] == self._hid.MOUSE_EVENT:
            self._usb_buttons = ev[1]
            self.mouse.feed(self._usb_buttons | self._bt_buttons | self._pad_click, ev[2], ev[3], ev[4])

    def _take_key(self, ev):
        hid = self._hid
        if ev[0] == hid.KEY_DOWN or ev[0] == hid.KEY_UP:
            self.keyboard.feed_hid(ev[0] == hid.KEY_DOWN, ev[1], ev[2])

    def _read_mice(self):
        if self.open:
            self._read_usb("pointer", self._take_mouse)
        if self._bt_in_use("pointer"):
            mouse = self.mouse
            for e in self._bthid.read("pointer"):
                t = e.type
                if t == inputevents.MOUSEMOTION:
                    mouse.feed(self._usb_buttons | self._bt_buttons | self._pad_click, e.rel[0], e.rel[1])
                elif t == inputevents.MOUSEBUTTONDOWN or t == inputevents.MOUSEBUTTONUP:
                    bit = _BUTTON_BITS.get(e.button, 0)
                    if t == inputevents.MOUSEBUTTONDOWN:
                        self._bt_buttons |= bit
                    else:
                        self._bt_buttons &= ~bit
                    mouse.feed(self._usb_buttons | self._bt_buttons | self._pad_click)
                elif t == inputevents.MOUSEWHEEL and e.y:
                    mouse.feed(self._usb_buttons | self._bt_buttons | self._pad_click, 0, 0, e.y)

        if self._pads and self.app is not None and self.app.gamepad_pointer:
            now = multimer.ticks_ms()
            previous = self._pointer_at
            self._pointer_at = now
            elapsed = min(40, multimer.ticks_diff(now, previous)) if previous is not None else 0
            if elapsed:
                for pad in self._pads.values():
                    x, y = pad.pointer()
                    if x or y:
                        self.mouse.feed(self._usb_buttons | self._bt_buttons | self._pad_click,
                                        round(0.75 * elapsed * x), round(0.75 * elapsed * y))

    def _read_keyboards(self):
        if self.open:
            self._read_usb("keys", self._take_key)
        if self._bt_in_use("keys"):
            for e in self._bthid.read("keys"):
                self.keyboard.feed(e)

    def _caps(self, on):
        """Light Caps Lock on every USB keyboard open."""
        for dev, kind in self.open.values():
            if kind == "keys":
                try:
                    dev.set_leds(_LED_CAPS if on else 0)
                except OSError:
                    pass  # a keyboard that won't take an LED still types; a pulled one is found by read

    def _close(self, ep_id):
        dev, kind = self.open.pop(ep_id)
        if kind == "gamepad":
            self._remove_pad(ep_id)
            self._sync_click()
        elif kind == "pointer" and self.mouse is not None:
            self._usb_buttons = 0
            self.mouse.feed(self._bt_buttons | self._pad_click)
        try:
            dev.close()
        except OSError:
            pass  # a device pulled out has nothing to release

    def close(self):
        """Stop following: close every USB input and take the devices off the App."""
        for timer in (self._timer, self._later):
            if timer is not None:
                timer.deinit()
        self._timer = self._later = None
        self._waiting = False
        if self._subscribed:
            self._reg().unsubscribe(self._listening)
            self._subscribed = False
        for ep_id in list(self.open):
            self._close(ep_id)
        self._enabled = False
        self._bt_kinds = ()
        self.bind(None)
        self._gone.clear()
        if _follower and _follower[0] is self:
            _follower.clear()
