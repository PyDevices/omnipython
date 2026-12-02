# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Tests for ``drivers/bus/rs485.py`` on CircuitPython's ``busio.UART``.

``busio`` and ``digitalio`` are fakes. The fake UART's ``read`` takes a
count or nothing, as CircuitPython's does: passing None raises there.
"""

import importlib
from pathlib import Path
import sys
import types
import unittest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402

_BUS = Path(_env.ROOT) / "drivers" / "bus"


class _UART:
    class Parity:
        ODD = "odd"
        EVEN = "even"

    def __init__(self, tx, rx, **kwargs):
        self.waiting = b"abcdef"
        self.written = b""

    def read(self, *args):
        if args and args[0] is None:
            raise TypeError("can't convert NoneType to int")
        n = args[0] if args else len(self.waiting)
        out, self.waiting = self.waiting[:n], self.waiting[n:]
        return out or None

    def write(self, buf):
        self.written += bytes(buf)
        return len(buf)

    @property
    def in_waiting(self):
        return len(self.waiting)


class RS485OnCircuitPythonTest(unittest.TestCase):
    def setUp(self):
        self._saved = {k: sys.modules.get(k) for k in ("busio", "digitalio", "machine", "rs485")}
        sys.modules["busio"] = types.SimpleNamespace(UART=_UART)
        sys.modules["digitalio"] = types.SimpleNamespace()
        sys.modules["machine"] = None  # no machine module: the CircuitPython path
        sys.modules.pop("rs485", None)
        sys.path.insert(0, str(_BUS))
        self.rs485 = importlib.import_module("rs485")

    def tearDown(self):
        sys.path.remove(str(_BUS))
        for k, v in self._saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    def test_read_with_no_count_returns_everything_waiting(self):
        link = self.rs485.RS485(1, tx="TX", rx="RX")
        self.assertEqual(link.any(), 6)
        self.assertEqual(link.read(2), b"ab")
        self.assertEqual(link.read(), b"cdef")
        self.assertIsNone(link.read())

    def test_write_returns_the_count(self):
        link = self.rs485.RS485(1, tx="TX", rx="RX")
        self.assertEqual(link.write(b"hello"), 5)
        self.assertEqual(link.uart.written, b"hello")


if __name__ == "__main__":
    unittest.main()
