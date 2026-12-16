# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Play a C major scale on the first available MIDI output.

The program prints the output name and plays eight notes on channel 1.
If no output is available, it says so and stops.

Needs: midiports, endpointkit and a MIDI synth. In a browser, allow
MIDI access first.

Run it:

    python midiports_simpletest.py

Tested on: Unix MicroPython 1.30.0-preview.395, Unix CircuitPython 11.0.0
and CPython 3.12.3 without a MIDI output.
"""

import time

import endpointkit
from midiports import endpoints

# Change these to match your setup.
SCALE = (60, 62, 64, 65, 67, 69, 71, 72)  # MIDI note numbers
NOTE_SECONDS = 0.25

# Skip entries that ask for permission or start a search.
try:
    endpoints.register()
except OSError as error:
    print("No MIDI output available.", error)
else:
    for output in endpointkit.endpoints("midi.out"):
        if output.state != endpointkit.AVAILABLE:
            continue
        endpointkit.select("midi.out", output.id)
        if output.error:
            print(output.label, output.error)
            continue

        # Send a note-on and a note-off for each key, then release the port.
        print("Playing on", output.label)
        port = endpoints.fan_out()
        try:
            for note in SCALE:
                port.write(bytes((0x90, note, 100)))
                time.sleep(NOTE_SECONDS)
                port.write(bytes((0x80, note, 0)))
        finally:
            endpointkit.select("midi.out", None)
        break
    else:
        print("No MIDI output available.")
