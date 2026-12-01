# SPDX-FileCopyrightText: 2019 Melissa LeBlanc-Williams for Adafruit Industries
#
# SPDX-License-Identifier: MIT

"""
ssd1351 — SSD1351 16-bit color OLED driver for MicroPython, on displaydev's BusDisplay.

The SSD1351 takes its command parameters as data, one byte per column or row
address, and has no MADCTL, COLMOD or INVON: the re-map register (0xA0) sets
the color order and the scan direction, and 0xA6/0xA7 set normal or inverse
display. This driver sends those in their place. Rotation is done by the
re-map register, so drawing costs the same at every rotation.

The bus is an SPI bus with the ``send(command, data)`` contract, such as
``spibus.SPIBus``. Colors go to the panel high byte first, so give the bus
``swap_bytes=True`` (or the driver ``reverse_bytes_in_word=True``).

CircuitPython uses ``drivers/display/circuitpython/ssd1351.py``, Adafruit's
driver on CircuitPython's own ``busdisplay``.

Init sequence from Adafruit's adafruit_ssd1351; commands checked against the
Solomon Systech SSD1351 datasheet Rev 1.5, section 9 (command table) and
section 10.1.4 (re-map).

* OLED Breakout Board - 16-bit Color 1.5" w/microSD holder:
  https://www.adafruit.com/product/1431
* OLED Breakout Board - 16-bit Color 1.27" w/microSD holder:
  https://www.adafruit.com/product/1673
"""

from displaydev.busdisplay import BusDisplay

_INIT_SEQUENCE = (
    b"\xfd\x01\x12"  # COMMAND_LOCK Unlock IC MCU
    b"\xfd\x01\xb1"  # COMMAND_LOCK
    b"\xae\x00"  # DISPLAY_OFF
    b"\xb2\x03\xa4\x00\x00"  # DISPLAY_ENHANCEMENT
    b"\xb3\x01\xf0"  # CLOCK_DIV
    b"\xca\x01\x7f"  # MUX_RATIO (patched to the panel height)
    b"\xa2\x01\x00"  # DISPLAY_OFFSET
    b"\xb5\x01\x00"  # SET_GPIO
    b"\xab\x01\x01"  # FUNCTION_SELECT
    b"\xb1\x01\x32"  # PRECHARGE
    b"\xbe\x01\x05"  # VCOMH
    b"\xa6\x00"  # NORMAL_DISPLAY
    b"\xc1\x03\xc8\x80\xc8"  # CONTRAST_ABC (RGB)
    b"\xc7\x01\x0f"  # CONTRAST_MASTER
    b"\xb4\x03\xa0\xb5\x55"  # SET_VSL Set segment low volt
    b"\xb6\x01\x01"  # PRECHARGE2
    b"\xa0\x01\x26"  # Set Color Mode
    b"\xaf\x00"  # DISPLAY_ON
)

_MUX = 18  # offset of the multiplex ratio parameter in _INIT_SEQUENCE

_SET_COLUMN = 0x15
_SET_ROW = 0x75
_WRITE_RAM = 0x5C
_REMAP = 0xA0
_NORMAL = 0xA6
_INVERT = 0xA7

# Re-map bits (datasheet 10.1.4).
_VERTICAL = 0x01  # address increment: rows first, then columns
_COLUMN_REVERSE = 0x02  # column 127 drives SEG0
_CBA = 0x04  # color order C, B, A
_COM_REVERSE = 0x10  # scan from COM[N-1] to COM0
# Adafruit's re-map at rotation 0: 65k colors, COM split odd/even, C-B-A,
# column 127 on SEG0.
_REMAP_BASE = 0x26
# Re-map for each quarter turn clockwise. 180 reverses both scans; 90 and 270
# write rows first, so each column address carries a logical row, and then
# reverse one scan so the picture turns rather than mirrors.
_ROTATIONS = (
    _REMAP_BASE,
    (_REMAP_BASE ^ _COLUMN_REVERSE) | _VERTICAL,
    _REMAP_BASE ^ _COLUMN_REVERSE ^ _COM_REVERSE,
    (_REMAP_BASE ^ _COM_REVERSE) | _VERTICAL,
)


class SSD1351(BusDisplay):
    """
    SSD1351 driver.

    Takes BusDisplay's arguments. ``bgr=True`` swaps the color order; ``mirrored``
    isn't supported.

    Args:
        bus: an SPI display bus (see the module docstring).
    """

    def __init__(self, bus, **kwargs):
        if kwargs.get("mirrored"):
            raise ValueError("the SSD1351 driver doesn't support mirrored")
        # A reversed scan runs from COM[N-1], N being the multiplex ratio, so
        # the ratio has to match the panel for 180 and 270 to line up on a
        # panel shorter than 128 rows.
        init_sequence = bytearray(_INIT_SEQUENCE)
        init_sequence[_MUX] = (kwargs.get("height") or 128) - 1
        super().__init__(
            bus,
            init_sequence,
            set_column_command=_SET_COLUMN,
            set_row_command=_SET_ROW,
            write_ram_command=_WRITE_RAM,
            single_byte_bounds=True,
            **kwargs,
        )

    def init(self):
        """Set the re-map for the rotation and color order, and the inversion."""
        self._initialized = True
        # The re-map sets the color mode, so BusDisplay sends no COLMOD.
        self._init_set_color_mode = True
        self._transposed = (self._rotation // 90) & 1 == 1
        remap = _ROTATIONS[(self._rotation // 90) % 4]
        if self.bgr:
            remap ^= _CBA
        self._param_buf[0] = remap
        self.send(_REMAP, self._param_mv[:1])
        self.invert_colors(self._invert)

    def invert_colors(self, value):
        """Show the panel's colors inverted, or not.

        Args:
            value (bool): True for inverse display.
        """
        self.send(_INVERT if value else _NORMAL, b"")

    def _set_window(self, x1, y1, x2, y2):
        # One byte per address. At 90 and 270 the panel writes rows first, so
        # a logical row goes down one RAM column.
        if self._transposed:
            x1, y1, x2, y2 = y1, x1, y2, x2
        buf = self._param_buf
        buf[0] = x1
        buf[1] = x2
        self.send(self._set_column_command, self._param_mv[:2])
        buf[0] = y1
        buf[1] = y2
        self.send(self._set_row_command, self._param_mv[:2])
