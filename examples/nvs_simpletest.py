# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Save and read a persistent integer.

Writes a 32-bit integer to non-volatile storage, commits it, and reads it back.
Success looks like "Saved count: 42", which persists across resets.

Needs: Use firmware with writable nonvolatile storage or a writable filesystem.

Run it:

    mpremote run nvs_simpletest.py

Tested on: Waveshare ESP32-S3-Touch-LCD-4.3 (MicroPython and CircuitPython 11.0.0).
"""

import nvs

# Change these to match your setup.
NAMESPACE = "example"

# Save a value and read it back.
store = nvs.NVS(NAMESPACE)
store.set_i32("count", 42)
store.commit()
print("Saved count: %d" % store.get_i32("count"))
