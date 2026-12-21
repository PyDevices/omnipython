# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Send a CAN frame and read it back.

Opens a CAN bus in loopback mode, where the controller hears what it sends,
so it needs no transceiver and no second board. It uses CircuitPython's canio
API and runs unchanged on both interpreters. It prints "Received 0x123
b'hello'" when it works.

Needs: a board with a CAN (TWAI) controller and one free pin, the canbus
driver, and CircuitPython with canio, or MicroPython with machine.CAN and the
canio package.

Run it:

    mpremote run canio_simpletest.py

Tested on: CircuitPython on a Waveshare ESP32-S3-Touch-LCD-4.3 and MicroPython
on a Waveshare ESP32-S3-Touch-LCD-7, with GPIO6 as both pins.
"""

import canbus
import canio

# Change these to match your setup.
TX_PIN = 6  # GPIO number: a free pin, or the one wired to a transceiver
RX_PIN = 6  # the same free pin, or the transceiver's other one
BAUDRATE = 500_000  # bits per second

# Open the bus. It closes itself when the block ends.
with canbus.open(TX_PIN, RX_PIN, baudrate=BAUDRATE, loopback=True) as bus:
    # Start listening first: frames that arrive before that are dropped.
    with bus.listen(timeout=1.0) as listener:
        bus.send(canio.Message(id=0x123, data=b"hello"))

        # Wait up to a second for the frame. None means that nothing came.
        message = listener.receive()
        if message is None:
            print("Nothing received")
        else:
            print("Received", hex(message.id), message.data)
