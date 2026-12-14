# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze device discovery and selection into your firmware."""

metadata(
    description="One list of everything a device connects to, by kind, and one choice per kind.",
    version="0.0.0",
    license="MIT",
)

options.defaults(opt=None)
require("boarddev", opt=options.opt)
require("omnipython-core", opt=options.opt)
require("wifi_manager", opt=options.opt)

# Bluetooth providers load bledev or btclassic when you use them.
package(
    "endpointkit",
    files=(
        "__init__.py", "device.py", "fake.py", "hid.py",
        "providers/__init__.py", "providers/boardserial.py", "providers/bt.py",
        "providers/btdevice.py", "providers/bthid.py", "providers/espnow.py",
        "providers/eth.py", "providers/lora.py", "providers/thread.py",
        "providers/webserial.py", "providers/wifi.py",
    ),
    opt=options.opt,
)
