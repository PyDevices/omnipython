# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031

"""`keys`, `keyboard` and `mouse`, fed by ``inputevents``, with gamepad and touch standing in for keys."""

import inputevents as ev
import keycodes as _k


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
    """Turn joystick events into key presses.

    By default buttons 0 to 3 press Space. Pass a dict of button numbers to key codes
    to replace those bindings. The hats and first stick press the arrow keys.
    A key stays down until every pad control holding it has been released.
    """

    def __init__(self, buttons=None):
        self._buttons = dict(buttons) if buttons is not None else dict.fromkeys(range(4), keys.SPACE)
        self._state = {}

    def _set(self, code, source, down, out):
        held = self._state.get(code)
        if down:
            if held is not None:
                held.add(source)
                return
            self._state[code] = {source}
            out.append((code, down))
        elif held is not None:
            held.discard(source)
            if not held:
                del self._state[code]
                out.append((code, down))

    def drop(self, instance_id):
        """Forget a disconnected pad and return the resulting ``(code, False)`` pairs."""
        out = []
        for code, held in list(self._state.items()):
            for source in tuple(held):
                if source[0] == instance_id:
                    self._set(code, source, False, out)
        return out

    def feed(self, event):
        """Return the ``(code, down)`` changes an event causes; empty for other events."""
        out = []
        kind = event.type
        if kind == ev.JOYBUTTONDOWN or kind == ev.JOYBUTTONUP:
            if event.button in self._buttons:
                source = (event.instance_id, ev.JOYBUTTONDOWN, event.button)
                self._set(self._buttons[event.button], source, kind == ev.JOYBUTTONDOWN, out)
        elif kind == ev.JOYHATMOTION:
            source = (event.instance_id, kind, event.hat)
            x, y = event.value
            self._set(keys.LEFT, source, x < 0, out)
            self._set(keys.RIGHT, source, x > 0, out)
            self._set(keys.UP, source, y > 0, out)
            self._set(keys.DOWN, source, y < 0, out)
        elif kind == ev.JOYAXISMOTION:
            source = (event.instance_id, kind, event.axis)
            if event.axis == 0:
                self._set(keys.LEFT, source, event.value < -_DEADZONE, out)
                self._set(keys.RIGHT, source, event.value > _DEADZONE, out)
            elif event.axis == 1:
                self._set(keys.UP, source, event.value < -_DEADZONE, out)
                self._set(keys.DOWN, source, event.value > _DEADZONE, out)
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


class _PanelTouch:
    """Turn a board's primary touch into mouse events in display pixels."""

    def __init__(self, read, display, rotation_table):
        self._read = read
        self._display = display
        self._rotation_table = rotation_table or (0b000, 0b101, 0b110, 0b011)
        if len(self._rotation_table) != 4:
            raise ValueError("touch_rotation_table must have exactly 4 items")
        self._pos = None

    def _map_point(self, sample):
        # Match appdev.devices.Touch: select the first contact, swap axes, then reflect.
        point = sample if isinstance(sample[0], int) else sample[0]
        x, y = int(point[0]), int(point[1])
        rotation = getattr(self._display, "rotation", 0) % 360
        mask = self._rotation_table[rotation // 90]
        if mask & 0b001:
            x, y = y, x
        if mask & 0b010:
            x = self._display.width - x - 1
        if mask & 0b100:
            y = self._display.height - y - 1
        return (x, y)

    def __call__(self):
        try:
            sample = self._read()
        except OSError:
            # Keep the current press through a failed panel read.
            return None
        pos = self._map_point(sample) if sample else None
        old = self._pos
        if pos == old:
            return None
        self._pos = pos
        if old is None:
            return [ev.Button(ev.MOUSEBUTTONDOWN, pos, Mouse.LEFT, True, None)]
        if pos is None:
            return [ev.Button(ev.MOUSEBUTTONUP, old, Mouse.LEFT, True, None)]
        return [ev.Motion(ev.MOUSEMOTION, pos, (pos[0] - old[0], pos[1] - old[1]), (1, 0, 0), True, None)]
