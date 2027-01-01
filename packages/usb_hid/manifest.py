# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze usb_hid into your firmware."""

metadata(
    description="CircuitPython-compatible USB HID on MicroPython.",
    version="0.0.0",
)

require("boarddev")

# On MicroPython, USB device mode needs machine.USBDevice and micropython-lib's
# usb-device-hid, which lib-lock.json lists as this package's upstream need.

module("usb_hid.py", base_path="../../lib")
