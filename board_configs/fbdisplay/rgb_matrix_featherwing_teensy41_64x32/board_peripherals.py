# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Lazy constructors for Teensy 4.1 RGB matrix wing. PERIPHERALS = lazy roles only."""
import boarddev
import sys

PERIPHERALS = frozenset()
STATUS_LIGHT = boarddev.status_light({"kind": "led", "pin": "LED"})


def load_peripherals(ns):
    boarddev.bind_lazy(ns, sys.modules[__name__])
