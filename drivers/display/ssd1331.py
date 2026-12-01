# SPDX-FileCopyrightText: 2019 Melissa LeBlanc-Williams for Adafruit Industries
#
# SPDX-License-Identifier: MIT

"""
ssd1331 — SSD1331 16-bit color OLED driver for MicroPython, on displaydev's BusDisplay.

The SSD1331 takes every byte of a command, its parameters included, with D/C
low, and one byte per column or row address. It has no RAM write command:
pixel data is whatever comes with D/C high after the window is set. It has no
MADCTL, COLMOD or INVON either: the re-map register (0xA0) sets the color
order and the scan direction, and 0xA4/0xA7 set normal or inverse display.
This driver sends those in their place. Rotation is done by the re-map
register, so drawing costs the same at every rotation.

The bus is an SPI bus with the ``send(command, data)`` contract, such as
``spibus.SPIBus``. Colors go to the panel high byte first, so give the bus
``swap_bytes=True`` (or the driver ``reverse_bytes_in_word=True``).

CircuitPython uses ``drivers/display/circuitpython/ssd1331.py``, Adafruit's
driver on CircuitPython's own ``busdisplay``.

Init sequence from Adafruit's adafruit_ssd1331; commands checked against the
Solomon Systech SSD1331 datasheet Rev 1.2, sections 7.1.3 and 7.2 (serial
interface and command decoder), 8 (command table) and 9.1.6 (re-map).

* OLED Breakout Board - 16-bit Color 0.96" w/microSD holder:
  https://www.adafruit.com/product/684
"""

from displaydev.busdisplay import BusDisplay

_INIT_SEQUENCE = (
    b"\xae\x00"  # DISPLAY_OFF
    b"\xa0\x01\x72"  # SET_REMAP (RGB)
    b"\xa1\x01\x00"  # START_LINE
    b"\xa2\x01\x00"  # DISPLAY_OFFSET
    b"\xa4\x00"  # NORMAL_DISPLAY
    b"\xa8\x01\x3f"  # SET_MULTIPLEX (patched to the panel height)
    b"\xad\x01\x8e"  # SET_MASTER
    b"\xb0\x01\x0b"  # POWER_MODE
    b"\xb1\x01\x31"  # PRECHARGE
    b"\xb3\x01\xf0"  # CLOCK_DIV 7:4 = Osc Freq, 3:0 = CLK Div Ratio
    b"\x8a\x01\x64"  # PRECHARGE_A
    b"\x8b\x01\x78"  # PRECHARGE_B
    b"\x8c\x01\x64"  # PRECHARGE_C
    b"\xbb\x01\x3a"  # PRECHARGE_LEVEL
    b"\xbe\x01\x3e"  # VCOMH
    b"\x87\x01\x06"  # MASTER_CURRENT
    b"\x81\x01\x91"  # CONTRAST_A
    b"\x82\x01\x50"  # CONTRAST_B
    b"\x83\x01\x7d"  # CONTRAST_C
    b"\xaf\x00"  # DISPLAY_ON
)

_MUX = 15  # offset of the multiplex ratio parameter in _INIT_SEQUENCE

_SET_COLUMN = 0x15
_SET_ROW = 0x75
_REMAP = 0xA0
_NORMAL = 0xA4
_INVERT = 0xA7
_DISPLAY_OFF = 0xAE
_DISPLAY_ON = 0xAF

# Re-map bits (datasheet 9.1.6).
_VERTICAL = 0x01  # address increment: rows first, then columns
_COLUMN_REVERSE = 0x02  # column 95 drives SEG0
_BGR = 0x04  # color order C, B, A
_COM_REVERSE = 0x10  # scan from COM[N-1] to COM0
# Adafruit's re-map at rotation 0: 65k colors, COM split odd/even, COM
# reversed, column 95 on SEG0.
_REMAP_BASE = 0x72
# Re-map for each quarter turn clockwise. 180 reverses both scans; 90 and 270
# write rows first, so each column address carries a logical row, and then
# reverse one scan so the picture turns rather than mirrors.
_ROTATIONS = (
    _REMAP_BASE,
    (_REMAP_BASE ^ _COLUMN_REVERSE) | _VERTICAL,
    _REMAP_BASE ^ _COLUMN_REVERSE ^ _COM_REVERSE,
    (_REMAP_BASE ^ _COM_REVERSE) | _VERTICAL,
)


class SSD1331(BusDisplay):
    """
    SSD1331 driver.

    Takes BusDisplay's arguments. ``bgr=True`` swaps the color order; ``mirrored``
    isn't supported.

    Args:
        bus: an SPI display bus (see the module docstring).
    """

    def __init__(self, bus, **kwargs):
        if kwargs.get("mirrored"):
            raise ValueError("the SSD1331 driver doesn't support mirrored")
        # A reversed scan runs from COM[N-1], N being the multiplex ratio, so
        # the ratio has to match the panel for 0 and 90 (COM reversed) to line
        # up on a panel shorter than 64 rows.
        init_sequence = bytearray(_INIT_SEQUENCE)
        init_sequence[_MUX] = (kwargs.get("height") or 64) - 1
        self._bus_send = bus.send
        self._bus_send_color = getattr(bus, "send_color", bus.send)
        self._row_end = 0
        super().__init__(
            bus,
            init_sequence,
            set_column_command=_SET_COLUMN,
            set_row_command=_SET_ROW,
            single_byte_bounds=True,
            data_as_commands=True,
            **kwargs,
        )

    def _init_bytes(self, init_sequence):
        # BusDisplay sends everything through self.send and self.send_color,
        # which it has just pointed at the bus. Point them here instead, before
        # the first command goes out.
        self.send = self._command
        self.send_color = self._write_ram
        super()._init_bytes(init_sequence)

    def _command(self, command, data=b""):
        """Send a command and its parameters, every byte with D/C low."""
        send = self._bus_send
        send(command, b"")
        for byte in data:
            send(byte, b"")

    def _write_ram(self, command, data):
        """Send pixel data to the window ``_set_window`` opened.

        The SSD1331 has no RAM write command, so ``command`` (BusDisplay's
        write_ram_command) is not sent. The window's last byte, held back by
        ``_set_window``, goes in its place: it is a command byte like the
        others, and sending it with the data lets a bus that swaps bytes as it
        sends colors do so here too.
        """
        self._bus_send_color(self._row_end, data)

    def init(self):
        """Set the re-map for the rotation and color order, and the inversion."""
        self._initialized = True
        # The re-map sets the color mode, so BusDisplay sends no COLMOD.
        self._init_set_color_mode = True
        self._transposed = (self._rotation // 90) & 1 == 1
        remap = _ROTATIONS[(self._rotation // 90) % 4]
        if self.bgr:
            remap ^= _BGR
        self._command(_REMAP, bytes((remap,)))
        self.invert_colors(self._invert)

    def invert_colors(self, value):
        """Show the panel's colors inverted, or not.

        Args:
            value (bool): True for inverse display.
        """
        self._command(_INVERT if value else _NORMAL)

    def sleep_mode(self, value):
        """Turn the panel off (sleep) or back on.

        Args:
            value (bool): True to sleep.
        """
        self._command(_DISPLAY_OFF if value else _DISPLAY_ON)

    def _set_window(self, x1, y1, x2, y2):
        # One byte per address. At 90 and 270 the panel writes rows first, so
        # a logical row goes down one RAM column. The last byte waits for the
        # pixel data (see _write_ram).
        if self._transposed:
            x1, y1, x2, y2 = y1, x1, y2, x2
        send = self._bus_send
        send(_SET_COLUMN, b"")
        send(x1, b"")
        send(x2, b"")
        send(_SET_ROW, b"")
        send(y1, b"")
        self._row_end = y2
