# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy constructors for contract_proof board peripherals. PERIPHERALS = lazy roles only."""
import boarddev
import sys

PERIPHERALS = frozenset({"sdcard", "can", "rs485", "usb_device", "wlan", "ble"})

_SD_MOSI = 11
_SD_SCK = 12
_SD_MISO = 13
_SD_CS_EXIO = 4  # CH422G
_SD_SPI = 2
_SD_BAUD = 20_000_000
# Same wiring as the 4.3: the FSUSB42UMX throws the ESP32-S3's own USB pins
# between the second USB-C connector and the TJA1051, so CAN TX/RX are the
# D+/D- pair. RS485 is the SP3485 on GPIO15/16, whose net names read backwards
# from the MCU (RS485_TXD is the transceiver's transmit, so our RX).
_CAN_TX = 20
_CAN_RX = 19
_CAN_SEL_EXIO = 5
_RS485_TX = 16
_RS485_RX = 15


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])


def sdcard():
    """TF card on hardware SPI at 20 MHz; CS on CH422G EXIO4."""
    import board_config as bc
    from machine import Pin, SPI

    from sdcard import SDCard

    cs = bc.io_expander.Pin(_SD_CS_EXIO, Pin.OUT, value=1)
    spi = SPI(
        _SD_SPI,
        baudrate=400_000,
        sck=Pin(_SD_SCK),
        mosi=Pin(_SD_MOSI),
        miso=Pin(_SD_MISO),
    )
    return SDCard(spi, cs, baudrate=_SD_BAUD)


def can(baudrate=500_000, **kwargs):
    """The TJA1051 transceiver on GPIO20/19, as a ``canio.CAN``; EXIO5 selects CAN vs USB.

    Driving EXIO5 high hands the second USB-C connector to the CAN transceiver,
    so the board's native USB goes away for as long as CAN is selected. Do not
    call this on a board being used as a USB host or reached over native USB.
    The bus opens before the switch, so a failed open leaves the connector on USB.
    """
    import board_config as bc
    import canbus

    bus = canbus.open(_CAN_TX, _CAN_RX, baudrate=baudrate, **kwargs)
    try:
        bc.io_expander.digital_write(_CAN_SEL_EXIO, 1)
    except BaseException:
        bus.deinit()
        raise
    return bus


def rs485():
    """SP3485 auto-direction UART (TX=16, RX=15 on this panel family).

    There is no DE pin to pass: the SP3485's DI is tied to ground and our TX
    drives DE/RE through an inverter, so the transceiver keys itself. Because
    RE is strapped to DE it stops receiving while it transmits, which means a
    loopback test sees no echo of what it just sent -- that is the circuit, not
    a fault.
    """
    from rs485 import RS485

    return RS485(1, tx=_RS485_TX, rx=_RS485_RX, baudrate=115200)


def usb_device():
    from machine import USBDevice

    return USBDevice()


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
