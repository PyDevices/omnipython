# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""audiodev.android_routes without a phone: a stand-in AudioManager that lists
devices and takes a communication device as Android 12 and later do."""

import sys
import types
import unittest

import _env  # noqa: F401  (puts lib/ on sys.path)

import endpointkit
from audiodev import android_routes


class Info:
    def __init__(self, kind, name, address=""):
        self.kind = kind
        self.name = name
        self.address = address

    def getAddress(self):
        return self.address

    def getType(self):
        return self.kind

    def getProductName(self):
        return self.name


class Manager:
    """AudioManager's two lists, and the one device it routes sound to."""

    def __init__(self):
        self.outputs = [Info(2, "SM-G991U"), Info(22, "Headset"), Info(18, "SM-G991U"), Info(25, "Submix")]
        self.inputs = [Info(15, "SM-G991U", "bottom"), Info(15, "SM-G991U", "back")]
        self.routed = None
        self.accepts = True

    def getDevices(self, flags):
        return self.outputs if flags == 2 else self.inputs

    def setCommunicationDevice(self, info):
        if self.accepts:
            self.routed = info
        return self.accepts

    def clearCommunicationDevice(self):
        self.routed = None


def _phone(sdk):
    android_routes.autoclass = lambda name: types.SimpleNamespace(SDK_INT=sdk)


class RoutesTest(unittest.TestCase):
    def setUp(self):
        self._was = android_routes.autoclass
        _phone(33)
        self.am = Manager()
        self.registry = endpointkit.Registry()
        self.out = self.registry.register(android_routes.Routes(False, self.am, rescan_ms=0))
        self.inp = self.registry.register(android_routes.Routes(True, self.am, rescan_ms=0))

    def tearDown(self):
        android_routes.autoclass = self._was

    def ids(self, kind):
        return [(ep.id, ep.label) for ep in self.registry.endpoints(kind)]

    def test_lists_the_phone_and_what_is_plugged_in(self):
        self.assertEqual(
            self.ids("audio.out"),
            [
                ("android-out:default", "System default"),
                ("android-out:2:SM-G991U:", "Phone speaker"),
                ("android-out:22:Headset:", "Headset (USB headset)"),
            ],
        )
        self.assertEqual(
            self.ids("audio.in")[1:],
            [
                ("android-in:15:SM-G991U:bottom", "Phone microphone (bottom)"),
                ("android-in:15:SM-G991U:back", "Phone microphone (back)"),
            ],
        )

    def test_a_program_still_opens_the_default_stream(self):
        from audiodev import endpoints

        self.registry.select("audio.out", "android-out:22:Headset:")
        self.assertIsNone(endpoints.device("audio.out", self.registry))

    def test_choosing_an_output_routes_sound_and_default_lets_go(self):
        self.registry.select("audio.out", "android-out:22:Headset:")
        self.assertIs(self.am.routed, self.am.outputs[1])
        self.assertEqual(self.registry.find("android-out:22:Headset:").state, endpointkit.CONNECTED)
        self.registry.select("audio.out", "android-out:default")
        self.assertIsNone(self.am.routed)

    def test_moving_the_choice_keeps_the_new_route(self):
        self.registry.select("audio.out", "android-out:22:Headset:")
        self.registry.select("audio.out", "android-out:2:SM-G991U:")
        self.assertIs(self.am.routed, self.am.outputs[0])

    def test_android_refusing_with_a_java_exception_says_so_briefly(self):
        def refuse(info):
            raise RuntimeError("JVM exception occurred: invalid device type\n\tat android.os.Parcel")

        self.am.setCommunicationDevice = refuse
        self.registry.select("audio.out", "android-out:22:Headset:")
        self.assertEqual(self.registry.find("android-out:22:Headset:").error, "Android won't send sound to Headset (USB headset)")

    def test_android_refusing_a_route_says_so(self):
        self.am.accepts = False
        self.registry.select("audio.out", "android-out:22:Headset:")
        self.assertEqual(self.registry.find("android-out:22:Headset:").error, "Android won't send sound to Headset (USB headset)")
        self.assertIsNone(self.am.routed)

    def test_before_android_12_only_the_default_can_be_chosen(self):
        _phone(30)
        self.registry.select("audio.out", "android-out:22:Headset:")
        self.assertIn("before version 12", self.registry.find("android-out:22:Headset:").error)
        self.registry.select("audio.out", "android-out:default")
        self.assertIsNone(self.registry.find("android-out:default").error)
        self.assertIsNone(self.am.routed)

    def test_a_microphone_can_be_chosen_without_routing_anything(self):
        self.registry.select("audio.in", "android-in:15:SM-G991U:bottom")
        self.assertEqual(self.registry.find("android-in:15:SM-G991U:bottom").state, endpointkit.CONNECTED)
        self.assertIsNone(self.am.routed)

    def test_poll_finds_a_device_plugged_in_later(self):
        self.assertFalse(self.registry.poll())
        self.am.outputs.append(Info(26, "Buds"))
        self.assertTrue(self.registry.poll())
        self.assertIn(("android-out:26:Buds:", "Buds (Bluetooth LE headset)"), self.ids("audio.out"))

    def test_two_of_one_device_get_two_rows(self):
        self.am.outputs.append(Info(22, "Headset"))
        self.registry.poll()
        self.assertEqual(
            [i for i, _ in self.ids("audio.out")][-2:], ["android-out:22:Headset:", "android-out:22:Headset: #2"]
        )

    def test_a_failing_audio_service_leaves_the_default(self):
        def broken(flags):
            raise RuntimeError("no audio service")

        self.am.getDevices = broken
        self.assertEqual([ep.local_id for ep in self.out.scan()], ["default"])

    def test_register_on_android_lists_routes_in_place_of_the_host(self):
        from audiodev import endpoints

        endpoints._providers.clear()
        android_routes._providers.clear()
        registry = endpointkit.Registry()
        self.addCleanup(endpoints._providers.clear)
        self.addCleanup(android_routes._providers.clear)
        was_manager = android_routes._audio_manager
        android_routes._audio_manager = Manager
        self.addCleanup(setattr, android_routes, "_audio_manager", was_manager)
        was = sys.platform
        sys.platform = "android"
        try:
            outputs, inputs = endpoints.register(registry)
            self.assertEqual(endpoints.register(registry), (outputs, inputs))
        finally:
            sys.platform = was
        self.assertEqual([type(outputs), type(inputs)], [android_routes.Routes] * 2)
        self.assertEqual(outputs.kind, "audio.out")
        self.assertEqual(inputs.kind, "audio.in")


if __name__ == "__main__":
    unittest.main()
