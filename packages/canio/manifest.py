# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze canio into your firmware."""

metadata(
    description="CircuitPython-compatible CAN bus on MicroPython.",
    version="0.0.0",
)

# Needs a firmware whose machine.CAN exists (ESP32 builds include it with the CAN patch).

module("canio.py", base_path="../../lib")
