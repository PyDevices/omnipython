# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check that the board's one hands-free unit is shared between Connections
and a user outside it, so neither stops it under the other."""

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

from audiodev.bt_audio import _Role  # noqa: E402


class _HandsFree:
    made = []

    def __init__(self, bt, buffer_ms=400, channels=1):
        self.channel_count = channels
        self.call_audio = _Bits.call_audio
        self.stopped = False
        _HandsFree.made.append(self)

    def deinit(self):
        self.stopped = True


class _Bits:
    HandsFree = _HandsFree
    call_audio = True


class _Finder:
    def radio(self):
        return object()


class TestShare(unittest.TestCase):
    def setUp(self):
        _HandsFree.made = []
        _Bits.call_audio = True
        self.role = _Role(_Bits, _Finder(), "HandsFree")

    def test_a_share_starts_the_unit_with_its_channels(self):
        unit = self.role.share("speaker")
        self.assertEqual(unit.channel_count, 2)
        self.assertIs(self.role.unit, unit)

    def test_connections_and_a_share_get_the_same_unit(self):
        unit = self.role.share("speaker")
        self.assertIs(self.role.start("audio.in", "phone"), unit)
        self.assertEqual(len(_HandsFree.made), 1)

    def test_connections_letting_go_leaves_the_shared_unit_running(self):
        unit = self.role.share("speaker")
        self.role.start("audio.in", "phone")
        self.role.stop("audio.in", "phone")
        self.assertFalse(unit.stopped)
        self.role.stop("speaker")
        self.assertTrue(unit.stopped)
        self.assertIsNone(self.role.unit)

    def test_the_share_letting_go_leaves_connections_unit_running(self):
        unit = self.role.start("audio.in", "phone")
        self.assertIs(self.role.share("speaker"), unit)
        self.assertEqual(unit.channel_count, 1)  # a running unit keeps its own
        self.role.stop("speaker")
        self.assertFalse(unit.stopped)

    def test_a_share_needs_no_call_audio(self):
        _Bits.call_audio = False
        unit = self.role.share("speaker")
        self.assertFalse(unit.stopped)

    def test_connections_refuses_a_unit_without_call_audio_but_leaves_the_share(self):
        _Bits.call_audio = False
        unit = self.role.share("speaker")
        with self.assertRaises(OSError):
            self.role.start("audio.in", "phone")
        self.assertFalse(unit.stopped)
        self.assertIs(self.role.unit, unit)

    def test_connections_alone_still_refuses_a_unit_without_call_audio(self):
        _Bits.call_audio = False
        with self.assertRaises(OSError):
            self.role.start("audio.in", "phone")
        self.assertTrue(_HandsFree.made[0].stopped)
        self.assertIsNone(self.role.unit)

    def test_a_shared_unit_isnt_called_by_follow(self):
        self.role.share("speaker")
        self.assertTrue(self.role.called)


if __name__ == "__main__":
    unittest.main()
