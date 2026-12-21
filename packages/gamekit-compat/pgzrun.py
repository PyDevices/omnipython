# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Let a Pygame Zero script that says `import pgzrun` run on gamekit."""

import gamekit

globals()["__version__"] = gamekit.PGZERO_VERSION


def go():
    """Start the game loop for the script that called this."""
    return gamekit.go()
