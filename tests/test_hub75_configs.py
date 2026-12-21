# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Exercise HUB75 board configs through the framebuffer display driver."""

from array import array
import sys


ROOT = "board_configs"
CASES = {
    "matrixportal_s3_64x64": ((42, 41, 40, 38, 39, 37), (45, 36, 48, 35, 21), (2, 47, 14)),
    "matrixportal_m4_64x32": (("PB00", "PB01", "PB02", "PB03", "PB04", "PB05"), ("PB07", "PB08", "PB09", "PB15"), ("PB06", "PB14", "PB12")),
    "feather_rp2040_rgb_matrix_64x32": ((8, 7, 9, 11, 10, 12), (25, 24, 29, 28), (13, 1, 0)),
    "rgb_matrix_featherwing_64x32": ((6, 5, 9, 11, 10, 12), (8, 14, 15, 16), (13, 38, 39)),
    "rgb_matrix_featherwing_teensy41_64x32": (("A0", "A1", "A2", "A3", "A4", "A5"), ("D6", "D9", "D10", "D11"), ("A6", "D0", "D1")),
}

# Teensy 4.1 pad groups from the MicroPython and CircuitPython board maps.
TEENSY_PORTS = {
    "A0": "GPIO_AD_B1", "A1": "GPIO_AD_B1", "A2": "GPIO_AD_B1",
    "A3": "GPIO_AD_B1", "A4": "GPIO_AD_B1", "A5": "GPIO_AD_B1",
    "A6": "GPIO_AD_B1", "D12": "GPIO_B0",
}


class Pin:
    def __init__(self, name):
        self.name = name


class Matrix(array):
    """An unsigned 16-bit framebuffer that records the last refresh."""

    def refresh(self):
        if self.deinitialized:
            raise RuntimeError("matrix deinitialized")
        self.shown = list(memoryview(self))

    def deinit(self):
        self.deinitialized = True


class NativeMatrix(Matrix):
    """The MicroPython module additionally exposes native rectangle fill."""

    def fill_rect(self, x, y, width, height, color):
        if self.deinitialized:
            raise RuntimeError("matrix deinitialized")
        pixels = memoryview(self)
        for row in range(y, y + height):
            for col in range(x, x + width):
                pixels[row * self.width + col] = color


def board_for(name):
    board = Module()
    if name.startswith("matrixportal"):
        rgb, addr, controls = CASES[name]
        names = ("MTX_R1", "MTX_G1", "MTX_B1", "MTX_R2", "MTX_G2", "MTX_B2", "MTX_ADDRA", "MTX_ADDRB", "MTX_ADDRC", "MTX_ADDRD")
        if len(addr) == 5:
            names += ("MTX_ADDRE",)
        names += ("MTX_CLK", "MTX_LAT", "MTX_OE")
        values = rgb + addr + controls
    elif name == "feather_rp2040_rgb_matrix_64x32":
        names = ("D6", "D5", "D9", "D11", "D10", "D12", "D25", "D24", "A3", "A2", "D13", "D0", "D1")
        values = sum(CASES[name], ())
    elif name == "rgb_matrix_featherwing_64x32":
        names = ("D6", "D5", "D9", "D11", "D10", "D12", "A5", "A4", "A3", "A2", "D13", "RX", "TX")
        values = sum(CASES[name], ())
    else:
        values = sum(CASES[name], ())
        names = values
    for key, value in zip(names, values):
        setattr(board, key, Pin(value))
    return board


class Module:
    """A module stand-in that also works on the Unix firmware interpreters."""

    def __init__(self, **attrs):
        for name, value in attrs.items():
            setattr(self, name, value)


def matrix_factory(matrix_type):
    def make(*, width, height=0, bit_depth, rgb_pins, addr_pins,
             clock_pin, latch_pin, output_enable_pin, doublebuffer=True):
        expected_height = 2 * (1 << len(addr_pins))
        if width <= 0 or not 1 <= bit_depth <= 6 or len(rgb_pins) != 6:
            raise ValueError("invalid matrix arguments")
        if height and height != expected_height:
            raise ValueError("height does not match pins")
        controls = [clock_pin, latch_pin, output_enable_pin]
        pins = list(rgb_pins) + list(addr_pins) + controls
        if any(not isinstance(pin, Pin) for pin in pins) or len({pin.name for pin in pins}) != len(pins):
            raise ValueError("invalid or repeated pins")
        matrix = matrix_type("H", [0] * (width * expected_height))
        matrix.width = width
        matrix.height = expected_height
        matrix.pins = tuple(tuple(pin.name for pin in group) for group in (rgb_pins, addr_pins, controls))
        matrix.deinitialized = False
        return matrix

    return make


def check_config(name, runtime):
    is_circuitpython = runtime.startswith("cp/")
    released = []
    modules = {
        "board": board_for(name),
        "machine": Module(Pin=Pin),
        "rgbmatrix": Module(RGBMatrix=matrix_factory(Matrix if is_circuitpython else NativeMatrix)),
        "displayio": Module(release_displays=lambda: released.append(True)),
        "board_peripherals": Module(PERIPHERALS=frozenset(), load_peripherals=lambda ns: None),
    }
    previous = {name: sys.modules.get(name) for name in modules}
    path = "%s/%s/%s/board_config.py" % (ROOT, runtime, name)
    config = {"__name__": "board_config"}
    try:
        sys.modules.update(modules)
        with open(path) as file:
            exec(file.read(), config)
    finally:
        for key, module in previous.items():
            if module is None:
                del sys.modules[key]
            else:
                sys.modules[key] = module

    matrix = config["matrix"]
    display = config["display_drv"]
    if name == "rgb_matrix_featherwing_teensy41_64x32":
        rgb, _, controls = matrix.pins
        ports = {TEENSY_PORTS[pin] for pin in rgb + (controls[0],)}
        assert len(ports) == 1, "%s: RGB and clock span GPIO ports" % path
    assert matrix.pins == CASES[name], path
    assert (display.width, display.height) == (64, 64 if "s3_64x64" in name else 32), path
    assert released == ([True] if is_circuitpython else []), path
    assert display.needs_refresh, path
    display.blit_rect(bytes((0x00, 0xf8, 0xe0, 0x07, 0x1f, 0x00)), 1, 1, 3, 1)
    display.fill_rect(4, 2, 1, 1, 0xffff)
    display.show()
    assert matrix.shown[65:68] == [0xf800, 0x07e0, 0x001f], path
    assert matrix.shown[132] == 0xffff, path
    display.deinit()
    matrix.deinit()
    assert matrix.deinitialized, path


if sys.implementation.name == "cpython":
    import contextlib
    import io
    import unittest

    import _env  # noqa: F401

    class Hub75ConfigTest(unittest.TestCase):
        def test_configs_draw_and_refresh(self):
            for name in CASES:
                for runtime in ("fbdisplay", "cp/fbdisplay"):
                    with self.subTest(board=name, runtime=runtime), contextlib.redirect_stdout(io.StringIO()):
                        check_config(name, runtime)


if __name__ == "__main__":
    if sys.implementation.name == "cpython":
        unittest.main()
    else:
        for runtime in ("fbdisplay", "cp/fbdisplay"):
            for name in CASES:
                check_config(name, runtime)
                print("stand-in passed", runtime, name)
