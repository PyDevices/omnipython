# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# manifest.py runs inside mpy-tool's freezer, which supplies these names.
# ruff: noqa: F821

"""Freeze the Pygame Zero and pygame stand-ins into your firmware."""

metadata(
    description="Import pgzrun, pgzero and a small slice of pygame on a board and run Pygame Zero games.",
    version="0.0.0",
    license="MIT",
)

options.defaults(opt=None)
require("gamekit", opt=options.opt)

package(
    "pgzero",
    files=("__init__.py",),
    opt=options.opt,
)
package(
    "pygame",
    files=("__init__.py",),
    opt=options.opt,
)
module("pgzrun.py", opt=options.opt)
module("enum.py", opt=options.opt)
