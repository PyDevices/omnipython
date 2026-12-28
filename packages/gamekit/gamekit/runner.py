# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031

"""Run a Pygame Zero script: build the screen, feed it input, call its hooks every frame."""

import sys
import time

import inputevents as ev

from . import audio as _audio
from .actor import Actor
from .animation import animate
from .art import images
from .canvas import Canvas, _budget_variants, _variants
from .clock import clock
from .hooks import call_hook, call_with_seconds, parse_defs, takes_no_seconds
from .hooks import forget as _forget_hooks
from .inputs import GamepadMap, TouchMap, _PanelTouch, keyboard, keymods, keys, mouse
from .rect import Rect, ZRect
from .screen import screen
from .storage import storage
from .text import _clear_caches as _clear_text_caches
from .text import get_font, wrap

PGZERO_VERSION = "1.2.1"
DEFAULT_WIDTH = 800
DEFAULT_HEIGHT = 600
FIXED_STEP = 1 / 60
_MAX_STEPS = 15  # the most steps a frame may owe: a quarter second
# The most a desktop game spends decoding its pictures with the speaker held.
_PREPARE_LIMIT_MS = 4000
_DEFAULT_GAMEPAD = object()

_current = None


class Quit(Exception):
    """Raised by ``exit()`` to end the game."""


def exit(*args):
    """End the game."""
    raise Quit()


def builtins_for_game():
    """Return the names a Pygame Zero script uses without importing them."""
    return {
        "Actor": Actor,
        "Rect": Rect,
        "ZRect": ZRect,
        "screen": screen,
        "keyboard": keyboard,
        "keys": keys,
        "keymods": keymods,
        "mouse": mouse,
        "clock": clock,
        "animate": animate,
        "sounds": _audio.sounds,
        "music": _audio.music,
        "tone": _audio.tone,
        "images": images,
        "storage": storage,
        "exit": exit,
    }


def _share_builtins():
    """Offer the game names to modules the script imports, as Pygame Zero does; return what to undo."""
    global _sharing
    try:
        import builtins
    except ImportError:
        return None
    # A game a host stepped by hand and never closed still holds the names: take them back first.
    _unshare_builtins(_sharing)
    undo = []
    for name, obj in builtins_for_game().items():
        undo.append((name, getattr(builtins, name, _MISSING)))
        try:
            setattr(builtins, name, obj)
        except (AttributeError, TypeError):
            pass
    _sharing = (builtins, undo)
    return _sharing


def _unshare_builtins(shared):
    global _sharing
    if shared is None or shared is not _sharing:
        return
    _sharing = None
    builtins, undo = shared
    for name, old in undo:
        try:
            if old is _MISSING:
                delattr(builtins, name)
            else:
                setattr(builtins, name, old)
        except (AttributeError, TypeError):
            pass


_MISSING = object()
_sharing = None


def _ticks_ms():
    fn = getattr(time, "ticks_ms", None)
    return fn() if fn else int(time.monotonic() * 1000)


def _ticks_diff(a, b):
    fn = getattr(time, "ticks_diff", None)
    return fn(a, b) if fn else a - b


def _sleep_ms(ms):
    if ms <= 0:
        return
    fn = getattr(time, "sleep_ms", None)
    if fn:
        fn(ms)
    else:
        time.sleep(ms / 1000)


def _browser():
    """Return True in a browser page (Pyodide, or MicroPython's WebAssembly build)."""
    return sys.platform in ("emscripten", "webassembly")


def _desktop():
    return sys.implementation.name == "cpython" and not _browser()


def _schedule(period_ms, callback):
    """Call ``callback(timer)`` every ``period_ms`` from the host's own loop; return the timer."""
    import multimer

    return multimer.every(period_ms, callback, name="gamekit")


def _folder_of(path):
    """Return the folder part of a script path, splitting on ``/`` and ``\\``; ``.`` if it has none."""
    cut = max(path.rfind("/"), path.rfind("\\"))
    if cut < 0:
        return "."
    return path[:cut] if cut else path[:1]


def _make_module(name):
    try:
        return type(sys)(name)
    except Exception:  # noqa: BLE001 - some ports can't call type() on a module
        class _Module:
            pass

        mod = _Module()
        mod.__name__ = name
        return mod


def _read_controls(namespace):
    if "CONTROLS" not in namespace:
        return None
    rows = namespace["CONTROLS"]
    expected = "CONTROLS must be a list of (control, action) string pairs"
    if not isinstance(rows, list):
        raise TypeError(expected)
    for index, row in enumerate(rows):
        if not isinstance(row, (tuple, list)) or len(row) != 2 or not all(isinstance(value, str) for value in row):
            raise TypeError("%s; invalid row %d" % (expected, index + 1))
    return rows


def _draw_controls(title, rows, touch):
    width, height = screen.width, screen.height
    scale = screen.canvas.scale
    # Keep the original layout through 320x240 and grow with the usable game area.
    size_scale = max(1, min(width / 320, height / 240))
    margin = max(2, min(width, height) // 16)
    gap = max(3, margin // 2)
    left, right = 2 * margin, width - 2 * margin
    middle = width // 2
    action_x = left + (right - left) * 2 // 5
    draw = screen.draw

    footer = [("Key, tap or pad button to start", (133, 223, 241))]
    if touch:
        footer.insert(0, ("Touches act as the arrows and space", (181, 199, 219)))
    footer_width = width - 2 * margin - 4
    footer_size = 10 * size_scale
    font = get_font(screen.base, None, footer_size * scale)
    footer_heights = [font.line_height * len(wrap(font, text, int(footer_width * scale))) / scale
                      for text, _ in footer]
    footer_height = sum(footer_heights) + len(footer) * gap
    row_height = min(32 * size_scale, max(8 / scale, (height - 2 * margin - footer_height) / (len(rows) + 2)))
    top = max(margin, (height - (len(rows) + 2) * row_height - footer_height) / 2)

    def font_size(space, chars, size):
        # Bitmap glyphs come in multiples of eight physical pixels.
        units = min(int(size * size_scale * scale / 10), int(row_height * scale / 8),
                    int(space * scale / (8 * max(1, chars))))
        return 10 * max(1, units) / scale

    title = " ".join(title.split())
    control_chars = max([len(control) for control, _ in rows] or [1])
    action_chars = max([len(action) for _, action in rows] or [1])
    row_size = min(font_size(action_x - left - gap, control_chars, 20),
                   font_size(right - action_x, action_chars, 20))

    screen.fill((12, 20, 34))
    draw.filled_rect((margin, margin, width - 2 * margin, height - 2 * margin), (24, 38, 58))
    draw.text(title, center=(middle, top + row_height / 2),
              fontsize=font_size(right - left, len(title), 32), color="white")
    y = top + row_height
    draw.line((left, y), (right, y), (75, 100, 126))
    y += row_height / 2
    for control, action in rows:
        draw.text(" ".join(control.split()), midleft=(left, y), fontsize=row_size, color=(133, 223, 241))
        draw.text(" ".join(action.split()), midleft=(action_x, y), fontsize=row_size, color="white")
        y += row_height
    y += row_height / 2
    for (text, color), text_height in zip(footer, footer_heights):
        y += gap
        draw.text(text, midtop=(middle, y), fontsize=footer_size, width=footer_width, align="center", color=color)
        y += text_height


class Game:
    """One running Pygame Zero script.

    ``frames`` counts presented game frames. It stays at zero while the controls card is open.

    Args:
        namespace (dict): The script's globals. Missing built-in names are added to it.
        base (str): The folder holding ``images/``, ``sounds/``, ``music/`` and ``fonts/``.
        display (displaydev.DisplayDriver | None): Where to show it. If omitted, the board's
            ``board_config.display_drv``, or a desktop window of the game's own size.
        events (callable | None): Returns a list of ``inputevents`` or None. If omitted,
            the display's ``get_events``, or else the board's ``touch_read`` as the left
            mouse button.
        touch (bool): Treat touches as the arrows and space.
        gamepad (GamepadMap | None): Use this map for pad input, or None to disable mapping.
            If omitted, each game gets its own default map. Read the map in use as ``gamepad``.
        source (str | None): The script's text, to read its ``def`` lines.
        fps (int): Frames a second to aim for.
        fixed60 (bool | None): Run the game's logic in 1/60 second steps, as many as the time since
            the last frame allows (at most 15 after a stall), and draw once. None, the default,
            does so when the script's ``update`` takes no argument, so it counts its motion in
            60 Hz steps. A slow ``update`` gets fewer steps, so the game slows down instead
            of spending the whole frame catching up.
        audio_out (callable | None): Open an AudioOut for the format gamekit requests.
            By default, gamekit chooses the output.
        size (tuple | str | None): Supply initial ``WIDTH`` and ``HEIGHT`` before the script runs.
            Pass ``(width, height)`` to set them or ``"display"`` to read them from the display.
            The script's own dimensions take precedence. None uses the usual script sizing.
    """

    def __init__(self, namespace, base=".", display=None, events=None, touch=False,
                 source=None, fps=60, reset=True, fixed60=None, *,
                 gamepad=_DEFAULT_GAMEPAD, audio_out=None, size=None):
        owns_display = False
        if size == "display":
            if display is None:
                display, owns_display = _open_display(title=namespace.get("TITLE", "gamekit"))
            size = (display.width, display.height)
        elif size is not None and (
            not isinstance(size, tuple) or len(size) != 2
            or any(type(side) is not int or side <= 0 for side in size)
        ):
            raise ValueError('size must be None, "display" or a tuple of two positive integers')
        if size is not None:
            namespace.setdefault("WIDTH", size[0])
            namespace.setdefault("HEIGHT", size[1])
        self.ns = namespace
        self.base = base
        self.display = display
        self.events = events
        self.touch = touch
        self.fps = fps
        self.fixed60 = fixed60
        self.table = parse_defs(source) if source else None
        self.running = False
        self.started = False
        self._closed = False
        self._audio_error = None
        self._owns_display = owns_display
        self.loop = True
        self.limit = None
        self._shared = None
        self._host_pygame = None
        self.canvas = None
        self._output = None
        self._direct = None
        self.frames = 0
        self.gamepad = GamepadMap() if gamepad is _DEFAULT_GAMEPAD else gamepad
        self._touchmap = None
        self._buttons = set()
        self._credit = 0.0
        self._cost = 0.0
        self._spent = 0.0
        self._decayed = (0.0, 0)
        self._auto = (None, False)
        self._last_pos = (0, 0)
        self._timer = None
        self._last = 0
        self._detached = False
        self._controls = None
        self._card_presented = False
        self._prepare_ms = 0
        self._start_requested = False
        for name, obj in builtins_for_game().items():
            namespace.setdefault(name, obj)
        # Scripts make their Actors at the top level, before the display opens.
        screen.base = base
        images.set_base(base)
        _audio.sounds.set_base(base)
        _audio.music.set_base(base)
        _audio.engine._factory = audio_out
        if reset:
            # A script schedules timers at the top level too, so forget the last game's now, not in start().
            clock.clear()
            animate.clear()
            keyboard.clear()
            # And the last game's saved values and file: this game names its own in start().
            for key in list(storage):
                del storage[key]
            storage.path = None

    @property
    def audio_error(self):
        """The exception that kept audio from opening, or None."""
        return self._audio_error if self._closed else _audio.engine.error

    # -- setup -----------------------------------------------------------------

    def start(self):
        """Read ``WIDTH``, ``HEIGHT``, ``TITLE`` and optional ``CONTROLS``, then open the display."""
        if self.started or self._closed:
            return
        width = int(self.ns.get("WIDTH", DEFAULT_WIDTH))
        height = int(self.ns.get("HEIGHT", DEFAULT_HEIGHT))
        title = self.ns.get("TITLE", "gamekit")
        self._controls = _read_controls(self.ns)
        if self.display is None:
            if self._host_pygame is None:
                self.display, self._owns_display = _open_display(width, height, title)
            else:
                # The display backend may use pygame-ce even if the game uses our stand-in.
                game_pygame = _pygame_modules()
                _restore_pygame_modules(self._host_pygame)
                try:
                    self.display, self._owns_display = _open_display(width, height, title)
                finally:
                    _restore_pygame_modules(game_pygame)
        if self.events is None:
            self.events = getattr(self.display, "get_events", None)
        if self.events is None:
            # A board's framebuffer has no events, but its touch panel can be the mouse.
            board = _board_config()
            touch_read = getattr(board, "touch_read", None)
            if touch_read is not None:
                self.events = _PanelTouch(touch_read, self.display, getattr(board, "touch_rotation_table", None))
        if self.events is None:
            self._controls = None
        if sys.implementation.name == "cpython" and sys.platform in ("linux", "darwin", "win32"):
            set_source_size = getattr(self.display, "set_source_size", None)
            if callable(set_source_size):
                set_source_size(width, height)
        self._direct = _direct_buffer(self.display)
        self._output = Canvas(width, height, self.display.width, self.display.height, self._direct)
        # Where the display can enlarge a finished frame, the game draws at its own size.
        self.canvas = self._output._drawing_canvas() if self._direct is not None else self._output
        self.canvas.fb.fill(0)
        _budget_variants(self.canvas.screen_w, self.canvas.screen_h)
        screen.canvas = self.canvas
        screen.base = self.base
        # Keep the pictures already loaded by top-level Actors on desktop.
        if not _desktop() or images._base != self.base:
            images.set_base(self.base)
        _audio.sounds.set_base(self.base)
        _audio.music.set_base(self.base)
        if storage.path is None:
            name = self.ns.get("__file__", "game")
            stem = name.split("/")[-1].split("\\")[-1]
            if stem.endswith(".py"):  # noqa: FURB188 - str.removesuffix is missing on some ports
                stem = stem[:-3]
            storage.path = self.base + "/" + stem + ".json"
        storage.load()
        if self.touch:
            self._touchmap = TouchMap(self._output.screen_w, self._output.screen_h)
        self.running = True
        self.started = True

    # -- hooks -----------------------------------------------------------------

    def _hook(self, name, **values):
        func = self.ns.get(name)
        if func is None or not callable(func):
            return None
        return call_hook(func, values, self.table)

    def _logical(self, pos):
        x, y = self._output.logical(pos[0], pos[1])
        return (round(x), round(y))

    def _key(self, code, down, mod=0, name=""):
        if down:
            keyboard.press(code)
            self._hook("on_key_down", key=code, mod=mod, unicode=name if len(name) == 1 else "")
        else:
            keyboard.release(code)
            self._hook("on_key_up", key=code, mod=mod)

    def handle_event(self, e):
        """Update input state and call the hook for one ``inputevents`` event."""
        kind = e.type
        if kind == ev.QUIT:
            self.running = False
        elif self._controls is not None:
            if kind in (ev.KEYDOWN, ev.MOUSEBUTTONDOWN, ev.FINGERDOWN, ev.JOYBUTTONDOWN):
                self._start_requested = True
            return
        elif kind == ev.KEYDOWN:
            self._key(e.key, True, e.mod, e.name)
        elif kind == ev.KEYUP:
            self._key(e.key, False, e.mod)
        elif kind == ev.MOUSEMOTION:
            pos = self._logical(e.pos)
            self._last_pos = pos
            rel = (round(e.rel[0] / self._output.scale), round(e.rel[1] / self._output.scale))
            buttons = set()
            for index, held in enumerate(e.buttons):
                if held:
                    buttons.add(index + 1)
            self._hook("on_mouse_move", pos=pos, rel=rel, buttons=buttons)
        elif kind == ev.MOUSEBUTTONDOWN:
            pos = self._logical(e.pos)
            self._last_pos = pos
            self._buttons.add(e.button)
            self._hook("on_mouse_down", pos=pos, button=e.button)
        elif kind == ev.MOUSEBUTTONUP:
            pos = self._logical(e.pos)
            self._buttons.discard(e.button)
            self._hook("on_mouse_up", pos=pos, button=e.button)
        elif kind == ev.MOUSEWHEEL:
            button = mouse.WHEEL_UP if e.y > 0 else mouse.WHEEL_DOWN
            if e.y:
                self._hook("on_mouse_down", pos=self._last_pos, button=button)
                self._hook("on_mouse_up", pos=self._last_pos, button=button)
        if self.gamepad is not None:
            for code, down in self.gamepad.feed(e):
                self._key(code, down)
        if self._touchmap is not None:
            for code, down in self._touchmap.feed(e):
                self._key(code, down)

    def poll_events(self):
        """Handle every event waiting."""
        if self.events is None:
            return
        batch = self.events()
        if batch:
            for e in batch:
                self.handle_event(e)

    # -- one frame -------------------------------------------------------------

    def update(self, dt):
        """Run one frame of game logic: input, timers, animation, then the script's ``update``."""
        if self._controls is not None:
            if self._card_presented:
                self.poll_events()
                if self._start_requested and self.running:
                    # Finish the entire batch before starting, including any emulated mouse click.
                    self._controls = None
                    screen.clear()
            return
        self.poll_events()
        clock.tick(dt)
        animate.tick(dt)
        if _audio.music.tick(dt):
            self._hook("on_music_end")
        if self._direct is None:
            # With a split present, `present` services the audio while the frame is on its way out.
            _audio.engine.service()
        func = self.ns.get("update")
        if func is None:
            return
        # Pygame Zero passes the seconds to `update` whatever its one parameter is called.
        if not call_with_seconds(func, dt, self.table):
            func()

    def _steps60(self):
        """True if frames run 1/60 second steps: ``fixed60``, or automatically for a no-argument ``update``."""
        if self.fixed60 is not None:
            return self.fixed60
        func = self.ns.get("update")
        if func is not self._auto[0]:
            if func is None:
                return False
            # Keep only a settled answer. Where the parameters can't be read, the first update
            # call learns them, so ask again until it has.
            answer = takes_no_seconds(func, self.table)
            if answer is None:
                return False
            self._auto = (func, answer)
        return self._auto[1]

    def _frame(self, dt):
        """Run one displayed frame: one update, or in 60 Hz mode as many 1/60 second updates as fit."""
        if not self._steps60():
            self.update(dt)
            if self.running:
                self.draw()
            return
        # Keep the fraction between frames, and drop what a stall of over a quarter second adds.
        self._credit = min(self._credit + min(dt, 0.25) / FIXED_STEP, _MAX_STEPS)
        count = int(self._credit)
        step = FIXED_STEP
        if not self._decayed[1]:
            # Until a step has been timed, take one, so a slow game doesn't spend a whole
            # stall's worth of catch-up finding out it was slow.
            count = min(count, 1)
        if self._cost > FIXED_STEP:
            # The updates alone take longer than a step, so catching up costs more time than it
            # earns, and every frame would then owe more steps than the last. Let the logic take
            # no more than the rest of the frame took, and drop the credit it can't pay for. When
            # that leaves one step, run it as a game with `update(dt)` would run: once, with the
            # seconds since the last frame, so its timers and animation keep real time.
            count = min(count, max(1, int(max(0.0, dt - self._spent) / self._cost)))
            if count == 1:
                step = min(dt, 0.25)
            self._credit = min(self._credit, count + self._credit % 1)
        started = _ticks_ms()
        ran = 0
        while ran < count and self.running:
            self._credit -= 1
            ran += 1
            self.update(step)
        if ran:
            self._spent = _ticks_diff(_ticks_ms(), started) / 1000
            # The cost of a step is the recent time spent over the recent steps, so a frame
            # that ran many steps counts for more than one that ran a single costly step.
            seconds, steps = self._decayed
            seconds = seconds * 0.875 + self._spent
            steps = steps * 0.875 + ran
            self._decayed = (seconds, steps)
            self._cost = seconds / steps
        else:
            self._spent = 0.0
        if self.running:
            self.draw()

    def draw(self):
        """Present the controls card once, or draw and count one game frame."""
        if self._controls is not None:
            if self._card_presented:
                return
            _draw_controls(str(self.ns.get("TITLE", "gamekit")), self._controls, self.touch)
            self.canvas.bars()
            self.present()
            self._card_presented = True
            self._prepare_step()
            return
        self.canvas._begin_draw()
        try:
            self._hook("draw")
        finally:
            self.canvas._end_draw()
        self.canvas.bars()
        self.present()
        self.frames += 1
        self._prepare_step()

    def _prepare_step(self):
        """On a desktop, decode one more picture while the speaker waits, then let it play.

        A picture's first decode takes 20 to 400 ms. Done in a frame while music plays, it leaves
        a hole in the sound, so each costs one frame before the music starts. The speaker plays
        once every picture is ready and the first game frame has been drawn, or after
        ``_PREPARE_LIMIT_MS`` of this work, whichever comes first.
        """
        engine = _audio.engine
        if engine._output_hold is not self:
            return
        started = _ticks_ms()
        more = images._prepare_next(self.canvas.scale)
        self._prepare_ms += _ticks_diff(_ticks_ms(), started)
        if (not more and self.frames) or self._prepare_ms >= _PREPARE_LIMIT_MS:
            engine._release_output(self)

    def present(self):
        """Send the canvas to the display."""
        canvas = self.canvas
        display = self.display
        if self._direct is not None:
            # The canvas is the display's back buffer, or a smaller one enlarged into it: flip it,
            # then draw into the new one. A frame that draws nothing still shows the last picture,
            # not the one from two flips ago.
            canvas.sync()
            output = self._output
            if canvas is not output:
                output.bars()
                output._scale_from(canvas)
            display.show_nowait()
            # The panel is busy scanning the frame out: keep the speaker fed during that wait.
            _audio.engine.service()
            display.wait_shown()
            back, front = display.framebuffers()[:2]
            self._direct = back
            output.rebind(back, sync_from=front if canvas is output else None)
            return
        display.blit_rect(canvas.buf, 0, 0, canvas.screen_w, canvas.screen_h)
        show = getattr(display, "show", None)
        if show is not None:
            show()

    def step(self, dt=FIXED_STEP):
        """Advance the game once when the host owns the loop.

        The first step shows the controls card if present. Later steps poll for dismissal.
        The dismissal step draws the first game frame, and game logic starts on the next step.
        The host decides when to stop stepping, regardless of the automatic loop's frame limit.
        """
        if self._closed:
            return
        hold = self.frames == 0 and _desktop()
        try:
            if hold:
                _audio.engine._hold_output(self)
            self.start()
            if self.running:
                self.update(dt)
            if self.running:
                self.draw()
        except BaseException:
            self.close()
            raise
        finally:
            if hold and _audio.engine.out is None:
                _audio.engine._release_output(self)

    def close(self):
        """Finish the game, release its audio and clear its drawing and resource caches.

        You can call this before starting the game or after it has already ended.
        Any display supplied by the caller or board stays open. A desktop window
        opened by gamekit closes.
        """
        if self._closed:
            return
        self._audio_error = _audio.engine.error
        self._closed = True
        self.running = False
        timer = self._timer
        self._timer = None
        if timer is not None:
            timer.deinit()
        shared = self._shared
        self._shared = None
        _unshare_builtins(shared)
        _audio.music.stop()
        _audio.engine.reset()
        _variants.clear()
        _clear_text_caches()
        _forget_hooks()
        images.forget()
        _audio.sounds.forget()
        _audio.music.forget()
        screen.canvas = None
        if self._owns_display:
            self.display.deinit()

    def go(self):
        """What ``pgzrun.go()`` does: run the loop, or just open the display if ``run`` was told not to loop."""
        if self.loop:
            return self.mainloop(self.limit)
        return self.start()

    def mainloop(self, frames=None):
        """Run until the window closes, ``exit()`` is called or the game frame limit is reached.

        An open controls card waits for an input or quit event. The game starts
        immediately if it has no event source.

        In a browser page this returns at once: the page keeps the thread, and the game draws one
        frame at a time from its timer until it ends. Check ``running`` to see whether it has.
        """
        if self._closed:
            return self
        try:
            if self.frames == 0 and _desktop():
                _audio.engine._hold_output(self)
            self.start()
            if _browser():
                return self._detach(frames)
            period = 1000 // self.fps
            last = _ticks_ms()
        except BaseException:
            self.close()
            raise
        try:
            while self.running and (frames is None or self.frames < frames):
                now = _ticks_ms()
                dt = max(0.0, _ticks_diff(now, last) / 1000)
                last = now
                self._frame(dt)
                spent = _ticks_diff(_ticks_ms(), now)
                _sleep_ms(period - spent)
        except (Quit, SystemExit):
            pass
        finally:
            self.close()
        return self

    def _detach(self, frames):
        """Hand the frames to the host's loop, so the page keeps its thread."""
        if self._timer is not None:
            return self
        self._detached = True
        self._last = _ticks_ms()
        self._timer = _schedule(max(1, 1000 // self.fps), lambda timer: self._tick(frames))
        return self

    def _tick(self, frames):
        """Draw one frame from the host's timer; stop the timer when the game ends."""
        if not self.running or (frames is not None and self.frames >= frames):
            self.close()
            return
        now = _ticks_ms()
        dt = max(0.0, _ticks_diff(now, self._last) / 1000)
        self._last = now
        try:
            self._frame(dt)
        except (Quit, SystemExit):
            self.close()
        except BaseException:
            self.close()
            raise
        else:
            if not self.running or (frames is not None and self.frames >= frames):
                self.close()


def _direct_buffer(display):
    """Return the back framebuffer of a double-buffered display a game can draw into, or None."""
    framebuffers = getattr(display, "framebuffers", None)
    if framebuffers is None or getattr(display, "show_nowait", None) is None or getattr(display, "wait_shown", None) is None:
        return None
    fbs = framebuffers()
    if not fbs or len(fbs) < 4 or fbs[0] is None or fbs[1] is None:
        return None
    if fbs[2] != display.width * display.height * 2 or fbs[3] != display.width * 2:
        return None
    return fbs[0]


def _board_config():
    try:
        import board_config
    except ImportError as exc:
        # A missing config is optional. A dependency missing from it is a real fault.
        name = getattr(exc, "name", None)
        if name != "board_config" and (name is not None or "'board_config'" not in str(exc)):
            raise
        return None
    return board_config


def _open_display(width=None, height=None, title="gamekit"):
    """Return the display and whether gamekit owns its desktop window."""
    board_config = _board_config()
    if board_config is not None:
        display = getattr(board_config, "display_drv", None)
        if display is not None:
            return display, False
    from displaydev.auto import AutoDisplay, host_kind

    if width is None:
        display = AutoDisplay(title=title)
    else:
        display = AutoDisplay(width, height, title=title)
    return display, host_kind() == "desktop"


def _pygame_modules():
    return {name: module for name, module in sys.modules.items()
            if name == "pygame" or name.startswith("pygame.")}


def _restore_pygame_modules(saved):
    for name in _pygame_modules():
        del sys.modules[name]
    sys.modules.update(saved)


def _load_pygame_standin():
    """Load pygame under its import name so the stand-in can register its submodules."""
    import importlib.util
    from pathlib import Path

    folder = Path(__file__).resolve().parent
    path = folder / "_pygame_standin.py"
    if not path.is_file():
        path = folder.parents[1] / "gamekit-compat" / "pygame" / "__init__.py"
    spec = importlib.util.spec_from_file_location("pygame", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["pygame"] = module
    spec.loader.exec_module(module)
    # The wheel builder stamps the copied file with the OmniPython release version.
    module.__version__ = "2.0.0-gamekit"


def _ours(name):
    """Return True if ``name`` resolves to ``gamekit-compat``'s own module, without executing foreign code."""
    mod = sys.modules.get(name)
    if mod is not None:
        return bool(getattr(mod, "_GAMEKIT_COMPAT", False))
    try:
        import importlib.util
    except ImportError:
        # MicroPython and CircuitPython have no third-party Pygame Zero; importing is safe there.
        try:
            mod = __import__(name)
        except ImportError as exc:
            if "'%s'" % name not in str(exc):
                raise
            return False
        return bool(getattr(mod, "_GAMEKIT_COMPAT", False))
    spec = importlib.util.find_spec(name)
    if spec is None or not spec.origin:
        return False
    try:
        with open(spec.origin) as f:
            return "_GAMEKIT_COMPAT = True" in f.read(1024)
    except OSError:
        return False


_FINISH_LINES = ("@finish", "@enum.finish")
_ENUM_HEADS = ("(Enum):", "(IntEnum):", "(enum.Enum):", "(enum.IntEnum):")


_NAME_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_"


def _member_names(lines, at):
    """Return the names assigned in the body of the class on ``lines[at]``, in the order written."""
    names = []
    indent = None
    for line in lines[at + 1:]:
        body = line.lstrip()
        if not body or body.startswith("#"):
            continue
        depth = len(line) - len(body)
        if indent is None:
            indent = depth
        if depth < indent:
            break
        name = body.split("=", 1)[0].strip() if depth == indent and "=" in body and "==" not in body else ""
        if name and not name[0].isdigit() and all(c in _NAME_CHARS for c in name):
            names.append(name)
    return tuple(names)


def _enum_source(source, namespace):
    """Return ``source`` with each top-level Enum class finished, on a port with no metaclasses.

    Where ``enum`` is gamekit-compat's, a class isn't iterable until finished, so the game would stop at
    ``for d in Direction``. A decorator line goes above each ``class X(Enum):``, and ``namespace`` gets its
    function. The decorator takes the blank line above a class, or the bare ``@finish`` there,
    so traceback line numbers hold. A class under any other decorator is left to it. Other ports
    and scripts with no Enum class get ``source`` back unchanged.
    """
    lines = source.split("\n")
    marks = [n for n, line in enumerate(lines) if line.startswith("class ") and line.rstrip().endswith(_ENUM_HEADS) and (not lines[n - 1].startswith("@") or lines[n - 1].strip() in _FINISH_LINES)]
    if not marks:
        return source
    try:
        import enum
    except ImportError:
        return source
    finish = getattr(enum, "_iterable", None)
    if finish is None:
        return source
    namespace["_gamekit_enum"] = finish
    for n in reversed(marks):
        mark = "@_gamekit_enum(%r)" % (_member_names(lines, n),)
        if n and (not lines[n - 1].strip() or lines[n - 1].strip() in _FINISH_LINES):
            lines[n - 1] = mark
        else:
            lines.insert(n, mark)
    return "\n".join(lines)


def _install_pgz_modules(game_go):
    """Put gamekit's ``pgzrun`` and ``pgzero`` stand-ins on ``sys.modules`` for this run.

    ``gamekit-compat``'s own modules are left to answer. Any other ``pgzrun`` or ``pgzero``
    (such as a real Pygame Zero installed on a desktop) is shadowed for the run and restored
    afterward. Returns ``(name, previous)`` pairs to restore.
    """
    saved = []
    if not _ours("pgzrun"):
        saved.append(("pgzrun", sys.modules.get("pgzrun")))
        mod = _make_module("pgzrun")
        mod.go = game_go
        mod.__version__ = PGZERO_VERSION
        sys.modules["pgzrun"] = mod
    if not _ours("pgzero"):
        saved.append(("pgzero", sys.modules.get("pgzero")))
        mod = _make_module("pgzero")
        mod.__version__ = PGZERO_VERSION
        sys.modules["pgzero"] = mod
    return saved


def go():
    """Start the loop for the running game, or for the ``__main__`` script if none is running."""
    if _current is not None:
        return _current.go()
    import __main__ as main

    return _run(main, reset=False)


def run(target, display=None, events=None, touch=False, base=None, fps=60, frames=None,
        pygame=None, start_loop=True, fixed60=None, *,
        gamepad=_DEFAULT_GAMEPAD, audio_out=None, size=None):
    """Run a Pygame Zero script.

    A script's optional ``CONTROLS`` list of ``(control, action)`` string pairs
    is shown on its first frame and dismissed by a key or pad button press, click or tap.
    The game skips the card if neither ``events`` nor the display supplies an
    event callback. In headless tests with an event source, supply a dismissal
    or quit event to end the wait.

    Args:
        target (str | module | dict): A path to the script, a module, or a namespace dict.
        display (displaydev.DisplayDriver | None): Where to show it. If omitted, the board's
            display or a desktop window.
        events (callable | None): Returns a list of ``inputevents`` or None. If omitted,
            the display's ``get_events``, or else the board's ``touch_read`` as the left
            mouse button.
        touch (bool): Treat touches as the arrows and space.
        gamepad (GamepadMap | None): Use this map for pad input, or None to disable mapping.
            Omit it to use the default bindings.
        base (str | None): Folder holding ``images/`` and friends, the script's folder if omitted.
        fps (int): Frames a second to aim for.
        frames (int | None): Stop the automatic loop after this many game frames.
        pygame (module | None): A module to offer scripts as ``import pygame``. On desktop CPython,
            the default supplies gamekit's pygame stand-in.
        start_loop (bool): False returns the `Game` before its first frame, so a host can step it.
        fixed60 (bool | None): True runs the logic in 1/60 second steps, catching up after a slow
            frame; False runs `update` once a frame. None, the default, chooses 60 Hz steps when
            `update` takes no argument, so games written for Pygame Zero's 60 frames a second keep
            their speed when the board draws fewer, and once a frame when it takes `dt`.
        audio_out (callable | None): Open an AudioOut for the format gamekit requests.
            By default, gamekit chooses the output.
        size (tuple | str | None): Supply initial ``WIDTH`` and ``HEIGHT`` before the script runs.
            Pass ``(width, height)`` to set them or ``"display"`` to read them from the display.
            The script's own dimensions take precedence. None uses the usual script sizing.

    Returns:
        (Game): The game, after its loop ends (or before it begins, with ``start_loop=False``).
    """
    return _run(
        target, display=display, events=events, touch=touch, base=base, fps=fps,
        frames=frames, pygame=pygame, start_loop=start_loop, reset=True, fixed60=fixed60, gamepad=gamepad,
        audio_out=audio_out, size=size,
    )


def _run(target, display=None, events=None, touch=False, base=None, fps=60, frames=None,
         pygame=None, start_loop=True, reset=True, fixed60=None, *,
         gamepad=_DEFAULT_GAMEPAD, audio_out=None, size=None):
    global _current
    source = None
    if isinstance(target, str):
        path = target
        with open(path) as f:
            source = f.read()
        namespace = {"__name__": "__main__", "__file__": path}
        folder = _folder_of(path)
    elif isinstance(target, dict):
        namespace = target
        path = namespace.get("__file__")
        folder = _folder_of(path) if path else "."
    else:
        namespace = target.__dict__
        path = getattr(target, "__file__", None)
        folder = _folder_of(path) if path else "."
    if path is not None and source is None:
        try:
            with open(path) as f:
                source = f.read()
        except OSError:
            source = None
    game = Game(
        namespace, base or folder, display, events, touch, source, fps,
        reset=reset, fixed60=fixed60, gamepad=gamepad, audio_out=audio_out, size=size,
    )
    previous = _current
    _current = game
    game.loop = start_loop
    game.limit = frames
    desktop = _desktop()
    use_standin = pygame is None and desktop
    saved_pygame = _pygame_modules() if use_standin or pygame is not None else None
    if use_standin:
        game._host_pygame = saved_pygame
    # The names go in first, so an installed pgzrun that offers them too finds them there.
    game._shared = _share_builtins()
    saved_pgz = _install_pgz_modules(game.go)
    try:
        if use_standin:
            _restore_pygame_modules({})
            _load_pygame_standin()
        elif pygame is not None:
            sys.modules["pygame"] = pygame
        if isinstance(target, str):
            if desktop:
                _audio.engine._hold_output(game)
            exec(compile(_enum_source(source, namespace), path, "exec"), namespace)  # noqa: S102 - running the game script is the point
        if start_loop and not game.started:
            game.mainloop(frames)
        elif start_loop is False:
            game.start()
    except (Quit, SystemExit):
        game.close()
    except BaseException:
        game.close()
        raise
    finally:
        if (start_loop and not game._detached) or not game.started:
            game.close()
        elif desktop and _audio.engine.out is None:
            _audio.engine._release_output(game)
        for name, prev in saved_pgz:
            if prev is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = prev
        if saved_pygame is not None:
            _restore_pygame_modules(saved_pygame)
        game._host_pygame = None
        _current = previous
    return game
