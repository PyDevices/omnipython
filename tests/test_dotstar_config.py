# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""The dotstar_12x6 board config builds its strip on an SPI bus.

The config passed two pins to ``dotstar.DotStar``, which takes an SPI bus, so
it stopped with a TypeError on every MicroPython. This imports the config with
a stand-in ``machine`` module and checks what reaches the bus: a 2x1 red fill
over the 72-pixel strip, in the APA102 frame the driver sends.
"""

import importlib.util
from pathlib import Path
import sys
import types
import unittest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402, F401

_ROOT = _TESTS.parent
_CONFIG = _ROOT / "board_configs/pixeldisplay/dotstar_12x6/board_config.py"


class _Pin:
    def __init__(self, n, *args, **kwargs):
        self.n = n


class _SoftSPI:
    made = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.writes = []
        _SoftSPI.made.append(self)

    def write(self, buf):
        self.writes.append(bytes(buf))


def _load_config():
    machine = types.ModuleType("machine")
    machine.Pin = _Pin
    machine.SoftSPI = _SoftSPI
    saved = {name: sys.modules.get(name) for name in ("machine", "dotstar")}
    sys.modules["machine"] = machine
    sys.path.insert(0, str(_ROOT / "drivers/led"))
    try:
        sys.modules.pop("dotstar", None)
        spec = importlib.util.spec_from_file_location("dotstar_12x6_board_config", _CONFIG)
        config = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(config)
        return config
    finally:
        sys.path.remove(str(_ROOT / "drivers/led"))
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


class DotStarConfigTest(unittest.TestCase):
    def setUp(self):
        _SoftSPI.made.clear()
        self.config = _load_config()

    def test_strip_is_on_d13_and_d11(self):
        self.assertEqual(len(_SoftSPI.made), 1)
        kwargs = _SoftSPI.made[0].kwargs
        self.assertEqual((kwargs["sck"].n, kwargs["mosi"].n), (13, 11))
        self.assertEqual(len(self.config.pixels), 72)

    def test_red_fill_reaches_the_bus(self):
        spi = _SoftSPI.made[0]
        spi.writes.clear()
        drv = self.config.display_drv
        drv.fill_rect(0, 0, 2, 1, 0xF800)
        drv.show()
        frame = spi.writes[-1]
        self.assertEqual(frame[:4], b"\x00\x00\x00\x00")
        # Brightness 0.3 scales each channel; BGR order puts red last.
        self.assertEqual(frame[4:12], b"\xff\x00\x00\x4c" * 2)
        self.assertEqual(frame[12:16], b"\xff\x00\x00\x00")
        self.assertEqual(len(frame), 4 + 72 * 4 + 5)


if __name__ == "__main__":
    unittest.main()
