# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Run with ``-m``: does a program end cleanly with a periodic timer running?

Arguments: the ``lib`` directory to test. The timer ticks every millisecond,
so it is due again while the interpreter shuts down.
"""

import sys
import time

sys.path.insert(0, sys.argv[1])

import multimer  # noqa: E402

timer = multimer.Timer(-1)
timer.init(period=1, callback=lambda _t: None)
time.sleep(0.1)
print("body done")
