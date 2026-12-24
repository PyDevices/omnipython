# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""audiodev.android_routes with a stand-in AudioManager, as Android 12 behaves."""

from pathlib import Path
import sys
import types
import unittest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401  (puts lib/ on sys.path)

_ENDPOINTKIT = str(_TESTS.parent / "packages" / "endpointkit")
if _ENDPOINTKIT not in sys.path:
    sys.path.insert(0, _ENDPOINTKIT)

import endpointkit  # noqa: E402
from audiodev import android_routes, endpoints  # noqa: E402


def Info(kind, name, address=""):
    return types.SimpleNamespace(getType=lambda: kind, getProductName=lambda: name, getAddress=lambda: address)


class Manager:
    """AudioManager's two lists, and the one device it routes sound to."""

    def __init__(self):
        self.outputs = [Info(2, "SM-G991U"), Info(22, "Headset"), Info(18, "SM-G991U"), Info(25, "Submix")]
        self.inputs = [Info(15, "SM-G991U", "bottom"), Info(15, "SM-G991U", "back")]
        self.routed = None
        self.refuse = None

    def getDevices(self, flags):
        return self.outputs if flags == 2 else self.inputs

    def setCommunicationDevice(self, info):
        if self.refuse is not None:
            return self.refuse()
        self.routed = info
        return True

    def clearCommunicationDevice(self):
        self.routed = None


def _phone(sdk):
    android_routes.autoclass = lambda name: types.SimpleNamespace(SDK_INT=sdk)


HEADSET = "android-out:22:Headset:"
SPEAKER = "android-out:2:SM-G991U:"


class RoutesTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, android_routes, "autoclass", android_routes.autoclass)
        _phone(33)
        self.am = Manager()
        self.registry = endpointkit.Registry()
        self.registry.register(android_routes.Routes(False, self.am, rescan_ms=0))
        self.registry.register(android_routes.Routes(True, self.am, rescan_ms=0))

    def ids(self, kind):
        return [(ep.id, ep.label) for ep in self.registry.endpoints(kind)]

    def test_lists_the_phone_and_what_is_plugged_in(self):
        self.assertEqual(
            self.ids("audio.out"),
            [("android-out:default", "System default"), (SPEAKER, "Phone speaker"), (HEADSET, "Headset (USB headset)")],
        )
        self.assertEqual(
            self.ids("audio.in")[1:],
            [
                ("android-in:15:SM-G991U:bottom", "Phone microphone (bottom)"),
                ("android-in:15:SM-G991U:back", "Phone microphone (back)"),
            ],
        )

    def test_choosing_routes_sound_and_a_program_still_opens_the_default_stream(self):
        self.registry.select("audio.out", HEADSET)
        self.assertIs(self.am.routed, self.am.outputs[1])
        self.assertEqual(self.registry.find(HEADSET).state, endpointkit.CONNECTED)
        self.assertIsNone(endpoints.device("audio.out", self.registry))
        self.registry.select("audio.out", SPEAKER)
        self.assertIs(self.am.routed, self.am.outputs[0])
        self.registry.select("audio.out", "android-out:default")
        self.assertIsNone(self.am.routed)
        self.registry.select("audio.in", "android-in:15:SM-G991U:back")  # listed as chosen, routes nothing
        self.assertEqual(self.registry.find("android-in:15:SM-G991U:back").state, endpointkit.CONNECTED)

    def test_android_refusing_says_so_briefly(self):
        def trace():
            raise RuntimeError("JVM exception occurred: invalid device type\n\tat android.os.Parcel")

        for refuse in (lambda: False, trace):
            self.am.refuse = refuse
            self.registry.select("audio.out", HEADSET)
            self.assertEqual(self.registry.find(HEADSET).error, "Android won't send sound to Headset (USB headset)")
            self.assertIsNone(self.am.routed)

    def test_before_android_12_only_the_default_can_be_chosen(self):
        _phone(30)
        self.registry.select("audio.out", HEADSET)
        self.assertIn("before version 12", self.registry.find(HEADSET).error)
        self.registry.select("audio.out", "android-out:default")
        self.assertIsNone(self.registry.find("android-out:default").error)

    def test_poll_finds_devices_plugged_in_later_and_two_of_a_kind(self):
        self.assertFalse(self.registry.poll())
        self.am.outputs += [Info(26, "Buds"), Info(22, "Headset")]
        self.assertTrue(self.registry.poll())
        self.assertEqual(
            [i for i, _ in self.ids("audio.out")][-2:], ["android-out:26:Buds:", HEADSET + " #2"]
        )

    def test_register_on_android_lists_routes_in_place_of_the_host(self):
        for cleared in (endpoints._providers, android_routes._providers):
            cleared.clear()
            self.addCleanup(cleared.clear)
        self.addCleanup(setattr, android_routes, "_audio_manager", android_routes._audio_manager)
        self.addCleanup(setattr, sys, "platform", sys.platform)
        android_routes._audio_manager = Manager
        sys.platform = "android"
        registry = endpointkit.Registry()
        outputs, inputs = endpoints.register(registry)
        self.assertEqual(endpoints.register(registry), (outputs, inputs))
        self.assertEqual([type(outputs), type(inputs)], [android_routes.Routes] * 2)
        self.assertEqual([outputs.kind, inputs.kind], ["audio.out", "audio.in"])


if __name__ == "__main__":
    unittest.main()
