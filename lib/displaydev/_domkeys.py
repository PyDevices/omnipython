# SPDX-FileCopyrightText: 2024 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Browser / DOM keyboard helpers for host display backends.

Translate values from a JavaScript ``KeyboardEvent`` (PyScript or ipyevents)
into SDL-style key codes and modifier masks from ``keycodes``.
"""

import keycodes

# ---------------------------------------------------------------------------
# Translate ``KeyboardEvent.key`` into ``keycodes.K_*`` codes so web/notebook
# backends emit the same ``inputevents.Key`` records as desktop SDL2 / PyGame.
# ---------------------------------------------------------------------------

_DOM_NAMED_KEYS = {
    "Backspace": keycodes.K_BACKSPACE,
    "Tab": keycodes.K_TAB,
    "Enter": keycodes.K_RETURN,
    "Escape": keycodes.K_ESCAPE,
    "Delete": keycodes.K_DELETE,
    "ArrowUp": keycodes.K_UP,
    "ArrowDown": keycodes.K_DOWN,
    "ArrowLeft": keycodes.K_LEFT,
    "ArrowRight": keycodes.K_RIGHT,
    # Why BrowserBack/GoBack/Back → K_AC_BACK: webOS / Tizen / some Chromium TV
    # remotes emit these DOM key names for the Back button; match Android SDL
    # Back so the display quit_chord can turn them into QUIT.
    "BrowserBack": keycodes.K_AC_BACK,
    "GoBack": keycodes.K_AC_BACK,
    "Back": keycodes.K_AC_BACK,
    "Home": keycodes.K_HOME,
    "End": keycodes.K_END,
    "PageUp": keycodes.K_PAGEUP,
    "PageDown": keycodes.K_PAGEDOWN,
    "Insert": keycodes.K_INSERT,
    "CapsLock": keycodes.K_CAPSLOCK,
    "NumLock": keycodes.K_NUMLOCKCLEAR,
    "ScrollLock": keycodes.K_SCROLLLOCK,
    "Pause": keycodes.K_PAUSE,
    "PrintScreen": keycodes.K_PRINTSCREEN,
    "ContextMenu": keycodes.K_MENU,
    "Control": keycodes.K_LCTRL,
    "Shift": keycodes.K_LSHIFT,
    "Alt": keycodes.K_LALT,
    "Meta": keycodes.K_LGUI,
    "F1": keycodes.K_F1,
    "F2": keycodes.K_F2,
    "F3": keycodes.K_F3,
    "F4": keycodes.K_F4,
    "F5": keycodes.K_F5,
    "F6": keycodes.K_F6,
    "F7": keycodes.K_F7,
    "F8": keycodes.K_F8,
    "F9": keycodes.K_F9,
    "F10": keycodes.K_F10,
    "F11": keycodes.K_F11,
    "F12": keycodes.K_F12,
}

# Right-hand variants of modifier keys, selected when the DOM key event reports
# ``location == DOM_KEY_LOCATION_RIGHT`` (2).
_DOM_RIGHT_KEYS = {
    "Control": keycodes.K_RCTRL,
    "Shift": keycodes.K_RSHIFT,
    "Alt": keycodes.K_RALT,
    "Meta": keycodes.K_RGUI,
}

_MOD_KEY_BITS = {
    keycodes.K_LSHIFT: keycodes.KMOD_LSHIFT,
    keycodes.K_RSHIFT: keycodes.KMOD_RSHIFT,
    keycodes.K_LCTRL: keycodes.KMOD_LCTRL,
    keycodes.K_RCTRL: keycodes.KMOD_RCTRL,
    keycodes.K_LALT: keycodes.KMOD_LALT,
    keycodes.K_RALT: keycodes.KMOD_RALT,
    keycodes.K_LGUI: keycodes.KMOD_LGUI,
    keycodes.K_RGUI: keycodes.KMOD_RGUI,
}

_BROWSER_SCROLL_KEYCODES = frozenset(
    (
        keycodes.K_UP,
        keycodes.K_DOWN,
        keycodes.K_LEFT,
        keycodes.K_RIGHT,
        keycodes.K_SPACE,
        keycodes.K_PAGEUP,
        keycodes.K_PAGEDOWN,
        keycodes.K_HOME,
        keycodes.K_END,
    )
)


def key_to_keycode(key, location=0):
    """
    Map a DOM ``KeyboardEvent.key`` value to an SDL-style key code.

    Args:
        key (str): The ``KeyboardEvent.key`` value (e.g. ``"a"`` or ``"ArrowUp"``).
        location (int): The ``KeyboardEvent.location`` value.  ``2`` selects the
            right-hand variant of a modifier key (e.g. ``keycodes.K_RCTRL``).

    Returns:
        int: The matching ``keycodes.K_*`` code, or ``keycodes.K_UNKNOWN``.
    """
    if location == 2:
        code = _DOM_RIGHT_KEYS.get(key)
        if code is not None:
            return code
    code = _DOM_NAMED_KEYS.get(key)
    if code is not None:
        return code
    if key and len(key) == 1:
        o = ord(key)
        if 0x41 <= o <= 0x5A:  # 'A'-'Z' -> lowercase code, matching SDL
            return o + 0x20
        return o
    return keycodes.K_UNKNOWN


def mod_mask(ctrl, shift, alt, meta):
    """
    Build a modifier mask from DOM modifier flags.

    DOM only reports that a modifier *group* is held, not left vs right.
    This returns the **left-hand** ``KMOD_L*`` bits. Prefer matching with
    group masks (``keycodes.KMOD_SHIFT`` / ``keycodes.KMOD_CTRL`` / …) or
    `keycodes.chord_matches`, or enrich with `enrich_mod` when pressed
    keycodes are known.

    Args:
        ctrl (bool): Whether Ctrl is held.
        shift (bool): Whether Shift is held.
        alt (bool): Whether Alt is held.
        meta (bool): Whether Meta/GUI (Cmd/Win) is held.

    Returns:
        int: A mask of ``keycodes.KMOD_*`` bits.
    """
    mask = 0
    if shift:
        mask |= keycodes.KMOD_LSHIFT
    if ctrl:
        mask |= keycodes.KMOD_LCTRL
    if alt:
        mask |= keycodes.KMOD_LALT
    if meta:
        mask |= keycodes.KMOD_LGUI
    return mask


def enrich_mod(mod, pressed_keys):
    """OR left/right ``KMOD_*`` bits for modifier keycodes in ``pressed_keys``.

    Use on browser backends after updating the pressed-key set so ambient
    ``event.mod`` reflects Right Shift/Ctrl/… when those keys are down.

    Args:
        mod (int): Base modifier mask (e.g. from `mod_mask`).
        pressed_keys: Iterable of currently pressed key codes.

    Returns:
        int: ``mod`` with bits from pressed modifier keys set.
    """
    mask = mod or 0
    if not pressed_keys:
        return mask
    for key in pressed_keys:
        bit = _MOD_KEY_BITS.get(key)
        if bit:
            mask |= bit
    return mask


def dom_key_scrolls_page(keycode):
    """
    Return True if the browser may scroll the page for this key code.

    Used by PyScript / notebook backends to suppress default scrolling while
    the game canvas is focused.
    """
    return keycode in _BROWSER_SCROLL_KEYCODES


def _buttons_tuple(buttons):
    """Convert a DOM ``buttons`` bitmask to an (left, middle, right) tuple."""
    return (
        1 if buttons & 1 else 0,  # left
        1 if buttons & 4 else 0,  # middle
        1 if buttons & 2 else 0,  # right
    )


def _caps(key, shift):
    """KMOD_CAPS when Caps Lock is on, read from the key itself.

    The keycode is the same for "a" and "A" (SDL style), and the browser
    reports Shift but not Caps Lock, so a capital typed with Caps Lock came
    out small. A letter whose case disagrees with Shift (a capital without
    it, or a small letter with it) means Caps Lock is on.
    """
    if isinstance(key, str) and len(key) == 1 and key.isalpha() and key.lower() != key.upper():
        if key.isupper() != bool(shift):
            return keycodes.KMOD_CAPS
    return 0
