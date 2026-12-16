# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Play a scale on a MIDI synth with adafruit_midi and midiports.

midiports opens MIDI ports, and Adafruit's adafruit_midi speaks MIDI over
them, the same as on CircuitPython. This plays a C major scale on the first
MIDI output it finds. On Windows that is the synth built into Windows, so
you hear it from the computer's speakers. If no output is available, it
says so and stops.

Needs: midiports, endpointkit and adafruit_midi (mip installs them), and a
MIDI output. In a browser, allow MIDI access first.

Run it:

    python midiports_simpletest.py

Tested on: CPython 3.14 on Windows, playing on Microsoft GS Wavetable
Synth; Unix MicroPython 1.30.0-preview.395, Unix CircuitPython 11.0.0 and
CPython 3.12.3 without a MIDI output.
"""

import time

import adafruit_midi
import endpointkit
from adafruit_midi.note_off import NoteOff
from adafruit_midi.note_on import NoteOn
from midiports import endpoints

# Change these to match your setup.
SCALE = (60, 62, 64, 65, 67, 69, 71, 72)  # C major, as MIDI note numbers
NOTE_SECONDS = 0.25


def first_output():
    """Select the first MIDI output that opens, and return its label."""
    for output in endpointkit.endpoints("midi.out"):
        # Skip entries that ask for permission or start a search.
        if output.state != endpointkit.AVAILABLE:
            continue
        endpointkit.select("midi.out", output.id)
        if output.error:
            print(output.label, output.error)
            continue
        return output.label
    return None


try:
    endpoints.register()
except OSError as error:
    label = None
    print("No MIDI output available.", error)
else:
    label = first_output()
    if label is None:
        print("No MIDI output available.")

if label is not None:
    print("Playing on", label)
    midi = adafruit_midi.MIDI(midi_out=endpoints.fan_out(), out_channel=0)
    try:
        # Play each note: press it, hold it, let it go.
        for note in SCALE:
            print("Note", note)
            midi.send(NoteOn(note, 100))
            time.sleep(NOTE_SECONDS)
            midi.send(NoteOff(note, 0))
    finally:
        endpointkit.select("midi.out", None)
    print("Done")
