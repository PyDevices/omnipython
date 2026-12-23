# SPDX-FileCopyrightText: 2024 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""
displaydev.pygamedisplay
"""

import boarddev

import sys
import time

import pygame as pg

from displaydev import _DESKTOP_WINDOW_CHROME_H, color_rgb
from displaydev._desktop import (
    DesktopDisplay,
    FrameRecorderMixin,
    desktop_work_area,
    maximized_auto_scale,
)
import inputevents
import keycodes

__all__ = ["PGDisplay", "get_events", "poll_event"]


def _pg_key_name(key):
    try:
        return pg.key.name(key)
    except Exception:
        return str(key)


_pg_displays = []


def _pg_window_cls():
    """Return public ``pygame.Window`` (pygame-ce) with software ``get_surface``/``flip``.

    Does **not** use ``pygame._sdl2.*``. Raises ``ImportError`` when the
    interpreter only has classic pygame (so ``board_config`` can fall back to SDL).
    """
    Window = getattr(pg, "Window", None)
    if Window is None or not hasattr(Window, "get_surface") or not hasattr(Window, "flip"):
        raise ImportError(
            "PGDisplay requires pygame-ce with public pygame.Window "
            "(get_surface/flip); classic pygame / pygame._sdl2 is not supported"
        )
    return Window


# Fail at import time (not only in PGDisplay.__init__) so board_config's
# try/except ImportError selects SDL when pygame-ce is absent.
_pg_window_cls()


def _window_id_of(window):
    if window is None:
        return None
    return getattr(window, "id", window)


def _display_for_window(window):
    wid = _window_id_of(window)
    if wid is None:
        return None
    for display in _pg_displays:
        if getattr(display, "_window_id", None) == wid:
            return display
    return None


def _panel_size(window=None):
    """Logical panel size for normalizing pygame finger coords (0..1 → pixels)."""
    d = _display_for_window(window)
    if d is None and _pg_displays:
        d = _pg_displays[0]
    if d is not None:
        return int(d.width), int(d.height)
    return 320, 240


def _handle_window_close(window):
    display = _display_for_window(window)
    if display is None or display is _pg_displays[0] or len(_pg_displays) <= 1:
        return inputevents.Quit(inputevents.QUIT)
    app = getattr(display, "app", None)
    if app is not None and callable(getattr(app, "remove_display", None)):
        app.remove_display(display)
    else:
        try:
            display.quit()
        except Exception:
            pass
        try:
            _pg_displays.remove(display)
        except ValueError:
            pass
    return None


def _convert(e):  # noqa: PLR0911 — one return per pygame event type
    """Convert a pygame event to an events namedtuple."""
    t = e.type
    if t == pg.QUIT:
        return inputevents.Quit(inputevents.QUIT)
    if t == getattr(pg, "WINDOWCLOSE", -1):
        return _handle_window_close(getattr(e, "window", None))
    window = getattr(e, "window", None)
    win = _window_id_of(window)
    display = _display_for_window(window)
    source_sized = getattr(display, "_source_sized", False)
    if t == pg.MOUSEMOTION:
        pos, rel = e.pos, e.rel
        if source_sized:
            viewport = display._source_viewport(*display._window.get_size())
            pos = display._source_point(*pos, viewport)
            if viewport[2] and viewport[3]:
                rel = int(rel[0] * display.width / viewport[2]), int(rel[1] * display.height / viewport[3])
        return inputevents.Motion(
            t,
            pos,
            rel,
            e.buttons,
            bool(getattr(e, "touch", False)),
            win,
        )
    if t in (pg.MOUSEBUTTONDOWN, pg.MOUSEBUTTONUP):
        pos = e.pos
        if source_sized:
            pos = display._source_point(*pos, display._source_viewport(*display._window.get_size()))
        return inputevents.Button(
            t,
            pos,
            e.button,
            bool(getattr(e, "touch", False)),
            win,
        )
    if t in (pg.FINGERDOWN, pg.FINGERUP, pg.FINGERMOTION):
        # Real OS multitouch (touchscreen). Same contract as sdldisplay SDL_FINGER*.
        # Not mouse-chord inject — trackpad OS-pinch still will not appear here.
        fx = float(getattr(e, "x", 0.0))
        fy = float(getattr(e, "y", 0.0))
        fid = int(getattr(e, "finger_id", getattr(e, "finger", 0)))
        if source_sized:
            w, h = display._window.get_size()
            pos = display._source_point(int(fx * w), int(fy * h), display._source_viewport(w, h))
        else:
            w, h = _panel_size(window)
            pos = int(fx * w), int(fy * h)
        return inputevents.Finger(t, pos, fid, win)
    if t == pg.MOUSEWHEEL:
        return inputevents.Wheel(
            t,
            bool(getattr(e, "flipped", False)),
            getattr(e, "x", 0),
            getattr(e, "y", 0),
            getattr(e, "precise_x", getattr(e, "x", 0)),
            getattr(e, "precise_y", getattr(e, "y", 0)),
            bool(getattr(e, "touch", False)),
            win,
        )
    if t in (pg.KEYDOWN, pg.KEYUP):
        # Match browser / SDL backends: drop OS auto-repeat KEYDOWNs.
        if t == pg.KEYDOWN and getattr(e, "repeat", False):
            return None
        return inputevents.Key(t, _pg_key_name(e.key), e.key, e.mod, getattr(e, "scancode", 0), win)
    if t == pg.JOYAXISMOTION:
        return inputevents.JoyAxisMotion(t, e.instance_id, e.axis, e.value / 32767.0)
    if t == pg.JOYBALLMOTION:
        return inputevents.JoyBallMotion(t, e.instance_id, e.ball, e.rel)
    if t == pg.JOYHATMOTION:
        return inputevents.JoyHatMotion(t, e.instance_id, e.hat, e.value)
    if t == pg.JOYBUTTONDOWN:
        return inputevents.JoyButtonDown(t, e.instance_id, e.button)
    if t == pg.JOYBUTTONUP:
        return inputevents.JoyButtonUp(t, e.instance_id, e.button)
    return inputevents.Unknown(t)


_REPAINT_EVENTS = (getattr(pg, "WINDOWSIZECHANGED", -1), getattr(pg, "WINDOWEXPOSED", -1))


def _process_pg_event(e):
    if e.type == pg.NOEVENT:
        return None
    if e.type in _REPAINT_EVENTS:
        display = _display_for_window(getattr(e, "window", None))
        if display is not None:
            display._repaint()
        return None
    if e.type == getattr(pg, "WINDOWCLOSE", -1) or e.type in inputevents.filter:
        return _convert(e)
    return None


def poll_event():
    """Non-blocking poll; return one events event or ``None`` (not for QUEUE ``read``)."""
    return _process_pg_event(pg.event.poll())


def get_events():
    """Drain the pygame queue; return a list of events or ``None``."""
    raw = pg.event.get()
    if not raw:
        return None
    eventlist = []
    for e in raw:
        evt = _process_pg_event(e)
        if evt is not None:
            eventlist.append(evt)
    return eventlist if eventlist else None


# Opened joystick handles, kept referenced so PyGame keeps delivering their
# events.  PyGame's joystick events (JOYAXISMOTION, JOYBUTTONDOWN, ...) already
# share events's numeric types and attribute names, so they flow through
# share events's numeric types once joysticks are opened.
_joysticks = []


def _init_joysticks() -> None:
    """
    Initialize the joystick subsystem and open all connected joysticks.

    Joysticks must be opened for PyGame to deliver their events.  Devices
    connected after startup are not hot-plugged (connect controllers before
    launching).  Failures are ignored so a missing joystick subsystem never
    breaks the display.
    """
    try:
        pg.joystick.init()
        for i in range(pg.joystick.get_count()):
            js = pg.joystick.Joystick(i)
            js.init()
            _joysticks.append(js)
    except Exception as exc:
        boarddev.log("displaydev.pygamedisplay", "Initializing Pygame joysticks failed.", exc, quiet=True)


class PGDisplay(FrameRecorderMixin, DesktopDisplay):
    """Emulate an LCD window with pygame-ce (``pygame.Window``).

    Requires pygame-ce with public ``Window.get_surface`` / ``Window.flip``
    (no ``pygame._sdl2``). Provides scrolling and rotation similar to a panel
    driver; scale is reduced when the window would not fit the desktop work area.

    Args:
        width (int, optional): Panel width in pixels. Defaults to 320.
        height (int, optional): Panel height in pixels. Defaults to 240.
        rotation (int, optional): Rotation in degrees. Defaults to 0.
        color_depth (int, optional): Bits per pixel. Defaults to 16.
        title (str, optional): Window title. Defaults to ``"displaydev"``.
        scale (float or None, optional): Window scale factor. Defaults to
            1.0. None, maximised only, picks the largest whole scale that
            keeps the panel at least 800x480, and 1 at the least.
        window_flags (int, optional): pygame display flags. Defaults to ``pg.SHOWN``.
        quiet (bool): Suppress init chatter when True.
        maximized (bool): Open the window maximised, the panel its client
            area divided by ``scale`` and rounded down, turned the way
            ``width`` and ``height`` say (their size is then ignored). The
            panel keeps that size if the window is restored or resized.

    Attributes:
        color_depth (int): Bits per pixel.
        touch_scale (float): Scale used to map host pointer coords into panel space.
        needs_refresh (bool): True — ``appdev.App`` drives periodic ``show()``.
    """

    needs_refresh = True
    quit_chord = (keycodes.K_q, keycodes.KMOD_CTRL)

    def __init__(
        self,
        width=320,
        height=240,
        rotation=0,
        color_depth=16,
        title="displaydev",
        scale=1.0,
        window_flags=pg.SHOWN,
        *,
        quiet=False,
        maximized=False,
    ):
        self._maximized = bool(maximized)
        # Only a pygame that can scale picks its own scale.
        self._auto_scale = scale is None and hasattr(pg.transform, "scale_by")
        no_scale = scale is None
        if no_scale:
            scale = 1.0
        self._width = width
        self._height = height
        self._rotation = rotation
        self.color_depth = color_depth
        self._title = title
        self._window_flags = window_flags
        self._scale = scale
        self.touch_scale = scale
        self._buffer = None
        self._pg_window = None
        self._window_id = None
        self._window = None  # Window.get_surface() display surface
        self.app = None
        self._render_dirty = False
        self._show_pending = False
        self._requires_byteswap = False
        self._frame_recorder = None
        if self._maximized and scale <= 0:
            raise ValueError("PGDisplay: scale must be above 0, not %r" % (scale,))
        if no_scale and not self._maximized:
            raise ValueError("PGDisplay: scale=None picks a scale only when maximized")

        self._bytes_per_pixel = color_depth // 8

        # Fail early if this interpreter lacks pygame-ce Window (e.g. system python3).
        _pg_window_cls()

        if self._scale != 1 and not hasattr(pg.transform, "scale_by"):
            if not quiet:
                boarddev.log("displaydev.pygamedisplay", f"PGDisplay scale is {self._scale}, but Pygame {pg.ver} does not support scaling.")
            self._scale = 1

        pg.init()
        ux, uy, desktop_w, desktop_h = desktop_work_area()
        if desktop_w <= 0 or desktop_h <= 0:
            try:
                info = pg.display.Info()
                desktop_w, desktop_h = info.current_w, info.current_h
                ux, uy = 0, 0
            except Exception as exc:
                boarddev.log("displaydev.pygamedisplay", "Reading the Pygame screen size failed.", exc, quiet=True)
                desktop_w, desktop_h = 0, 0
        self._work_area = (ux, uy, desktop_w, desktop_h)
        if self._auto_scale and desktop_w > 0 and desktop_h > 0:
            # Restored, the window is the panel at the scale the work area
            # would pick; maximised, its real client area picks again.
            self._scale = float(maximized_auto_scale(desktop_w, desktop_h))
        requested = self._scale
        self._scale = self._fit_scale(desktop_w, desktop_h, quiet)
        # Maximised, the scale divides the client area, so it never shrinks;
        # the fitted one only sizes the window it restores to.
        self._restore_scale = self._scale
        if self._maximized:
            self._scale = requested
        self.touch_scale = self._scale
        _init_joysticks()

        self._buffer = pg.Surface(size=(self._width, self._height), depth=self.color_depth)
        self._buffer.fill((0, 0, 0))

        super().__init__(quiet=quiet)
        # DisplayDriver.__init__ used to reset touch_scale to 1.0; keep window scale
        # so HostEventsDevice maps pygame coords into panel space.
        self.touch_scale = self._scale
        # System-wide pygame queue drain (same callable on every PGDisplay).
        self.get_events = get_events
        if self not in _pg_displays:
            _pg_displays.append(self)

    ############### Required API Methods ################

    def _lock_window_size(self) -> None:
        """Keep the OS window fixed to the scaled panel size (not user-resizable)."""
        win = self._pg_window
        if win is not None:
            try:
                win.resizable = False
            except Exception as exc:
                boarddev.log("displaydev.pygamedisplay", "Locking the Pygame window size failed.", exc, quiet=True)

    def _place_window(self, win_w, win_h) -> None:
        """Center the window in the usable work area (taskbar / chrome aware)."""
        win = self._pg_window
        if win is None:
            return
        ux, uy, uw, uh = getattr(self, "_work_area", (0, 0, 0, 0))
        if uw <= 0 or uh <= 0:
            return
        x = ux + max(0, (uw - win_w) // 2)
        y = uy + _DESKTOP_WINDOW_CHROME_H + max(0, (uh - _DESKTOP_WINDOW_CHROME_H - win_h) // 2)
        try:
            win.position = (x, y)
        except Exception as exc:
            boarddev.log("displaydev.pygamedisplay", "Positioning the Pygame window failed.", exc, quiet=True)

    def init(self) -> None:
        """
        Initializes the display instance.  Called by __init__ and rotation setter.
        """
        if self._source_sized:
            self._reset_vscroll()
            return
        win_w = int(self.width * self._scale)
        win_h = int(self.height * self._scale)
        Window = _pg_window_cls()
        if self._maximized:
            if self._pg_window is None:
                self._open_maximized(Window)
            self._window = self._pg_window.get_surface()
            self._reset_vscroll()
            return
        if self._pg_window is None:
            self._pg_window = Window(title=self._title, size=(win_w, win_h))
            self._window_id = int(self._pg_window.id)
        else:
            try:
                self._pg_window.size = (win_w, win_h)
                self._pg_window.title = self._title
            except Exception as exc:
                boarddev.log("displaydev.pygamedisplay", "Updating the Pygame window failed.", exc, quiet=True)
        self._window = self._pg_window.get_surface()
        self._lock_window_size()
        self._place_window(win_w, win_h)

        # Full-height scroll region, no repaint during init.
        self._reset_vscroll()

    def _open_maximized(self, Window, timeout_s=1.5):
        """Open the window maximised and make the panel its client over the scale.

        A desktop may maximise a window a little after it appears, so this
        waits until the size has moved off the one asked for and held still,
        or *timeout_s* has passed, and then takes whatever size it has.
        """
        restore = self._restore_scale
        created = (int(self.width * restore), int(self.height * restore))
        window = Window(title=self._title, size=created, resizable=True, maximized=True)
        self._pg_window = window
        self._window_id = int(window.id)
        size = tuple(window.size)
        deadline = time.time() + timeout_s
        held = 0
        last = size
        while time.time() < deadline:
            pg.event.pump()
            size = tuple(window.size)
            if size != created and size == last:
                held += 1
                if held >= 5:
                    break
            else:
                held = 0
            last = size
            time.sleep(0.02)
        if self._auto_scale:
            self._scale = self.touch_scale = float(maximized_auto_scale(size[0], size[1]))
        w = max(1, int(size[0] / self._scale))
        h = max(1, int(size[1] / self._scale))
        if (self._rotation // 90) & 1:
            self._width, self._height = h, w
        else:
            self._width, self._height = w, h
        self._buffer = pg.Surface(size=(w, h), depth=self.color_depth)
        self._buffer.fill((0, 0, 0))

    def set_source_size(self, width, height):
        """Set the drawing size and fit it to the open window with black bars."""
        self._check_source_size(width, height)
        buffer = pg.Surface(size=(width, height), depth=self.color_depth)
        buffer.fill((0, 0, 0))
        self._buffer = buffer
        self.touch_scale = 1.0
        self._set_source_dimensions(width, height)

    def blit_rect(self, buffer: memoryview, x: int, y: int, w: int, h: int):
        """
        Blit a buffer into the logical framebuffer.  Compositing is deferred until ``show()``.
        """

        if (
            self.color_depth == 16
            and sys.byteorder == "little"
            and self._buffer.get_masks() == (0xF800, 0x07E0, 0x001F, 0)
            and type(buffer) in (bytes, bytearray, memoryview)
            and isinstance(x, int)
            and isinstance(y, int)
            and isinstance(w, int)
            and isinstance(h, int)
            and w > 0
            and h > 0
        ):
            with memoryview(buffer) as pixels:
                if pixels.ndim == 1 and pixels.format == "B" and len(pixels) >= w * h * 2:
                    self._blit_rgb565(pixels, x, y, w, h)
                else:
                    self._blit_colors(buffer, x, y, w, h)
        else:
            self._blit_colors(buffer, x, y, w, h)
        self._render_dirty = True
        return (x, y, w, h)

    def _blit_rgb565(self, pixels, x, y, w, h):
        # The surface clip uses actual surface coordinates, even after rotation.
        clip = self._buffer.get_clip()
        left, top = max(x, clip.left), max(y, clip.top)
        right, bottom = min(x + w, clip.right), min(y + h, clip.bottom)
        if left >= right or top >= bottom:
            return

        source_pitch = w * 2
        surface_pitch = self._buffer.get_pitch()
        source_start = (top - y) * source_pitch + (left - x) * 2
        surface_start = top * surface_pitch + left * 2
        row_bytes = (right - left) * 2
        rows = bottom - top

        with memoryview(self._buffer.get_buffer()) as surface:
            if row_bytes == source_pitch == surface_pitch:
                count = rows * row_bytes
                surface[surface_start : surface_start + count] = pixels[source_start : source_start + count]
            else:
                for _ in range(rows):
                    surface[surface_start : surface_start + row_bytes] = pixels[source_start : source_start + row_bytes]
                    surface_start += surface_pitch
                    source_start += source_pitch

    def _blit_colors(self, buffer, x, y, w, h):
        # RGB triples and other color sequences need pygame's pixel mapping.
        for i in range(h):
            for j in range(w):
                pixel_index = (i * w + j) * self._bytes_per_pixel
                color = color_rgb(buffer[pixel_index : pixel_index + self._bytes_per_pixel])
                self._buffer.set_at((x + j, y + i), color)

    def fill_rect(self, x: int, y: int, w: int, h: int, c: int):
        """
        Fill a rectangle in the logical framebuffer.  Compositing is deferred until ``show()``.
        """
        fillRect = pg.Rect(x, y, w, h)
        self._buffer.fill(color_rgb(c), fillRect)
        self._render_dirty = True
        return (x, y, w, h)

    def pixel(self, x: int, y: int, c: int):
        """
        Set a pixel on the display.

        Args:
            x (int): The x-coordinate of the pixel.
            y (int): The y-coordinate of the pixel.
            c (int): The color of the pixel.

        Returns:
            (tuple): A tuple containing the x, y, w & h values.
        """
        return self.blit_rect(bytearray(c.to_bytes(2, "little")), x, y, 1, 1)

    ############### API Method Overrides ################

    def _rotation_helper(self, value):
        """
        Helper function for the rotation setter.
        """
        if (angle := (value % 360) - (self._rotation % 360)) != 0:
            tempBuffer = pg.transform.rotate(self._buffer, -angle)
            self._buffer = tempBuffer

    ############### Class Specific Methods ##############

    def _video_active(self) -> bool:
        """True while pygame is initialized and this window is live."""
        if getattr(self, "_deinitialized", False):
            return False
        if self._pg_window is None or self._window is None:
            return False
        try:
            return bool(pg.get_init())
        except pg.error:
            return False

    def capture_rgb(self):
        """Return the visible window as ``(RGB24 bytes, width, height)``."""
        if not self._video_active():
            raise RuntimeError("pygame display is not active")
        self.show()
        width, height = self._window.get_size()
        return self._window_rgb(), width, height

    def _window_rgb(self):
        """Export the composed visible window as packed RGB24 bytes."""
        if hasattr(pg.image, "tobytes"):
            return pg.image.tobytes(self._window, "RGB")
        return pg.image.tostring(self._window, "RGB")

    def render(self, renderRect=None) -> None:
        """
        Composite the logical framebuffer to the window.  Called from ``show()`` when draws are pending.
        """
        if not self._video_active():
            return
        x0 = y0 = 0
        sx = sy = self._scale
        if self._source_sized:
            x0, y0, w, h = self._source_viewport(*self._window.get_size())
            if not w or not h:
                return
            buffer = pg.transform.scale(self._buffer, (w, h))
            self._window.fill((0, 0, 0))
            sx, sy = w / self.width, h / self.height
            renderRect = None
        else:
            buffer = pg.transform.scale_by(self._buffer, sx) if sx != 1 else self._buffer
        if not (y_start := self.vscsad()):
            if renderRect is not None:
                x, y, w, h = renderRect
                renderRect = pg.Rect(x * sx, y * sy, w * sx, h * sy)
                dest = renderRect
            else:
                dest = (x0, y0)
            self._window.blit(buffer, dest, renderRect)
        else:
            # Ignore renderRect and render the entire buffer to the window in four steps
            y_start *= sy
            tfa = self._tfa * sy
            vsa = self._vsa * sy
            bfa = self._bfa * sy
            width = self.width * sx

            if tfa > 0:
                tfaRect = pg.Rect(0, 0, width, tfa)
                self._window.blit(buffer, (x0, y0), tfaRect)

            vsaTopHeight = vsa + tfa - y_start
            vsaTopSrcRect = pg.Rect(0, y_start, width, vsaTopHeight)
            vsaTopDestRect = pg.Rect(x0, y0 + tfa, width, vsaTopHeight)
            self._window.blit(buffer, vsaTopDestRect, vsaTopSrcRect)

            vsaBtmHeight = vsa - vsaTopHeight
            vsaBtmSrcRect = pg.Rect(0, tfa, width, vsaBtmHeight)
            vsaBtmDestRect = pg.Rect(x0, y0 + tfa + vsaTopHeight, width, vsaBtmHeight)
            self._window.blit(buffer, vsaBtmDestRect, vsaBtmSrcRect)

            if bfa > 0:
                bfaRect = pg.Rect(0, tfa + vsa, width, bfa)
                self._window.blit(buffer, (x0, y0 + int(tfa + vsa)), bfaRect)

    def _repaint(self) -> None:
        """Draw the panel again after the window was resized or uncovered.

        A resized window has a new surface, and an app that draws nothing new
        would leave what the desktop kept until its next frame. The panel
        keeps its size: in a smaller window, its right and bottom are cut off.
        """
        if not self._video_active():
            return
        self._window = self._pg_window.get_surface()
        self._window.fill((0, 0, 0))
        self._render_dirty = True
        self.show()

    def show(self, _timer=None) -> None:
        """
        Show the display.
        """
        if not self._video_active():
            return
        if self._render_dirty:
            self.render()
            self._render_dirty = False
        if self._frame_recorder is not None:
            self._record_frame(self._window_rgb())
        try:
            self._pg_window.flip()
        except pg.error:
            if getattr(self, "_deinitialized", False):
                return
            raise

    def quit(self, code: int = 0, force: bool = False) -> None:
        """Release pygame resources (REPL-safe unless ``force=True``)."""
        self.deinit()
        if not force:
            return
        try:
            import os

            os._exit(code)
        except Exception:
            pass
        raise SystemExit(code)

    def _deinit(self) -> None:
        """Release this window; quit pygame only when no PGDisplay remains."""
        self.close_frame_recorder()
        try:
            _pg_displays.remove(self)
        except ValueError:
            pass
        window = self._pg_window
        self._pg_window = None
        self._window = None
        self._window_id = None
        self.app = None
        if window is not None:
            try:
                window.destroy()
            except Exception:
                pass
        if _pg_displays:
            return
        global _joysticks
        try:
            pg.joystick.quit()
        except Exception:
            pass
        _joysticks = []
        try:
            pg.quit()
        except Exception:
            pass
        self._window = None
        self._buffer = None
