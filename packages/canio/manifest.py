# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze canio into your firmware."""

metadata(
    description="CircuitPython-compatible CAN bus on MicroPython.",
    version="0.0.0",
)

# Needs firmware that has machine.CAN, as OmniPython builds for the ESP32 family do.

module("canio.py", base_path="../../lib")
