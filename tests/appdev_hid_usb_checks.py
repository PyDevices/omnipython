# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""appdev's mice and keyboards on the real USB host stack, runnable on MicroPython and CPython.

    python tests/appdev_hid_usb_checks.py        # from the repo root, or
    micropython tests/appdev_hid_usb_checks.py

The stand-in is the firmware's _usbhost C module, so the real usb.core,
usbdev.host.endpoints and usbdev.host.hid run on top of it, with appdev.hid's
follower over them. Keyboards and mice are plugged in and pulled out by
changing its list and counters, and type or move by queueing boot-protocol
reports on their interrupt endpoint. test_appdev_hid_usb.py runs this under
both interpreters.
"""

import os
import sys

_root = os.getcwd()
try:
    sys.dont_write_bytecode = True  # the tree below is removed after the run
except AttributeError:
    pass  # MicroPython writes no bytecode and has no such setting

def _copy(src, dst):
    with open(src, "rb") as f:
        data = f.read()
    with open(dst, "wb") as f:
        f.write(data)


_PARTS = (("usb-core", "usb/core.py"), ("usb-core", "usb/util.py"), ("usbdev-host-endpoints", "usbdev/host/endpoints.py"),
          ("usbdev-host-hid", "usbdev/host/hid.py"), ("usbdev-host-hid", "usbdev/host/hid_generic.py"))

FAILS = []


def check(cond, what):
    if cond:
        print("ok   ", what)
    else:
        FAILS.append(what)
        print("FAIL ", what)


# -- the stand-in host port -------------------------------------------------------


def _utf16(text):
    out = bytearray([2 + 2 * len(text), 3])
    for c in text:
        out += bytes([ord(c) & 0xFF, ord(c) >> 8])
    return bytes(out)


def _config(*parts):
    blob = bytes([9, 2, 0, 0, 1, 1, 0, 0x80, 50]) + b"".join(parts)
    return blob[:2] + bytes([len(blob) & 0xFF, len(blob) >> 8]) + blob[4:]


# A boot keyboard: interface 0, HID class, boot subclass, keyboard protocol,
# a 65-byte report descriptor and an 8-byte interrupt IN endpoint.
BOOT_KEYBOARD = _config(bytes([9, 4, 0, 0, 1, 3, 1, 1, 0]), bytes([9, 0x21, 0x11, 1, 0, 1, 0x22, 65, 0]),
                        bytes([7, 5, 0x81, 3, 8, 0, 10]))
# A boot mouse: the same, with the mouse protocol and a 4-byte endpoint.
BOOT_MOUSE = _config(bytes([9, 4, 0, 0, 1, 3, 1, 2, 0]), bytes([9, 0x21, 0x11, 1, 0, 1, 0x22, 52, 0]),
                     bytes([7, 5, 0x81, 3, 4, 0, 10]))


# HID gamepad with one unsigned 8-bit X axis.
PAD_REPORT = bytes.fromhex("05010905a1010930150026ff00750895018102c0")
PAD_CONFIG = _config(bytes([9, 4, 0, 0, 1, 3, 0, 0, 0]),
                     bytes([9, 0x21, 0x11, 1, 0, 1, 0x22, len(PAD_REPORT), 0]),
                     bytes([7, 5, 0x81, 3, 8, 0, 10]))


class Gadget:
    """A keyboard or a mouse on the stand-in port."""

    def __init__(self, pid, product, config=BOOT_KEYBOARD):
        self.vid, self.pid, self.product = 0x03F0, pid, product
        self.config = config
        self.reports = []
        self.leds = []
        self.stalled = False

    def device_descriptor(self):
        return bytes([18, 1, 0, 2, 0, 0, 0, 64, self.vid & 0xFF, self.vid >> 8, self.pid & 0xFF, self.pid >> 8,
                      0, 1, 0, 2, 0, 1])


class FakeUsbHost:
    """What usb.core calls on the firmware's _usbhost."""

    def __init__(self):
        self.running = False
        self.busy = False
        self.attaches = self.detaches = 0
        self.devices = {}   # id -> Gadget
        self.claimed = {}   # id -> interfaces claimed
        self._next = 1
        self.polls = 0

    def plug(self, gadget):
        dev_id = self._next
        self._next += 1
        self.devices[dev_id] = gadget
        self.claimed[dev_id] = set()
        self.attaches += 1
        return dev_id

    def pull(self, dev_id):
        del self.devices[dev_id]
        self.detaches += 1

    def _dev(self, dev_id):
        if dev_id not in self.devices:
            raise OSError(19, "no such device")
        return self.devices[dev_id]

    def host_start(self, classes, full_speed=False):
        if self.busy:
            raise OSError(16)
        self.running = True

    def host_stop(self):
        self.running = False

    def host_stats(self):
        return (self.running, self.attaches, self.detaches, 0, len(self.devices), 1)

    def host_devices(self):
        return tuple((i, g.vid, g.pid, None, None, {"hid"}, "full") for i, g in self.devices.items())

    def host_desc(self, dev_id):
        return self._dev(dev_id).config

    def host_ctrl(self, dev_id, setup, buf, timeout):
        gadget = self._dev(dev_id)
        request_type, request, value = setup[0], setup[1], setup[2] | setup[3] << 8
        if request_type == 0x21 and request == 9:   # SET_REPORT: the keyboard's LEDs
            gadget.leds.append(buf[0] if len(buf) else None)
            return len(buf)
        if request != 6:
            return 0   # SET_PROTOCOL, SET_IDLE, CLEAR_FEATURE
        kind, number = value >> 8, value & 0xFF
        if request_type == 0x80 and kind == 1:
            reply = gadget.device_descriptor()
        elif request_type == 0x80 and kind == 3:
            reply = {0: bytes([4, 3, 9, 4]), 2: _utf16(gadget.product)}[number]
        elif request_type == 0x81 and kind == 0x22 and gadget.config == PAD_CONFIG:
            reply = PAD_REPORT
        else:
            raise OSError(32, "stall")
        n = min(len(reply), len(buf))
        buf[:n] = reply[:n]
        return n

    def host_claim(self, dev_id, interface, alternate=0):
        self._dev(dev_id)
        fresh = interface not in self.claimed[dev_id]
        self.claimed[dev_id].add(interface)
        return fresh

    def host_release(self, dev_id, interface):
        self.claimed[dev_id].discard(interface)
        self._dev(dev_id)

    def host_poll(self, dev_id, endpoint, buf):
        self.polls += 1
        gadget = self._dev(dev_id)
        if gadget.stalled:
            raise OSError(32, "stall")
        if not gadget.reports:
            return 0
        report = gadget.reports.pop(0)
        buf[: len(report)] = report
        return len(report)

    def host_xfer(self, dev_id, endpoint, buf, timeout, raise_on_timeout=True):
        return self.host_poll(dev_id, endpoint, buf)


fake = FakeUsbHost()
sys.modules["_usbhost"] = fake


class Display:
    width = 480
    height = 320


class StandInApp:
    """The parts of an App the follower uses."""

    gamepad_pointer = True

    def __init__(self):
        self.primary = Display()
        self.devices = []

    def register(self, dev):
        self.devices.append(dev)

    def unregister(self, dev):
        self.devices.remove(dev)

    def of(self, kind):
        return [d for d in self.devices if d.type == kind]


SHIFT = 0x02
USAGE = {"h": 0x0B, "i": 0x0C, "o": 0x12, "k": 0x0E, "a": 0x04, "b": 0x05, "c": 0x06, "x": 0x1B, "y": 0x1C,
         "!": 0x1E}


def type_on(kb, text):
    """Queue the reports a boot keyboard sends for *text*: each key down, then all keys up."""
    for ch in text:
        mods = SHIFT if ch.isupper() or ch == "!" else 0
        kb.reports.append(bytes([mods, 0, USAGE[ch.lower()], 0, 0, 0, 0, 0]))
        kb.reports.append(bytes(8))


def press(kb, usage, mods=0):
    kb.reports.append(bytes([mods, 0, usage, 0, 0, 0, 0, 0]))
    kb.reports.append(bytes(8))


def mouse_on(mouse, dx=0, dy=0, buttons=0, wheel=0):
    """Queue the report a boot mouse sends for one move or button change."""
    mouse.reports.append(bytes([buttons, dx & 0xFF, dy & 0xFF, wheel & 0xFF]))


_SHIFTED = {"1": "!"}


def typed(app):
    """What the App's Keyboard types now: its KEYDOWNs as text, with Shift and Caps Lock."""
    out = ""
    for dev in app.of(KEYPAD):
        for e in dev.poll():
            if e.type != inputevents.KEYDOWN or not (32 <= e.key < 127):
                continue
            ch = chr(e.key)
            upper = bool(e.mod & keycodes.KMOD_SHIFT) != bool(e.mod & keycodes.KMOD_CAPS)
            if "a" <= ch <= "z":
                ch = ch.upper() if upper else ch
            elif e.mod & keycodes.KMOD_SHIFT:
                ch = _SHIFTED.get(ch, ch)
            out += ch
    return out


def moved(app):
    """The App's Mouse's events now, as (type, position or button)."""
    out = []
    for dev in app.of(MOUSE):
        for e in dev.poll():
            if e.type == inputevents.MOUSEMOTION:
                out.append(("move", tuple(e.pos)))
            elif e.type in (inputevents.MOUSEBUTTONDOWN, inputevents.MOUSEBUTTONUP):
                out.append(("down" if e.type == inputevents.MOUSEBUTTONDOWN else "up", e.button))
            elif e.type == inputevents.MOUSEWHEEL:
                out.append(("wheel", e.y))
    return out


def look(f):
    """One look, and the update a choice heard in it asked for."""
    f._look()
    if f._later is not None:
        f._later.deinit()
        f._update_later(None)


def main():
    reg = endpointkit.Registry()
    app = StandInApp()
    f = follow.Follower(app, registry=reg, look_ms=1000000)

    # -- nothing plugged in ----------------------------------------------------------
    fake.busy = True
    look(f)
    check(not fake.running and not follow.usb_registered(reg), "a busy port defers USB registration")
    fake.busy = False
    look(f)
    check(fake.running and follow.usb_registered(reg), "the next look starts the host port and registers it")
    polls = fake.polls
    look(f)
    check(not app.devices and not f.open and fake.polls == polls,
          "nothing plugged in: no devices, and nothing read (%d)" % (fake.polls - polls))
    check(follow.register_usb(reg), "registering the port again is a no-op that says it's there")

    # -- a keyboard types -----------------------------------------------------------
    hp = Gadget(0x0941, "HP Wireless Keyboard")
    hp_id = fake.plug(hp)
    look(f)
    check(len(f.open) == 1 and len(app.of(KEYPAD)) == 1, "plugging a keyboard in adds a Keyboard: %r" % (list(f.open),))
    type_on(hp, "Hi!")
    got = typed(app)
    check(got == "Hi!", "it types, with Shift: %r" % (got,))

    press(hp, 0x39)  # Caps Lock
    type_on(hp, "ab")
    press(hp, USAGE["c"], SHIFT)
    got = typed(app)
    check(got == "ABc", "Caps Lock on: capitals, and Shift gives lowercase: %r" % (got,))
    check(f.keyboard.caps and hp.leds and hp.leds[-1] == 0x02, "and its light comes on: %r" % (hp.leds,))
    press(hp, 0x39)
    type_on(hp, "ab")
    got = typed(app)
    check(got == "ab" and not f.keyboard.caps and hp.leds[-1] == 0, "pressed again: lowercase, light off: %r" % (got,))

    # -- the choice: the chosen keyboard only, every one while none is chosen ---------
    other = Gadget(0x0942, "Other Keyboard")
    other_id = fake.plug(other)
    look(f)
    check(len(f.open) == 2 and len(app.of(KEYPAD)) == 1, "a second keyboard opens, on the same Keyboard")
    ids = [ep.id for ep in reg.endpoints("keys")]
    other_ep = [i for i in ids if "0942" in i]
    hp_ep = [i for i in ids if "0941" in i]
    reg.select("keys", other_ep)
    look(f)
    check(list(f.open) == other_ep, "choosing one closes the other: %r" % (list(f.open),))
    check(not fake.claimed[hp_id], "and lets go of its interface")
    type_on(hp, "x")
    type_on(other, "y")
    got = typed(app)
    check(got == "y", "only the chosen keyboard types: %r" % (got,))
    reg.select("keys", [])
    look(f)
    check(len(f.open) == 2, "clearing the choice opens both again")
    hp.reports[:] = []

    # -- pulling one out ------------------------------------------------------------
    type_on(hp, "a")
    fake.pull(hp_id)
    type_on(other, "b")
    try:
        got = typed(app)
        err = None
    except Exception as e:  # noqa: BLE001 - the check says which errors are wrong
        got, err = "", e
    check(err is None, "a keyboard pulled out raises nothing: %r" % (err,))
    check(got == "b" and hp_ep[0] not in f.open, "it's closed, and the other keeps typing: %r" % (got,))
    look(f)
    check(list(f.open) == other_ep, "the host drops it, and only the other is open")
    fake.pull(other_id)
    look(f)
    check(not f.open and not app.of(KEYPAD), "the last one pulled out: the Keyboard goes")
    polls = fake.polls
    look(f)
    check(fake.polls == polls, "and nothing is read")

    # -- plugged back in ------------------------------------------------------------
    keyboard = f.keyboard
    hp.reports[:] = []  # what it sent as it was pulled went nowhere
    hp_id = fake.plug(hp)
    look(f)
    type_on(hp, "ok")
    got = typed(app)
    check(got == "ok" and app.of(KEYPAD) == [keyboard], "plugged back in, the same Keyboard types again: %r" % (got,))
    fake.pull(hp_id)
    hp_id = fake.plug(hp)
    try:
        typed(app)
        err = None
    except Exception as e:  # noqa: BLE001
        err = e
    check(err is None, "out and in between two looks raises nothing: %r" % (err,))
    look(f)
    type_on(hp, "c")
    got = typed(app)
    check(got == "c", "and it types after the next look: %r" % (got,))

    # -- a keyboard that fails is closed --------------------------------------------
    hp.stalled = True
    type_on(hp, "x")
    try:
        typed(app)
        err = None
    except Exception as e:  # noqa: BLE001
        err = e
    check(err is None and not f.open, "a stall closes the keyboard without stopping the App: %r" % (err,))
    hp.stalled = False
    hp.reports[:] = []
    fake.pull(hp_id)
    look(f)

    # -- a mouse --------------------------------------------------------------------
    mouse = Gadget(0x0945, "HP Wireless Mouse", BOOT_MOUSE)
    mouse_id = fake.plug(mouse)
    look(f)
    check(len(app.of(MOUSE)) == 1, "plugging a mouse in adds a Mouse")
    mouse_on(mouse, 40, 10)
    got = moved(app)
    check(got == [("move", (280, 170))], "it moves from the middle: %r" % (got,))
    mouse_on(mouse, buttons=1)
    mouse_on(mouse, buttons=0)
    got = moved(app)
    check(got == [("down", 1), ("up", 1)], "a click is the left button down and up: %r" % (got,))
    mouse_on(mouse, wheel=-1)
    got = moved(app)
    check(got == [("wheel", -1)], "the wheel turns: %r" % (got,))
    for _ in range(4):
        mouse_on(mouse, -127, -127)
    got = moved(app)
    check(got and got[-1] == ("move", (0, 0)), "it stops at the screen's edge: %r" % (got[-1:],))
    mouse_on(mouse, buttons=1)
    moved(app)
    fake.pull(mouse_id)
    look(f)
    got = [e.type for e in f.mouse.poll()] if f.mouse is not None else []
    check(inputevents.MOUSEBUTTONUP in got, "a mouse pulled out mid-press lets go: %r" % (got,))
    check(not app.of(MOUSE), "and the Mouse goes")

    # -- a receiver with both -------------------------------------------------------
    hp_id = fake.plug(hp)
    mouse_id = fake.plug(mouse)
    look(f)
    check(len(app.of(MOUSE)) == 1 and len(app.of(KEYPAD)) == 1, "a keyboard and a mouse at once: both")

    pad = Gadget(0x0946, "Gamepad", PAD_CONFIG)
    pad.reports.append(b"\xff")
    pad_id = fake.plug(pad)
    look(f)
    check(len(pad.reports) == 1, "the look lists a gamepad without reading its report")
    evs = f._poll_pads()
    check([e.type for e in evs] == [inputevents.JOYDEVICEADDED, inputevents.JOYAXISMOTION]
          and evs[1].axis == 0 and evs[1].value == 1.0, "a USB HID report gives a scaled stick event: %r" % (evs,))
    fake.pull(pad_id)
    look(f)
    evs = f._poll_pads()
    check([e.type for e in evs] == [inputevents.JOYDEVICEREMOVED], "unplugging a gamepad gives a removal event")

    # -- close ----------------------------------------------------------------------
    f.close()
    check(not f.open and not app.devices, "close takes both off the App")
    usb.core.stop()


# MicroPython has no namespace packages, so merge the USB packages into
# one tree for each run.
_tree = _root + "/.appdev_hid_usb_tree-" + os.urandom(16).hex()
os.mkdir(_tree)
try:
    for _d in ("/usb", "/usbdev", "/usbdev/host"):
        os.mkdir(_tree + _d)
    # Take the checkout's USB stack even if PyUSB is installed.
    open(_tree + "/usb/__init__.py", "w").close()
    for _pkg, _path in _PARTS:
        _copy(_root + "/packages/usb/" + _pkg + "/" + _path, _tree + "/" + _path)
    for _p in (_root + "/utils", _tree, _root + "/packages/endpointkit", _root + "/lib"):
        sys.path.insert(0, _p)

    import endpointkit
    import inputevents
    import keycodes
    import usb.core
    from usbdev.host import endpoints

    from appdev import KEYPAD, MOUSE
    from appdev import hid as follow

    # A board with a host port of its own.
    follow.on_board = lambda: True
    follow._machine = lambda: "ESP32P4"

    main()
finally:
    try:
        os.remove(_tree + "/usb/__init__.py")
    except OSError:
        pass
    for _pkg, _path in _PARTS:
        try:
            os.remove(_tree + "/" + _path)
        except OSError:
            pass
    for _d in ("/usbdev/host", "/usbdev", "/usb", ""):
        try:
            os.rmdir(_tree + _d)
        except OSError:
            pass

if FAILS:
    print("%d checks failed" % len(FAILS))
    sys.exit(1)
print("all checks passed on %s" % sys.implementation.name)
