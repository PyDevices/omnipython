# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check that the Bluetooth speaker provider takes back a source a soft reset left running."""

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

SPEAKER = bytes.fromhex("704bca25432e")


def _module(running, linked=True, has_running=True):
    """A btclassic whose one source, like the firmware's, outlives the program."""
    bc = types.SimpleNamespace(made=0)

    class Bluetooth:
        def active(self, on=None):
            return True

    class AudioSource:
        def __init__(self, bt):
            bc.made += 1
            self.connected = linked
            self.peer = SPEAKER if linked else None
            self.peer_name = "Audio Kit" if linked else ""

    if has_running:
        AudioSource.running = staticmethod(lambda: running)
    bc.Bluetooth = Bluetooth
    bc.AudioSource = AudioSource
    return bc


class SoftReset(unittest.TestCase):
    def test_running_source_is_taken_back_and_listed_connected(self):
        bc = _module(running=True)
        provider = BluetoothOut(module=bc)
        found = provider.scan()
        self.assertIsNotNone(provider.source)
        self.assertEqual(bc.made, 1)
        self.assertEqual([(ep.local_id, ep.label, ep.state) for ep in found],
                         [("704bca25432e", "Audio Kit", endpointkit.CONNECTED)])

    def test_nothing_running_starts_nothing(self):
        bc = _module(running=False, linked=False)
        provider = BluetoothOut(module=bc)
        self.assertEqual(provider.scan(), [])
        self.assertIsNone(provider.source)
        self.assertEqual(bc.made, 0)

    def test_firmware_without_running_starts_nothing(self):
        bc = _module(running=True, has_running=False)
        provider = BluetoothOut(module=bc)
        self.assertEqual(provider.scan(), [])
        self.assertIsNone(provider.source)
        self.assertEqual(bc.made, 0)


if __name__ == "__main__":
    unittest.main()
