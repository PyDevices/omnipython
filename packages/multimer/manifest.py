# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze multimer into your firmware."""

metadata(
    description="Portable timers and scheduling.",
    version="0.0.0",
)

package(
    "multimer",
    files=(
        "__init__.py",
        "_asyncio_loader.py",
        "_background_host.py",
        "_background_mp.py",
        "_dispatch.py",
        "_hostloop.py",
        "_mpasyncio.py",
        "_repl.py",
        "_src_asyncio.py",
        "_src_machine.py",
        "_src_none.py",
        "_ticks.py",
    ),
    base_path="../../lib",
)
