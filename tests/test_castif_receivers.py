# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""What an ESP32-P4's castio sends to, as cast.target endpoints."""
import json
import os
import sys
import tempfile
import types
import unittest

import _env  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "packages", "castdisplay"))
sys.path.insert(0, os.path.join(ROOT, "packages", "endpointkit"))

import endpointkit  # noqa: E402
from castdisplay import endpoints  # noqa: E402


def castio(*classes):
    """A stand-in castio with only *classes*."""
    m = types.ModuleType("castio")
    for name in classes:
        setattr(m, name, type(name, (), {}))
    return m


class ReceiversTest(unittest.TestCase):
    def setUp(self):
        self.registry = endpointkit.Registry(store=None)
        self.dir = tempfile.mkdtemp()
        self.keep = os.path.join(self.dir, "receivers.json")

    def tearDown(self):
        if os.path.exists(self.keep):
            os.remove(self.keep)
        os.rmdir(self.dir)

    def provider(self, *classes, keep=None):
        p = endpoints.Receivers(keep=keep, castio=castio(*classes))
        self.registry.register(p)
        return p

    def listed(self):
        return [(ep.id, ep.label, ep.caps.get("type"), ep.caps.get("host")) for ep in self.registry.endpoints("cast.target")]

    def test_streams_are_targets(self):
        self.provider("Cast", "Hls", "Rtsp")
        self.assertEqual(
            self.listed(),
            [("castio:hls", "HLS from this board (VLC, a browser)", "hls", None),
             ("castio:rtsp", "RTSP from this board (VLC, ffplay)", "rtsp", None)],
        )
        ep = self.registry.endpoints("cast.target")[1]
        self.assertEqual(ep.caps["port"], 8554)

    def test_only_what_castif_has(self):
        self.provider("Hls")
        self.assertEqual([i for i, _, _, _ in self.listed()], ["castio:hls"])

    def test_remembered_receivers_listed_first(self):
        with open(self.keep, "w") as f:
            json.dump({"receivers": [{"name": "Living room", "host": "192.0.2.5", "kind": "roku"},
                                     {"name": "no address"}]}, f)
        self.provider("Cast", "Hls", "Rtsp", keep=self.keep)
        self.assertEqual(self.listed()[0], ("castio:192.0.2.5", "Living room", "roku", "192.0.2.5"))
        self.assertEqual(len(self.listed()), 3)

    def test_receivers_need_cast(self):
        with open(self.keep, "w") as f:
            json.dump({"receivers": [{"name": "Living room", "host": "192.0.2.5", "kind": "roku"}]}, f)
        self.provider("Hls", keep=self.keep)
        self.assertEqual([i for i, _, _, _ in self.listed()], ["castio:hls"])

    def test_added_receivers_show_at_the_next_poll(self):
        p = self.provider("Cast", keep=self.keep)
        self.assertEqual(self.listed(), [])
        p.add([{"name": "Computer at 192.0.2.7", "host": "192.0.2.7", "kind": "windows"}])
        self.registry.poll()
        self.assertEqual(self.listed(), [("castio:192.0.2.7", "Computer at 192.0.2.7", "windows", "192.0.2.7")])
        # A name beats an address; the same host is never listed twice.
        p.add([{"name": "DESK-PC", "host": "192.0.2.7", "kind": "windows"}])
        self.registry.poll()
        self.assertEqual(self.listed(), [("castio:192.0.2.7", "DESK-PC", "windows", "192.0.2.7")])
        self.assertIsNone(p.poll())

    def test_choice_starts_nothing(self):
        self.provider("Cast", "Rtsp")
        self.registry.select("cast.target", "castio:rtsp")
        self.assertEqual([ep.id for ep in self.registry.selected("cast.target")], ["castio:rtsp"])

    def test_no_castif_raises_import_error(self):
        saved = sys.modules.pop("castio", None)
        sys.modules["castio"] = None  # import castio raises ImportError
        try:
            with self.assertRaises(ImportError):
                endpoints.Receivers()
        finally:
            del sys.modules["castio"]
            if saved is not None:
                sys.modules["castio"] = saved


if __name__ == "__main__":
    unittest.main()
