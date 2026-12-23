# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""A browser page's grants as devices to pair: Web MIDI, Web Bluetooth MIDI and Web Serial.

Each runs on CPython against fakes of what the page gives (the browser's
permission state, its serial ports), so no browser is needed. The wasm
checks in ``webmidi_page_checks.py`` and ``serial_page_checks.py`` cover
the JavaScript side.
"""

from pathlib import Path
from unittest import mock
import sys
import types
import unittest

ROOT = Path(__file__).resolve().parents[1]
for package in ("endpointkit", "midiports"):
    sys.path.insert(0, str(ROOT / "packages" / package))

import endpointkit  # noqa: E402
from endpointkit.providers import webserial  # noqa: E402
from midiports import IN, OUT, PortInfo, endpoints, webble  # noqa: E402

PAGE = "emscripten"


def _grant_backend(state="idle", ports=()):
    """A module shaped like `midiports.webmidi`: ports only once the person allows."""
    backend = types.ModuleType("midiports.webmidi")
    backend.state_now = state
    backend.asked = 0
    backend.ports = list(ports)
    backend.moved = 0

    def request():
        backend.asked += 1
        backend.state_now = "granted"
        backend.moved += 1

    backend.state = lambda: backend.state_now
    backend.why = lambda: "Blocked: change it in the site settings"
    backend.request = request
    backend.changes = lambda: backend.moved
    backend.available = lambda: tuple(p for name in backend.ports for p in (PortInfo(id=name, name=name, direction=IN), PortInfo(id=name, name=name, direction=OUT)))
    return backend


def _midi_registry(backend, platform=PAGE):
    reg = endpointkit.Registry()
    with mock.patch.object(sys, "platform", platform):
        providers = [reg.register(endpoints.HostMidi(way, backend)) for way in (IN, OUT)]
    return reg, providers


class WebMidiGrant(unittest.TestCase):
    def test_the_allow_row_is_a_device_to_pair_and_the_tap_asks(self):
        backend = _grant_backend()
        reg, providers = _midi_registry(backend)
        self.assertTrue(all(p.pairs for p in providers))
        [device] = reg.devices("midi")
        self.assertEqual((device.id, device.state), ("midi:webmidi:allow", endpointkit.NEEDS_PAIRING))
        self.assertEqual(backend.asked, 0)  # listing it asks nothing
        reg.pair_device("midi:webmidi:allow")
        self.assertEqual(backend.asked, 1)

    def test_what_is_allowed_comes_back_as_ordinary_devices(self):
        backend = _grant_backend(ports=["Launchkey"])
        reg, _ = _midi_registry(backend)
        reg.pair_device("midi:webmidi:allow")
        reg.poll()
        self.assertEqual([(d.id, d.state) for d in reg.devices("midi")], [("midi:webmidi:Launchkey", endpointkit.AVAILABLE)])

    def test_a_grant_the_browser_cant_give_is_not_a_device(self):
        backend = _grant_backend(state="unavailable")
        backend.state = lambda: "unavailable"
        reg, _ = _midi_registry(backend)
        [ep] = reg.endpoints("midi.in")
        self.assertEqual(ep.state, endpointkit.UNAVAILABLE)
        self.assertIsNone(ep.device)
        self.assertEqual(reg.devices("midi"), [])

    def test_outside_a_page_a_backend_with_a_state_pairs_nothing(self):
        # Network MIDI sessions have a state() too; they stay where they were.
        backend = _grant_backend()
        reg, providers = _midi_registry(backend, platform="linux")
        self.assertFalse(any(p.pairs for p in providers))
        [ep] = reg.endpoints("midi.in")
        self.assertIsNone(ep.device)
        self.assertEqual(reg.devices("midi"), [])

    def test_the_bluetooth_chooser_is_a_device_to_pair(self):
        with mock.patch.object(webble, "_available", lambda: True), mock.patch.object(sys, "platform", PAGE):
            reg = endpointkit.Registry()
            provider = reg.register(endpoints.HostMidi(IN, webble))
            asked = []
            with mock.patch.object(webble, "request", lambda: asked.append(True)):
                self.assertTrue(provider.pairs)
                [device] = reg.devices("midi")
                self.assertEqual((device.id, device.state), ("midi:webble:allow", endpointkit.NEEDS_PAIRING))
                reg.pair_device(device.id)
            self.assertEqual(asked, [True])


class _Page:
    """What `webserial.Ports` reads from the page: ports the person allowed, and a chooser."""

    def __init__(self, ports=(), present=True, refuse=""):
        self.ports = list(ports)  # each a (vendor id, product id) pair, or None once unplugged
        self.present = present
        self.refuse = refuse
        self.asked = 0
        self.moved = 0
        self.message = ""

    def has(self):
        return self.present

    def count(self):
        return len(self.ports)

    def gone(self, i):
        return self.ports[i] is None

    def info(self, i):
        vid, pid = self.ports[i]
        return vid * 65536 + pid

    def changes(self):
        return self.moved

    def asking(self):
        return False

    def refused(self):
        message, self.message = self.message, ""
        return message

    def request(self):
        self.asked += 1
        if self.refuse:
            self.message = self.refuse
        else:
            self.ports.append((0x1A86, 0x7523))
        self.moved += 1


ESPRESSIF = (0x303A, 0x1001)


class WebSerial(unittest.TestCase):
    def _registry(self, **page):
        page = _Page(**page)
        reg = endpointkit.Registry()
        provider = webserial.register(reg, page)
        return page, reg, provider

    def test_each_port_is_a_device_beside_the_chooser(self):
        page, reg, provider = self._registry(ports=[ESPRESSIF])
        self.assertEqual((provider.transport, provider.pairs), ("serial", True))
        self.assertEqual([(d.id, d.state) for d in reg.devices("serial")], [
            ("serial:Espressif (303a:1001)", endpointkit.AVAILABLE),
            ("serial:ask", endpointkit.NEEDS_PAIRING)])
        [port] = [d for d in reg.devices("serial") if d.state == endpointkit.AVAILABLE]
        self.assertEqual([(s.key, s.role, s.enabled) for s in port.services], [("Serial", endpointkit.USE, False)])
        self.assertEqual(page.asked, 0)

    def test_tapping_the_chooser_row_asks_and_the_port_picked_is_a_new_device(self):
        page, reg, _ = self._registry(ports=[ESPRESSIF])
        reg.pair_device("serial:ask")
        self.assertEqual(page.asked, 1)
        reg.poll()
        self.assertEqual([d.id for d in reg.devices("serial")], [
            "serial:Espressif (303a:1001)", "serial:WCH (1a86:7523)", "serial:ask"])  # the chooser stays: each tap adds one

    def test_a_refusal_keeps_the_row_and_says_why(self):
        page, reg, _ = self._registry(refuse="No port selected by the user.")
        reg.pair_device("serial:ask")
        reg.poll()
        [device] = reg.devices("serial")
        self.assertEqual(device.state, endpointkit.NEEDS_PAIRING)
        [ep] = reg.endpoints("serial")
        self.assertEqual(ep.caps["why"], "No port selected by the user.")

    def test_a_port_that_is_unplugged_leaves_its_device(self):
        page, reg, _ = self._registry(ports=[ESPRESSIF])
        page.ports[0] = None
        page.moved += 1
        reg.poll()
        self.assertEqual([d.id for d in reg.devices("serial")], ["serial:ask"])

    def test_a_browser_without_web_serial_lists_no_device(self):
        page, reg, _ = self._registry(present=False)
        [ep] = reg.endpoints("serial")
        self.assertEqual(ep.state, endpointkit.UNAVAILABLE)
        self.assertIsNone(ep.device)
        self.assertEqual(reg.devices("serial"), [])

    def test_a_port_can_be_ticked_on_and_opened(self):
        page, reg, provider = self._registry(ports=[ESPRESSIF])
        reg.enable("serial:Espressif (303a:1001)", "Serial", endpointkit.USE)
        self.assertEqual(reg.selected("serial")[0].id, "webserial:Espressif (303a:1001)")


if __name__ == "__main__":
    unittest.main()
