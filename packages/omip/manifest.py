# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze omip into your firmware."""

metadata(
    description="Install, update and remove packages on your device.",
    version="0.9.1rc7",
)

# For Wi-Fi, omip uses network on MicroPython and the native wifi module on CircuitPython.

module("omip.py", base_path="../../lib")
