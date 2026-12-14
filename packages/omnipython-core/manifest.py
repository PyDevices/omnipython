# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze omnipython-core into your firmware."""

metadata(
    description="Shared events, keys, orientation, backends and sockets.",
    version="0.9.1rc7",
)

# Backend lookup can use boarddev if installed. CircuitPython supplies its own wifi.
# omnipython/__init__.py holds only its docstring and ships in the omnipython package.

package(
    "omnipython",
    files=("backends.py", "events.py", "keys.py", "orientation.py", "sockets.py"),
    base_path="../../lib",
)
