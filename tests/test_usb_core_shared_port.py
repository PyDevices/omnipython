# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""usb.core.start() on a board whose USB host and USB device are one port.

On an ESP32-S2 or S3, a host started while the board is a USB device to a
computer takes the port from the computer, and the device can't come back
on it until the board resets. So start() there must refuse while
usbdev.device.endpoints has a role on the port, before it touches the host.
These run the real usb.core over a fake _usbhost that records its calls.
"""

import pathlib
import sys
import time
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]

S3 = "LILYGO T-HMI with ESP32S3"
S3_DASHED = "Waveshare ESP32-S3-Touch-LCD-4.3 with ESP32-S3"
S2 = "Adafruit Feather ESP32-S2 with ESP32S2"
S31 = "ESP32-S31 Function EV Board with ESP32S31"
P4 = "Waveshare ESP32-P4-WIFI6-DEV-KIT, USB device on H2 with ESP32-P4"


class FakeHost:
    def __init__(self):
        self.calls = []

    def host_start(self, classes, full_speed=False):
        self.calls.append("start")

    def host_stop(self):
        self.calls.append("stop")

    def host_stats(self):
        return (1, 0, 0, 0, 0)

    def host_devices(self):
        return []


class FakePort:
    def __init__(self, names):
        self._names = names

    def names(self):
        return list(self._names)


class SharedPortTests(unittest.TestCase):
    def setUp(self):
        names = ("usb", "usb.core", "usb.util", "_usbhost", "micropython", "usbdev.device.endpoints")
        saved = {n: sys.modules.get(n) for n in names}
        self.addCleanup(self._restore, saved)
        if "micropython" not in sys.modules:
            mp = types.ModuleType("micropython")
            mp.const = lambda x: x
            sys.modules["micropython"] = mp
        for name, fn in (("ticks_ms", lambda: 0), ("ticks_diff", lambda a, b: a - b),
                         ("sleep_ms", lambda ms: None)):
            patch = mock.patch.object(time, name, fn, create=True)
            patch.start()
            self.addCleanup(patch.stop)
        self.host = FakeHost()
        sys.modules["_usbhost"] = self.host
        for n in ("usb", "usb.core", "usb.util", "usbdev.device.endpoints"):
            sys.modules.pop(n, None)
        pkg = types.ModuleType("usb")
        pkg.__path__ = [str(ROOT / "packages" / "usb" / "usb-core" / "usb")]
        sys.modules["usb"] = pkg
        import usb.core
        self.core = usb.core

    @staticmethod
    def _restore(saved):
        for name, mod in saved.items():
            if mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = mod

    def board(self, machine):
        patch = mock.patch.object(sys.implementation, "_machine", machine, create=True)
        patch.start()
        self.addCleanup(patch.stop)

    def roles(self, *names):
        endpoints = types.ModuleType("usbdev.device.endpoints")
        endpoints.port = FakePort(names)
        sys.modules["usbdev.device.endpoints"] = endpoints

    def test_computer_attachment_tracks_the_firmware_without_starting_the_host(self):
        self.host.computer_attached = mock.Mock(side_effect=(True, False))
        self.assertTrue(self.core.computer_attached())
        self.assertFalse(self.core.computer_attached())
        self.assertEqual(self.host.computer_attached.call_count, 2)
        self.assertEqual(self.host.calls, [])

    def test_older_firmware_defaults_to_no_computer_attachment(self):
        self.assertFalse(self.core.computer_attached())
        self.assertEqual(self.host.calls, [])

    def test_an_explicit_start_still_works(self):
        self.board(P4)
        self.host.computer_attached = mock.Mock(return_value=True)
        self.assertTrue(self.core.start())
        self.assertEqual(self.host.calls, ["start"])
        self.host.computer_attached.assert_not_called()

    def test_which_chips_share_the_port(self):
        for machine, shared in ((S3, True), (S3_DASHED, True), (S2, True), (S31, False), (P4, False), ("", False)):
            with mock.patch.object(sys.implementation, "_machine", machine, create=True):
                self.assertEqual(self.core.shares_port(), shared, machine)

    def test_refused_while_the_board_is_a_usb_device(self):
        self.board(S3)
        self.roles("MIDI")
        with self.assertRaises(self.core.USBError) as cm:
            self.core.start()
        self.assertEqual(cm.exception.errno, 16)
        self.assertIn("USB device to the computer now (MIDI)", str(cm.exception))
        self.assertIn("Computer over USB", str(cm.exception))
        self.assertEqual(self.host.calls, [], "refused before it touched the host")
        self.assertFalse(self.core.running())

    def test_find_is_refused_too(self):
        # find() starts the host the first time, as midiports' hub does
        self.board(S2)
        self.roles("keyboard, mouse or gamepad", "drive")
        with self.assertRaises(self.core.USBError):
            self.core.find(find_all=True)
        self.assertEqual(self.host.calls, [])

    def test_starts_once_the_roles_are_let_go(self):
        self.board(S3)
        self.roles()
        self.assertTrue(self.core.start())
        self.assertEqual(self.host.calls, ["start"])

    def test_starts_where_endpoints_was_never_imported(self):
        self.board(S3)
        self.assertTrue(self.core.start())

    def test_a_host_with_its_own_port_starts_beside_the_device(self):
        for machine in (P4, S31):
            self.core.stop()
            self.host.calls.clear()
            with mock.patch.object(sys.implementation, "_machine", machine, create=True):
                self.roles("MIDI")
                self.assertTrue(self.core.start(), machine)
            self.assertEqual(self.host.calls, ["start"], machine)


if __name__ == "__main__":
    unittest.main()
