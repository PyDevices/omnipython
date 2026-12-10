# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Talk to a board's REPL over Web Serial, from a browser page.

Registers webserial's provider, so the serial ports the browser has let
the page use appear as endpointkit endpoints. When one appears, it opens
it, presses Enter, and prints what comes back: a board's REPL answers with
its >>> prompt. With no port granted yet, it lists only "Choose a serial
port"; pair that one (a tap in applibs.app's picker) and the browser asks.

Needs: MicroPython's WebAssembly port in Chrome or Edge on a computer,
with OmniPython's endpointkit, multimer and webserial, and a board on USB.

Run it:

    bin/wasm.py examples/webserial_simpletest.py

Tested on: Microsoft Edge on Windows 11, in the WebAssembly port's page,
with a LILYGO T-Display-S3 on USB: it answered with its banner and >>>.
Headless Chromium on Linux through bin/wasm.py, with no port granted: it
listed "Choose a serial port".
"""

import endpointkit
import multimer
from endpointkit.providers import webserial

# Change these to match your setup.
BAUDRATE = 115200

webserial.register()
port = None


def check(_timer):
    """Open the first port that appears, then print what it sends."""
    global port
    endpointkit.poll()
    if port is None:
        for endpoint in endpointkit.endpoints("serial"):
            if "index" in endpoint.caps:
                print("Opening", endpoint.label)
                port = webserial.open(endpoint, baudrate=BAUDRATE)
                port.write(b"\r\n")
                return
    else:
        data = port.read()
        if data:
            print(data.decode("utf-8", "replace"), end="")


# Look every 100 ms; nothing here blocks the page.
for endpoint in endpointkit.endpoints("serial"):
    print("Found:", endpoint.label)
multimer.every(100, check)
