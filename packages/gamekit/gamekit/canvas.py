# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031

"""The pixels a game draws into: a framebuffer, the logical canvas over it, and blits."""

import gc
import math
import struct

import pygraphics

from .colors import rgba, to565

try:
    import pixelops
    from uctypes import addressof
except ImportError:
    pixelops = addressof = None

# The ESP32-P4's pixel accelerator, which also needs `addressof` to check a buffer's alignment.
# Elsewhere `pixelops` runs in software, which is slower than the code below, so it is not used.
_ppa = pixelops if pixelops is not None and pixelops.HARDWARE else None
# The accelerator writes whole 64-byte cache lines, so it needs a buffer that starts on one.
_LINE = 64
# Below these sizes the CPU is quicker than the accelerator's setup.
_FILL_MIN = 4096
_COPY_MIN = 16384

_unpack_from = struct.unpack_from
_pack_into = struct.pack_into
# A newer `pygraphics` resizes a buffer by nearest pixel itself.
_scale_buffer = getattr(pygraphics, "scale_buffer", None)


def _drop_opaque_alpha(alpha):
    """Keep the alpha plane only when it contains some transparency."""
    if not alpha or (alpha[0] == 255 and alpha[-1] == 255 and alpha.count(b"\xff") == len(alpha)):
        return None
    return alpha


def _ppa_writes(buf, size):
    """Whether the accelerator can write ``size`` bytes of picture into ``buf``."""
    return _ppa is not None and addressof(buf) % _LINE == 0 and len(buf) >= -(-size // _LINE) * _LINE


class _Cache:
    """A least-recently-used store with a ceiling on its bytes and its entries.

    Pictures and text layouts are rebuilt only when asked for again after they were pushed out,
    so a game that makes many variants can't grow the heap without limit.
    """

    def __init__(self, max_bytes, max_items):
        self.max_bytes = max_bytes
        self.max_items = max_items
        self.items = {}
        self.size = 0
        self._tick = 0

    def get(self, key):
        """Return what ``key`` holds and mark it recently used, or None."""
        entry = self.items.get(key)
        if entry is None:
            return None
        self._tick += 1
        entry[2] = self._tick
        return entry[0]

    def put(self, key, value, size):
        """Keep ``value`` costing ``size`` bytes, dropping the stalest entries to make room.

        A value bigger than the whole budget is not kept.
        """
        old = self.items.pop(key, None)
        if old is not None:
            self.size -= old[1]
        if size > self.max_bytes:
            return
        while self.items and (self.size + size > self.max_bytes or len(self.items) >= self.max_items):
            stalest = None
            for k, entry in self.items.items():
                if stalest is None or entry[2] < self.items[stalest][2]:
                    stalest = k
            self.size -= self.items.pop(stalest)[1]
        self._tick += 1
        self.items[key] = [value, size, self._tick]
        self.size += size

    def clear(self):
        self.items.clear()
        self.size = 0


# Scaled, turned and flipped copies of pictures and surfaces share this budget. It starts at 2 MiB,
# and a game on a bigger screen gets more, so its screen-sized pictures aren't scaled again each frame.
_VARIANT_BYTES = 2 * 1024 * 1024
_variants = _Cache(_VARIANT_BYTES, 128)


def _budget_variants(screen_w, screen_h):
    """Budget the shared copies for a screen: six framebuffers, within a quarter of free memory.

    The budget never drops below 2 MiB. CPython doesn't report free memory, so nothing caps it there.
    """
    budget = 6 * screen_w * screen_h * 2
    if hasattr(gc, "mem_free"):
        gc.collect()
        # What the cache already holds can be given back, so it counts as free.
        budget = min(budget, (gc.mem_free() + _variants.size) // 4)
    _variants.max_bytes = max(_VARIANT_BYTES, budget)


def _cost(bitmap):
    """Bytes a bitmap holds."""
    return len(bitmap.pix) + (len(bitmap.alpha) if bitmap.alpha is not None else 0)


class Bitmap:
    """A picture in device pixels: RGB565 bytes and, if it has soft edges, one alpha byte a pixel.

    Args:
        w (int): Width in pixels.
        h (int): Height in pixels.
        pix (bytearray): ``w * h * 2`` bytes of native-order RGB565.
        alpha (bytearray | None): ``w * h`` bytes of opacity, or None if it is opaque.
    """

    def __init__(self, w, h, pix, alpha=None):
        self.w = w
        self.h = h
        self.pix = pix
        self.alpha = alpha

    def scaled(self, nw, nh):
        """Return a copy resized to ``nw`` by ``nh`` by nearest pixel."""
        nw = max(1, int(nw))
        nh = max(1, int(nh))
        if nw == self.w and nh == self.h:
            return self
        if _scale_buffer is not None:
            pix = _scale_buffer(self.pix, self.w, self.h, nw, nh, 2)
            alpha = None if self.alpha is None else _scale_buffer(self.alpha, self.w, self.h, nw, nh, 1)
            return Bitmap(nw, nh, pix, _drop_opaque_alpha(alpha))
        cols = [(x * self.w) // nw for x in range(nw)]
        pix = bytearray(nw * nh * 2)
        alpha = bytearray(nw * nh) if self.alpha is not None else None
        alpha_view = memoryview(alpha) if alpha is not None else None
        fmt = "<%dH" % nw
        last = -1
        row = None
        arow = None
        for y in range(nh):
            sy = (y * self.h) // nh
            if sy != last:
                last = sy
                src = _unpack_from("<%dH" % self.w, self.pix, sy * self.w * 2)
                row = [src[c] for c in cols]
                if alpha is not None:
                    a = self.alpha[sy * self.w:(sy + 1) * self.w]
                    arow = bytes([a[c] for c in cols])
            _pack_into(fmt, pix, y * nw * 2, *row)
            if alpha_view is not None:
                alpha_view[y * nw:(y + 1) * nw][:] = arow
        return Bitmap(nw, nh, pix, _drop_opaque_alpha(alpha))

    def flipped(self, horizontal, vertical):
        """Return a mirrored copy."""
        pix = bytearray(len(self.pix))
        alpha = bytearray(len(self.alpha)) if self.alpha is not None else None
        w, h = self.w, self.h
        for y in range(h):
            sy = h - 1 - y if vertical else y
            row = _unpack_from("<%dH" % w, self.pix, sy * w * 2)
            if horizontal:
                row = tuple([row[w - 1 - i] for i in range(w)])
            _pack_into("<%dH" % w, pix, y * w * 2, *row)
            if alpha is not None:
                a = self.alpha[sy * w:(sy + 1) * w]
                if horizontal:
                    a = bytes([a[w - 1 - i] for i in range(w)])
                alpha[y * w:(y + 1) * w] = a
        return Bitmap(w, h, pix, alpha)

    def rotated(self, degrees):
        """Return a copy turned counter-clockwise by ``degrees``, grown to hold every corner.

        The new corners are transparent. Pixels are taken from the nearest source pixel.
        """
        import math

        rad = math.radians(degrees)
        cos_a = math.cos(rad)
        sin_a = math.sin(rad)
        w, h = self.w, self.h
        nw = max(1, math.ceil(abs(w * cos_a) + abs(h * sin_a) - 1e-6))
        nh = max(1, math.ceil(abs(w * sin_a) + abs(h * cos_a) - 1e-6))
        pix = bytearray(nw * nh * 2)
        alpha = bytearray(nw * nh)
        src_alpha = self.alpha
        scx = w / 2.0
        scy = h / 2.0
        dcx = nw / 2.0
        dcy = nh / 2.0
        src = memoryview(self.pix)
        for y in range(nh):
            dy = y + 0.5 - dcy
            base = y * nw
            for x in range(nw):
                dx = x + 0.5 - dcx
                sx = int(dx * cos_a - dy * sin_a + scx)
                sy = int(dx * sin_a + dy * cos_a + scy)
                if 0 <= sx < w and 0 <= sy < h:
                    at = sy * w + sx
                    pix[(base + x) * 2:(base + x) * 2 + 2] = src[at * 2:at * 2 + 2]
                    alpha[base + x] = src_alpha[at] if src_alpha is not None else 255
        return Bitmap(nw, nh, pix, alpha)


def _clip(x, y, w, h, bx0, by0, bx1, by1):
    """Clip ``x, y, w, h`` to a box; return ``(sx, sy, w, h)`` of what survives or None."""
    x0 = max(x, bx0)
    y0 = max(y, by0)
    x1 = min(x + w, bx1)
    y1 = min(y + h, by1)
    if x1 <= x0 or y1 <= y0:
        return None
    return x0 - x, y0 - y, x1 - x0, y1 - y0


def _blend565(dst, src, alpha):
    """Blend one RGB565 pixel over another at 0..255 opacity."""
    inv = 255 - alpha
    r = (((src >> 11) & 31) * alpha + ((dst >> 11) & 31) * inv) // 255
    g = (((src >> 5) & 63) * alpha + ((dst >> 5) & 63) * inv) // 255
    b = ((src & 31) * alpha + (dst & 31) * inv) // 255
    return (r << 11) | (g << 5) | b


class Canvas:
    """The framebuffer a game draws into, and the transform from its logical size.

    A game's ``WIDTH`` and ``HEIGHT`` are the logical canvas. It is scaled by the largest
    factor that fits the screen and centred, and the bars left over stay black. Everything
    takes logical coordinates and turns them into device pixels here, so art is baked at the
    device size once and never resized per frame. When the logical size equals the screen,
    the scale is 1 and nothing is converted.

    Args:
        width (int): Logical width.
        height (int): Logical height.
        screen_w (int | None): Device width, ``width`` if omitted.
        screen_h (int | None): Device height, ``height`` if omitted.
        buf (bytearray | memoryview | None): ``screen_w * screen_h * 2`` bytes of RGB565 to draw
            into, such as a display's back framebuffer. A new ``bytearray`` if omitted.
    """

    def __init__(self, width, height, screen_w=None, screen_h=None, buf=None):
        self.width = width
        self.height = height
        self.screen_w = screen_w or width
        self.screen_h = screen_h or height
        self.scale = min(self.screen_w / width, self.screen_h / height)
        if abs(self.scale - 1) < 1e-9:
            self.scale = 1
        self.out_w = max(1, round(width * self.scale))
        self.out_h = max(1, round(height * self.scale))
        self.ox = (self.screen_w - self.out_w) // 2
        self.oy = (self.screen_h - self.out_h) // 2
        self._buf = None
        self._fb = None
        self._rows = []
        self._drawn = 0
        self._batch = None
        self._target = None
        self._batching = None
        self._shapes = False
        self._lines = {}
        self._last_lines = {}
        self._fresh = False
        self._sync_from = None
        self._barred = []
        self._spilled = False
        self.rebind(buf if buf is not None else bytearray(self.screen_w * self.screen_h * 2))
        self.letterboxed = self.out_w != self.screen_w or self.out_h != self.screen_h
        self._blend = None

    @property
    def fb(self):
        if self._rows:
            self._flush()
        return self._fb

    @fb.setter
    def fb(self, value):
        self._flush()
        self._fb = value

    @property
    def buf(self):
        if self._rows:
            self._flush()
        return self._buf

    @buf.setter
    def buf(self, value):
        self._flush()
        self._buf = value

    # A frame's sprites are queued and drawn in one call. Reading `fb` or `buf` draws the queue first.
    def _draw_batch(self, fb, rows):
        """Draw ``(buf, alpha, x, y, w, h[, opacity])`` records in order. Every use of the call is here."""
        fb.blit_batch(rows)

    def _probe_batch(self):
        """Return 2 if `blit_batch` draws sprites and shapes as expected, 1 for sprites only, else 0."""
        if self._blend is None:
            self._blend = self._probe_blend()
        if not self._blend or not hasattr(self._fb, "blit_batch"):
            return 0
        try:
            probe = pygraphics.FrameBuffer(bytearray(8), 2, 2, pygraphics.RGB565, areas=False)
            probe.fill(0)
            self._draw_batch(probe, [(bytes([0xFF, 0xFF] * 4), bytes([255, 0, 128, 255]), 0, 0, 2, 2, 255)])
            got = [probe.pixel(0, 0), probe.pixel(1, 0), probe.pixel(0, 1), probe.pixel(1, 1)]
            want = [0xFFFF, 0, _blend565(0, 0xFFFF, 128), 0xFFFF]
            if not all(abs(a - b) <= 0x0841 for a, b in zip(got, want)):
                return 0
        except Exception:  # noqa: BLE001 - any failure means batches are unusable
            return 0
        try:
            # The same call takes shape records in pygraphics that has them, and refuses them otherwise.
            probe.fill(0)
            self._draw_batch(probe, [(4, 0, 0, 2, 1, 0xFFFF, 0, bytes([255, 0])), (2, 1, 1, 1, 1, 0x07E0, 1, None)])
            return 2 if (probe.pixel(0, 0), probe.pixel(1, 0), probe.pixel(1, 1)) == (0xFFFF, 0, 0x07E0) else 1
        except Exception:  # noqa: BLE001
            return 1

    def _begin_draw(self):
        """Start queuing a frame's sprites, if pygraphics can draw them in one call."""
        if self._batching is None:
            self._batching = self._probe_batch()
        if self._batching:
            self._target = self._viewport_fb() if self.letterboxed else self._fb
            self._batch = self._rows
            self._shapes = self._batching == 2
            # Keep the lines of the frame just drawn and drop the ones before it, so lines that move don't pile up.
            # A frame that found every line already cached changes nothing, so a still scene pays nothing.
            if self._fresh:
                self._last_lines, self._lines = self._lines, self._last_lines
                self._lines.clear()
                self._fresh = False
            else:
                self._last_lines.clear()

    def _flush(self):
        rows = self._rows
        if rows:
            self._drawn += 1  # records queued before this are drawn, so their owners may rewrite them
            try:
                self._draw_batch(self._target, rows)
            finally:
                rows.clear()

    def _end_draw(self):
        try:
            self._flush()
        finally:
            self._batch = self._target = None

    def _queueing(self):
        """True if a shape can join the batch: the picture on show has been copied, so the order holds."""
        return self._shapes and self._batch is not None and self._sync_from is None

    def _shape(self, kind, x, y, w, h, colour, fill=0, mask=None):
        """Draw a shape at device pixels now, or queue it relative to the viewport."""
        if self._queueing():
            ox, oy = self.ox, self.oy
            if kind == 1:  # a line ends at (w, h)
                self._rows.append((1, x - ox, y - oy, w - ox, h - oy, colour, 0, None))
            else:
                self._rows.append((kind, x - ox, y - oy, w, h, colour, fill, mask))
            return
        fb = self.fb
        if kind == 1:
            fb.line(x, y, w, h, colour)
        elif kind == 2:
            fb.rect(x, y, w, h, colour, fill)
        else:
            fb.circle(x, y, w, colour, fill)

    def rebind(self, buf, sync_from=None):
        """Draw into ``buf`` from now on, which must hold ``screen_w * screen_h * 2`` bytes.

        Args:
            buf (bytearray | memoryview): The new buffer to draw into.
            sync_from (bytearray | memoryview | None): The picture on show, which ``buf`` is
                brought up to date with before the first draw that doesn't replace it all. A
                frame that starts with `clear` or an opaque canvas-sized blit skips the copy.
        """
        self.buf = buf
        self._sync_from = sync_from
        self.fb = pygraphics.FrameBuffer(buf, self.screen_w, self.screen_h, pygraphics.RGB565, areas=False)
        self._viewport = None
        self._accel = _ppa_writes(buf, self.screen_w * self.screen_h * 2)

    def _drawing_canvas(self):
        """Return the canvas a game draws into: one at the game's own size if the accelerator
        can enlarge it into this one exactly, else this canvas.

        The accelerator scales in sixteenths, so a ratio it can't make is found here, by trying
        it, and the game draws at full size instead.
        """
        if not self._accel or self.scale <= 1:
            return self
        size = self.width * self.height * 2
        padded = -(-size // _LINE) * _LINE
        raw = bytearray(padded + _LINE - 1)
        start = -addressof(raw) % _LINE
        canvas = Canvas(self.width, self.height, buf=memoryview(raw)[start:start + padded])
        try:
            self._scale_from(canvas)
        except OSError:
            return self
        return canvas

    def _scale_from(self, canvas):
        """Enlarge a logical canvas into this canvas's viewport. Raises ``OSError`` if the accelerator can't."""
        _ppa.srm(canvas.buf, self.width, self.height, self.buf, self.screen_w, self.screen_h,
                 x=self.ox, y=self.oy, w=self.out_w, h=self.out_h, hardware=True)

    # -- logical to device ----------------------------------------------------

    def dx(self, x):
        """Device column of a logical x."""
        return self.ox + round(x * self.scale)

    def dy(self, y):
        """Device row of a logical y."""
        return self.oy + round(y * self.scale)

    def ds(self, length):
        """Device length of a logical length, at least 1 for anything above 0."""
        value = round(length * self.scale)
        return value if value > 0 or length <= 0 else 1

    def logical(self, px, py):
        """Logical point under a device pixel."""
        return ((px - self.ox) / self.scale, (py - self.oy) / self.scale)

    def device_rect(self, x, y, w, h):
        """Device ``(x, y, w, h)`` for a logical rectangle; edges round, so neighbours tile."""
        left = self.dx(x)
        top = self.dy(y)
        return left, top, self.dx(x + w) - left, self.dy(y + h) - top

    # -- drawing --------------------------------------------------------------

    def sync(self):
        """Copy the picture on show into the buffer, if it hasn't been yet, so a frame can build on it."""
        source = self._sync_from
        if source is None:
            return
        self._flush()
        self._sync_from = None
        if self._accel and self.out_w * self.out_h >= _COPY_MIN:
            # Each buffer keeps its own black bars, so only the viewport needs to come across.
            _ppa.srm(source, self.screen_w, self.screen_h, self.buf, self.screen_w, self.screen_h,
                     src_rect=(self.ox, self.oy, self.out_w, self.out_h),
                     x=self.ox, y=self.oy, w=self.out_w, h=self.out_h, hardware=True)
        else:
            memoryview(self.buf)[:] = memoryview(source)

    def covered(self):
        """Say the whole logical canvas is about to be repainted, so the old picture isn't needed."""
        self._sync_from = None

    def _spill(self, x, y, w, h):
        """Note a device rectangle just drawn that may reach the bars, so `bars` paints them again."""
        if x < self.ox or y < self.oy or x + w > self.ox + self.out_w or y + h > self.oy + self.out_h:
            self._spilled = True

    def bars(self):
        """Paint the letterbox bars black, unless this buffer's are still black.

        A buffer keeps its bars until a draw reaches past the logical canvas. The two buffers of a
        double-buffered display are each painted once, and then again only after such a draw.
        """
        if not self.letterboxed:
            return
        buf = self.buf
        if not self._spilled and any(done is buf for done in self._barred):
            return
        self._spilled = False
        self._barred = [done for done in self._barred if done is not buf][-1:] + [buf]
        fb = self.fb
        sw, sh = self.screen_w, self.screen_h
        if self.oy:
            fb.fill_rect(0, 0, sw, self.oy, 0)
        if sh - self.oy - self.out_h > 0:
            fb.fill_rect(0, self.oy + self.out_h, sw, sh - self.oy - self.out_h, 0)
        if self.ox:
            fb.fill_rect(0, self.oy, self.ox, self.out_h, 0)
        if sw - self.ox - self.out_w > 0:
            fb.fill_rect(self.ox + self.out_w, self.oy, sw - self.ox - self.out_w, self.out_h, 0)

    def clear(self, color=(0, 0, 0)):
        """Fill the whole logical canvas with a colour."""
        r, g, b, _ = rgba(color)
        self._sync_from = None
        self._fill(self.ox, self.oy, self.out_w, self.out_h, r, g, b)

    def _fill(self, x, y, w, h, r, g, b):
        if self._accel and w * h >= _FILL_MIN:
            _ppa.fill(self.buf, self.screen_w, self.screen_h, (r << 16) | (g << 8) | b, x=x, y=y, w=w, h=h)
        else:
            self.fb.fill_rect(x, y, w, h, to565(r, g, b))

    def fill_rect(self, x, y, w, h, color):
        """Fill a logical rectangle, blending if the colour has an alpha below 255."""
        dx, dy, dw, dh = self.device_rect(x, y, w, h)
        r, g, b, a = rgba(color)
        clipped = _clip(dx, dy, dw, dh, self.ox, self.oy, self.ox + self.out_w, self.oy + self.out_h)
        if clipped is None:
            return
        sx, sy, cw, ch = clipped
        if a >= 255:
            if cw == self.out_w and ch == self.out_h:
                self.covered()
            else:
                self.sync()
            if self._queueing() and not (self._accel and cw * ch >= _FILL_MIN):
                self._shape(2, dx + sx, dy + sy, cw, ch, to565(r, g, b), 1)
            else:
                self._fill(dx + sx, dy + sy, cw, ch, r, g, b)
        elif a > 0:
            self.blend_mask(bytes([255]) * (cw * ch), cw, ch, dx + sx, dy + sy, (r, g, b), a)

    def pixel(self, x, y, color):
        """Set one device pixel at a logical point, ignoring any alpha."""
        self.sync()
        px = self.dx(x)
        py = self.dy(y)
        if self.ox <= px < self.ox + self.out_w and self.oy <= py < self.oy + self.out_h:
            r, g, b, _ = rgba(color)
            self.fb.pixel(px, py, to565(r, g, b))

    def get_pixel(self, x, y):
        """Return ``(r, g, b)`` at a logical point.

        Raises:
            IndexError: If the point is outside the canvas, as ``pygame``'s ``get_at`` does.
        """
        self.sync()
        px = self.dx(x)
        py = self.dy(y)
        if not (self.ox <= px < self.ox + self.out_w and self.oy <= py < self.oy + self.out_h):
            raise IndexError("pixel index out of range")
        value = self.fb.pixel(px, py)
        return ((value >> 11) << 3, ((value >> 5) & 63) << 2, (value & 31) << 3)

    def line(self, x0, y0, x1, y1, color, width=1):
        """Draw a line between logical points, about ``width`` logical units thick."""
        key = None
        if width == 1 and self._shapes and self._batch is not None and self._sync_from is None:
            # A game that draws the same lines every frame gets their records back without the arithmetic.
            key = (x0, y0, x1, y1, color) if type(color) in (tuple, str) else None
            row = self._lines.get(key)
            if row is None and key is not None:
                row = self._last_lines.get(key)
                if row is not None:
                    self._lines[key] = row
            if row is not None:
                self._rows.append(row)
                return
        self.sync()
        r, g, b, _ = rgba(color)
        c = to565(r, g, b)
        ax, ay, bx, by = self.dx(x0), self.dy(y0), self.dx(x1), self.dy(y1)
        thick = max(1, self.ds(width))
        if not self._queueing():
            self._spill(min(ax, bx) - thick, min(ay, by) - thick, abs(bx - ax) + 2 * thick, abs(by - ay) + 2 * thick)
        steep = abs(by - ay) > abs(bx - ax)
        for k in range(thick):
            off = k - thick // 2
            if steep:
                self._shape(1, ax + off, ay, bx + off, by, c)
            else:
                self._shape(1, ax, ay + off, bx, by + off, c)
        if key is not None and thick == 1 and self._queueing():
            self._fresh = True
            self._lines[key] = self._rows[-1]

    def rect_outline(self, x, y, w, h, color, width=1):
        """Draw the edge of a logical rectangle."""
        self.sync()
        r, g, b, _ = rgba(color)
        c = to565(r, g, b)
        dx, dy, dw, dh = self.device_rect(x, y, w, h)
        if not self._queueing():
            self._spill(dx, dy, dw, dh)
        for k in range(max(1, self.ds(width))):
            if dw - 2 * k <= 0 or dh - 2 * k <= 0:
                break
            self._shape(2, dx + k, dy + k, dw - 2 * k, dh - 2 * k, c)

    def circle(self, x, y, radius, color, width=1, filled=False):
        """Draw a circle at a logical centre."""
        self.sync()
        r, g, b, _ = rgba(color)
        c = to565(r, g, b)
        cx, cy, rad = self.dx(x), self.dy(y), self.ds(radius)
        if not self._queueing():
            self._spill(cx - rad, cy - rad, 2 * rad + 1, 2 * rad + 1)
        if filled:
            self._shape(3, cx, cy, rad, 0, c, 1)
            return
        for k in range(max(1, self.ds(width))):
            if rad - k < 0:
                break
            self._shape(3, cx, cy, rad - k, 0, c)

    # -- blending -------------------------------------------------------------

    def blend_mask(self, mask, mw, mh, x, y, rgb, opacity=255):
        """Draw one colour through a coverage mask whose top-left sits at device ``(x, y)``.

        Args:
            mask (bytes): ``mw * mh`` bytes, 0 for nothing and 255 for solid.
            rgb (tuple): ``(r, g, b)`` or a per-row list of them, ``mh`` long.
            opacity (int): 0 to 255, multiplied into the mask.
        """
        self.sync()
        clipped = _clip(x, y, mw, mh, 0, 0, self.screen_w, self.screen_h)
        if clipped is None:
            return
        sx, sy, cw, ch = clipped
        queueing = self._queueing()
        if not queueing:
            self._spill(x + sx, y + sy, cw, ch)
        rows = isinstance(rgb, list)
        if not rows:
            colour = to565(*rgb[:3])
            blit_alpha = True if queueing else getattr(self.fb, "blit_alpha", None)
            if blit_alpha is not None:
                if sx == 0 and sy == 0 and cw == mw and ch == mh and opacity >= 255:
                    sub = mask
                else:
                    sub = bytearray(cw * ch)
                    for j in range(ch):
                        row = mask[(sy + j) * mw + sx:(sy + j) * mw + sx + cw]
                        if opacity < 255:
                            row = bytes([(v * opacity) // 255 for v in row])
                        sub[j * cw:(j + 1) * cw] = row
                if queueing:
                    self._shape(4, x + sx, y + sy, cw, ch, colour, 0, sub)
                else:
                    blit_alpha(sub, x + sx, y + sy, cw, ch, colour)
                return
        buf = self.buf
        fmt = "<%dH" % cw
        for j in range(ch):
            mrow = mask[(sy + j) * mw + sx:(sy + j) * mw + sx + cw]
            if opacity < 255:
                mrow = bytes([(v * opacity) // 255 for v in mrow])
            if not any(mrow):
                continue
            if rows:
                colour = to565(*rgb[sy + j][:3])
            at = ((y + sy + j) * self.screen_w + x + sx) * 2
            if mrow.count(b"\xff") == cw:
                _pack_into(fmt, buf, at, *([colour] * cw))
                continue
            dst = list(_unpack_from(fmt, buf, at))
            for i in range(cw):
                a = mrow[i]
                if a == 0:
                    continue
                dst[i] = colour if a == 255 else _blend565(dst[i], colour, a)
            _pack_into(fmt, buf, at, *dst)

    def blit(self, bitmap, x, y, opacity=255):
        """Draw a bitmap with its top-left at device ``(x, y)``, through its alpha and ``opacity``."""
        w, h = bitmap.w, bitmap.h
        if self._batch is not None and self._sync_from is None:
            self._batch.append((bitmap.pix, bitmap.alpha, x - self.ox, y - self.oy, w, h, opacity))
            return
        clipped = _clip(x, y, w, h, self.ox, self.oy, self.ox + self.out_w, self.oy + self.out_h)
        if clipped is None:
            return
        sx, sy, cw, ch = clipped
        pix = bitmap.pix
        alpha = bitmap.alpha
        opaque = alpha is None and opacity >= 255
        covers = cw == self.out_w and ch == self.out_h
        if covers and self._sync_from is not None and alpha is not None and opacity == 255:
            # A scrolling background may have transparency outside the viewport.
            opaque = all(
                alpha.count(b"\xff", start + sx, start + sx + cw) == cw
                for start in range(sy * w, (sy + ch) * w, w)
            )
        covers = covers and opaque
        if not covers:
            self.sync()
        if opaque and cw == w:
            rows = pix if ch == h else memoryview(pix)[sy * w * 2:(sy + ch) * w * 2]
            self.fb.blit_rect(rows, x, y + sy, cw, ch)
            if covers:
                self.covered()
            return
        if not opaque:
            if self._blend is None:
                self._blend = self._probe_blend()
            if self._blend:
                if self.letterboxed and (cw < w or ch < h):
                    self._viewport_fb().blit_blend(
                        pix, alpha, x - self.ox, y - self.oy, w, h, 1.0, None, 0.0, opacity
                    )
                else:
                    self.fb.blit_blend(pix, alpha, x, y, w, h, 1.0, None, 0.0, opacity)
                return
        buf = self.buf
        mv_buf = memoryview(buf)
        mv_pix = memoryview(pix)
        fmt = "<%dH" % cw
        row_bytes = cw * 2
        for j in range(ch):
            at = ((y + sy + j) * self.screen_w + x + sx) * 2
            so = ((sy + j) * w + sx) * 2
            if opaque:
                mv_buf[at:at + row_bytes][:] = mv_pix[so:so + row_bytes]
                continue
            if alpha is None:
                arow = bytes([opacity]) * cw
            else:
                arow = alpha[(sy + j) * w + sx:(sy + j) * w + sx + cw]
                if opacity < 255:
                    arow = bytes([(v * opacity) // 255 for v in arow])
            if not any(arow):
                continue
            if arow.count(b"\xff") == cw:
                # Bound the view so MicroPython's slice assignment has no suffix to move.
                mv_buf[at:at + row_bytes][:] = mv_pix[so:so + row_bytes]
                continue
            src = _unpack_from(fmt, pix, so)
            dst = list(_unpack_from(fmt, buf, at))
            for i in range(cw):
                a = arow[i]
                if a == 0:
                    continue
                dst[i] = src[i] if a == 255 else _blend565(dst[i], src[i], a)
            _pack_into(fmt, buf, at, *dst)
        if covers:
            self.covered()

    def _scaled_actor(self, source, cx, cy, scale, opacity):
        """Queue a picture scaled about device ``(cx, cy)`` from a kept copy; False if it is too big to keep."""
        key = (source, scale)
        found = _variants.get(key)
        if found is None:
            # The blender truncates the scale to 16.16 before it rounds the box up.
            q = int(scale * 65536)
            w = (source.w * q + 65535) >> 16
            h = (source.h * q + 65535) >> 16
            if not w or not h or w * h * 3 > _variants.max_bytes // 3:
                return False
            try:
                pix = bytearray(w * h * 2)
                mask = bytearray(w * h)
                pygraphics.FrameBuffer(pix, w, h, pygraphics.RGB565, areas=False).blit_blend(
                    source.pix, None, 0, 0, source.w, source.h, scale)
                # Even an opaque picture can leave an empty edge at a fractional scale.
                plane = source.alpha if source.alpha is not None else b"\xff" * (source.w * source.h)
                pygraphics.FrameBuffer(mask, w, h, pygraphics.GS8, areas=False).blit_blend(
                    plane, None, 0, 0, source.w, source.h, scale)
            except MemoryError:
                return False
            bitmap = Bitmap(w, h, pix, _drop_opaque_alpha(mask))
            found = (bitmap, math.ceil(source.w * scale - 1e-6) // 2, math.ceil(source.h * scale - 1e-6) // 2)
            _variants.put(key, found, _cost(bitmap))
        bitmap, ax, ay = found
        self.blit(bitmap, cx - ax, cy - ay, opacity)
        return True

    def blit_turned(self, bitmap, cx, cy, scale, degrees, opacity=255, flip=None):
        """Draw a bitmap scaled and turned about device ``(cx, cy)`` with pygraphics, if it can.

        Uses ``FrameBuffer.blit_blend(buf, alpha, x, y, w, h, scale, scale_y, angle, opacity)``,
        which turns counter-clockwise like ``Actor.angle``. Returns False without drawing when
        pygraphics has no such method. The caller then draws a bitmap baked at that size and angle.

        Args:
            bitmap (Bitmap): The picture at its own size.
            cx (int): Device x of the picture's centre.
            cy (int): Device y of the picture's centre.
            scale (float): Device pixels per picture pixel.
            degrees (float): Counter-clockwise turn.
            opacity (int): 0 to 255.
            flip (tuple | None): ``(horizontal, vertical)``.
        """
        if self._blend is None:
            self._blend = self._probe_blend()
        if not self._blend:
            return False
        self.sync()
        rad = math.radians(degrees)
        bw = bitmap.w * scale
        bh = bitmap.h * scale
        nw = math.ceil(abs(bw * math.cos(rad)) + abs(bh * math.sin(rad)) - 1e-6)
        nh = math.ceil(abs(bw * math.sin(rad)) + abs(bh * math.cos(rad)) - 1e-6)
        x = cx - nw // 2
        y = cy - nh // 2
        sx = -scale if flip and flip[0] else scale
        sy = -scale if flip and flip[1] else scale
        fb = self._viewport_fb() if self.letterboxed else self.fb
        fb.blit_blend(bitmap.pix, bitmap.alpha, x - self.ox, y - self.oy, bitmap.w, bitmap.h, sx, sy, degrees, opacity)
        return True

    def _viewport_fb(self):
        """Let the native kernel clip at the viewport using the original sprite stride."""
        if self._viewport is None:
            start = (self.oy * self.screen_w + self.ox) * 2
            size = ((self.out_h - 1) * self.screen_w + self.out_w) * 2
            self._viewport = pygraphics.FrameBuffer(
                memoryview(self._buf)[start:start + size],
                self.out_w, self.out_h, pygraphics.RGB565, self.screen_w, areas=False,
            )
        return self._viewport

    def _probe_blend(self):
        """Use ``FrameBuffer.blit_blend`` only if pygraphics has one that agrees with ours."""
        fn = getattr(self.fb, "blit_blend", None)
        if fn is None:
            return False
        try:
            probe = pygraphics.FrameBuffer(bytearray(8), 2, 2, pygraphics.RGB565, areas=False)
            probe.fill(0)
            probe.blit_blend(bytes([0xFF, 0xFF] * 4), bytes([255, 0, 128, 255]), 0, 0, 2, 2, 1.0, None, 0.0, 255)
            got = [probe.pixel(0, 0), probe.pixel(1, 0), probe.pixel(0, 1), probe.pixel(1, 1)]
            want = [0xFFFF, 0, _blend565(0, 0xFFFF, 128), 0xFFFF]
            return all(abs(a - b) <= 0x0841 for a, b in zip(got, want))
        except Exception:  # noqa: BLE001 - any failure means the blend path is unusable
            return False

    def snapshot(self):
        """Return the framebuffer's bytes, for tests and screenshots."""
        self.sync()
        return bytes(self.buf)
