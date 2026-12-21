# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""board_peripherals for the Waveshare ESP32-S3-Touch-LCD-4.3, on CircuitPython.

The same board as the MicroPython config in fbdisplay/esp32-s3-touch-lcd-4_3, whose
board_peripherals.py has the wiring. The microSD slot's chip select is EXIO4
on the board's CH422G expander, on the board I2C. The expander is written
with the state the firmware set at boot (backlight on, panel and touch out of
reset, SD card deselected, USB selected), so taking it over changes nothing
on the screen.
"""

import sys

import board
import boarddev

PERIPHERALS = frozenset({"can", "rs485", "sdcard"})

_EXIO_SD_CS = 4
_EXIO_USB_SEL = 5  # high gives the second USB-C connector to CAN
_CAN_TX = 20
_CAN_RX = 19
_BOOT_STATE = 0xFF & ~(1 << _EXIO_USB_SEL)

_expander = None


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


class _I2C:
    """machine.I2C's writeto and readfrom over a busio.I2C, for the
    CH422G driver written for MicroPython."""

    def __init__(self, bus):
        self._bus = bus

    def _lock(self):
        while not self._bus.try_lock():
            pass

    def writeto(self, addr, buf):
        self._lock()
        try:
            self._bus.writeto(addr, buf)
        finally:
            self._bus.unlock()

    def readfrom(self, addr, n):
        buf = bytearray(n)
        self._lock()
        try:
            self._bus.readfrom_into(addr, buf)
        finally:
            self._bus.unlock()
        return buf


def expander():
    """The CH422G, once. Not a role: ``sdcard`` uses it."""
    global _expander
    if _expander is None:
        from ch422g import CH422G

        _expander = CH422G(_I2C(board.I2C()), initial=_BOOT_STATE)
    return _expander


class _ExpanderPin:
    """A chip select on the expander, with the ``digitalio.DigitalInOut``
    calls ``adafruit_bus_device`` makes."""

    def __init__(self, pin):
        self._pin = pin
        self._value = True

    def switch_to_output(self, value=False, **kwargs):
        self.value = value

    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, v):
        self._value = bool(v)
        expander().digital_write(self._pin, self._value)


def can(baudrate=500_000, **kwargs):
    """The TJA1051 CAN transceiver on GPIO20 (TX) and GPIO19 (RX), as ``canio.CAN``. Unproven.

    GPIO19 and GPIO20 are the S3's USB pins. A CircuitPython build with USB
    device support holds them, and then ``canio.CAN`` raises ``ValueError``
    ("CAN_RX in use"); only a build without USB device support can open the
    bus. The expander switch that hands the USB-C connector to CAN is thrown
    after the bus opens, so a build that refuses leaves USB working.
    """
    import canbus

    bus = canbus.open(_CAN_TX, _CAN_RX, baudrate=baudrate, **kwargs)
    try:
        expander().digital_write(_EXIO_USB_SEL, 1)
    except BaseException:
        bus.deinit()
        raise
    return bus


def rs485(baudrate=115200, **kwargs):
    """The SP3485 transceiver (TX GPIO16, RX GPIO15) as ``busio.UART``. It
    switches direction from TX by itself, so there is no DE pin, and it hears
    nothing while it sends."""
    import busio

    return busio.UART(board.RS485_TX, board.RS485_RX, baudrate=baudrate, **kwargs)


class _SPIDevice:
    """``adafruit_bus_device.spi_device.SPIDevice`` for a chip select on the
    expander. CircuitPython's own SPIDevice is built in and takes only a
    ``digitalio.DigitalInOut``, so ``sdcard`` hands ``adafruit_sdcard`` this
    one while it builds the card."""

    def __init__(self, spi, chip_select, *, baudrate=100000, polarity=0, phase=0, extra_clocks=0):
        self.spi = spi
        self.baudrate = baudrate
        self.polarity = polarity
        self.phase = phase
        self.extra_clocks = extra_clocks
        self.chip_select = chip_select
        chip_select.value = True

    def __enter__(self):
        while not self.spi.try_lock():
            pass
        self.spi.configure(baudrate=self.baudrate, polarity=self.polarity, phase=self.phase)
        self.chip_select.value = False
        return self.spi

    def __exit__(self, *exc):
        self.chip_select.value = True
        for _ in range((self.extra_clocks + 7) // 8):
            self.spi.write(b"\xff")
        self.spi.unlock()
        return False


class _SPIDeviceModule:
    SPIDevice = _SPIDevice


def sdcard():
    """The microSD slot over SPI (SCK 12, MOSI 11, MISO 13) as
    ``adafruit_sdcard.SDCard``, with its chip select on EXIO4. Mount it with
    ``storage.mount(storage.VfsFat(card), "/sd")``. ``sdcardio`` can't be
    used here: it takes the chip select as a GPIO."""
    import adafruit_sdcard
    import busio

    spi = busio.SPI(board.SD_SCK, MOSI=board.SD_MOSI, MISO=board.SD_MISO)
    builtin = adafruit_sdcard.spi_device
    adafruit_sdcard.spi_device = _SPIDeviceModule
    try:
        return adafruit_sdcard.SDCard(spi, _ExpanderPin(_EXIO_SD_CS))
    finally:
        adafruit_sdcard.spi_device = builtin
