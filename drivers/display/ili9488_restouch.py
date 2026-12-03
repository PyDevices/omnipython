# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Drive the ILI9488 on Waveshare's Pico-ResTouch-LCD-3.5.

The 3.5" ResTouch doesn't talk SPI to its ILI9488 directly: shift registers
turn the SPI stream into the panel's 16-bit parallel bus, so it takes 16-bit
RGB565 pixels where a plain SPI ILI9488 needs 18-bit ones. The registers
latch a command or a parameter when chip select rises, so each command byte
and each parameter byte goes in a chip-select frame of its own, and the
pixels go in a frame after their command. `ILI9488ResTouch` wraps the bus to
send that way, so a board config passes it an ordinary `SPIBus`.

The panel is 320x480 in portrait; rotation 270 gives the landscape 480x320
Waveshare's own examples use.
"""

from displaydev.busdisplay import BusDisplay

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
    """Send each command and parameter byte in its own chip-select frame.

    Args:
        bus: The `SPIBus` the ResTouch is on. Anything else is passed through
            to it.
    """

    def __init__(self, bus):
        self._bus = bus
        self._byte = bytearray(1)
        self._send_pixels = getattr(bus, "send_color", None)

    def send(self, command=None, data=None):
        bus = self._bus
        if command is not None:
            bus.send(command, None)
        if data:
            one = self._byte
            for value in data:
                one[0] = value
                bus.send(None, one)

    def send_color(self, command, data):
        self._bus.send(command, None)
        if self._send_pixels is not None:
            self._send_pixels(None, data)
        else:
            self._bus.send(None, data)

    def __getattr__(self, name):
        return getattr(self._bus, name)


class ILI9488ResTouch(BusDisplay):
    """The ILI9488 on a Pico-ResTouch-LCD-3.5.

    Args:
        bus: The `SPIBus` the board's SPI pins make. Build it with
            ``swap_bytes=True`` on MicroPython, since the panel takes each
            pixel high byte first.
        **kwargs: The `BusDisplay` settings: width, height, rotation and the
            rest.
    """

    def __init__(self, bus, **kwargs):
        super().__init__(_FrameBus(bus), _INIT_SEQUENCE, **kwargs)
