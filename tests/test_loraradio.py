# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""A board's LoRa radio as an endpointkit endpoint, against a stand-in board config and radio."""

import os
import sys
import types
import unittest

import _env  # noqa: F401  (puts lib/ on sys.path)

sys.path.insert(0, os.path.join(_env.ROOT, "packages", "endpointkit"))

import endpointkit

from endpointkit.providers import lora as loraradio


class FakeRadio:
    def __init__(self):
        self.configured = None
        self.sent = []

    def configure(self, mhz, **settings):
        self.configured = (mhz, settings)

    def send(self, data):
        self.sent.append(data)
        return 42

    def receive(self, timeout_ms):
        return (b"hi", -80, 7.5)

    def channel_active(self):
        return False


def board(with_radio=True):
    mod = types.SimpleNamespace(PERIPHERALS=("lora",) if with_radio else ("audio_out",))
    mod.log = []
    mod.radio = FakeRadio()
    mod.lora = lambda: (mod.log.append("lora"), mod.radio)[1]
    mod.release = lambda role: mod.log.append("release " + role)
    return mod


class LoraRadio(unittest.TestCase):
    def test_a_board_config_with_no_radio_says_so_and_lists_nothing(self):
        registry = endpointkit.Registry()
        with self.assertRaises(OSError):
            loraradio.register(registry, board(False))
        self.assertEqual(registry.providers(), [])

    def test_the_radio_is_listed_and_untouched_until_opened(self):
        mod, registry = board(), endpointkit.Registry()
        loraradio.register(registry, mod)
        self.assertEqual([ep.id for ep in registry.endpoints("lora.radio")], ["lora:radio"])
        registry.select("lora.radio", "lora:radio")
        self.assertEqual(mod.log, [])  # choosing powers nothing

    def test_open_tunes_to_the_frequency_given_and_close_switches_it_off(self):
        mod, registry = board(), endpointkit.Registry()
        loraradio.register(registry, mod)
        registry.select("lora.radio", "lora:radio")
        radio = loraradio.open_radio(868.0, registry, sf=7)
        self.assertEqual(mod.radio.configured, (868.0, {"sf": 7, "bw_khz": 125, "power_dbm": 10}))
        self.assertEqual(radio.send(b"x"), 42)
        self.assertEqual(radio.recv(10), (b"hi", -80, 7.5))
        radio.close()
        self.assertEqual(mod.log, ["lora", "release lora"])
        with self.assertRaises(OSError):
            radio.send(b"x")

    def test_a_radio_that_will_not_configure_is_switched_off_and_the_error_kept(self):
        mod, registry = board(), endpointkit.Registry()

        def refuse(mhz, **settings):
            raise OSError("no answer")

        mod.radio.configure = refuse
        loraradio.register(registry, mod)
        registry.select("lora.radio", "lora:radio")
        with self.assertRaises(OSError):
            loraradio.open_radio(915.0, registry)
        self.assertEqual(mod.log, ["lora", "release lora"])

    def test_opening_without_a_choice_fails(self):
        registry = endpointkit.Registry()
        loraradio.register(registry, board())
        with self.assertRaises(OSError):
            loraradio.open_radio(915.0, registry)


if __name__ == "__main__":
    unittest.main()
