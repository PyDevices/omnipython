# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze usb_hid into your firmware."""

metadata(
    description="CircuitPython-compatible USB HID on MicroPython.",
    version="0.9.1rc7",
)

require("boarddev")

# On MicroPython, USB device mode needs the usb-device-hid backend and machine.USBDevice.

module("usb_hid.py", base_path="../../lib")
