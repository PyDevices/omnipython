# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy constructors for the 3.5" TFT FeatherWing on a FeatherS3. PERIPHERALS = lazy roles only.

Pins are from Unexpected Maker's FeatherS3 pinout card and MicroPython
helper, and the wing's schematic. Each role is constructed on first use:

    pixels        the RGB LED (data GPIO40, powered by the second LDO, GPIO39)
    led           the blue LED on GPIO13, high = on
    boot_button   GPIO0, low when pressed
    battery       the LiPo's voltage through the divider on GPIO2
    vbus          the VBUS sense input on GPIO34: 1 when USB power is present
    light         the ambient light sensor on GPIO4, a ``machine.ADC``
    i2c           the STEMMA QT port: SDA GPIO8, SCL GPIO9
    uart          the header's RX and TX pins (GPIO44 and GPIO43), 115200 baud
    sdcard        the wing's microSD slot: chip select D5 (GPIO33) on the
                  display's SPI bus (SCK 36, MOSI 35, MISO 37)
    usb_device    the native USB port, as ``machine.USBDevice``
    sleep         light or deep sleep, waking on the BOOT button or a timer
    wlan, ble     the module's radios
"""
import boarddev
import sys

PERIPHERALS = frozenset(
    {"pixels", "led", "boot_button", "battery", "vbus", "light", "i2c", "uart", "sdcard", "usb_device", "sleep", "wlan", "ble"}
)

# sleep is a factory: the first board_config access does not construct.
FACTORY_ROLES = frozenset({"sleep"})

_PIXEL = 40
_LDO2 = 39  # the second LDO's enable; it also powers the RGB LED
_LED = 13
_BOOT = 0
_BATTERY = 2
_VBUS = 34
_LIGHT = 4
_UART_TX = 43
_UART_RX = 44
_SD_CS = 33  # the wing's D5
STATUS_LIGHT = boarddev.status_light({"kind": "neopixel", "pin": _PIXEL, "power": _LDO2})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def pixels():
    """The RGB LED, as a one-pixel ``neopixel.NeoPixel``, with the second LDO on."""
    from machine import Pin
    from neopixel import NeoPixel

    Pin(_LDO2, Pin.OUT, value=1)
    return NeoPixel(Pin(_PIXEL, Pin.OUT), 1)


def led():
    """The blue LED on GPIO13, a ``machine.Pin``: ``led(1)`` turns it on."""
    from machine import Pin

    return Pin(_LED, Pin.OUT, value=0)


def boot_button():
    """The BOOT button (GPIO0, ``value()`` 0 when pressed).

    It is a strap at reset: holding it through a reset starts the
    bootloader, so a program reads it only after boot.
    """
    from machine import Pin

    return Pin(_BOOT, Pin.IN, Pin.PULL_UP)


def battery():
    """The LiPo's voltage, through the divider on GPIO2 (``voltage`` in volts).

    The divider is 442k over 160k. With no cell fitted and USB power on,
    it reads the charger's output, about 4.2 V.
    """
    from battery_adc import BatteryADC

    return BatteryADC(_BATTERY, scale=3.7624)


def vbus():
    """The VBUS sense input (GPIO34): ``value()`` is 1 when USB power is present."""
    from machine import Pin

    return Pin(_VBUS, Pin.IN)


def light():
    """The ambient light sensor on GPIO4, a ``machine.ADC``: a brighter room reads higher."""
    from machine import ADC, Pin

    return ADC(Pin(_LIGHT))


def uart():
    """The header's RX and TX pins as a ``machine.UART`` at 115200 baud."""
    from machine import UART, Pin

    return UART(1, baudrate=115200, tx=Pin(_UART_TX), rx=Pin(_UART_RX))


def sdcard():
    """The wing's microSD slot, on the SPI bus the display and touch chip use.

    The wing's chip select for the card is D5. The display's bus re-applies its
    own settings before every transfer, so the card and the screen take turns.
    """
    import board_config as bc
    from machine import Pin

    from sdcard import SDCard

    if hasattr(bc.display_bus, "device"):
        raise NotImplementedError("the microSD slot isn't wired up on firmware whose SPIBus shares the bus by DMA")
    return SDCard(bc.touch_spi, Pin(_SD_CS, Pin.OUT, value=1))


def usb_device():
    """``machine.USBDevice``; it needs the ``usb-device`` package for the classes."""
    try:
        import usb.device  # noqa: F401
    except ImportError:
        raise OSError("usb_device needs the usb.device package, which this firmware lacks") from None
    from machine import USBDevice

    return USBDevice()


WAKE_SOURCES = ("boot",)


def _sleep(ms=None, *, deep=False, wake=("boot",)):
    """Sleep until ``ms`` pass or one of ``wake`` fires; the names come from
    ``WAKE_SOURCES``:

    * ``"boot"``: a press of the BOOT button (GPIO0)

    Light sleep returns ``"boot"`` or ``"timer"``. Deep sleep restarts the
    board on wake, so it never returns; ``machine.wake_reason()`` says why it
    woke. The native USB serial port drops while the chip sleeps, so a REPL on
    it needs a replug or USB reset afterwards.
    """
    import esp32
    import machine
    from machine import Pin

    for name in wake:
        if name not in WAKE_SOURCES:
            raise ValueError("wake sources are %s" % (WAKE_SOURCES,))
    # A sleep leaves the pads held; hold=False lets them go, or the line keeps its old level.
    pin = Pin(_BOOT, Pin.IN, Pin.PULL_UP, hold=False)
    armed = "boot" in wake
    esp32.wake_on_gpio(pins=(), level=False)
    esp32.wake_on_ext0(pin=None, level=esp32.WAKEUP_ALL_LOW)
    try:
        if deep:
            if armed:
                esp32.wake_on_ext0(pin=pin, level=esp32.WAKEUP_ALL_LOW)
            machine.deepsleep(ms) if ms else machine.deepsleep()
        if armed:
            esp32.wake_on_gpio(pins=(pin,), level=False)
        machine.lightsleep(ms) if ms else machine.lightsleep()
    finally:
        esp32.wake_on_gpio(pins=(), level=False)
        esp32.wake_on_ext0(pin=None, level=esp32.WAKEUP_ALL_LOW)
    return "timer" if machine.wake_reason() == machine.TIMER_WAKE else "boot"


sleep = _sleep


def i2c():
    """The FeatherS3's STEMMA QT / I2C: SDA GPIO8, SCL GPIO9."""
    from machine import I2C, Pin

    return I2C(0, sda=Pin(8), scl=Pin(9), freq=400_000)


def wlan():
    import network

    return network.WLAN(network.STA_IF)


def ble():
    # A bledev adapter (docs/guides/bluetooth-le.md). It also answers every bluetooth.BLE
    # method, so code written for the raw radio keeps working. Without bledev
    # (or aioble) installed, the raw radio, as before.
    try:
        import bledev.mpble
    except ImportError:
        import bluetooth

        return bluetooth.BLE()
    return bledev.mpble.get()
