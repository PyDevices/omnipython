# SPDX-FileCopyrightText: 2024 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""
displaydev._webinput

Browser input turned into ``inputevents`` objects, shared by the PyScript canvas
(`displaydev.pyscriptdisplay`, which listens on the DOM itself) and the Web
Worker display (`displaydev.workerdisplay`, which is handed the same
events by the page). Nothing here touches ``document``, so it imports in a
worker too.
"""

import inputevents
import keycodes
from displaydev._domkeys import (  # noqa: F401  (_buttons_tuple re-exported)
    _buttons_tuple,
    _caps,
    dom_key_scrolls_page,
    enrich_mod,
    key_to_keycode,
    mod_mask,
)

try:  # Gamepads are a page API; a worker has no getGamepads().
    from js import navigator
except ImportError:
    navigator = None


class WebInput:
    """Pointer, wheel, keyboard and gamepad input as an appdev HOST device.

    Subclasses decide where the browser events come from; the handlers below
    turn each one into ``inputevents`` objects, drained through `read`.
    """

    canvas = None

    def __init__(self, display=None):
        self._display = display
        self._queue = []
        self._pressed = set()
        # Last panel position per touch pointer, for Motion.rel (touch pointer
        # events carry no movementX).
        self._touch_pos = {}
        # Gamepad state keyed by gamepad index: (axes list, pressed-bool list).
        self._gp_axes = {}
        self._gp_buttons = {}

    def _focus_canvas(self):
        """Move keyboard focus to the canvas so keys reach the app, not the page."""
        try:
            self.canvas.focus()
        except Exception:
            pass

    def read(self):
        """
        Returns queued input events for an appdev device.

        Polls connected gamepads (if any) and returns all events received since
        the last call.

        Returns:
            list or None: The events, or None if there were none.
        """
        self._poll_gamepads()
        if not self._queue:
            return None
        queued = self._queue
        self._queue = []
        return queued

    ############### Pointer (mouse / touch / pen) ################

    def _is_touch(self, e):
        try:
            return e.pointerType != "mouse"
        except Exception:
            return False

    def _map_pos(self, x, y):
        try:
            return (int(x), int(y))
        except Exception:
            return (int(float(x)), int(float(y)))

    def _map_rel(self, dx, dy):
        try:
            return (int(dx), int(dy))
        except Exception:
            return (int(float(dx)), int(float(dy)))

    def _local_xy(self, e):
        """Element-local CSS pixels (prefer ``client*`` - rect for synthetics)."""
        try:
            rect = self.canvas.getBoundingClientRect()
            return float(e.clientX) - float(rect.left), float(e.clientY) - float(rect.top)
        except Exception:
            return float(e.offsetX), float(e.offsetY)

    def _pointer_pos(self, e):
        """Framebuffer pixels for host scaling / LVGL fingers."""
        x, y = self._local_xy(e)
        # Fingers must be panel-normalized (SDL contract); mouse stays CSS and
        # HostEventsDevice applies ``touch_scale``.
        if self._is_touch(e) and self._display is not None:
            try:
                return self._display.map_pointer(x, y)
            except Exception:
                pass
        return self._map_pos(x, y)

    def _css_pos(self, e):
        """Element-local CSS pixels, for the mouse-style events (scaled by the host)."""
        return self._map_pos(*self._local_xy(e))

    def _finger_id(self, e):
        try:
            return int(e.pointerId)
        except Exception:
            return 0

    def _on_pointer_down(self, e):
        self._focus_canvas()
        try:
            self.canvas.setPointerCapture(e.pointerId)
        except Exception:
            pass
        pos = self._pointer_pos(e)
        if self._is_touch(e):
            self._touch_pos[self._finger_id(e)] = self._css_pos(e)
            # Multipoint path for LVGL gestures (VirtualDevices tracks fingers).
            self._queue.append(inputevents.Finger(inputevents.FINGERDOWN, pos, self._finger_id(e), None))
        self._queue.append(
            inputevents.Button(
                inputevents.MOUSEBUTTONDOWN,
                self._css_pos(e),
                getattr(e, "button", 0) + 1,  # DOM 0/1/2 -> SDL 1/2/3
                self._is_touch(e),
                None,
            )
        )

    def _on_pointer_up(self, e):
        pos = self._pointer_pos(e)
        if self._is_touch(e):
            self._touch_pos.pop(self._finger_id(e), None)
            self._queue.append(inputevents.Finger(inputevents.FINGERUP, pos, self._finger_id(e), None))
        self._queue.append(
            inputevents.Button(
                inputevents.MOUSEBUTTONUP,
                self._css_pos(e),
                getattr(e, "button", 0) + 1,
                self._is_touch(e),
                None,
            )
        )

    def _on_pointer_move(self, e):
        pos = self._css_pos(e)
        touch = self._is_touch(e)
        if touch:
            fid = self._finger_id(e)
            old = self._touch_pos.get(fid, pos)
            self._touch_pos[fid] = pos
            rel = (pos[0] - old[0], pos[1] - old[1])
            self._queue.append(
                inputevents.Finger(inputevents.FINGERMOTION, self._pointer_pos(e), fid, None)
            )
        else:
            rel = self._map_rel(e.movementX, e.movementY)
        self._queue.append(
            inputevents.Motion(
                inputevents.MOUSEMOTION,
                pos,
                rel,
                _buttons_tuple(e.buttons),
                touch,
                None,
            )
        )

    def _on_wheel(self, e):
        try:
            e.preventDefault()
        except Exception:
            pass
        # DOM deltaY > 0 means scrolling down; SDL/PyGame report up as positive.
        x = -1 if e.deltaX < 0 else (1 if e.deltaX > 0 else 0)
        y = 1 if e.deltaY < 0 else (-1 if e.deltaY > 0 else 0)
        self._queue.append(
            inputevents.Wheel(inputevents.MOUSEWHEEL, False, x, y, e.deltaX, e.deltaY, False, None)
        )

    def _on_contextmenu(self, e):
        # Suppress the browser menu so right-click is usable as a button event.
        try:
            e.preventDefault()
        except Exception:
            pass

    ############### Keyboard ################

    def _enqueue_key(self, type, keycode, mod):
        self._queue.append(inputevents.Key(type, keycodes.keyname(keycode), keycode, mod, 0, None))

    def _suppress_browser_scroll(self, e, keycode):
        if dom_key_scrolls_page(keycode):
            try:
                e.preventDefault()
            except Exception:
                pass

    def _on_keydown(self, e):
        keycode = key_to_keycode(e.key, e.location)
        self._suppress_browser_scroll(e, keycode)
        if e.repeat:  # ignore auto-repeat
            return
        self._pressed.add(keycode)
        mod = enrich_mod(mod_mask(e.ctrlKey, e.shiftKey, e.altKey, e.metaKey), self._pressed)
        self._enqueue_key(inputevents.KEYDOWN, keycode, mod | _caps(e.key, e.shiftKey))

    def _on_keyup(self, e):
        keycode = key_to_keycode(e.key, e.location)
        self._suppress_browser_scroll(e, keycode)
        self._pressed.discard(keycode)
        mod = enrich_mod(mod_mask(e.ctrlKey, e.shiftKey, e.altKey, e.metaKey), self._pressed)
        self._enqueue_key(inputevents.KEYUP, keycode, mod | _caps(e.key, e.shiftKey))

    ############### Gamepad ################

    def _poll_gamepads(self):
        if navigator is None:
            return
        try:
            pads = navigator.getGamepads()
        except Exception:
            return
        for i in range(pads.length):
            pad = pads[i]
            if not pad:
                continue
            gid = pad.index

            axes = pad.axes
            cur_axes = [float(axes[a]) for a in range(axes.length)]
            prev_axes = self._gp_axes.get(gid, [0.0] * len(cur_axes))
            for a in range(len(cur_axes)):
                prev = prev_axes[a] if a < len(prev_axes) else 0.0
                if cur_axes[a] != prev:
                    self._queue.append(
                        inputevents.JoyAxisMotion(inputevents.JOYAXISMOTION, gid, a, cur_axes[a])
                    )
            self._gp_axes[gid] = cur_axes

            btns = pad.buttons
            cur_btns = [bool(btns[b].pressed) for b in range(btns.length)]
            prev_btns = self._gp_buttons.get(gid, [False] * len(cur_btns))
            for b in range(len(cur_btns)):
                prev = prev_btns[b] if b < len(prev_btns) else False
                if cur_btns[b] != prev:
                    if cur_btns[b]:
                        self._queue.append(inputevents.JoyButtonDown(inputevents.JOYBUTTONDOWN, gid, b))
                    else:
                        self._queue.append(inputevents.JoyButtonUp(inputevents.JOYBUTTONUP, gid, b))
            self._gp_buttons[gid] = cur_btns
