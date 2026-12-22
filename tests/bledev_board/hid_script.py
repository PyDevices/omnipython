# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""The scripted input for the HID gate, and the events it must produce.

Shared by the fake-radio check (``tests/bledev_hid_checks.py``) and the
board-to-board gate (``hid_peripheral.py`` / ``hid_central.py``). The
peripheral `perform`\\ s ``STEPS`` through Adafruit's ``adafruit_hid``
(``Keyboard``, ``KeyboardLayoutUS``, ``Mouse``, ``ConsumerControl``) and
`bledev.hid_gamepad`, over the peripheral's ``devices``; the central
collects its events and compares them with `expected`.

`expected` is written from the rules in ``docs/guides/bluetooth-le-services.md``, not from
``bledev.hidreport``: it builds each event by hand (the usbif chord order,
axis ``2 * (v + 127) / 254 - 1``, hat positions clockwise from north), so a
decoder bug can't produce its own answer. `typed_text` reads the key
events back into text, which is what a person at the other end would see.
"""

import inputevents
import keycodes

TEXT = "Hello, World! 1+1=2 (ok?) ~_~\n"

# (step kind, arguments).
STEPS = (
    ("type", TEXT),
    ("chord", 0x01, 0x06),            # Ctrl+C: left Ctrl, usage 0x06 ('c')
    ("chord", 0x40 | 0x02, 0x3E),     # Right Alt + Left Shift + F5
    ("consumer", 0xE9),               # volume up
    ("consumer", 0xCD),               # play/pause
    ("mouse", 40, -12, 0),            # move right and up
    ("click", 1),                     # left button
    ("mouse", -5, 7, 1),              # move back a little, wheel one notch away
    ("pad", (0, 0, 0, 0), 0x0001, None),
    ("pad", (127, -127, 0, 0), 0x0001, 0),
    ("pad", (64, -127, -64, 5), 0x8003, 3),
    ("pad", (64, -127, -64, 5), 0x8003, 3),   # unchanged: no events
    ("pad", (0, 0, 0, 0), 0x0000, None),
)

# US layout, written out again rather than imported from bledev.hid.
_SHIFTED = '~!@#$%^&*()_+{}|:"<>?ABCDEFGHIJKLMNOPQRSTUVWXYZ'
_UNSHIFTED = "`1234567890-=[]\\;',./abcdefghijklmnopqrstuvwxyz"
_USAGE = {}
for _i, _c in enumerate("abcdefghijklmnopqrstuvwxyz"):
    _USAGE[_c] = 0x04 + _i
for _i, _c in enumerate("1234567890"):
    _USAGE[_c] = 0x1E + _i
_USAGE.update({"\n": 0x28, "\t": 0x2B, " ": 0x2C, "-": 0x2D, "=": 0x2E, "[": 0x2F, "]": 0x30,
               "\\": 0x31, ";": 0x33, "'": 0x34, "`": 0x35, ",": 0x36, ".": 0x37, "/": 0x38})


def _plain(ch):
    i = _SHIFTED.find(ch)
    return (_UNSHIFTED[i], True) if i >= 0 else (ch, False)


def _code(usage):
    # The keycode for the usages this script uses.
    for ch, u in _USAGE.items():
        if u == usage:
            return {"\n": keycodes.K_RETURN, "\t": keycodes.K_TAB, " ": keycodes.K_SPACE}.get(ch, ord(ch))
    return {0x3E: keycodes.K_F5}[usage]


_MODS = (  # report bit -> (KMOD, keycode, usage)
    (0x01, keycodes.KMOD_LCTRL, keycodes.K_LCTRL, 0xE0), (0x02, keycodes.KMOD_LSHIFT, keycodes.K_LSHIFT, 0xE1),
    (0x04, keycodes.KMOD_LALT, keycodes.K_LALT, 0xE2), (0x08, keycodes.KMOD_LGUI, keycodes.K_LGUI, 0xE3),
    (0x10, keycodes.KMOD_RCTRL, keycodes.K_RCTRL, 0xE4), (0x20, keycodes.KMOD_RSHIFT, keycodes.K_RSHIFT, 0xE5),
    (0x40, keycodes.KMOD_RALT, keycodes.K_RALT, 0xE6), (0x80, keycodes.KMOD_RGUI, keycodes.K_RGUI, 0xE7),
)


def _key(kind, code, mod, scancode):
    return inputevents.Key(kind, keycodes.keyname(code) if code is not None else "Unknown", code, mod, scancode, None)


def _chord(bits, usage):
    kmod = 0
    for bit, km, _, _ in _MODS:
        if bits & bit:
            kmod |= km
    code = _code(usage)
    # Down: the key, then its modifiers. Up: the modifiers, then the key.
    out = [_key(inputevents.KEYDOWN, code, kmod, usage)]
    out += [_key(inputevents.KEYDOWN, kc, kmod, u) for bit, _, kc, u in _MODS if bits & bit]
    out += [_key(inputevents.KEYUP, kc, 0, u) for bit, _, kc, u in _MODS if bits & bit]
    out.append(_key(inputevents.KEYUP, code, 0, usage))
    return out


_HAT = ((0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0), (-1, 1))
CONSUMER_KEYS = {0xE9: keycodes.K_VOLUMEUP, 0xCD: keycodes.K_AUDIOPLAY}


def expected(steps=STEPS, instance_id=0, has_gamepad=True):
    out = []
    pos = (0, 0)
    axes = [0.0] * 4
    buttons = 0
    hat = (0, 0)
    for step in steps:
        kind = step[0]
        if kind == "type":
            # adafruit_hid's KeyboardLayoutUS presses Shift in a report of its
            # own, then the key, then releases both in one report.
            for ch in step[1]:
                plain, shift = _plain(ch)
                code, usage = _code(_USAGE[plain]), _USAGE[plain]
                if shift:
                    out.append(_key(inputevents.KEYDOWN, keycodes.K_LSHIFT, keycodes.KMOD_LSHIFT, 0xE1))
                    out.append(_key(inputevents.KEYDOWN, code, keycodes.KMOD_LSHIFT, usage))
                    out.append(_key(inputevents.KEYUP, keycodes.K_LSHIFT, 0, 0xE1))
                else:
                    out.append(_key(inputevents.KEYDOWN, code, 0, usage))
                out.append(_key(inputevents.KEYUP, code, 0, usage))
        elif kind == "chord":
            out += _chord(step[1], step[2])
        elif kind == "consumer":
            u = step[1]
            out.append(_key(inputevents.KEYDOWN, CONSUMER_KEYS[u], 0, 0x000C0000 | u))
            out.append(_key(inputevents.KEYUP, CONSUMER_KEYS[u], 0, 0x000C0000 | u))
        elif kind == "mouse":
            dx, dy, wheel = step[1], step[2], step[3]
            if dx or dy:
                pos = (pos[0] + dx, pos[1] + dy)
                out.append(inputevents.Motion(inputevents.MOUSEMOTION, pos, (dx, dy), (0, 0, 0), False, None))
            if wheel:
                out.append(inputevents.Wheel(inputevents.MOUSEWHEEL, False, 0, wheel, 0.0, float(wheel), False, None))
        elif kind == "click":
            out.append(inputevents.Button(inputevents.MOUSEBUTTONDOWN, pos, step[1], False, None))
            out.append(inputevents.Button(inputevents.MOUSEBUTTONUP, pos, step[1], False, None))
        elif kind == "pad" and has_gamepad:
            new_axes, new_buttons, new_hat = step[1], step[2], step[3]
            for i in range(4):
                v = 2.0 * (new_axes[i] + 127) / 254 - 1.0
                if v != axes[i]:
                    axes[i] = v
                    out.append(inputevents.JoyAxisMotion(inputevents.JOYAXISMOTION, instance_id, i, v))
            h = (0, 0) if new_hat is None else _HAT[new_hat]
            if h != hat:
                hat = h
                out.append(inputevents.JoyHatMotion(inputevents.JOYHATMOTION, instance_id, 0, h))
            for b in range(16):
                if buttons & (1 << b) and not new_buttons & (1 << b):
                    out.append(inputevents.JoyButtonUp(inputevents.JOYBUTTONUP, instance_id, b))
            for b in range(16):
                if new_buttons & (1 << b) and not buttons & (1 << b):
                    out.append(inputevents.JoyButtonDown(inputevents.JOYBUTTONDOWN, instance_id, b))
            buttons = new_buttons
    return out


def typed_text(evs):
    """What the key events spell, reading Shift the way a US keyboard does."""
    text = ""
    for e in evs:
        if e.type != inputevents.KEYDOWN or e.key is None:
            continue
        if e.mod & ~keycodes.KMOD_SHIFT:
            continue  # a chord, not typing
        if e.key == keycodes.K_RETURN:
            ch = "\n"
        elif e.key == keycodes.K_TAB:
            ch = "\t"
        elif 32 <= e.key < 127:
            ch = chr(e.key)
        else:
            continue
        if e.mod & keycodes.KMOD_SHIFT:
            i = _UNSHIFTED.find(ch)
            ch = _SHIFTED[i] if i >= 0 else ch
        text += ch
    return text


# adafruit_hid's Keycode values for the chords' modifier bits.
_MOD_KEYCODES = ((0x01, 0xE0), (0x02, 0xE1), (0x04, 0xE2), (0x08, 0xE3),
                 (0x10, 0xE4), (0x20, 0xE5), (0x40, 0xE6), (0x80, 0xE7))


async def perform(peripheral, steps=STEPS, gap_ms=0, sleep_ms=None):
    """Send ``steps`` from a `bledev.hid.Peripheral`'s ``devices``,
    through ``adafruit_hid`` as a CircuitPython script would over USB."""
    from adafruit_hid.consumer_control import ConsumerControl
    from adafruit_hid.keyboard import Keyboard
    from adafruit_hid.keyboard_layout_us import KeyboardLayoutUS
    from adafruit_hid.mouse import Mouse

    devices = peripheral.devices
    kb = Keyboard(devices)
    layout = KeyboardLayoutUS(kb)
    cc = ConsumerControl(devices)
    mouse = Mouse(devices)
    gamepad = None
    if any(d.usage_page == 0x01 and d.usage == 0x05 for d in devices):
        from bledev.hid_gamepad import Gamepad

        gamepad = Gamepad(devices)
    for step in steps:
        kind = step[0]
        if kind == "type":
            if gap_ms and sleep_ms is not None:
                for ch in step[1]:
                    layout.write(ch)
                    await sleep_ms(gap_ms)
            else:
                layout.write(step[1])
        elif kind == "chord":
            kb.send(*([kc for bit, kc in _MOD_KEYCODES if step[1] & bit] + [step[2]]))
        elif kind == "consumer":
            cc.send(step[1])
        elif kind == "mouse":
            mouse.move(x=step[1], y=step[2], wheel=step[3])
        elif kind == "click":
            mouse.click(step[1])
        elif kind == "pad":
            if gamepad is not None:
                axes = step[1]
                gamepad.set(buttons=step[2], hat=step[3], x=axes[0], y=axes[1], z=axes[2], r_z=axes[3])
        if gap_ms and sleep_ms is not None:
            await sleep_ms(gap_ms)
        elif sleep_ms is None:
            await _yield()


async def _yield():
    import asyncio

    await asyncio.sleep(0)


def compare(got, want):
    """``None`` if equal, else a one-line description of the first difference."""
    for i in range(min(len(got), len(want))):
        if got[i] != want[i]:
            return "event {}: got {!r}, want {!r}".format(i, got[i], want[i])
    if len(got) != len(want):
        return "got {} events, want {}".format(len(got), len(want))
    return None
