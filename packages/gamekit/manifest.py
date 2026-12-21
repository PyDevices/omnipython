# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# manifest.py runs inside mpy-tool's freezer, which supplies these names.
# ruff: noqa: F821

"""Freeze the gamekit game engine into your firmware."""

metadata(
    description="A small game engine in the shape of Pygame Zero: write draw() and update(), get a game.",
    version="0.0.0",
    license="MIT",
)

options.defaults(opt=None)
require("omnipython-core", opt=options.opt)
# pygraphics is built into OmniPython firmware (not in omnipython-lib), like vtterm.

package(
    "gamekit",
    files=(
        "__init__.py", "actor.py", "animation.py", "art.py", "audio.py",
        "canvas.py", "clock.py", "colors.py", "hooks.py", "inputs.py",
        "rect.py", "resources.py", "runner.py", "screen.py", "storage.py",
        "text.py",
    ),
    opt=options.opt,
)
