# SPDX-FileCopyrightText: 2026 Brad Barnett / PyDevices
#
# SPDX-License-Identifier: MIT
"""Open a CAN bus on a transceiver's pins, with CircuitPython's ``canio`` on both interpreters.

``open()`` returns a ``canio.CAN``. On MicroPython that is OmniPython's
``canio`` over ``machine.CAN``, which the firmware has to provide (OmniPython's
ESP32 firmware does from 0.10.0rc10). On CircuitPython it is the native module.
"""

import sys


def open(tx, rx, *, baudrate=500_000, loopback=False, silent=False, auto_restart=False):
    """Return a ``canio.CAN`` on the given transmit and receive pins.

    Args:
        tx (int): The GPIO number the transceiver's TXD pin is on.
        rx (int): The GPIO number the transceiver's RXD pin is on.
        baudrate (int): The bus bit rate in Hz.
        loopback (bool): Receive the frames sent, with no other node on the bus. On
            ESP32 use a transceiver's two pins, or one free GPIO for both.
        silent (bool): Listen without driving the bus.
        auto_restart (bool): Restart communications after a bus-off.

    Returns:
        canio.CAN: The bus. Send with ``send(canio.Message(...))`` and receive
        with ``listen()``.

    Raises:
        NotImplementedError: The firmware has no CAN controller to drive
            (no ``machine.CAN`` on MicroPython, no ``canio`` on CircuitPython).
        ImportError: On MicroPython, ``canio.py`` isn't on the board.
    """
    if sys.implementation.name == "micropython":
        # Ask for the controller first, so a missing canio.py isn't mistaken for one.
        import machine

        if not hasattr(machine, "CAN"):
            raise NotImplementedError("this firmware has no machine.CAN")
        import canio
    else:
        try:
            import canio
        except ImportError as exc:
            raise NotImplementedError("this firmware has no canio") from exc

    if sys.implementation.name == "circuitpython":
        # CircuitPython's canio takes pin objects, not GPIO numbers.
        import microcontroller

        tx = getattr(microcontroller.pin, "GPIO%d" % tx)
        rx = getattr(microcontroller.pin, "GPIO%d" % rx)
    return canio.CAN(tx, rx, baudrate=baudrate, loopback=loopback, silent=silent, auto_restart=auto_restart)
