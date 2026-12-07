# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check that a Bluetooth speaker chosen before a restart connects again without a scan."""

from pathlib import Path
import sys
import types
import unittest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401

_ENDPOINTKIT = str(_TESTS.parent / "packages" / "endpointkit")
if _ENDPOINTKIT not in sys.path:
    sys.path.insert(0, _ENDPOINTKIT)

sys.modules.setdefault("btclassic", types.ModuleType("btclassic"))

import endpointkit  # noqa: E402
from audiodev.bt_audio import BluetoothOut  # noqa: E402

SPEAKER = bytes.fromhex("2cfdb4db4863")
PHONE = bytes.fromhex("704bca25432e")


def _module(paired):
    """A btclassic paired with *paired*, whose scans find nothing and whose
    source connects to whatever it's called to."""
    bc = types.SimpleNamespace(calls=[], inquiries=0)

    class Bluetooth:
        def active(self, on=None):
            return True

        def paired(self):
            return list(paired)

        def inquiry(self, ms):
            bc.inquiries += 1

        def inquiring(self):
            return False

        def found(self):
            return []

    class AudioSource:
        running = staticmethod(lambda: False)

        def __init__(self, bt):
            self.connected = False
            self.peer = None
            self.peer_name = ""

        def connect(self, addr):
            bc.calls.append(bytes(addr))
            self.connected = True
            self.peer = bytes(addr)
            self.peer_name = "JBL GO 2"

    bc.Bluetooth = Bluetooth
    bc.AudioSource = AudioSource
    return bc


def _restart(bc, kept):
    """A registry as a board has after a restart: the choice kept, the provider new."""
    registry = endpointkit.Registry()
    registry.select("audio.out", kept)
    registry.register(BluetoothOut(module=bc))
    return registry


class Recall(unittest.TestCase):
    def test_kept_paired_speaker_connects_without_a_scan(self):
        bc = _module([PHONE, SPEAKER])
        registry = _restart(bc, "bt-out:2cfdb4db4863")
        self.assertEqual(bc.calls, [SPEAKER])
        self.assertEqual(bc.inquiries, 0)
        registry.poll()
        ep = registry.find("bt-out:2cfdb4db4863")
        self.assertEqual((ep.label, ep.state), ("JBL GO 2", endpointkit.CONNECTED))

    def test_unpaired_speaker_waits_for_a_scan(self):
        bc = _module([PHONE])
        registry = _restart(bc, "bt-out:2cfdb4db4863")
        self.assertEqual(bc.calls, [])
        self.assertIsNone(registry.find("bt-out:2cfdb4db4863"))
        self.assertEqual(registry.chosen("audio.out"), ["bt-out:2cfdb4db4863"])

    def test_paired_devices_not_chosen_stay_unlisted(self):
        bc = _module([PHONE, SPEAKER])
        registry = endpointkit.Registry()
        registry.register(BluetoothOut(module=bc))
        self.assertEqual(registry.endpoints("audio.out"), [])


if __name__ == "__main__":
    unittest.main()
