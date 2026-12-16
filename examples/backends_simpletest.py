# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""List the display backends in the order OmniPython tries them.

Importing displaydev.auto registers the built-in display drivers.
Compare the full list with the candidates for this platform.

Needs: OmniPython with displaydev.

Run it:

    python backends_simpletest.py

Tested on: Unix MicroPython 1.30.0-preview.395, Unix CircuitPython 11.0.0
and CPython 3.12.3.
"""

import displaydev.auto
from omnipython import backends

# Each candidate names the factory that would open the display.
print("Registered:", backends.names("display"))
for name, factory, _builtin in backends.candidates("display"):
    print(name, factory)
