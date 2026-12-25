# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""On the ESP32-P4 dev kit, Ethernet takes the BOOT button's pin (GPIO35).

Once ``ethernet()`` has run, ``boot_button`` must not be a role any more:
a program that listens to it would hear whatever the MAC drives.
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

import boarddev  # noqa: E402

BOARDS = _env.ROOT / "board_configs"
DEV_KITS = (
    BOARDS / "nodisplay" / "esp32-p4-wifi6-dev-kit",
    BOARDS / "fbdisplay" / "esp32-p4-wifi6-dev-kit_kedei-5in-dsi",
    BOARDS / "fbdisplay" / "esp32-p4-wifi6-dev-kit_lt8912b-hdmi",
    BOARDS / "fbdisplay" / "esp32-p4-wifi6-dev-kit_pi-7in-dsi",
)


class FakePin:
    IN = 0
    PULL_UP = 2
    IRQ_FALLING = 2

    def __init__(self, number, mode=None, pull=None, **kwargs):
        self.number = number
        self.handler = None

    def irq(self, handler=None, trigger=None):
        self.handler = handler


class FakeLAN:
    def __init__(self, **kwargs):
        self.pins = kwargs


class DevKitBootButton(unittest.TestCase):
    def load(self, board_dir):
        names = ("board_peripherals", "board_config", "machine", "network", "audiocore")
        saved = {name: sys.modules.get(name) for name in names}

        def restore():
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module

        self.addCleanup(restore)
        sys.modules["machine"] = types.SimpleNamespace(Pin=FakePin)
        sys.modules["network"] = types.SimpleNamespace(LAN=FakeLAN, PHY_IP101=1)
        sys.modules["audiocore"] = types.SimpleNamespace()
        spec = importlib.util.spec_from_file_location("board_peripherals", board_dir / "board_peripherals.py")
        peripherals = importlib.util.module_from_spec(spec)
        sys.modules["board_peripherals"] = peripherals
        spec.loader.exec_module(peripherals)
        config = types.ModuleType("board_config")
        config.PERIPHERALS = peripherals.PERIPHERALS
        sys.modules["board_config"] = config
        peripherals.load_peripherals(config.__dict__)
        return peripherals, config

    def test_ethernet_withdraws_the_boot_button(self):
        for board_dir in DEV_KITS:
            with self.subTest(board=board_dir.name):
                peripherals, config = self.load(board_dir)
                self.assertIn("boot_button", peripherals.PERIPHERALS)
                button = config.boot_button  # a program has the button and listens to it
                button.irq(handler=print, trigger=FakePin.IRQ_FALLING)

                lan = peripherals.ethernet()

                self.assertEqual(lan.pins["txd1"].number, 35)
                self.assertNotIn("boot_button", peripherals.PERIPHERALS)
                self.assertNotIn("boot_button", config.PERIPHERALS)
                self.assertNotIn("boot_button", dir(config))
                with self.assertRaises(AttributeError):
                    config.boot_button
                with self.assertRaisesRegex(RuntimeError, "TXD1"):
                    peripherals.boot_button()
                self.assertIsNone(button.handler, "the interrupt on the old button is cleared")
                peripherals.ethernet()  # a second call has nothing left to withdraw

    def test_the_button_works_while_ethernet_is_off(self):
        for board_dir in DEV_KITS:
            with self.subTest(board=board_dir.name):
                peripherals, config = self.load(board_dir)
                self.assertEqual(config.boot_button.number, 35)
                self.assertIn("boot_button", peripherals.PERIPHERALS)


class WithdrawRole(unittest.TestCase):
    def test_a_role_is_withdrawn_for_every_caller(self):
        mod = types.ModuleType("fake_peripherals")
        mod.PERIPHERALS = frozenset({"sdcard", "button"})
        mod.sdcard = lambda: "card"
        mod.button = lambda: "button"
        ns = {}
        boarddev.bind_lazy(ns, mod)

        boarddev.withdraw_role(mod, "button", "the pin is taken")
        boarddev.withdraw_role(mod, "button", "the pin is taken")

        self.assertEqual(mod.PERIPHERALS, frozenset({"sdcard"}))
        self.assertEqual(ns["__getattr__"]("sdcard"), "card")
        with self.assertRaises(AttributeError):
            ns["__getattr__"]("button")
        self.assertNotIn("button", ns["__dir__"]())
        with self.assertRaisesRegex(RuntimeError, "the pin is taken"):
            mod.button()


if __name__ == "__main__":
    unittest.main()
