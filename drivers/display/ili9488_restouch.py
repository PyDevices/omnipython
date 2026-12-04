# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Drive the ILI9488 on Waveshare's Pico-ResTouch-LCD-3.5.

The 3.5" ResTouch doesn't talk SPI to its ILI9488 directly: shift registers
turn the SPI stream into the panel's 16-bit parallel bus. The panel takes one
word for every 16 clocks after chip select falls, so commands and parameters
go as 16-bit words with a zero high byte, and pixels as 16-bit RGB565 where a
plain SPI ILI9488 needs 18-bit ones. A command is two sends of the bus's
8-bit command, so `ILI9488ResTouch` drives chip select itself to keep them in
one frame: build the `SPIBus` without a chip select and pass the pin here.

The panel is 320x480 in portrait; rotation 270 gives the landscape 480x320
Waveshare's own examples use.
"""

from displaydev.busdisplay import BusDisplay

try:
    from machine import Pin
except ImportError:  # a desktop, where chip_select is passed as a callable
    Pin = None

# Waveshare's own bring-up for this board, after a software reset. MADCTL and
# inversion come from the driver's rotation, bgr and invert settings.
_INIT_SEQUENCE = (
    b"\x01\x80\x96"  # software reset, 150 ms
    b"\xc2\x01\x33"  # power control 3, normal mode
    b"\xc5\x03\x00\x1e\x80"  # VCOM
    b"\xb1\x01\xb0"  # frame rate, 70 Hz
    b"\xb6\x02\x00\x02"  # display function control: source and gate scan forward
    b"\xe0\x0f\x00\x13\x18\x04\x0f\x06\x3a\x56\x4d\x03\x0a\x06\x30\x3e\x0f"  # positive gamma
    b"\xe1\x0f\x00\x13\x18\x01\x11\x06\x38\x34\x4d\x06\x0d\x0b\x31\x37\x0f"  # negative gamma
    b"\x3a\x01\x55"  # 16 bits per pixel
    b"\x11\x80\x78"  # sleep out, 120 ms
    b"\x29\x00"  # display on
)


class _FrameBus:
    """Send commands and parameters as 16-bit words, framed by chip select.

    Args:
        bus: The `SPIBus` the ResTouch is on, built without a chip select.
            Anything else is passed through to it.
        chip_select: Sets the panel's chip select line, called with 0 or 1.
    """

    def __init__(self, bus, chip_select):
        self._bus = bus
        self._cs = chip_select
        self._words = memoryview(bytearray(32))
        self._send_pixels = getattr(bus, "send_color", bus.send)
        self._wait = getattr(bus, "wait", None)

    def _send_command(self, command):
        send = self._bus.send
        send(0)
        send(command)

    def send(self, command=None, data=None):
        self._cs(0)
        if command is not None:
            self._send_command(command)
        if data:
            length = 2 * len(data)
            words = self._words
            if length > len(words):
                words = memoryview(bytearray(length))
            i = 1
            for value in data:
                words[i - 1] = 0
                words[i] = value
                i += 2
            self._bus.send(None, words[:length])
        self._cs(1)

    def send_color(self, command, data):
        self._cs(0)
        self._send_command(command)
        self._send_pixels(None, data)
        # A DMA bus returns with the pixels still going out.
        if self._wait is not None:
            self._wait()
        self._cs(1)

    def __getattr__(self, name):
        return getattr(self._bus, name)


class ILI9488ResTouch(BusDisplay):
    """The ILI9488 on a Pico-ResTouch-LCD-3.5.

    Args:
        bus: The `SPIBus` the board's SPI pins make, without a
            ``chip_select``. Build it with ``swap_bytes=True`` on MicroPython,
            since the panel takes each pixel high byte first.
        chip_select: The panel's chip select, as a pin number or a callable
            that takes the level, such as a ``machine.Pin``.
        **kwargs: The `BusDisplay` settings: width, height, rotation and the
            rest.
    """

    def __init__(self, bus, chip_select, **kwargs):
        if not callable(chip_select):
            chip_select = Pin(chip_select, Pin.OUT, value=1)
        super().__init__(_FrameBus(bus, chip_select), _INIT_SEQUENCE, **kwargs)
