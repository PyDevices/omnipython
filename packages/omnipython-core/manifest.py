# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze omnipython-core into your firmware."""

metadata(
    description="Shared events, keys, orientation, backends and sockets.",
    version="0.0.0",
)

# Backend lookup can use boarddev if installed. CircuitPython supplies its own wifi.
# omnipython/__init__.py holds only its docstring and ships in the omnipython package.

module("backends.py", base_path="../../lib")
module("inputevents.py", base_path="../../lib")
module("keycodes.py", base_path="../../lib")
module("orientation.py", base_path="../../lib")
module("netsockets.py", base_path="../../lib")
