# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031

"""`keys`, `keyboard` and `mouse`, fed by ``omnipython.events``, with gamepad and touch standing in for keys."""

from omnipython import events as ev
from omnipython import keys as _k


class Keys:
    """``keys.SPACE``, ``keys.LEFT``, ``keys.A``: the key codes a game compares against.

    Digits are ``keys.K_0`` to ``keys.K_9`` and the number pad is ``keys.KP0`` to ``keys.KP9``.
    """

    def __init__(self):
        for name in dir(_k):
            if not name.startswith("K_") or name.startswith("KMOD"):
                continue
            code = getattr(_k, name)
            if not isinstance(code, int):
                continue
            tail = name[2:]
            if len(tail) == 1 and tail.isalpha():
                tail = tail.upper()
            elif tail.startswith("KP_") and tail[3:].isdigit():
                tail = "KP" + tail[3:]
            elif tail.isdigit():
                tail = name
            else:
                tail = tail.upper()
            setattr(self, tail, code)

    def name_of(self, code):
        """Return the name of a key code, or None."""
        for name in dir(self):
            if not name.startswith("_") and getattr(self, name, None) == code and not callable(getattr(self, name)):
                return name
        return None


keys = Keys()


class Keymods:
    """``keymods.SHIFT``, ``keymods.LCTRL``: the modifier bits a key hook's ``mod`` is tested against.

    Example::

        def on_key_down(key, mod):
            if key == keys.S and mod & keymods.CTRL:
                storage.save()
    """

    def __init__(self):
        for name in dir(_k):
            if name.startswith("KMOD_") and isinstance(getattr(_k, name), int):
                setattr(self, name[5:], getattr(_k, name))
        # Pygame Zero calls the Windows or Command key META.
        for side in ("", "L", "R"):
            if hasattr(self, side + "GUI"):
                setattr(self, side + "META", getattr(self, side + "GUI"))


keymods = Keymods()


class Keyboard:
    """``keyboard.left``, ``keyboard.space`` or ``keyboard[keys.SPACE]``: True while that key is held."""

    def __init__(self):
        self._held = set()

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        code = getattr(keys, name.upper(), None)
        if code is None:
            code = getattr(keys, name, None)
        if code is None:
            raise AttributeError("keyboard has no key %r" % name)
        return code in self._held

    def __getitem__(self, code):
        return code in self._held

    def press(self, code):
        """Mark a key held."""
        self._held.add(code)

    def release(self, code):
        """Mark a key let go."""
        self._held.discard(code)

    def clear(self):
        """Let every key go."""
        self._held.clear()


class Mouse:
    """The button numbers a game compares ``on_mouse_down``'s ``button`` against."""

    LEFT = 1
    MIDDLE = 2
    RIGHT = 3
    WHEEL_UP = 4
    WHEEL_DOWN = 5


keyboard = Keyboard()
mouse = Mouse()

_DEADZONE = 0.5


class GamepadMap:
    """Turn joystick events into arrow and space presses.

    Button 0 to 3 are space, the hat and the first stick are the arrows. It reports changes
    only, as ``(code, down)`` pairs, so a held stick makes one press and one release.
    """

    def __init__(self):
        self._state = {}

    def _set(self, code, down, out):
        if self._state.get(code, False) != down:
            self._state[code] = down
            out.append((code, down))

    def feed(self, event):
        """Return the ``(code, down)`` changes an event causes; empty for other events."""
        out = []
        kind = event.type
        if kind == ev.JOYBUTTONDOWN or kind == ev.JOYBUTTONUP:
            if event.button <= 3:
                self._set(keys.SPACE, kind == ev.JOYBUTTONDOWN, out)
        elif kind == ev.JOYHATMOTION:
            x, y = event.value
            self._set(keys.LEFT, x < 0, out)
            self._set(keys.RIGHT, x > 0, out)
            self._set(keys.UP, y > 0, out)
            self._set(keys.DOWN, y < 0, out)
        elif kind == ev.JOYAXISMOTION:
            if event.axis == 0:
                self._set(keys.LEFT, event.value < -_DEADZONE, out)
                self._set(keys.RIGHT, event.value > _DEADZONE, out)
            elif event.axis == 1:
                self._set(keys.UP, event.value < -_DEADZONE, out)
                self._set(keys.DOWN, event.value > _DEADZONE, out)
        return out


class TouchMap:
    """Turn touches into arrow and space presses by where they land.

    The screen's left quarter is left, the next quarter is right, and the right half is up
    over space. Only touches count: a mouse click doesn't press a key.
    """

    def __init__(self, width, height):
        self.width = width
        self.height = height
        self._held = {}

    def _zone(self, x, y):
        fx = x / self.width
        if fx < 0.25:
            return keys.LEFT
        if fx < 0.5:
            return keys.RIGHT
        return keys.UP if y / self.height < 0.5 else keys.SPACE

    def feed(self, event):
        """Return the ``(code, down)`` changes an event causes."""
        out = []
        kind = event.type
        if kind == ev.FINGERDOWN or kind == ev.FINGERMOTION:
            x, y = event.pos
            if x <= 1.0 and y <= 1.0:
                x, y = x * self.width, y * self.height
            code = self._zone(x, y)
            old = self._held.get(event.finger_id)
            if old != code:
                if old is not None:
                    out.append((old, False))
                self._held[event.finger_id] = code
                out.append((code, True))
        elif kind == ev.FINGERUP:
            old = self._held.pop(event.finger_id, None)
            if old is not None:
                out.append((old, False))
        elif kind in (ev.MOUSEBUTTONDOWN, ev.MOUSEBUTTONUP, ev.MOUSEMOTION) and getattr(event, "touch", False):
            fid = "mouse"
            if kind == ev.MOUSEBUTTONUP:
                old = self._held.pop(fid, None)
                if old is not None:
                    out.append((old, False))
            elif kind == ev.MOUSEBUTTONDOWN or fid in self._held:
                code = self._zone(event.pos[0], event.pos[1])
                old = self._held.get(fid)
                if old != code:
                    if old is not None:
                        out.append((old, False))
                    self._held[fid] = code
                    out.append((code, True))
        return out
