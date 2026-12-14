# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze audiodev into your firmware."""

metadata(
    description="PCM audio, tone output and audio endpoints.",
    version="0.9.1rc7",
)

require("boarddev")
require("endpointkit")
require("multimer")
require("omnipython-core")

# Bluetooth audio needs firmware with btclassic. Host backends ship in omnipython-desktop.

package(
    "audiodev",
    files=(
        "__init__.py",
        "accel.py",
        "auto.py",
        "bt_audio.py",
        "bytequeue.py",
        "emulated_audio.py",
        "endpoints.py",
        "i2s_audio.py",
        "pump.py",
        "pwm_tone.py",
        "sample_out.py",
    ),
    base_path="../../lib",
)
