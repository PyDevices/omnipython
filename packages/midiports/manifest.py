# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Freezing midiports into a firmware. adafruit_midi isn't here: package.json
# fetches it from Adafruit at a pinned tag, and a firmware that wants it
# frozen adds Adafruit's files itself. The desktop ports (windows, linux)
# stay out of a board's flash. usb_device needs micropython-lib's
# usb-device-midi; require it here too if the firmware freezes MIDI over USB.
# usb_host needs usb-core (usb.core) and a firmware with its host. ble needs
# bledev, and aioble on MicroPython. endpoints and onboard list the board's own
# MIDI links as endpointkit endpoints, and need endpointkit; rtpsessions
# lists network MIDI sessions to join, and needs an mdns module; blenearby
# lists the Bluetooth MIDI devices nearby, and needs ble's.
metadata(
    description="MIDI ports for adafruit_midi: USB device and host, UART, Bluetooth LE, and a computer's own MIDI ports.",
    version="0.0.0",
    license="MIT",
)

require("boarddev")

package("midiports", files=("__init__.py", "uart.py", "usb_device.py", "usb_host.py", "ble.py", "rtpmidi.py", "rtpsessions.py", "endpoints.py", "onboard.py", "blenearby.py"))
