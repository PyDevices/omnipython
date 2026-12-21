# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Send CAN frames from one board and print them on another.

Run this file on two boards joined by a CAN bus. The board whose SENDER
setting is True sends a counter every half second. The other board listens
and prints each frame it hears. It uses CircuitPython's canio API, so the same
file runs on both interpreters, and you can mix them.

Needs: two boards, each with a CAN controller and a transceiver wired to
TX_PIN and RX_PIN. Join CAN-H to CAN-H and CAN-L to CAN-L, with a 120 ohm
resistor across the pair at each end. On MicroPython the firmware needs
machine.CAN, and canio.py and canbus.py must be on the board. CircuitPython
has canio built in; copy canbus.py onto the board.

Run it:
    mpremote run canio_two_boards.py

Edit SENDER on one of the two boards first. The listener prints a line per
frame, and a line each second when the bus is quiet.
"""

import time

import canbus
import canio

# Change these to match your setup.
SENDER = True  # True on the board that sends, False on the one that listens
TX_PIN = 20  # GPIO number of the transceiver's TXD pin
RX_PIN = 19  # GPIO number of the transceiver's RXD pin
BAUDRATE = 500_000  # bits per second; both boards must use the same one
FRAME_ID = 0x321  # the id of the frames that are sent and listened for

with canbus.open(TX_PIN, RX_PIN, baudrate=BAUDRATE) as bus:
    if SENDER:
        # Send the numbers 0 to 255 over and over, one per half second.
        count = 0
        while True:
            bus.send(canio.Message(id=FRAME_ID, data=bytes([count])))
            print("Sent", count)
            count = (count + 1) % 256
            time.sleep(0.5)
    else:
        # Only accept frames with our id.
        with bus.listen([canio.Match(FRAME_ID)], timeout=1.0) as listener:
            while True:
                message = listener.receive()
                if message is None:
                    print("Bus is quiet")
                else:
                    print("Received", message.data[0])
