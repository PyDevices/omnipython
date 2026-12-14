# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze bledev into your firmware."""

metadata(
    description="Portable async Bluetooth Low Energy.",
    version="0.9.1rc7",
)

require("boarddev")
require("omnipython-core")

# The index supplies aioble on MicroPython and asyncio on CircuitPython for omip.

package(
    "bledev",
    files=(
        "__init__.py",
        "_sig.py",
        "auto.py",
        "battery.py",
        "cpble.py",
        "cyclingpower.py",
        "cyclingspeed.py",
        "deviceinfo.py",
        "environmental.py",
        "fake.py",
        "filetransfer.py",
        "heartrate.py",
        "hid.py",
        "hid_gamepad.py",
        "hidreport.py",
        "improv.py",
        "midi.py",
        "midi_codec.py",
        "mpble.py",
        "nus.py",
        "repl.py",
        "runningspeed.py",
        "security.py",
    ),
    base_path="../../lib",
)
