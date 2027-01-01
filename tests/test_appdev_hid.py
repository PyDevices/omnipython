# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Mice and keyboards as appdev devices, and the follower that adds them.

* **`Mouse`** keeps a position on the display from a report's motion and
  posts MOUSEMOTION, MOUSEBUTTONDOWN/UP (1 left, 2 middle, 3 right) and
  MOUSEWHEEL. LVGL's read takes one event at a time, and ``has_pending``
  asks for the next, so a click's press and release in one report both land.
* **`Keyboard`** turns HID usages into KEYDOWN/KEYUP and keeps Caps Lock.
* **`App.on_device`** hears a device come and go.
* **The follower** registers a Mouse while a USB mouse is in use and a
  Keyboard while a keyboard is, reads them, and takes them away when they're
  pulled out; a Bluetooth one is read while it's chosen.
* **appdev.lvgl** gives a Mouse a pointer input with a cursor, made when
  the follower's device first comes, and switched off while it's gone.
"""

import ast
import errno
import pathlib
import sys
import tempfile
import types
import unittest
from unittest import mock

import _env

import inputevents
import keycodes

import appdev
from appdev import App, Keyboard, Mouse
from appdev import hid as appdev_hid


class _Display:
    width = 100
    height = 50
    needs_refresh = False

    def show(self, timer=None):
        pass


def _types(evs):
    return [e.type for e in evs]


class MouseTest(unittest.TestCase):
    def test_it_starts_in_the_middle_and_moves_by_the_report(self):
        mouse = Mouse(_Display())
        self.assertEqual((mouse.x, mouse.y), (50, 25))
        mouse.feed(0, 5, -3)
        (moved,) = mouse.poll()
        self.assertEqual(moved.type, inputevents.MOUSEMOTION)
        self.assertEqual((moved.pos, moved.rel, moved.touch), ((55, 22), (5, -3), False))

    def test_it_stops_at_the_edges(self):
        mouse = Mouse(_Display())
        mouse.feed(0, 500, 500)
        self.assertEqual(mouse.poll()[0].pos, (99, 49))
        mouse.feed(0, 10, 10)
        self.assertEqual(mouse.poll(), [], "no motion past the corner")

    def test_buttons_are_numbered_as_events_number_them(self):
        mouse = Mouse(_Display())
        mouse.feed(0x01)  # left
        mouse.feed(0x01 | 0x02)  # and right
        mouse.feed(0x04)  # middle only
        got = [(e.type, e.button) for e in mouse.poll()]
        self.assertEqual(got, [
            (inputevents.MOUSEBUTTONDOWN, 1),
            (inputevents.MOUSEBUTTONDOWN, 3),
            (inputevents.MOUSEBUTTONUP, 1),
            (inputevents.MOUSEBUTTONDOWN, 2),
            (inputevents.MOUSEBUTTONUP, 3),
        ])

    def test_the_wheel(self):
        mouse = Mouse(_Display())
        mouse.feed(0, 0, 0, -2)
        (wheel,) = mouse.poll()
        self.assertEqual((wheel.type, wheel.y, wheel.touch), (inputevents.MOUSEWHEEL, -2, False))

    def test_lvgl_reads_one_event_at_a_time(self):
        # A quick click: the press and release in one poll of the source.
        mouse = Mouse(_Display(), read=lambda: [(1, 0, 0, 0), (0, 0, 0, 0)])
        heard = []
        mouse.subscribe(lambda e, *args: heard.append(e.type))
        first = mouse.poll("indev", "data")
        self.assertEqual(_types(first), [inputevents.MOUSEBUTTONDOWN])
        self.assertTrue(mouse.has_pending)
        second = mouse.poll("indev", "data")
        self.assertEqual(_types(second), [inputevents.MOUSEBUTTONUP])
        self.assertFalse(mouse.has_pending)
        self.assertEqual(heard, [inputevents.MOUSEBUTTONDOWN, inputevents.MOUSEBUTTONUP])

    def test_it_needs_a_display(self):
        with self.assertRaises(ValueError):
            Mouse(None)


class KeyboardTest(unittest.TestCase):
    def test_a_hid_key_down_and_up(self):
        kb = Keyboard()
        kb.feed_hid(True, 0x04, 0x02)  # a, with left Shift held
        kb.feed_hid(False, 0x04, 0x02)
        down, up = kb.poll()
        self.assertEqual((down.type, down.key, down.mod), (inputevents.KEYDOWN, keycodes.K_a, keycodes.KMOD_LSHIFT))
        self.assertEqual((up.type, up.key), (inputevents.KEYUP, keycodes.K_a))

    def test_a_modifier_key_is_its_own_key(self):
        kb = Keyboard()
        kb.feed_hid(True, 0xE1, 0x02)
        (down,) = kb.poll()
        self.assertEqual(down.key, keycodes.K_LSHIFT)

    def test_caps_lock_is_kept_across_keys(self):
        lights = []
        kb = Keyboard(on_caps=lights.append)
        kb.feed_hid(True, 0x39)  # Caps Lock
        kb.feed_hid(False, 0x39)
        kb.feed_hid(True, 0x04)
        (a,) = kb.poll()
        self.assertEqual(a.mod & keycodes.KMOD_CAPS, keycodes.KMOD_CAPS)
        self.assertEqual(lights, [True])
        kb.feed_hid(True, 0x39)
        kb.feed_hid(True, 0x04)
        (a,) = kb.poll()
        self.assertEqual(a.mod & keycodes.KMOD_CAPS, 0)
        self.assertEqual(lights, [True, False])

    def test_lvgl_reads_one_event_at_a_time(self):
        kb = Keyboard()
        kb.feed_hid(True, 0x04)
        kb.feed_hid(False, 0x04)
        self.assertEqual(len(kb.poll("indev", "data")), 1)
        self.assertTrue(kb.has_pending)
        self.assertEqual(len(kb.poll("indev", "data")), 1)
        self.assertFalse(kb.has_pending)

    def test_it_is_a_keypad(self):
        self.assertEqual(Keyboard.type, appdev.KEYPAD)


class AppDeviceListenerTest(unittest.TestCase):
    def tearDown(self):
        if App.current() is not None:
            App.current()._perform_teardown()

    def test_it_hears_a_device_come_and_go(self):
        app = App()
        heard = []
        app.on_device(lambda dev, added: heard.append((dev, added)))
        kb = Keyboard()
        app.register(kb)
        app.register(kb)  # already there: nothing new
        app.unregister(kb)
        app.unregister(kb)
        self.assertEqual(heard, [(kb, True), (kb, False)])

    def test_off_device(self):
        app = App()
        heard = []
        cb = app.on_device(lambda dev, added: heard.append(added))
        app.off_device(cb)
        app.register(Keyboard())
        self.assertEqual(heard, [])

    def test_a_computer_follows_nothing(self):
        class BoardConfig:
            display_drv = _Display()

        app = App(BoardConfig)
        self.assertIsNone(app.hid)


# -- the follower, on stand-ins for the USB host and endpointkit -------------------


class _Endpoint:
    def __init__(self, ep_id, kind, dev):
        self.id = ep_id
        self.kind = kind
        self.label = ep_id
        self.dev = dev


class _Registry:
    def __init__(self):
        self.listed = {"keys": [], "pointer": [], "gamepad": []}
        self.chosen = {"keys": [], "pointer": [], "gamepad": []}
        self.listeners = []
        self.polls = 0

    def providers(self, kind=None):
        return []

    def subscribe(self, kind, cb):
        self.listeners.append((kind, cb))

    def unsubscribe(self, cb):
        self.listeners = [(k, c) for k, c in self.listeners if c is not cb]

    def poll(self, spread=1):
        self.polls += 1

    def selection(self, kind):
        return [ep.id for ep in self.chosen[kind]]

    def selected(self, kind):
        return list(self.chosen[kind])

    def endpoints(self, kind):
        return list(self.listed[kind])


class _UsbError(OSError):
    pass


class _HidDevice:
    """A ``usbdev.host.hid.Device`` reading from a list of events."""

    opened = []

    def __init__(self, dev, protocol, interface=None):
        if dev.fail is not None:
            raise _UsbError(dev.fail, "fails")
        self.dev = dev
        self.protocol = protocol
        self.leds = []
        self.closed = False
        _HidDevice.opened.append(self)

    def read(self, timeout=1):
        if self.dev.gone:
            raise _UsbError(errno.ENODEV, "gone")
        return self.dev.queue.pop(0) if self.dev.queue else None

    def set_leds(self, leds):
        self.leds.append(leds)

    def close(self):
        self.closed = True


class _UsbDev:
    def __init__(self, *queue, fail=None):
        self.queue = list(queue)
        self.gone = False
        self.fail = fail


def _fake_usb():
    core = types.ModuleType("usb.core")
    core.USBError = _UsbError
    core.count = [0]
    core.counters = lambda: core.count[0]
    hid = types.ModuleType("usbdev.host.hid")
    hid.KEYBOARD, hid.MOUSE = 1, 2
    hid.KEY_DOWN, hid.KEY_UP, hid.MOUSE_EVENT = 1, 2, 5
    hid.Device = _HidDevice
    endpoints = types.ModuleType("usbdev.host.endpoints")
    endpoints.device = lambda ep: ep.dev
    endpoints.interface = lambda ep: 0
    return core, hid, endpoints


class _BoardConfig:
    display_drv = _Display()


class FollowerTest(unittest.TestCase):
    def setUp(self):
        _HidDevice.opened = []
        self.core, self.hid, self.endpoints = _fake_usb()
        self.reg = _Registry()
        self.app = App(_BoardConfig)
        self.timers = []
        patches = [
            mock.patch.object(appdev_hid, "_register_usb", lambda registry, board_config=None: True),
            mock.patch.dict(sys.modules, {"usb.core": self.core, "usbdev.host.hid": self.hid,
                                          "usbdev.host.endpoints": self.endpoints}),
        ]
        usb = types.ModuleType("usb")
        usb.core = self.core
        usbdev = types.ModuleType("usbdev")
        host = types.ModuleType("usbdev.host")
        host.hid, host.endpoints = self.hid, self.endpoints
        host.hid_generic = types.SimpleNamespace(
            Gamepad=lambda dev, interface: _HidDevice(dev, "gamepad", interface),
            BUTTON_DOWN=6, BUTTON_UP=7, AXIS=8, HAT=9)
        usbdev.host = host
        patches.append(mock.patch.dict(sys.modules, {"usb": usb, "usbdev": usbdev, "usbdev.host": host}))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.follower = appdev_hid.Follower(self.app, registry=self.reg, look_ms=100000)
        self.addCleanup(self.follower.close)
        self.app.hid = self.follower  # as hid.follow does on a board
        self.follower._look()

    def tearDown(self):
        if App.current() is not None:
            App.current()._perform_teardown()

    def plug(self, ep_id, kind, *queue):
        dev = _UsbDev(*queue)
        ep = _Endpoint(ep_id, kind, dev)
        self.reg.listed[kind].append(ep)
        self.core.count[0] += 1
        self.follower._look()
        return ep

    def pull(self, ep):
        ep.dev.gone = True
        self.reg.listed[ep.kind].remove(ep)
        self.core.count[0] += 1
        self.follower._look()

    def test_nothing_plugged_in_adds_nothing(self):
        self.assertEqual(self.app.devices, [])
        self.assertEqual(self.reg.polls, 1, "the first look lists what was plugged in before")
        self.follower._look()
        self.assertEqual(self.reg.polls, 1, "no plug, no poll")

    def test_usb_pad_events_reach_the_app_and_face_buttons_click(self):
        events = inputevents
        heard = []
        self.app.on([events.JOYDEVICEADDED, events.JOYDEVICEREMOVED], heard.append)
        ep = self.plug("pad", "gamepad", (8, 0x10030, 0.5), (9, 0, 1), (6, 4, 0), (7, 4, 0))
        pad = self.follower.open["pad"][0]
        pad.scaled = lambda usage: 0.5
        self.assertEqual(len(ep.dev.queue), 4, "the one-second look does not read the pad")
        with mock.patch.object(appdev_hid.multimer, "ticks_ms", side_effect=[100, 180]):
            added, axis, hat, down, up, click, release = self.app.poll()
            (motion,) = self.app.poll()
        self.assertEqual(_types([added, axis, hat, down, up, click, release, motion]), [
            events.JOYDEVICEADDED, events.JOYAXISMOTION, events.JOYHATMOTION,
            events.JOYBUTTONDOWN, events.JOYBUTTONUP, events.MOUSEBUTTONDOWN,
            events.MOUSEBUTTONUP, events.MOUSEMOTION,
        ])
        self.assertEqual((axis.axis, axis.value, hat.hat, hat.value), (0, 0.5, 0, (1, 1)))
        self.assertEqual((down.button, up.button, click.button, release.button), (3, 3, 1, 1))
        self.assertEqual(motion.rel, (30, -25), "40 ms cap and diagonal hat, clipped at the top")
        self.pull(ep)
        (removed,) = self.app.poll()
        self.assertEqual(heard, [added, removed])
        self.assertEqual(removed.type, events.JOYDEVICEREMOVED)
        self.assertTrue(all(e.instance_id == added.instance_id for e in (axis, hat, down, up, removed)))
        self.assertTrue(pad.closed)

    def test_bluetooth_pad_can_send_only_joy_events(self):
        self.app.gamepad_pointer = False
        pad = types.SimpleNamespace(axes={0x10031: -0.6}, hats={0: 3}, buttons={1})
        bthid = types.ModuleType("bthid")
        bthid.registered = lambda: True
        link = types.SimpleNamespace(chosen={})
        bthid.links = lambda: [link]
        bthid.pad = mock.Mock(return_value=pad)
        events = inputevents
        with mock.patch.dict(sys.modules, {"endpointkit.providers.bthid": bthid}):
            self.follower._look()
            self.assertEqual(self.app.poll(), [])
            bthid.pad.assert_not_called()
            link.chosen["gamepad"] = ["bt"]
            self.follower.update()
            added, axis, hat, down = self.app.poll()
            self.assertEqual(self.app.devices, [])
            pad.buttons.clear()
            (up,) = self.app.poll()
            bthid.pad.return_value = None
            (removed,) = self.app.poll()
        self.assertEqual(_types([added, axis, hat, down, up, removed]), [
            events.JOYDEVICEADDED, events.JOYAXISMOTION, events.JOYHATMOTION,
            events.JOYBUTTONDOWN, events.JOYBUTTONUP, events.JOYDEVICEREMOVED,
        ])
        self.assertEqual((axis.axis, axis.value, hat.value, down.button), (1, -0.6, (1, -1), 0))
        self.assertEqual(added.instance_id, removed.instance_id)

    def test_auto_off_follows_only_chosen_usb_devices_of_each_kind(self):
        self.reg.auto = lambda kind: False
        for kind in ("keys", "pointer", "gamepad"):
            ep = self.plug(kind, kind)
            self.assertNotIn(kind, self.follower.open)
            self.reg.chosen[kind] = [ep]
            self.follower.update()
            self.assertIn(kind, self.follower.open)

    def test_a_mouse_comes_and_goes(self):
        ep = self.plug("m", "pointer", (5, 0x01, 3, 4, 0), (5, 0x00, 0, 0, 0))
        mouse = self.follower.mouse
        self.assertIn(mouse, self.app.devices)
        got = [(e.type, getattr(e, "pos", None)) for e in self.app.poll()]
        self.assertEqual(got[0], (inputevents.MOUSEMOTION, (53, 29)))
        self.assertEqual([t for t, _ in got[1:]], [inputevents.MOUSEBUTTONDOWN, inputevents.MOUSEBUTTONUP])
        self.pull(ep)
        self.assertNotIn(mouse, self.app.devices)
        self.assertTrue(_HidDevice.opened[0].closed)

    def test_a_keyboard_types_and_lights_caps_lock(self):
        self.plug("k", "keys", (1, 0x39, 0), (2, 0x39, 0), (1, 0x04, 0))
        kb = self.follower.keyboard
        self.assertIn(kb, self.app.devices)
        evs = self.app.poll()
        self.assertEqual([(e.type, e.key) for e in evs], [(inputevents.KEYDOWN, keycodes.K_a)])
        self.assertTrue(evs[0].mod & keycodes.KMOD_CAPS)
        self.assertEqual(_HidDevice.opened[0].leds, [0x02])

    def test_a_keyboard_pulled_out_mid_read_is_let_go(self):
        ep = self.plug("k", "keys")
        ep.dev.gone = True
        self.assertEqual(self.app.poll(), [])
        self.assertTrue(_HidDevice.opened[0].closed)
        self.reg.listed["keys"].remove(ep)
        self.core.count[0] += 1
        self.follower._look()
        self.assertNotIn(self.follower.keyboard, self.app.devices)

    def test_a_device_that_wont_open_is_not_retried_until_replugged(self):
        dev = _UsbDev(fail=errno.ENODEV)
        self.reg.listed["keys"].append(_Endpoint("k", "keys", dev))
        self.core.count[0] += 1
        self.follower._look()
        self.follower._look()
        self.assertEqual(_HidDevice.opened, [])
        self.assertEqual(self.app.devices, [])

    def test_only_the_chosen_ones_once_any_is_chosen(self):
        ep = self.plug("k1", "keys")
        other = self.plug("k2", "keys")
        self.assertEqual(sorted(self.follower.open), ["k1", "k2"])
        self.reg.chosen["keys"] = [other]
        self.follower.update()
        self.assertEqual(sorted(self.follower.open), ["k2"])
        self.assertIn(self.follower.keyboard, self.app.devices)
        self.assertIsNot(ep, other)

    def test_a_registry_change_waits_for_a_timer(self):
        self.reg.listed["keys"].append(_Endpoint("k", "keys", _UsbDev()))
        (_kind, cb), *_ = self.reg.listeners
        cb("endpoints", "keys")
        self.assertEqual(self.app.devices, [], "not inside the read that heard it")
        self.assertIsNotNone(self.follower._later)
        self.follower._update_later(None)
        self.assertIn(self.follower.keyboard, self.app.devices)

    def test_a_change_heard_while_the_timer_fires_at_once(self):
        # A board's timer can fire before multimer.after returns.
        def at_once(ms, callback, name=None):
            callback(None)
            return types.SimpleNamespace(deinit=lambda: None)

        (_kind, cb), *_ = self.reg.listeners
        with mock.patch.object(appdev_hid.multimer, "after", at_once):
            self.reg.listed["keys"].append(_Endpoint("k", "keys", _UsbDev()))
            cb("endpoints", "keys")
            self.assertIn(self.follower.keyboard, self.app.devices)
            self.reg.listed["keys"].clear()
            cb("endpoints", "keys")
        self.assertNotIn(self.follower.keyboard, self.app.devices, "the second change was heard too")

    def test_the_next_app_gets_the_devices(self):
        self.plug("m", "pointer")
        mouse = self.follower.mouse
        self.app._perform_teardown()
        self.assertNotIn(mouse, self.app.devices)
        app2 = App(_BoardConfig)
        self.follower.bind(app2)
        self.assertIn(mouse, app2.devices)

    def test_a_chosen_bluetooth_mouse_and_keyboard(self):
        link = types.SimpleNamespace(chosen={"pointer": ["bt"], "keys": ["bt"]})
        queue = {
            "pointer": [
                inputevents.Motion(inputevents.MOUSEMOTION, (0, 0), (4, 1), (0, 0, 0), False, None),
                inputevents.Button(inputevents.MOUSEBUTTONDOWN, (0, 0), 1, False, None),
                inputevents.Wheel(inputevents.MOUSEWHEEL, False, 0, 1, 0.0, 1.0, False, None),
            ],
            "keys": [inputevents.Key(inputevents.KEYDOWN, "b", keycodes.K_b, 0, 5, None)],
        }
        bthid = types.ModuleType("bthid")
        bthid.registered = lambda: True
        bthid.links = lambda: [link]
        bthid.read = lambda kind: queue[kind] and [queue[kind].pop(0) for _ in range(len(queue[kind]))]
        with mock.patch.dict(sys.modules, {"endpointkit.providers.bthid": bthid}):
            self.follower._look()
            self.assertIn(self.follower.mouse, self.app.devices)
            self.assertIn(self.follower.keyboard, self.app.devices)
            evs = self.app.poll()
        got = [e.type for e in evs]
        self.assertEqual(got, [inputevents.MOUSEMOTION, inputevents.MOUSEBUTTONDOWN, inputevents.MOUSEWHEEL, inputevents.KEYDOWN])
        self.assertEqual(evs[0].rel, (4, 1))

    def test_bthid_half_imported_waits_for_the_next_look(self):
        # A look can fire while bthid is being imported: it's in sys.modules
        # before registered() is defined.
        bthid = types.ModuleType("bthid")
        with mock.patch.dict(sys.modules, {"endpointkit.providers.bthid": bthid}):
            self.follower._look()
            self.assertIsNone(self.follower._bthid)
            link = types.SimpleNamespace(chosen={"pointer": ["bt"]})
            bthid.registered = lambda: True
            bthid.links = lambda: [link]
            bthid.read = lambda kind: []
            self.follower._look()
            self.assertIs(self.follower._bthid, bthid)
            self.assertIn(self.follower.mouse, self.app.devices)


# The modules the first look imports, as source files: the stand-in for
# usbdev.host.endpoints reads endpointkit.MANY as it's imported, as the real one does.
_USB_TREE = {
    "endpointkit.py": "MANY = 0\n",
    "usb/__init__.py": "",
    "usb/core.py": "def stats():\n    return (True, 0, 0, 0, 0, 1)\n\n"
                   "def running():\n    return True\n\n"
                   "def counters():\n    return 0\n",
    "usbdev/__init__.py": "",
    "usbdev/host/__init__.py": "",
    "usbdev/host/endpoints.py": "import endpointkit\n\nNEW_KINDS = {'storage': endpointkit.MANY}\n\n"
                             "class UsbProvider:\n    pass\n\n"
                             "def register(registry, start=True):\n    pass\n\n"
                             "def device(ep):\n    return ep.dev\n",
    "usbdev/host/hid.py": "",
}


class FirstLookDuringAnImportTest(unittest.TestCase):
    """On a board the follower's look is a scheduled callback, so it can run
    in the middle of an import the App's thread started after the follower
    was made. Whatever that thread imports then is in sys.modules half made."""

    def setUp(self):
        tree = tempfile.TemporaryDirectory()
        self.addCleanup(tree.cleanup)
        for path, text in _USB_TREE.items():
            full = pathlib.Path(tree.name) / path
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_text(text)
        names = ("endpointkit", "usb", "usb.core", "usbdev", "usbdev.host", "usbdev.host.endpoints", "usbdev.host.hid")
        saved = {n: sys.modules[n] for n in names if n in sys.modules}
        for n in names:
            sys.modules.pop(n, None)
        sys.path.insert(0, tree.name)

        def restore():
            sys.path.remove(tree.name)
            for n in names:
                sys.modules.pop(n, None)
            sys.modules.update(saved)

        self.addCleanup(restore)
        for p in (mock.patch.object(appdev_hid, "on_board", lambda: True),
                  mock.patch.object(appdev_hid, "_machine", lambda: "ESP32P4")):
            p.start()
            self.addCleanup(p.stop)
        self.app = App(_BoardConfig)

    def tearDown(self):
        if App.current() is not None:
            App.current()._perform_teardown()

    def test_plug_and_play_off_does_not_start_or_follow(self):
        with mock.patch.object(appdev_hid.boarddev, "env_int", return_value=0), \
                mock.patch.object(appdev_hid, "_register_usb") as register:
            follower = appdev_hid.Follower(self.app, registry=_Registry())
            self.addCleanup(follower.close)
            follower._look()
            follower.update()
        register.assert_not_called()
        self.assertIsNone(follower._timer)
        self.assertEqual(self.app.devices, [])

    def test_board_config_controls_usb_host_autostart(self):
        import usb.core

        usb.core.running = mock.Mock(return_value=False)
        usb.core.start = mock.Mock()
        for setting in (False, True, "full_speed"):
            with self.subTest(setting=setting):
                usb.core.start.reset_mock()
                cfg = types.SimpleNamespace(display_drv=_Display(), usb_host_port=setting)
                app = App(cfg)
                follower = appdev_hid.Follower(app, registry=_Registry(), look_ms=100000)
                try:
                    follower._look()
                    if setting is False:
                        usb.core.start.assert_not_called()
                        usb.core.running.return_value = True
                        joined = appdev_hid.Follower(app, registry=_Registry(), look_ms=100000)
                        try:
                            joined._look()
                            self.assertTrue(joined._usb, "join a host that already runs")
                        finally:
                            joined.close()
                            usb.core.running.return_value = False
                    else:
                        usb.core.start.assert_called_once_with(full_speed=setting == "full_speed")
                finally:
                    follower.close()

        for setting in ("fullspeed", "", 0, 1, None):
            with self.subTest(invalid_setting=setting):
                usb.core.start.reset_mock()
                cfg = types.SimpleNamespace(display_drv=_Display(), usb_host_port=setting)
                app = App(cfg)
                with self.assertRaisesRegex(ValueError, "usb_host_port"):
                    follower = appdev_hid.Follower(app, registry=_Registry(), look_ms=100000)
                    self.addCleanup(follower.close)
                usb.core.start.assert_not_called()

    def test_the_first_look_follows_the_port(self):
        follower = appdev_hid.Follower(self.app, registry=_Registry(), look_ms=100000)
        self.addCleanup(follower.close)
        # The App's thread starts importing endpointkit, and the timer fires
        # before it has run the module: it's in sys.modules with nothing in it.
        if "endpointkit" not in sys.modules:
            sys.modules["endpointkit"] = types.ModuleType("endpointkit")
        follower._look()
        self.assertTrue(follower._usb, "the first look found the host port")

    def test_a_busy_port_defers_registration_until_a_later_look(self):
        import usb.core

        usb.core.running = mock.Mock(return_value=False)
        usb.core.start = mock.Mock(side_effect=OSError(errno.EBUSY, "a USB host is using this port"))
        follower = appdev_hid.Follower(self.app, registry=_Registry(), look_ms=100000)
        self.addCleanup(follower.close)

        self.assertEqual(appdev_hid.usb_host_start(), {"full_speed": False})
        self.assertFalse(appdev_hid.register_usb(follower.registry))
        follower._look()
        follower._look()
        self.assertEqual(usb.core.start.call_count, 3)
        self.assertFalse(follower._usb)

        usb.core.start.side_effect = None
        follower._look()
        follower._look()
        self.assertEqual(usb.core.start.call_count, 4)
        usb.core.start.assert_called_with(full_speed=False)
        self.assertTrue(follower._usb)

    def test_a_refused_first_look_retries_after_the_port_is_free(self):
        import usb.core

        usb.core.running = mock.Mock(return_value=False)
        usb.core.start = mock.Mock(side_effect=(OSError(errno.EBUSY), None))
        follower = appdev_hid.Follower(self.app, registry=_Registry(), look_ms=100000)
        self.addCleanup(follower.close)

        follower._look()
        usb.core.start.assert_called_once_with(full_speed=False)
        self.assertFalse(follower._usb)

        follower._look()
        follower._look()
        self.assertEqual(usb.core.start.call_count, 2)
        self.assertTrue(follower._usb)

    def test_registration_raises_other_start_errors(self):
        import usb.core

        usb.core.running = mock.Mock(return_value=False)
        usb.core.start = mock.Mock(side_effect=OSError(errno.EIO, "start failed"))
        with self.assertRaises(OSError) as cm:
            appdev_hid.register_usb(_Registry())
        self.assertEqual(cm.exception.errno, errno.EIO)


class OnBoardTest(unittest.TestCase):
    def test_a_computer_is_not_a_board(self):
        self.assertFalse(appdev_hid.on_board())
        self.assertIsNone(appdev_hid.usb_host_start())
        self.assertFalse(appdev_hid.register_usb(_Registry()))


# -- appdev.lvgl: a pointer input with a cursor, made as devices come ----------

DISPLAY_DRIVER = _env.ROOT / "lib" / "appdev" / "lvgl.py"


def _function_source(name):
    source = DISPLAY_DRIVER.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(DISPLAY_DRIVER))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    return ast.get_source_segment(source, node)


class _Point:
    def __init__(self, d):
        self.x, self.y = d["x"], d["y"]


class _Input:
    def __init__(self):
        self.enabled = True

    def enable(self, on):
        self.enabled = on


class _Cursor:
    def __init__(self):
        self.hidden = False

    def add_flag(self, flag):
        self.hidden = True

    def remove_flag(self, flag):
        self.hidden = False


def _driver_namespace(made):
    lv = types.SimpleNamespace(point_t=_Point,
                               INDEV_STATE=types.SimpleNamespace(PRESSED="pressed", RELEASED="released"),
                               obj=types.SimpleNamespace(FLAG=types.SimpleNamespace(HIDDEN=1)))
    ns = {"lv": lv, "inputevents": inputevents, "appdev": appdev, "MOUSE": appdev.MOUSE,
          "_drivers": [types.SimpleNamespace(lv_display="display")]}

    def create_devices(devs, lv_display):
        for dev in devs:
            dev.user_data = _Input()
            dev._lv_cursor = _Cursor()
            made.append((dev, lv_display))

    ns["create_devices"] = create_devices
    for name in ("_make_mouse_cb", "_follows", "_device_changed", "cursor"):
        exec(compile(_function_source(name), str(DISPLAY_DRIVER), "exec"), ns)
    return ns


class DisplayDriverMouseTest(unittest.TestCase):
    def setUp(self):
        self.made = []
        self.ns = _driver_namespace(self.made)

    def read(self, cb, event):
        data = types.SimpleNamespace(enc_diff=0)
        cb(event, None, data)
        if event is not None:
            cb(None, None, data)  # _read_cb's idle write after each event
        return (data.point.x, data.point.y), data.state, data.enc_diff

    def test_the_program_can_poll_lvgl_bound_pointers(self):
        app = App(_BoardConfig)
        self.addCleanup(app._perform_teardown)
        # The program drives poll() here. Otherwise the service tick may poll
        # the panel first and take the touch out of poll()'s return.
        app._app_drives_poll = True
        mouse = Mouse(app.primary)
        samples = iter(((12, 18), ()))
        touch = appdev.Touch(lambda: next(samples, ()), display=app.primary)
        indevs = [mock.Mock(), mock.Mock()]
        for indev in indevs:
            indev.get_read_timer.return_value = None
        self.ns.update({name: getattr(appdev, name)
                        for name in ("POINTER", "ENCODER", "KEYPAD", "HOST")})
        self.ns.update(LVGL_PERIOD_MS=10, _PARKED=(-1, -1), _gesture_slots={},
                       _make_cursor=lambda display: _Cursor(),
                       _configure_gesture_recognizers=mock.Mock(), _gesture_feed=mock.Mock())
        lv = self.ns["lv"]
        lv.indev_create = mock.Mock(side_effect=indevs)
        lv.INDEV_TYPE = types.SimpleNamespace(POINTER="pointer")
        lv.group_get_default = lambda: None
        for name in ("_touch_state_for", "_make_touch_cb", "create_devices"):
            exec(compile(_function_source(name), str(DISPLAY_DRIVER), "exec"), self.ns)
        for device in (mouse, touch):
            app.register(device)
        self.ns["create_devices"](app.devices, "display")

        mouse.feed(1, 3, 1)
        events = app.poll()
        self.assertEqual(_types(events), [inputevents.MOUSEMOTION, inputevents.MOUSEBUTTONDOWN,
                                         inputevents.MOUSEBUTTONDOWN])
        self.assertEqual([event.pos for event in events], [(53, 26), (53, 26), (12, 18)])

        mouse.feed(0)
        for indev, pos in zip(indevs, ((53, 26), (12, 18))):
            read = indev.set_read_cb.call_args.args[0]
            data = types.SimpleNamespace()
            read(indev, data)
            self.assertEqual((data.point.x, data.point.y, data.state), (*pos, "released"))

        indev = indevs[0]
        read = indev.set_read_cb.call_args.args[0]
        data = types.SimpleNamespace()
        mouse.feed(1)
        read(indev, data)
        self.assertEqual(data.state, "pressed")
        mouse.feed(0, 2, 0, 1)
        self.assertEqual(_types(app.poll()), [inputevents.MOUSEMOTION, inputevents.MOUSEBUTTONUP,
                                             inputevents.MOUSEWHEEL])
        read(indev, data)
        self.assertEqual((data.point.x, data.point.y, data.state, data.enc_diff), (55, 26, "released", 0))

    def test_the_pointer_starts_where_the_mouse_is_and_follows_it(self):
        mouse = Mouse(_Display())
        cb = self.ns["_make_mouse_cb"](mouse)
        self.assertEqual(self.read(cb, None), ((50, 25), "released", 0))
        mouse.feed(0, 3, 1)
        (moved,) = mouse.poll()
        self.assertEqual(self.read(cb, moved), ((53, 26), "released", 0))

    def test_only_the_left_button_presses(self):
        cb = self.ns["_make_mouse_cb"](Mouse(_Display()))
        e = inputevents
        self.assertEqual(self.read(cb, e.Button(e.MOUSEBUTTONDOWN, (5, 5), 3, False, None))[1], "released")
        self.assertEqual(self.read(cb, e.Button(e.MOUSEBUTTONDOWN, (5, 5), 1, False, None))[1], "pressed")
        self.assertEqual(self.read(cb, e.Button(e.MOUSEBUTTONUP, (5, 5), 1, False, None))[1], "released")

    def test_the_wheel_scrolls_once(self):
        cb = self.ns["_make_mouse_cb"](Mouse(_Display()))
        up = inputevents.Wheel(inputevents.MOUSEWHEEL, False, 0, 1, 0.0, 1.0, False, None)
        self.assertEqual(self.read(cb, up)[2], -1, "away from you scrolls up, as LVGL counts it")
        self.assertEqual(self.read(cb, None)[2], 0)

    def test_a_followed_device_gets_an_input_switched_off_while_it_is_gone(self):
        mouse = Mouse(_Display())
        self.ns["_device_changed"](mouse, True)
        self.assertEqual(self.made, [(mouse, "display")])
        indev, cursor = mouse.user_data, self.ns["cursor"](mouse)
        self.ns["_device_changed"](mouse, False)
        self.assertFalse(indev.enabled)
        self.assertTrue(cursor.hidden)
        self.ns["_device_changed"](mouse, True)
        self.assertEqual(len(self.made), 1, "plugged in again: the same input, back on")
        self.assertTrue(indev.enabled)
        self.assertFalse(cursor.hidden)

    def test_other_devices_are_left_to_their_program(self):
        touch = appdev.Touch(lambda: None, display=_Display())
        self.ns["_device_changed"](touch, True)
        self.assertEqual(self.made, [])


if __name__ == "__main__":
    unittest.main()
