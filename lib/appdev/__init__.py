# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""appdev — application coordinator and event loop for every Python.

Quick start::

    import board_config
    import appdev
    from omnipython import events

    app = appdev.App(board_config)

    @app.on(events.KEYDOWN)
    def on_key(e):
        print("Key pressed:", e.key)

    @app.every(1000)
    def heartbeat(timer=None):
        print("Heartbeat")

    app.run()
"""

from .app import (
    DEFAULT_REFRESH_MS,
    App,
    load_board_config,
)
from .devices import (
    ENCODER,
    HOST,
    JOYSTICK,
    KEYPAD,
    MOUSE,
    POINTER,
    Device,
    Encoder,
    HostEvents,
    Joystick,
    JoyMap,
    Keyboard,
    Keypad,
    Mouse,
    Touch,
    TouchGrid,
)

__all__ = [
    "DEFAULT_REFRESH_MS",
    "ENCODER",
    "HOST",
    "JOYSTICK",
    "KEYPAD",
    "MOUSE",
    "POINTER",
    "App",
    "load_board_config",
    "Device",
    "Encoder",
    "HostEvents",
    "JoyMap",
    "Joystick",
    "Keyboard",
    "Keypad",
    "Mouse",
    "Touch",
    "TouchGrid",
]
