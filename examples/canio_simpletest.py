# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Send a CAN frame to yourself and read it back.

The program opens a CAN bus in loopback mode, so it needs no second node and
no bus wiring. It sends one frame, receives it, and prints it. It uses
CircuitPython's canio API, so the same file runs on both interpreters. The
program prints "Received" followed by the frame when it works.

Needs: a board with a CAN controller and a transceiver wired to TX_PIN and
RX_PIN. On MicroPython the firmware needs machine.CAN, and canio.py and
canbus.py must be on the board. CircuitPython has canio built in; copy
canbus.py onto the board.

Run it:
    mpremote run canio_simpletest.py
"""

import canbus
import canio

# Change these to match your setup.
TX_PIN = 20  # GPIO number of the transceiver's TXD pin
RX_PIN = 19  # GPIO number of the transceiver's RXD pin
BAUDRATE = 500_000  # bits per second
LOOPBACK = True  # Set to False to use a real bus.

# Open the bus. canbus.open turns the GPIO numbers into whatever each
# interpreter wants.
with canbus.open(TX_PIN, RX_PIN, baudrate=BAUDRATE, loopback=LOOPBACK) as bus:
    # Listen for every frame. Nothing is received until you listen.
    with bus.listen(timeout=1.0) as listener:
        # Send a frame with the id 0x123 and three bytes of data.
        bus.send(canio.Message(id=0x123, data=b"\x01\x02\x03"))

        # Wait up to a second for a frame to arrive.
        message = listener.receive()
        if message is None:
            print("Nothing received")
        else:
            print("Received", hex(message.id), bytes(message.data))
