# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Device adapters and input mappers for appdev."""

import boarddev

import inputevents
import keycodes

try:
    from micropython import const
except ImportError:

    def const(x):
        return x


HOST = const(0x01)
POINTER = const(0x02)
ENCODER = const(0x03)
KEYPAD = const(0x04)
JOYSTICK = const(0x05)
MOUSE = const(0x06)

_DEFAULT_TOUCH_ROTATION_TABLE = (0b000, 0b101, 0b110, 0b011)

SWAP_XY = const(0b001)
REVERSE_X = const(0b010)
REVERSE_Y = const(0b100)


def _key_name(key):
    """Human-readable name for a key code (never assume chr-safe)."""
    name = keycodes.keyname(key)
    if name != "Unknown":
        return name
    if isinstance(key, int) and 32 <= key <= 126:
        return chr(key)
    return "0x%x" % key if isinstance(key, int) else str(key)


def _normalize_points(sample):
    """Coerce a touch_read sample to a tuple of (x, y[, ...]) points."""
    if not sample:
        return ()
    first = sample[0]
    if isinstance(first, int):
        return (tuple(sample),)
    return tuple(tuple(p) for p in sample)


class Device:
    """Base class for hardware input device adapters."""

    type = 0

    def __init__(self):
        self.app = None
        self.user_data = None
        self._callbacks = []

    def subscribe(self, callback, event_types=None):
        if not callable(callback):
            raise ValueError("callback must be callable")
        item = (callback, event_types)
        if item not in self._callbacks:
            self._callbacks.append(item)

    def unsubscribe(self, callback, event_types=None):
        self._callbacks = [item for item in self._callbacks if item[0] is not callback]

    def _notify_callbacks(self, eventlist, *args):
        if not self._callbacks or not eventlist:
            return
        for event in eventlist:
            for cb, event_types in tuple(self._callbacks):
                if event_types is None or event.type in event_types:
                    cb(event, *args)


class Touch(Device):
    """Touchscreen adapter mapped to MOUSEMOTION and MOUSEBUTTONDOWN/UP events.

    The first contact drives the mouse events. A panel that reports several
    fingers (*fingers* above 1) also sends FINGERDOWN, FINGERMOTION and
    FINGERUP for every contact, each with the id the chip gives it, and its
    mouse events are marked ``touch`` so a listener following the fingers can
    leave them out.

    Args:
        read: the board's ``touch_read``, returning ``()`` when up, else a
            sequence of ``(x, y[, size, id])`` contacts in panel coordinates.
        display: the display the panel covers.
        rotation_table: four rotation masks for the panel's coordinates.
        fingers: how many fingers the panel reports at once (the board
            config's ``touch_fingers``); 1 sends the mouse events alone.
    """

    type = POINTER

    def __init__(self, read, display=None, rotation_table=None, fingers=1):
        super().__init__()
        if not callable(read):
            raise TypeError("read must be callable")
        if display is None:
            raise ValueError("Touch requires display=")
        self._read = read
        self._display = display
        self._rotation_table = rotation_table or _DEFAULT_TOUCH_ROTATION_TABLE
        if len(self._rotation_table) != 4:
            raise ValueError("rotation_table must have exactly 4 items")
        self._state = None
        self.rotation = getattr(display, "rotation", 0)
        display.touch_device = self
        self._inject_q = []
        self.points = ()
        self.fingers = int(fingers or 1)
        self._touch = self.fingers > 1
        self._down = {}  # finger id -> (x, y), while it touches

    @property
    def rotation(self):
        return self._rotation

    @rotation.setter
    def rotation(self, value):
        self._rotation = value % 360
        self._mask = self._rotation_table[self._rotation // 90]

    def inject_clear(self):
        """Drop pending synthetic samples."""
        self._inject_q.clear()

    def inject_point(self, xy):
        """Queue one sample: (x, y) display coords, or None for release."""
        self._inject_q.append(xy)

    def inject_points(self, points):
        """Queue one sample of several contacts, in display coords.

        Args:
            points: ``((x, y[, size, id]), ...)``, or ``()`` to lift them all.
        """
        self._inject_q.append(tuple(tuple(p) for p in points) or None)

    def inject_tap(self, x, y, hold_frames=1):
        """Queue a press and release at display coordinates."""
        pt = (int(x), int(y))
        self._inject_q.append(pt)
        for _ in range(max(1, int(hold_frames)) - 1):
            self._inject_q.append(pt)
        self._inject_q.append(None)

    def _map_point(self, point):
        x = int(point[0])
        y = int(point[1])
        if self._mask & SWAP_XY:
            x, y = y, x
        if self._mask & REVERSE_X:
            x = self._display.width - x - 1
        if self._mask & REVERSE_Y:
            y = self._display.height - y - 1
        if len(point) > 2:
            return (x, y) + tuple(point[2:])
        return (x, y)

    def _emit_primary(self, x, y):
        last_pos = self._state
        self._state = (x, y)
        if last_pos is not None:
            last_x, last_y = last_pos
            return inputevents.Motion(
                inputevents.MOUSEMOTION,
                self._state,
                (x - last_x, y - last_y),
                (1, 0, 0),
                self._touch,
                None,
            )
        return inputevents.Button(inputevents.MOUSEBUTTONDOWN, self._state, 1, self._touch, None)

    def _emit_up(self):
        if self._state is not None:
            last_pos = self._state
            self._state = None
            return inputevents.Button(inputevents.MOUSEBUTTONUP, last_pos, 1, self._touch, None)
        return None

    def _finger_events(self, points):
        """FINGER* events for what changed since the last sample.

        A contact's id is its fourth field, as the chip numbers it, or its
        place in the sample when the driver gives none.
        """
        was = self._down
        now = {}
        ids = []
        for i, p in enumerate(points):
            fid = p[3] if len(p) > 3 else i
            now[fid] = (int(p[0]), int(p[1]))
            ids.append(fid)
        evs = []
        for fid in was:
            if fid not in now:
                evs.append(inputevents.Finger(inputevents.FINGERUP, was[fid], fid, None))
        for fid in ids:
            pos = now[fid]
            old = was.get(fid)
            if old is None:
                evs.append(inputevents.Finger(inputevents.FINGERDOWN, pos, fid, None))
            elif old != pos:
                evs.append(inputevents.Finger(inputevents.FINGERMOTION, pos, fid, None))
        self._down = now
        return evs

    def poll(self, *args):
        if self._inject_q:
            sample = self._inject_q.pop(0)
            if sample is None:
                mapped = ()
            elif isinstance(sample[0], int):
                mapped = ((int(sample[0]), int(sample[1])),)
            else:
                mapped = sample
        else:
            try:
                raw = self._read()
            except OSError:
                return []
            mapped = tuple(self._map_point(p) for p in _normalize_points(raw))
        self.points = mapped
        if self._touch and (mapped or self._down):
            evs = self._finger_events(mapped)
        else:
            evs = []
        if mapped:
            ev = self._emit_primary(int(mapped[0][0]), int(mapped[0][1]))
        else:
            ev = self._emit_up()
        if ev:
            evs.append(ev)
        self._notify_callbacks(evs, *args)
        return evs


class Keypad(Device):
    """Keypad/keyboard adapter mapped to KEYDOWN and KEYUP events."""

    type = KEYPAD

    def __init__(self, read):
        super().__init__()
        if not callable(read):
            raise TypeError("read must be callable")
        self._read = read
        self._state = set()

    def poll(self, *args):
        pressed_keys = set(self._read() or ())
        eventlist = []
        released = self._state - pressed_keys
        if released:
            for key in released:
                self._state.remove(key)
                eventlist.append(inputevents.Key(inputevents.KEYUP, _key_name(key), key, 0, 0, None))
        pressed = pressed_keys - self._state
        if pressed:
            for key in pressed:
                self._state.add(key)
                eventlist.append(inputevents.Key(inputevents.KEYDOWN, _key_name(key), key, 0, 0, None))
        self._notify_callbacks(eventlist, *args)
        return eventlist


# A HID report's button bits (bit 0 left, 1 right, 2 middle) as the button
# numbers events use (1 left, 2 middle, 3 right).
_HID_BUTTONS = ((0x01, 1), (0x04, 2), (0x02, 3))


class Mouse(Device):
    """A mouse, trackball or touchpad, moving a position over the display.

    It keeps a position clamped to the display, starting in the middle, and
    moves it by what each report says. It posts the events a touch does,
    ``MOUSEMOTION`` and ``MOUSEBUTTONDOWN``/``UP``, with ``touch`` False, plus
    ``MOUSEWHEEL`` for the wheel. Buttons are numbered as events number them:
    1 left, 2 middle, 3 right.

    Reports come from *read*, called on each poll, and from `feed`. A poll
    with arguments is LVGL's read, which takes one event at a time:
    `has_pending` then says more are waiting. A poll without them returns
    every event, as an `App` wants.

    Args:
        display: the display the position is kept on.
        read: called with no arguments on each poll, returning a list of
            ``(buttons, dx, dy, wheel)`` reports (*buttons* is a HID report's
            bit mask: 1 left, 2 right, 4 middle), or None.
    """

    type = MOUSE

    def __init__(self, display, read=None):
        super().__init__()
        if display is None:
            raise ValueError("Mouse requires display=")
        if read is not None and not callable(read):
            raise TypeError("read must be callable")
        self._display = display
        self._read = read
        self.x = display.width // 2
        self.y = display.height // 2
        #: The buttons held, as a HID report's bit mask.
        self.buttons = 0
        self._reports = []
        self._fifo = []

    @property
    def has_pending(self):
        """Whether events are waiting after a one-event poll."""
        return bool(self._fifo)

    def feed(self, buttons, dx=0, dy=0, wheel=0):
        """Queue one report: the buttons held (HID bits), the motion and the wheel's turn."""
        self._reports.append((buttons, dx, dy, wheel))

    def _events(self, report):
        buttons, dx, dy, wheel = report
        out = []
        if dx or dy:
            d = self._display
            x = max(0, min(d.width - 1, self.x + int(dx)))
            y = max(0, min(d.height - 1, self.y + int(dy)))
            if x != self.x or y != self.y:
                held = (buttons & 1, (buttons >> 2) & 1, (buttons >> 1) & 1)
                out.append(inputevents.Motion(inputevents.MOUSEMOTION, (x, y), (x - self.x, y - self.y), held, False, None))
                self.x, self.y = x, y
        changed = buttons ^ self.buttons
        self.buttons = buttons
        for bit, number in _HID_BUTTONS:
            if changed & bit:
                kind = inputevents.MOUSEBUTTONDOWN if buttons & bit else inputevents.MOUSEBUTTONUP
                out.append(inputevents.Button(kind, (self.x, self.y), number, False, None))
        if wheel:
            out.append(inputevents.Wheel(inputevents.MOUSEWHEEL, False, 0, int(wheel), 0.0, float(wheel), False, None))
        return out

    def poll(self, *args):
        if not self._fifo:
            if self._read is not None:
                got = self._read()
                if got:
                    self._reports.extend(got)
            for report in self._reports:
                self._fifo.extend(self._events(report))
            self._reports = []
        if args:
            evs = [self._fifo.pop(0)] if self._fifo else []
        else:
            evs, self._fifo = self._fifo, []
        self._notify_callbacks(evs, *args)
        return evs


class Keyboard(Device):
    """A keyboard, posting ``KEYDOWN`` and ``KEYUP`` with key codes and modifiers.

    It is a `KEYPAD`, so LVGL takes it as a keypad and `App` posts its keys.
    Keys come as ``inputevents.Key`` records, from *read* on each poll and from
    `feed`; `feed_hid` takes a HID keyboard usage and modifier byte instead.
    Caps Lock is kept here, across every source: it adds ``KMOD_CAPS`` to
    the keys that follow, and *on_caps* hears it change, to light a
    keyboard's LED.

    A poll with arguments (LVGL's read) returns one event, like `Mouse`.

    Args:
        read: called with no arguments on each poll, returning a list of
            ``inputevents.Key``, or None.
        on_caps: called with True or False when Caps Lock turns on or off.
    """

    type = KEYPAD

    def __init__(self, read=None, on_caps=None):
        super().__init__()
        if read is not None and not callable(read):
            raise TypeError("read must be callable")
        self._read = read
        self.on_caps = on_caps
        #: Caps Lock is on.
        self.caps = False
        self._keys = []
        self._fifo = []

    @property
    def has_pending(self):
        """Whether events are waiting after a one-event poll."""
        return bool(self._fifo)

    def feed(self, event):
        """Queue one ``inputevents.Key``."""
        self._keys.append(event)

    def feed_hid(self, down, usage, modifiers=0):
        """Queue a HID keyboard key going down (*down* True) or up.

        Args:
            usage: the key's HID usage (``0x04`` is A; ``0xE0`` to ``0xE7`` the modifiers).
            modifiers: the report's modifier byte, after the key changed.
        """
        if 0xE0 <= usage <= 0xE7:
            code = keycodes.HID_MODIFIERS[usage - 0xE0][1]
        else:
            code = keycodes.hid_keycode(usage)
        if code is None:
            return
        kind = inputevents.KEYDOWN if down else inputevents.KEYUP
        self._keys.append(inputevents.Key(kind, keycodes.keyname(code), code, keycodes.hid_modifiers(modifiers), usage, None))

    def _take(self, event):
        if event.key == keycodes.K_CAPSLOCK:
            if event.type == inputevents.KEYDOWN:
                self.caps = not self.caps
                if self.on_caps is not None:
                    self.on_caps(self.caps)
            return
        mod = event.mod & ~keycodes.KMOD_CAPS
        if self.caps:
            mod |= keycodes.KMOD_CAPS
        if mod != event.mod:
            event = inputevents.Key(event.type, event.name, event.key, mod, event.scancode, event.window)
        self._fifo.append(event)

    def poll(self, *args):
        if not self._fifo:
            if self._read is not None:
                got = self._read()
                if got:
                    self._keys.extend(got)
            for event in self._keys:
                self._take(event)
            self._keys = []
        if args:
            evs = [self._fifo.pop(0)] if self._fifo else []
        else:
            evs, self._fifo = self._fifo, []
        self._notify_callbacks(evs, *args)
        return evs


class Encoder(Device):
    """Rotary encoder and button adapter mapped to MOUSEWHEEL and MOUSEBUTTON* events."""

    type = ENCODER

    def __init__(self, read, *, button_read=None, button=2):
        super().__init__()
        if not callable(read):
            raise TypeError("read must be callable")
        if button_read is not None and not callable(button_read):
            raise TypeError("button_read must be callable")
        self._read = read
        self._button_read = button_read
        self._button = button
        self._last_pos = 0
        self._last_pressed = False
        try:
            self._last_pos = self._read() or 0
        except Exception as exc:
            boarddev.log("appdev.devices", "Reading the encoder's initial position failed.", exc, quiet=True)

    def poll(self, *args):
        eventlist = []
        if self._button_read is not None:
            pressed = bool(self._button_read())
            if pressed != self._last_pressed:
                self._last_pressed = pressed
                eventlist.append(
                    inputevents.Button(
                        inputevents.MOUSEBUTTONDOWN if pressed else inputevents.MOUSEBUTTONUP,
                        (0, 0),
                        self._button,
                        False,
                        None,
                    )
                )

        try:
            pos = self._read()
        except Exception:
            pos = self._last_pos
        if pos is not None and pos != self._last_pos:
            steps = pos - self._last_pos
            self._last_pos = pos
            if self._button % 2 == 0:
                eventlist.append(
                    inputevents.Wheel(inputevents.MOUSEWHEEL, False, 0, steps, 0, steps, False, None)
                )
            else:
                eventlist.append(
                    inputevents.Wheel(inputevents.MOUSEWHEEL, False, steps, 0, steps, 0, False, None)
                )
        self._notify_callbacks(eventlist, *args)
        return eventlist


# Pygame's hat y points up. Stick y and the display's y point down.
_HAT = ((0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (-1, 1), (0, 0))
_PAD_AXES = (0x10030, 0x10031, 0x10032, 0x10033, 0x10034, 0x10035, 0x10036,
             0x10037, 0x10038, 0x200BA, 0x200BB, 0x200C4, 0x200C5, 0x200C8)
_FACE_BUTTONS = (1, 2, 3, 4)


class _HidPad:
    def __init__(self, source, instance_id):
        self.source = source
        self.instance_id = instance_id
        self.axes = {}
        self.hats = {}
        self.buttons = set()

    def axis(self, usage, value, out):
        if value is not None and value != self.axes.get(usage) and usage in _PAD_AXES:
            self.axes[usage] = value
            out.append(inputevents.JoyAxisMotion(
                inputevents.JOYAXISMOTION, self.instance_id, _PAD_AXES.index(usage), value))

    def hat(self, index, direction, out):
        if self.hats.get(index) != direction:
            self.hats[index] = direction
            out.append(inputevents.JoyHatMotion(
                inputevents.JOYHATMOTION, self.instance_id, index, _HAT[direction]))

    def button(self, number, down, out):
        if down:
            self.buttons.add(number)
            out.append(inputevents.JoyButtonDown(inputevents.JOYBUTTONDOWN, self.instance_id, number - 1))
        else:
            self.buttons.discard(number)
            out.append(inputevents.JoyButtonUp(inputevents.JOYBUTTONUP, self.instance_id, number - 1))

    def snapshot(self, out):
        for usage, value in self.source.axes.items():
            self.axis(usage, value, out)
        for index, direction in self.source.hats.items():
            self.hat(index, direction, out)
        for number in self.buttons - self.source.buttons:
            self.button(number, False, out)
        for number in self.source.buttons - self.buttons:
            self.button(number, True, out)

    def pointer(self):
        direction = self.hats.get(0, -1)
        if direction != -1:
            x, y = _HAT[direction]
            return x, -y
        x = self.axes.get(_PAD_AXES[0], 0)
        y = self.axes.get(_PAD_AXES[1], 0)
        return x if abs(x) >= 0.25 else 0, y if abs(y) >= 0.25 else 0

    def clicking(self):
        return any(number in self.buttons for number in _FACE_BUTTONS)


class Joystick(Device):
    """Joystick adapter mapped to SDL Joy* events."""

    type = JOYSTICK

    def __init__(self, joystick_driver, *, emulate_digital=None, digital_threshold=0.5):
        super().__init__()
        self.driver = joystick_driver
        self.emulate_digital = emulate_digital
        self.digital_threshold = float(digital_threshold)
        self._state = [
            [0] * self.driver.get_numaxes(),
            [False] * self.driver.get_numbuttons(),
            [(0, 0)] * self.driver.get_numhats(),
            [(0, 0)] * self.driver.get_numballs(),
        ]
        if self.emulate_digital:
            self._state.append([(0, 0)] * len(self.emulate_digital))

    def _emulate(self, value):
        return (
            -1 if value < -self.digital_threshold else 1 if value > self.digital_threshold else 0
        )

    def poll(self, *args):
        eventlist = []
        new_state = [
            [self.driver.get_axis(i) for i in range(self.driver.get_numaxes())],
            [self.driver.get_button(i) for i in range(self.driver.get_numbuttons())],
            [self.driver.get_hat(i) for i in range(self.driver.get_numhats())],
            [self.driver.get_ball(i) for i in range(self.driver.get_numballs())],
        ]
        instance_id = self.driver.get_instance_id()

        for i, (old, new) in enumerate(zip(self._state[0], new_state[0])):
            if old != new:
                eventlist.append(inputevents.JoyAxisMotion(inputevents.JOYAXISMOTION, instance_id, i, new))

        for i, (old, new) in enumerate(zip(self._state[1], new_state[1])):
            if old != new:
                eventlist.append(
                    inputevents.JoyButtonDown(inputevents.JOYBUTTONDOWN, instance_id, i)
                    if new
                    else inputevents.JoyButtonUp(inputevents.JOYBUTTONUP, instance_id, i)
                )

        for i, (old, new) in enumerate(zip(self._state[2], new_state[2])):
            if old != new:
                eventlist.append(inputevents.JoyHatMotion(inputevents.JOYHATMOTION, instance_id, i, new))

        for i, (old, new) in enumerate(zip(self._state[3], new_state[3])):
            if old != new:
                eventlist.append(inputevents.JoyBallMotion(inputevents.JOYBALLMOTION, instance_id, i, new))

        if self.emulate_digital:
            axes = new_state[0]
            emulated = [
                (self._emulate(axes[x]), self._emulate(axes[y])) for x, y in self.emulate_digital
            ]
            new_state.append(emulated)
            for i, (old, new) in enumerate(zip(self._state[4], emulated)):
                if old != new:
                    eventlist.append(
                        inputevents.JoyHatMotion(
                            inputevents.JOYHATMOTION,
                            instance_id,
                            i + self.driver.get_numhats(),
                            new,
                        )
                    )

        self._state = new_state
        self._notify_callbacks(eventlist, *args)
        return eventlist


class HostEvents(Device):
    """Host event pump adapter for SDL2/PyGame and OS events."""

    type = HOST

    def __init__(self, host_read, display=None, event_filter=None):
        super().__init__()
        if not callable(host_read):
            raise TypeError("host_read must be callable")
        self._read = host_read
        self._display = display
        self._filter = event_filter or inputevents.filter
        self.scale = getattr(display, "touch_scale", 1) if display is not None else 1
        self._quit_chord_ok = hasattr(display, "quit_chord")

    def _touch_scale_for(self, window_id):
        panel = self._display
        if window_id is not None and self.app is not None:
            for candidate in self.app.displays:
                if getattr(candidate, "_window_id", None) == window_id:
                    panel = candidate
                    break
        scale = getattr(panel, "touch_scale", None) if panel is not None else None
        if scale is None:
            return self.scale
        self.scale = scale
        return scale

    def poll(self, *args):
        raw = self._read()
        if not raw:
            return []
        eventlist = []
        quit_chord = getattr(self._display, "quit_chord", None) if self._quit_chord_ok else None
        chord_key = quit_chord[0] if quit_chord else None

        for event in raw:
            if event.type == inputevents.KEYDOWN:
                if keycodes.chord_matches(quit_chord, event.key, event.mod):
                    event = inputevents.Quit(inputevents.QUIT)
            elif event.type == inputevents.KEYUP and quit_chord and event.key == chord_key:
                continue

            if event.type in self._filter:
                if event.type in (
                    inputevents.MOUSEMOTION,
                    inputevents.MOUSEBUTTONDOWN,
                    inputevents.MOUSEBUTTONUP,
                ):
                    scale = self._touch_scale_for(getattr(event, "window", None))
                    if scale and scale != 1:
                        pos = (int(event.pos[0] // scale), int(event.pos[1] // scale))
                        if event.type == inputevents.MOUSEMOTION:
                            rel = (int(event.rel[0] // scale), int(event.rel[1] // scale))
                            event = inputevents.Motion(
                                event.type,
                                pos,
                                rel,
                                event.buttons,
                                event.touch,
                                event.window,
                            )
                        else:
                            event = inputevents.Button(
                                event.type,
                                pos,
                                event.button,
                                event.touch,
                                event.window,
                            )
                eventlist.append(event)
        self._notify_callbacks(eventlist, *args)
        return eventlist


class TouchGrid:
    """Maps a screen rectangle into a grid of app key IDs."""

    def __init__(
        self,
        app,
        x,
        y,
        w,
        h,
        cols=3,
        rows=3,
        keys=None,
        translate=None,
        on_press=None,
        on_release=None,
    ):
        self._app = app
        self._keys = keys if keys else list(range(cols * rows))
        self._on_press = on_press
        self._on_release = on_release
        self.x = x
        self.y = y
        self.w = w
        self.h = h
        self.cols = cols
        self.rows = rows
        self.key_width = w / cols
        self.key_height = h / rows
        self._translate = translate or (lambda point: point)
        self._state = dict.fromkeys(self._keys, False)
        self._clicks = []
        self._app.on(
            [inputevents.MOUSEBUTTONDOWN, inputevents.MOUSEBUTTONUP, inputevents.KEYDOWN, inputevents.KEYUP],
            self._handle_event,
        )

    def _handle_event(self, event):
        if event.type in (inputevents.MOUSEBUTTONDOWN, inputevents.MOUSEBUTTONUP) and getattr(event, "button", 0) == 1:
            x, y = self._translate(event.pos)
            if x < self.x or x > self.x + self.w or y < self.y or y > self.y + self.h:
                return
            col = int((x - self.x) / self.key_width)
            row = int((y - self.y) / self.key_height)
            try:
                key = self._keys[row * self.cols + col]
                pressed = event.type == inputevents.MOUSEBUTTONDOWN
                if pressed:
                    self._clicks.append(key)
                self._state[key] = pressed
                cb = self._on_press if pressed else self._on_release
                if cb is not None:
                    cb(key)
            except IndexError:
                return

        elif event.type in (inputevents.KEYDOWN, inputevents.KEYUP):
            key = event.key
            if key in self._keys:
                pressed = event.type == inputevents.KEYDOWN
                if pressed:
                    self._clicks.append(key)
                self._state[key] = pressed
                cb = self._on_press if pressed else self._on_release
                if cb is not None:
                    cb(key)

    def read(self):
        """Return keys pressed since the last read (edge triggered)."""
        if not self._clicks:
            return None
        clicks = self._clicks
        self._clicks = []
        return clicks

    def read_held(self):
        """Return keys currently held down (level triggered)."""
        return [k for k, v in self._state.items() if v]


class JoyMap:
    """Maps joystick hat directions and buttons onto held key codes."""

    def __init__(self, app, joymap):
        self._app = app
        self._joymap = joymap
        self._state = {}
        for j in joymap.values():
            for h in j.get("hats", {}).values():
                for key in h:
                    self._state[key] = False
            for b in j.get("buttons", {}).values():
                self._state[b] = False
        self._app.on(
            [inputevents.JOYHATMOTION, inputevents.JOYBUTTONDOWN, inputevents.JOYBUTTONUP],
            self._handle_event,
        )

    def _handle_event(self, event):
        if (
            event.type == inputevents.JOYHATMOTION
            and (j := self._joymap.get(event.instance_id))
            and (h := j.get("hats", {}).get(event.hat))
        ):
            x, y = event.value
            self._state[h[0]] = x == -1
            self._state[h[1]] = x == 1
            self._state[h[2]] = y == -1
            self._state[h[3]] = y == 1
            return
        if (
            event.type in (inputevents.JOYBUTTONDOWN, inputevents.JOYBUTTONUP)
            and (j := self._joymap.get(event.instance_id))
            and (b := j.get("buttons", {}).get(event.button))
        ):
            self._state[b] = event.type == inputevents.JOYBUTTONDOWN

    def read(self):
        """Return key codes currently held according to joymap."""
        return [k for k, v in self._state.items() if v]
