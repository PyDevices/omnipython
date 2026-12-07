# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check that a player on a Bluetooth speaker survives another output being chosen."""

from pathlib import Path
import struct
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

from audiodev import AudioFormat  # noqa: E402
from audiodev.bt_audio import SourceOutput  # noqa: E402


class _Source:
    """Raises on every call once `deinit` has run, as btclassic's source does."""

    def __init__(self):
        self.rate = 44100
        self.channels = 2
        self._status = "stopped"
        self.streaming = True
        self.stopped = False
        self.written = []

    def _check(self):
        if self.stopped:
            raise OSError("btclassic: the source is stopped")

    @property
    def status(self):
        self._check()
        return self._status

    @status.setter
    def status(self, value):
        self._check()
        self._status = value

    def write(self, buf):
        self._check()
        self.written.append(bytes(buf))
        return len(buf)

    def deinit(self):
        self.stopped = True

    def stats(self):
        return {}


FMT = AudioFormat(44100, 2, 16)
PCM = struct.pack("<4h", 10000, -10000, 20000, -20000)


class SwitchAway(unittest.TestCase):
    def test_write_after_the_source_stops_is_dropped(self):
        src = _Source()
        out = SourceOutput(src, FMT)
        out.open()
        out.write(PCM)
        src.deinit()
        out.write(PCM)
        self.assertEqual(src.written, [PCM])
        self.assertEqual(out.stats()["dropped"], len(PCM))

    def test_close_after_the_source_stops(self):
        src = _Source()
        out = SourceOutput(src, FMT)
        out.open()
        src.deinit()
        out.close()


if __name__ == "__main__":
    unittest.main()
