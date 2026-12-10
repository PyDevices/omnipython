# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Freezing endpointkit into a firmware. Both modules are pure Python with no
# LVGL and run on MicroPython and CPython; fake is only for tests and demos,
# so a board may leave it out.
metadata(
    description="One list of everything a device connects to, by kind, and one choice per kind.",
    version="0.0.1",
    license="MIT",
)

# The providers are the ways a board reaches each kind of device. They use
# OmniPython's library, such as multimer, bledev and appdev, so they freeze
# beside it.
package(
    "endpointkit",
    files=(
        "__init__.py", "device.py", "fake.py", "hid.py",
        "providers/__init__.py", "providers/boardserial.py", "providers/bt.py",
        "providers/btdevice.py", "providers/bthid.py", "providers/espnow.py",
        "providers/eth.py", "providers/lora.py", "providers/thread.py",
        "providers/webserial.py", "providers/wifi.py",
    ),
)
