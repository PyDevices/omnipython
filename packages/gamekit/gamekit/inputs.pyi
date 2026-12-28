# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
from _typeshed import Incomplete

class Keys:
    """``keys.SPACE``, ``keys.LEFT``, ``keys.A``: the key codes a game compares against.

    Digits are ``keys.K_0`` to ``keys.K_9`` and the number pad is ``keys.KP0`` to ``keys.KP9``.
    """
    def __init__(self) -> None: ...
    def name_of(self, code):
        """Return the name of a key code, or None."""

keys: Incomplete

class Keymods:
    """``keymods.SHIFT``, ``keymods.LCTRL``: the modifier bits a key hook's ``mod`` is tested against.

    Example::

        def on_key_down(key, mod):
            if key == keys.S and mod & keymods.CTRL:
                storage.save()
    """
    def __init__(self) -> None: ...

keymods: Incomplete

class Keyboard:
    """``keyboard.left``, ``keyboard.space`` or ``keyboard[keys.SPACE]``: True while that key is held."""
    def __init__(self) -> None: ...
    def __getattr__(self, name): ...
    def __getitem__(self, code): ...
    def press(self, code) -> None:
        """Mark a key held."""
    def release(self, code) -> None:
        """Mark a key let go."""
    def clear(self) -> None:
        """Let every key go."""

class Mouse:
    """The button numbers a game compares ``on_mouse_down``'s ``button`` against."""
    LEFT: int
    MIDDLE: int
    RIGHT: int
    WHEEL_UP: int
    WHEEL_DOWN: int

keyboard: Incomplete
mouse: Incomplete

class GamepadMap:
    """Turn joystick events into key presses.

    By default buttons 0 to 3 press Space. Pass a dict of button numbers to key codes
    to replace those bindings. The hats and first stick press the arrow keys.
    A key stays down until every pad control holding it has been released.
    """
    def __init__(self, buttons: dict[int, int] | None = None) -> None: ...
    def drop(self, instance_id: int) -> list[tuple[int, bool]]:
        """Forget a disconnected pad and return the resulting ``(code, False)`` pairs."""
    def feed(self, event) -> list[tuple[int, bool]]:
        """Return the ``(code, down)`` changes an event causes; empty for other events."""

class TouchMap:
    """Turn touches into arrow and space presses by where they land.

    The screen's left quarter is left, the next quarter is right, and the right half is up
    over space. Only touches count: a mouse click doesn't press a key.
    """
    width: Incomplete
    height: Incomplete
    def __init__(self, width, height) -> None: ...
    def feed(self, event):
        """Return the ``(code, down)`` changes an event causes."""
