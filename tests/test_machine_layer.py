# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Tests for ``drivers/bus/machine.py``, MicroPython's ``machine`` on CircuitPython.

The CircuitPython modules it stands on (``board``, ``busio``, ``digitalio``
and ``microcontroller``) are fakes that record what they're asked to do.
"""

import importlib.util
from pathlib import Path
import sys
import types
import unittest

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _env  # noqa: E402

_BUS = Path(_env.ROOT) / "drivers" / "bus"
if str(_BUS) not in sys.path:
    sys.path.insert(0, str(_BUS))


class _CpuPin:
    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return "board.%s" % self.name


class _DigitalInOut:
    def __init__(self, pin):
        self.pin = pin
        self.direction = _digitalio.Direction.INPUT
        self.pull = None
        self.value = False
        self.drive_mode = None
        self.released = False

    def switch_to_input(self, pull=None):
        self.direction = _digitalio.Direction.INPUT
        self.pull = pull

    def switch_to_output(self, value=False, drive_mode=None):
        self.direction = _digitalio.Direction.OUTPUT
        self.value = value
        self.drive_mode = drive_mode

    def deinit(self):
        self.released = True


class _Bus:
    """A busio.I2C or busio.SPI that logs each call and checks the lock."""

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.log = []
        self.locked = False

    def try_lock(self):
        self.locked = True
        return True

    def unlock(self):
        self.locked = False

    def _call(self, name, *args, **kwargs):
        if not self.locked:
            raise RuntimeError("%s without the lock" % name)
        self.log.append((name, args, kwargs))

    def writeto(self, addr, buf):
        self._call("writeto", addr, bytes(buf))

    def readfrom_into(self, addr, buf):
        self._call("readfrom_into", addr, len(buf))
        buf[:] = bytes(range(1, len(buf) + 1))

    def writeto_then_readfrom(self, addr, out, buf):
        self._call("writeto_then_readfrom", addr, bytes(out), len(buf))
        buf[:] = bytes(range(1, len(buf) + 1))

    def configure(self, **settings):
        self._call("configure", **settings)

    def write(self, buf):
        self._call("write", bytes(buf))

    def readinto(self, buf, write_value=0):
        self._call("readinto", len(buf), write_value=write_value)

    def write_readinto(self, out, buf):
        self._call("write_readinto", bytes(out), len(buf))

    def deinit(self):
        self.log.append(("deinit", (), {}))


_digitalio = types.SimpleNamespace(
    DigitalInOut=_DigitalInOut,
    Direction=types.SimpleNamespace(INPUT="input", OUTPUT="output"),
    Pull=types.SimpleNamespace(UP="up", DOWN="down"),
    DriveMode=types.SimpleNamespace(PUSH_PULL="push-pull", OPEN_DRAIN="open-drain"),
)


def _load_on_circuitpython(implementation="circuitpython", prefix="GPIO"):
    """machine.py as CircuitPython would import it, with fresh fakes.

    With ``implementation="cpython"`` and ``prefix="GP"``, the fakes are
    Blinka's on a PC, driving an RP2040 bridge whose pins are named GP0 on.
    """
    pins = types.SimpleNamespace(**{prefix + n: _CpuPin(prefix + n) for n in ("10", "11", "3")})
    board_i2c = _Bus("board.I2C")
    board_spi = _Bus("board.SPI")
    fakes = {
        "board": types.SimpleNamespace(
            SCL=getattr(pins, prefix + "11"), SDA=getattr(pins, prefix + "10"), I2C=lambda: board_i2c, SPI=lambda: board_spi
        ),
        "busio": types.SimpleNamespace(I2C=_Bus, SPI=_Bus),
        "digitalio": _digitalio,
        "microcontroller": types.SimpleNamespace(Pin=_CpuPin, pin=pins),
    }
    spec = importlib.util.spec_from_file_location("machine_on_cp", str(_BUS / "machine.py"))
    module = importlib.util.module_from_spec(spec)
    saved_modules = {name: sys.modules.get(name) for name in fakes}
    saved_impl = sys.implementation
    sys.modules.update(fakes)
    # No cache_tag, so the import writes no bytecode under the fake name.
    sys.implementation = types.SimpleNamespace(name=implementation, cache_tag=None)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.implementation = saved_impl
        for name, old in saved_modules.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old
    return module, pins, board_i2c, board_spi


class PinTest(unittest.TestCase):
    def setUp(self):
        self.machine, self.pins, _, _ = _load_on_circuitpython()

    def test_a_number_a_name_or_a_cpu_pin_names_the_same_pin(self):
        Pin = self.machine.Pin
        self.assertIs(Pin(11).id, self.pins.GPIO11)
        self.assertIs(Pin("SCL").id, self.pins.GPIO11)
        self.assertIs(Pin(self.pins.GPIO11).id, self.pins.GPIO11)

    def test_a_pin_the_board_lacks_raises(self):
        with self.assertRaises(ValueError):
            self.machine.Pin(99)
        with self.assertRaises(ValueError):
            self.machine.Pin("NOPE")

    def test_an_output_starts_at_its_value_and_follows_calls(self):
        Pin = self.machine.Pin
        pin = Pin(3, Pin.OUT, value=1)
        self.assertEqual(pin.value(), 1)
        pin(0)
        self.assertEqual(pin.value(), 0)
        pin.on()
        self.assertEqual(pin(), 1)
        self.assertEqual(pin._io.drive_mode, "push-pull")

    def test_an_input_takes_its_pull_and_refuses_a_level(self):
        Pin = self.machine.Pin
        pin = Pin(3, Pin.IN, Pin.PULL_UP)
        self.assertEqual(pin._io.pull, "up")
        with self.assertRaises(ValueError):
            pin.value(1)

    def test_an_unknown_mode_raises(self):
        with self.assertRaises(ValueError):
            self.machine.Pin(3, 7)

    def test_irq_with_a_handler_raises_and_without_one_does_nothing(self):
        pin = self.machine.Pin(3, self.machine.Pin.IN)
        pin.irq(handler=None)
        with self.assertRaises(NotImplementedError):
            pin.irq(handler=print, trigger=self.machine.Pin.IRQ_FALLING)


class I2CTest(unittest.TestCase):
    def setUp(self):
        self.machine, self.pins, self.board_i2c, _ = _load_on_circuitpython()

    def test_pins_open_a_busio_bus_at_the_rate(self):
        Pin = self.machine.Pin
        i2c = self.machine.I2C(0, scl=Pin(11), sda=Pin(10), freq=100_000)
        self.assertEqual(i2c._i2c.args, (self.pins.GPIO11, self.pins.GPIO10))
        self.assertEqual(i2c._i2c.kwargs, {"frequency": 100_000})

    def test_no_pins_is_the_boards_bus(self):
        self.assertIs(self.machine.I2C()._i2c, self.board_i2c)

    def test_one_pin_raises(self):
        with self.assertRaises(ValueError):
            self.machine.I2C(0, scl=11)

    def test_register_reads_and_writes_go_through_the_lock(self):
        i2c = self.machine.I2C(0, scl=11, sda=10)
        self.assertEqual(i2c.readfrom_mem(0x34, 0x03, 2), b"\x01\x02")
        i2c.writeto_mem(0x34, 0x90, b"\xbf")
        self.assertEqual(
            i2c._i2c.log,
            [("writeto_then_readfrom", (0x34, b"\x03", 2), {}), ("writeto", (0x34, b"\x90\xbf"), {})],
        )
        self.assertFalse(i2c._i2c.locked)


class SPITest(unittest.TestCase):
    def setUp(self):
        self.machine, self.pins, _, self.board_spi = _load_on_circuitpython()

    def test_each_transfer_sets_the_bus_up_first(self):
        spi = self.machine.SPI(1, baudrate=8_000_000, sck=3, mosi=10, miso=11)
        spi.write_readinto(b"\xc0\x00", bytearray(2))
        spi.init(baudrate=1_000_000, phase=1)
        spi.write(b"\x01")
        log = spi._spi.log
        self.assertEqual(log[0], ("configure", (), {"baudrate": 8_000_000, "polarity": 0, "phase": 0, "bits": 8}))
        self.assertEqual(log[1], ("write_readinto", (b"\xc0\x00", 2), {}))
        self.assertEqual(log[2], ("configure", (), {"baudrate": 1_000_000, "polarity": 0, "phase": 1, "bits": 8}))
        self.assertEqual(log[3], ("write", (b"\x01",), {}))

    def test_read_sends_the_fill_byte(self):
        spi = self.machine.SPI(sck=3, miso=11)
        self.assertEqual(spi.read(4, 0xFF), bytes(4))
        self.assertEqual(spi._spi.log[-1], ("readinto", (4,), {"write_value": 0xFF}))

    def test_no_pins_is_the_boards_bus(self):
        self.assertIs(self.machine.SPI()._spi, self.board_spi)

    def test_lsb_first_raises(self):
        with self.assertRaises(ValueError):
            self.machine.SPI(sck=3, mosi=10, firstbit=self.machine.SPI.LSB)


class OtherInterpretersTest(unittest.TestCase):
    def _load_on_cpython(self, board):
        """machine.py on CPython with sys.modules["board"] set to *board*."""
        spec = importlib.util.spec_from_file_location("machine_on_cpython", str(_BUS / "machine.py"))
        saved = sys.modules.get("board")
        sys.modules["board"] = board
        try:
            spec.loader.exec_module(importlib.util.module_from_spec(spec))
        finally:
            if saved is None:
                sys.modules.pop("board", None)
            else:
                sys.modules["board"] = saved

    def test_cpython_without_blinka_has_no_machine(self):
        # None in sys.modules makes the import raise ImportError, as with no Blinka.
        with self.assertRaisesRegex(ImportError, "BLINKA_U2IF"):
            self._load_on_cpython(None)

    def test_cpython_with_blinka_but_no_bridge_has_no_machine(self):
        # A module whose import fails the way Blinka's board does with nothing plugged in.
        finder = _RaisingFinder("board", NotImplementedError("Board not supported"))
        sys.meta_path.insert(0, finder)
        try:
            with self.assertRaisesRegex(ImportError, "Board not supported"):
                self._load_on_cpython_fresh()
        finally:
            sys.meta_path.remove(finder)

    def _load_on_cpython_fresh(self):
        spec = importlib.util.spec_from_file_location("machine_on_cpython", str(_BUS / "machine.py"))
        saved = sys.modules.pop("board", None)
        try:
            spec.loader.exec_module(importlib.util.module_from_spec(spec))
        finally:
            sys.modules.pop("board", None)
            if saved is not None:
                sys.modules["board"] = saved


class _RaisingFinder:
    """An import finder whose one module raises *exc* when imported."""

    def __init__(self, name, exc):
        self.name = name
        self.exc = exc

    def find_spec(self, name, path=None, target=None):
        if name != self.name:
            return None
        return importlib.util.spec_from_loader(name, self)

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        raise self.exc


class BlinkaBridgeTest(unittest.TestCase):
    """On a PC, Blinka's board, busio and digitalio drive a u2if bridge."""

    def setUp(self):
        self.machine, self.pins, _, _ = _load_on_circuitpython("cpython", prefix="GP")

    def test_a_number_is_the_bridges_gp_pin(self):
        self.assertIs(self.machine.Pin(11).id, self.pins.GP11)

    def test_i2c_on_numbered_pins_opens_busio_on_the_bridge(self):
        i2c = self.machine.I2C(0, scl=self.machine.Pin(11), sda=self.machine.Pin(10), freq=100_000)
        self.assertEqual(i2c._i2c.args, (self.pins.GP11, self.pins.GP10))
        self.assertEqual(i2c._i2c.kwargs, {"frequency": 100_000})


class SmallIOTest(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        self.patch = patch.dict(sys.modules, {})
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.machine, self.pins, _, _ = _load_on_circuitpython()

    def test_encoder_and_counter(self):
        class Hardware:
            def __init__(self, *args, **kwargs):
                self.args, self.kwargs = args, kwargs
                self.position = 7
                self.count = 5
                self.released = False
            def deinit(self):
                self.released = True
        sys.modules["rotaryio"] = types.SimpleNamespace(IncrementalEncoder=Hardware)
        sys.modules["countio"] = types.SimpleNamespace(Counter=Hardware, Edge=types.SimpleNamespace(RISE=1, FALL=2, RISE_AND_FALL=3))
        encoder = self.machine.Encoder(0, 10, 11, 2)
        self.assertEqual(encoder._encoder.kwargs["divisor"], 2)
        self.assertEqual(encoder.value(20), 7)
        self.assertEqual(encoder.value(), 20)
        self.assertEqual(encoder.phases(), 2)
        with self.assertRaises(ValueError):
            encoder.init(10, 11, 3)
        counter = self.machine.Counter(0, 10, 3, -1)
        self.assertEqual(counter.value(9), -5)
        counter._counter.count = 8
        self.assertEqual(counter.value(), 6)
        with self.assertRaises(ValueError):
            counter.init(10, direction=0)
        hardware = counter._counter
        counter.deinit()
        self.assertTrue(hardware.released)
        encoder.deinit()

    def test_touch_and_watchdog(self):
        class Touch:
            def __init__(self, pin):
                self.raw_value = 123
                self.threshold = 0
            def deinit(self):
                self.released = True
        class Watchdog:
            def feed(self):
                self.fed = True
        sys.modules["touchio"] = types.SimpleNamespace(TouchIn=Touch)
        sys.modules["watchdog"] = types.SimpleNamespace(WatchDogMode=types.SimpleNamespace(RESET="reset"))
        self.machine.microcontroller.watchdog = Watchdog()
        touch = self.machine.TouchPad(10)
        self.assertEqual(touch.read(), 123)
        touch.config(77)
        self.assertEqual(touch._touch.threshold, 77)
        touch.deinit()
        watchdog = self.machine.WDT(timeout=1200)
        watchdog.feed()
        self.assertEqual(watchdog._watchdog.timeout, 1.2)
        self.assertTrue(watchdog._watchdog.fed)
        with self.assertRaises(ValueError):
            self.machine.WDT(timeout=0)


if __name__ == "__main__":
    unittest.main()
