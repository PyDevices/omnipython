# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""``endpointkit.providers.bthid`` over a stand-in ``btclassic`` and ``bledev.fake``: found, paired, chosen, read.

A plain script, so it runs on CPython and MicroPython::

    python tests/bthid_checks.py
    micropython tests/bthid_checks.py
    python tests/bthid_checks.py --plant=no_quiet     # must FAIL
"""

import sys

try:
    _here = __file__
except NameError:  # pragma: no cover
    _here = sys.argv[0]
_sep = "\\" if "\\" in _here else "/"
_dir = _here.rsplit(_sep, 1)[0] if _sep in _here else "."
_root = _dir + _sep + ".."
sys.path.insert(0, _root + _sep + "lib")
sys.path.insert(0, _root + _sep + "packages" + _sep + "endpointkit")

import asyncio

import endpointkit
import inputevents
import keycodes
from bledev import hid
from bledev.fake import Air, FakeBLE
from endpointkit import hid as kinds
from endpointkit.fake import FakeProvider

from endpointkit.providers import bthid

MICROPYTHON = sys.implementation.name == "micropython"
CHECK_TIMEOUT_S = 20


class Failed(Exception):
    pass


def equal(got, want, what):
    if got != want:
        raise Failed("{}: got {!r}, want {!r}".format(what, got, want))


# -- a stand-in btclassic ---------------------------------------------------------

KEYBOARD_COD = 0x002540
GAMEPAD_COD = 0x002508
PHONE_COD = 0x5A020C
PERIPHERAL_COD = 0x002500
COMBO_COD = 0x0025C0

KB = bytes.fromhex("a1b2c3d4e5f6")
PAD = bytes.fromhex("0a0b0c0d0e0f")
PHONE = bytes.fromhex("112233445566")
ODD = bytes.fromhex("665544332211")


class FakeRadio:
    def __init__(self, bc):
        self.bc = bc
        self.on = False
        self.inquiries = 0
        self.looking = False

    def active(self, on=None):
        if on is not None:
            self.on = on
        return self.on

    def inquiry(self, ms=10240):
        if not self.on:
            raise OSError("the radio is off")
        if ms:
            self.inquiries += 1
        self.looking = bool(ms)

    def inquiring(self):
        return self.looking

    def found(self):
        return list(self.bc.nearby)


class FakeHost:
    def __init__(self, bc, bt):
        self.bc = bc
        self.connected = False
        self.peer = None
        self.descriptor = None
        self.calls = []
        self.reports = []
        bc.host = self

    def connect(self, addr=None, *, boot=False):
        self.calls.append(bytes(addr))

    def answer(self, addr, descriptor):
        """The device called answers: it's connected now."""
        self.connected = True
        self.peer = addr
        self.descriptor = descriptor

    def drop(self):
        self.connected = False
        self.peer = None

    def disconnect(self):
        self.drop()

    def read(self):
        return self.reports.pop(0) if self.reports else None

    def deinit(self):
        self.drop()


class FakeClassic:
    """What bthid uses of btclassic."""

    def __init__(self):
        self.nearby = []
        self.radio = None
        self.host = None
        me = self

        class Bluetooth:
            def __new__(cls):
                if me.radio is None:
                    me.radio = FakeRadio(me)
                return me.radio

        class HIDHost:
            def __new__(cls, bt):
                return FakeHost(me, bt)

        self.Bluetooth = Bluetooth
        self.HIDHost = HIDHost


def _keyboard_report(mod, *usages):
    """A report as btclassic's HIDHost reads it: the ID first."""
    return bytes((hid.KEYBOARD_ID, mod, 0) + usages + (0,) * (6 - len(usages)))


def _registry(**links):
    reg = endpointkit.Registry()
    bthid._providers[:] = []
    bthid._links[:] = []
    bthid.register(reg, classic=links.get("classic", False), ble=links.get("ble", False))
    return reg


def _ids(reg, kind):
    return [(ep.id, ep.state) for ep in reg.endpoints(kind)]


_STORE = "bthid-check-%s.json" % sys.implementation.name


def _forget_store():
    try:
        import os

        os.remove(_STORE)
    except OSError:
        pass


def _store():
    _forget_store()
    return _STORE


# -- the checks ---------------------------------------------------------------------


async def c_kinds_from_class_and_appearance():
    equal(kinds.class_kinds(KEYBOARD_COD), ["keys"], "a keyboard's class")
    equal(kinds.class_kinds(GAMEPAD_COD), ["gamepad"], "a gamepad's class")
    equal(kinds.class_kinds(0x0025C0), ["keys", "pointer"], "a keyboard with a pointer")
    equal(kinds.class_kinds(PHONE_COD), [], "a phone is no HID device")
    equal(kinds.class_kinds(PERIPHERAL_COD), list(kinds.KINDS), "a peripheral that doesn't say")
    equal(kinds.appearance_kinds(0x03C1), ["keys"], "a keyboard's appearance")
    equal(kinds.appearance_kinds(0x03C4), ["gamepad"], "a gamepad's appearance")
    equal(kinds.appearance_kinds(0x03C0), list(kinds.KINDS), "the plain HID appearance")
    equal(kinds.appearance_kinds(0x0040), [], "a phone's appearance")
    equal(kinds.report_kinds(hid.report_map(True, True, True, False)), ["keys", "pointer"],
          "a keyboard, mouse and media keys' report map")
    equal(kinds.report_kinds(hid.GAMEPAD_MAP), ["gamepad"], "a gamepad's report map")


async def c_classic_lists_found_without_touching_the_radio():
    bc = FakeClassic()
    reg = _registry(classic=bthid.ClassicLink(bc))
    equal(bc.radio, None, "registering turned the radio on")
    bc.nearby = [(KB, "Desk keys", KEYBOARD_COD, -50), (PAD, "Pad", GAMEPAD_COD, -60),
                 (PHONE, "Phone", PHONE_COD, -40), (ODD, "", PERIPHERAL_COD, None)]
    reg.refresh("keys")
    equal(bc.radio.inquiries, 1, "a refresh looks")
    reg.poll()
    equal(_ids(reg, "keys"), [("bt-keys:a1b2c3d4e5f6", "needs pairing"), ("bt-keys:665544332211", "needs pairing")],
          "keyboards found")
    equal(_ids(reg, "gamepad"), [("bt-gamepad:0a0b0c0d0e0f", "needs pairing"), ("bt-gamepad:665544332211", "needs pairing")],
          "gamepads found")
    equal([ep.label for ep in reg.endpoints("pointer")], ["Bluetooth device 66:55:44:33:22:11"],
          "a nameless device is named by its address")


async def c_classic_pairs_chooses_and_types():
    bc = FakeClassic()
    store = _store()
    reg = _registry(classic=bthid.ClassicLink(bc, store=store))
    bc.nearby = [(KB, "Desk keys", KEYBOARD_COD, -50), (ODD, "", PERIPHERAL_COD, None)]
    reg.refresh("keys")
    reg.poll()
    ep = reg.pair("bt-keys:665544332211")
    equal(bc.radio.inquiries, 1, "pairing started a scan")
    equal(bc.host.calls, [ODD], "pairing calls the device")
    equal(ep.state, endpointkit.AVAILABLE, "a device being paired")
    reg.select("keys", ep.id)
    bc.host.answer(ODD, hid.KEYBOARD_MAP + hid.MOUSE_MAP)
    reg.poll()
    equal(reg.find(ep.id).state, endpointkit.CONNECTED, "the device answered")
    equal([e.id for e in reg.endpoints("gamepad")], [], "its report map says it's no gamepad")
    equal(_ids(reg, "pointer"), [("bt-pointer:665544332211", "connected")], "nor only a keyboard")
    bc.host.reports += [_keyboard_report(0x02, 0x0B), _keyboard_report(0), _keyboard_report(0, 0x0C),
                        _keyboard_report(0), bytes((hid.MOUSE_ID, 0, 5, 0xFD, 0))]
    got = bthid.read("keys")
    typed = [(e.type, e.key) for e in got if e.key not in (keycodes.K_LSHIFT,)]
    equal(typed, [(inputevents.KEYDOWN, keycodes.K_h), (inputevents.KEYUP, keycodes.K_h), (inputevents.KEYDOWN, keycodes.K_i),
                  (inputevents.KEYUP, keycodes.K_i)], "what the keyboard typed")
    equal(bthid.read("pointer"), [], "the pointer isn't chosen, so its moves aren't kept")
    # A restart: the paired keyboard is listed from the file, and the radio stays off.
    bc2 = FakeClassic()
    reg2 = _registry(classic=bthid.ClassicLink(bc2, store=store))
    equal(_ids(reg2, "keys"), [("bt-keys:665544332211", "available")], "the paired keyboard after a restart")
    equal(bc2.radio, None, "the restart turned the radio on")
    # Its choice comes back with the registry's store, and calls it.
    reg2.select("keys", "bt-keys:665544332211")
    equal(bc2.host.calls, [ODD], "a chosen paired keyboard is called after a restart")


async def c_classic_one_at_a_time():
    bc = FakeClassic()
    reg = _registry(classic=bthid.ClassicLink(bc))
    bc.nearby = [(KB, "Desk keys", KEYBOARD_COD, -50), (PAD, "Pad", GAMEPAD_COD, -60)]
    reg.refresh("keys")
    reg.poll()
    reg.pair("bt-keys:a1b2c3d4e5f6")
    reg.select("keys", "bt-keys:a1b2c3d4e5f6")
    bc.host.answer(KB, hid.KEYBOARD_MAP)
    reg.poll()
    try:
        reg.select("gamepad", "bt-gamepad:0a0b0c0d0e0f")
    except endpointkit.Conflict as c:
        equal([e.label for e in c.stops], ["Desk keys"], "what choosing the pad stops")
        equal(c.resources, ["bt.hid"], "the resource they share")
    else:
        raise Failed("a second Classic device was chosen beside the first")


async def c_classic_keyboard_with_a_touchpad():
    bc = FakeClassic()
    reg = _registry(classic=bthid.ClassicLink(bc))
    bc.nearby = [(KB, "Desk keys", COMBO_COD, -50)]
    reg.refresh("keys")
    reg.poll()
    reg.pair("bt-keys:a1b2c3d4e5f6")
    bc.host.answer(KB, hid.KEYBOARD_MAP + hid.MOUSE_MAP)
    reg.poll()
    reg.select("keys", "bt-keys:a1b2c3d4e5f6")
    # Its touchpad is the same device, so choosing it stops nothing.
    reg.select("pointer", "bt-pointer:a1b2c3d4e5f6")
    equal(reg.selection("keys"), ["bt-keys:a1b2c3d4e5f6"], "the keyboard, once its touchpad is chosen too")
    equal(bc.host.calls, [KB], "calls to the keyboard with a touchpad")


async def c_classic_unanswered_call_needs_pairing_again():
    bc = FakeClassic()
    reg = _registry(classic=bthid.ClassicLink(bc))
    bc.nearby = [(KB, "Desk keys", KEYBOARD_COD, -50)]
    reg.refresh("keys")
    reg.poll()
    reg.pair("bt-keys:a1b2c3d4e5f6")
    saved, bthid.CALL_MS = bthid.CALL_MS, -1
    try:
        reg.poll()
    finally:
        bthid.CALL_MS = saved
    equal(_ids(reg, "keys"), [("bt-keys:a1b2c3d4e5f6", "needs pairing")], "a call nobody answered")


async def c_classic_gamepad_state():
    bc = FakeClassic()
    reg = _registry(classic=bthid.ClassicLink(bc))
    bc.nearby = [(PAD, "Pad", GAMEPAD_COD, -60)]
    reg.refresh("gamepad")
    reg.poll()
    reg.pair("bt-gamepad:0a0b0c0d0e0f")
    reg.select("gamepad", "bt-gamepad:0a0b0c0d0e0f")
    bc.host.answer(PAD, hid.GAMEPAD_MAP)
    reg.poll()
    # Buttons 1 and 3, the hat to the right (its logical 3, as it counts from 1), X full right, Y full up.
    bc.host.reports.append(bytes((hid.GAMEPAD_ID, 0b101, 0, 3, 127, 0x81, 0, 0)))
    pad = bthid.pad()
    if pad is None:
        raise Failed("no pad for the chosen gamepad")
    equal(pad.layout[0], tuple(range(1, 17)), "the pad's buttons")
    equal(pad.layout[1], (0x010030, 0x010031, 0x010032, 0x010035), "the pad's axes, by usage")
    equal(sorted(pad.buttons), [1, 3], "the buttons held")
    equal(pad.hats.get(0), 2, "the hat")
    equal(round(pad.axes.get(0x010030), 2), 1.0, "X")
    equal(round(pad.axes.get(0x010031), 2), -1.0, "Y")
    equal(len([e for e in bthid.read("gamepad") if e.type == inputevents.JOYBUTTONDOWN]), 2, "the pad's button events")


async def _settle(n=20):
    for _ in range(n):
        await asyncio.sleep(0)


async def _until(fn, what, ms=3000):
    for _ in range(ms // 10):
        if fn():
            return
        await asyncio.sleep(0.01)
    raise Failed("timed out waiting for " + what)


class _ScanningBLE(FakeBLE):
    def __init__(self, air):
        super().__init__(air=air, mtu=247)
        self.scanners = []

    def scan(self, duration_ms, **kwargs):
        scanner = super().scan(duration_ms, **kwargs)
        self.scanners.append(scanner)
        return scanner


async def c_discover_pairs_classic_and_ble():
    bc = FakeClassic()
    bc.nearby = [(PAD, "Classic pad", GAMEPAD_COD, -60)]
    air = Air()
    peripheral_only = bthid.BleLink(FakeBLE(air=air, central=False))
    equal(any(p.pairs for p in peripheral_only.providers()), False, "a peripheral-only adapter can't discover peers")
    board = FakeBLE(air=air, mtu=247)
    per = hid.Peripheral(board, name="BLE keys", mouse=False, encrypted=True)
    serving = asyncio.create_task(per.serve())
    radio = _ScanningBLE(air)
    store = _store()
    link = bthid.BleLink(radio, store=store, scan_ms=5000)
    reg = _registry(classic=bthid.ClassicLink(bc, store=store), ble=link)
    unrelated = reg.register(FakeProvider("keys", "usb", [("kb", "USB keys")]))
    unrelated.discover = lambda on: unrelated.log.append(("discover", on))

    reg.discover(True)
    reg.discover(True)
    equal(bc.radio is not None and bc.radio.inquiries, 1, "discovery starts one Classic inquiry")
    await _until(lambda: (reg.poll() or True) and len(reg.devices()) == 2, "both transports to list peers")
    equal(len(radio.scanners), 1, "discovery starts one BLE scan")
    classic, ble = reg.devices()
    equal([(d.id.split(":")[0], d.transport, d.state) for d in (classic, ble)],
          [("bt", "bt", endpointkit.NEEDS_PAIRING), ("ble", "ble", endpointkit.NEEDS_PAIRING)],
          "the device list tags both pairing candidates by transport")
    equal([s.kind for s in classic.services], ["gamepad"], "the Classic non-leader exposes its service")
    equal([s.kind for s in ble.services], ["keys"], "the BLE keyboard exposes its service")

    reg.discover(False)
    equal(bc.radio.inquiring(), False, "closing discovery stops Classic inquiry")
    try:
        await asyncio.wait_for(radio.scanners[0].__anext__(), 0.5)
    except StopAsyncIteration:
        pass
    else:
        raise Failed("closing discovery didn't stop the BLE scanner")
    equal(unrelated.log, [], "discovery leaves an unrelated provider alone")

    reg.discover(True)
    await _until(lambda: len(radio.scanners) == 2, "BLE discovery to restart")
    reg.pair_device(classic.id)
    equal(bc.host.calls, [PAD], "device pairing calls the existing Classic HID host")
    bc.host.answer(PAD, hid.GAMEPAD_MAP)
    reg.pair_device(ble.id)
    await _until(lambda: (reg.poll() or True) and reg.find_device(ble.id).state == endpointkit.CONNECTED,
                 "the BLE device to pair")
    await serving
    equal(reg.find_device(classic.id).state, endpointkit.CONNECTED, "the Classic pad paired")
    equal(bool(radio.bonds), True, "the BLE keyboard bonded through the existing HID pairing path")
    equal([s.kind for s in reg.find_device(ble.id).services], ["keys"],
          "the paired BLE device reports its actual services")
    equal([s.enabled for d in reg.devices() for s in d.services], [False, False],
          "pairing leaves the services of both peers off")
    equal(len(radio.scanners), 2, "pairing doesn't restart the scan")
    equal(bc.radio.inquiries, 2, "pairing doesn't restart inquiry")
    reg.forget(ble.id)
    await _until(lambda: (reg.poll() or True) and not reg.find_device(ble.id), "the forgotten BLE peer to leave")
    await _until(lambda: not per.connection.is_connected(), "forget to disconnect the BLE link")
    equal(bthid.BleLink(radio, store=store).devices, {}, "forget removes the BLE peer from disk")
    equal(len(bthid.ClassicLink(bc, store=store).devices), 1, "forget keeps the other transport's peer")
    reg.forget(classic.id)
    reg.poll()
    equal(reg.find_device(classic.id), None, "forget removes the Classic peer")
    equal(bc.host.connected, False, "forget disconnects the Classic link")
    equal(bthid.ClassicLink(bc, store=store).devices, {}, "forget removes the Classic peer from disk")
    bthid.unregister(reg)
    await _settle()


async def c_ble_finds_pairs_and_types():
    air = Air()
    board = FakeBLE(air=air, mtu=247, notify_buffers=512)
    per = hid.Peripheral(board, name="BLE keys", encrypted=True)
    serving = asyncio.create_task(per.serve())
    link = bthid.BleLink(FakeBLE(air=air, mtu=247), scan_ms=300)
    link.step = lambda: None
    reg = _registry(ble=link)
    reg.refresh("keys")
    await _until(lambda: reg.poll() is not None and reg.endpoints("keys"), "the keyboard to be listed")
    eps = reg.endpoints("keys")
    equal([(e.label, e.state) for e in eps], [("BLE keys", "needs pairing")], "the BLE keyboard found")
    reg.pair(eps[0].id)
    reg.select("keys", eps[0].id)
    await _until(lambda: reg.poll() is not None and reg.find(eps[0].id).state == "connected", "the keyboard to connect")
    await serving
    equal([e.id for e in reg.endpoints("gamepad")], [], "its report map says it's no gamepad")
    kb = per.devices[0]
    kb.send_report(bytes((0x02, 0, 0x0B, 0, 0, 0, 0, 0)))
    kb.send_report(bytes(8))
    await _settle()
    got = [(e.type, e.key) for e in bthid.read("keys") if e.key != keycodes.K_LSHIFT]
    equal(got, [(inputevents.KEYDOWN, keycodes.K_h), (inputevents.KEYUP, keycodes.K_h)], "what the BLE keyboard typed")
    # It goes, and the link calls it again while it's chosen.
    await per.connection.disconnect()
    await _until(lambda: (reg.poll() or True) and reg.find(eps[0].id).state != "connected", "the keyboard to go")
    serving = asyncio.create_task(per.serve())
    saved, bthid.RECONNECT_MS = bthid.RECONNECT_MS, 0
    try:
        await _until(lambda: (reg.poll() or True) and reg.find(eps[0].id).state == "connected", "the keyboard to come back")
    finally:
        bthid.RECONNECT_MS = saved
    await serving
    link.stop()
    await _settle()



async def c_ble_poll_waits_for_import():
    class Importing:
        pass

    partial = Importing()
    calls = []
    saved = sys.modules["bledev"]
    cached = bthid._bledev
    try:
        sys.modules["bledev"] = partial
        bthid._bledev = None
        bthid._step()
        equal(calls, [], "a timer cannot step bledev while it imports")
        partial.step = lambda: calls.append("step")
        bthid._step()
        equal(calls, ["step"], "the next tick steps the completed module")
    finally:
        sys.modules["bledev"] = saved
        bthid._bledev = cached


TESTS = [
    c_kinds_from_class_and_appearance,
    c_classic_lists_found_without_touching_the_radio,
    c_classic_pairs_chooses_and_types,
    c_classic_one_at_a_time,
    c_classic_keyboard_with_a_touchpad,
    c_classic_unanswered_call_needs_pairing_again,
    c_classic_gamepad_state,
    c_discover_pairs_classic_and_ble,
    c_ble_finds_pairs_and_types,
    c_ble_poll_waits_for_import,
]


def _plant(name):
    if name == "no_quiet":
        # Pairing's rescan looks again, as a refresh does.
        def scan(self):
            self._scans += 1
            if self._scans > 1:
                self.link.look()
            return self._endpoints()

        bthid.HIDProvider.scan = scan
    elif name == "no_resource":
        bthid.ClassicLink.resources = ()
    elif name == "every_kind":
        # Events reach a kind whether or not the device is chosen there.
        bthid.Link.is_chosen = lambda self, key, kind=None: True
    elif name == "no_device":
        # Each kind of one device is a device of its own.
        real = bthid.HIDProvider.endpoint

        def endpoint(self, *args, **kw):
            kw.pop("device", None)
            return real(self, *args, **kw)

        bthid.HIDProvider.endpoint = endpoint
    elif name == "no_forget":
        bthid.HIDProvider.forget = endpointkit.Provider.forget
    elif name == "no_described":
        bthid.Link.described = lambda self, key, descriptor: None
    else:
        raise SystemExit("no plant %r" % name)


def run():
    failed = 0
    for fn in TESTS:
        if MICROPYTHON:
            asyncio.new_event_loop()
        try:
            asyncio.run(asyncio.wait_for(fn(), CHECK_TIMEOUT_S))
        except Exception as e:
            failed += 1
            print("FAIL", fn.__name__, "-", type(e).__name__, e)
        else:
            print("PASS", fn.__name__)
    _forget_store()
    print("{} checks, {} failed ({})".format(len(TESTS), failed, sys.implementation.name))
    return failed


def main(argv):
    for arg in argv:
        if arg.startswith("--plant="):
            _plant(arg.split("=", 1)[1])
            print("PLANTED", arg.split("=", 1)[1])
    sys.exit(1 if run() else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
