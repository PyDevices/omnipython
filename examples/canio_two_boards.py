# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Send CAN frames from one board and print them on another.

One board sends a counter every half second, and the other prints each number
it hears. It uses CircuitPython's canio API, so the same file runs on both
interpreters and the two boards can differ. The listener prints "Received"
and a rising number when it works, or "Bus is quiet" each second.

Needs: two boards, each with a CAN (TWAI) controller, a transceiver, the
canbus driver, and CircuitPython with canio, or MicroPython with machine.CAN
and the canio package. Join CAN-H to CAN-H and CAN-L to CAN-L, with a 120 ohm
resistor across the pair at each end; many boards have one fitted.

Run it:

    mpremote run canio_two_boards.py

Start the listener first, with SENDER set to False. Then set it to True and
run the file on the other board: a sender that nobody answers stops with an
error.

Some boards share the transceiver with a USB connector and need a switch
thrown first. On the Waveshare Touch LCD-4.3 and LCD-7, open the bus with
board_peripherals.can(baudrate=BAUDRATE) in place of canbus.open(...).

Tested on: MicroPython 1.30.0-preview.395 on a Waveshare
ESP32-S3-Touch-LCD-4.3 and ESP32-S3-Touch-LCD-7, each sending to the other,
with the CAN switch thrown first.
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
        # Accept only frames with our id, and wait a second for each.
        with bus.listen([canio.Match(FRAME_ID)], timeout=1.0) as listener:
            while True:
                message = listener.receive()
                if message is None:
                    print("Bus is quiet")
                else:
                    print("Received", message.data[0])
