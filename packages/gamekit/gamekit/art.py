# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031

"""Look pictures up by name and bake them at the screen's size."""

import math
import os
import sys

try:
    import zlib
except ImportError:
    zlib = None
    try:
        import deflate
    except ImportError:
        deflate = None
else:
    deflate = None

try:
    import svgio
except ImportError:
    svgio = None
try:
    import pngio
except ImportError:
    pngio = None
try:
    import jpegio
except ImportError:
    jpegio = None
# On a desktop, Pillow reads a PNG's alpha in C: a full-screen sprite takes 10 ms, not 330.
_Image = None
if sys.implementation.name == "cpython":
    try:
        from PIL import Image as _Image
    except ImportError:
        pass

from .canvas import Bitmap, _cost, _drop_opaque_alpha, _variants
from .resources import Folder, read_bytes

# A newer `pngio` writes a PNG's opacity in the pass that writes its colour. An older one refuses
# the keyword before it looks for an open image.
_DECODES_ALPHA = False
if pngio is not None:
    try:
        pngio.PngDecoder().decode(bytearray(0), alpha=None)
    except TypeError:
        pass
    except RuntimeError:
        _DECODES_ALPHA = True

# A rotated picture is made once per this many degrees and reused.
ROTATION_STEP = 3


def _inflate(data, size=None):
    """Unpack a zlib stream. ``size``, when the length is known, is how many bytes it must hold."""
    if zlib is not None:
        return zlib.decompress(data)
    import io

    stream = deflate.DeflateIO(io.BytesIO(data), deflate.ZLIB)
    if size is None:
        return stream.read()
    # Filling one buffer of the right size is many times faster than letting `read` grow one.
    out = bytearray(size)
    view = memoryview(out)
    at = 0
    while at < size:
        got = stream.readinto(view[at:])
        if not got:
            raise ValueError("PNG data ends after %d of %d bytes" % (at, size))
        at += got
    return out


_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def _png_chunks(data):
    """Return ``(width, height, depth, colour_type, interlace, palette, trns, idat)`` of a PNG file."""
    pos = 8
    idat = []
    palette = trns = None
    width = height = depth = colour_type = interlace = None
    while pos + 8 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], "big")
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        if kind == b"IHDR":
            width = int.from_bytes(body[0:4], "big")
            height = int.from_bytes(body[4:8], "big")
            depth, colour_type, interlace = body[8], body[9], body[12]
        elif kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
        pos += 12 + length
    return width, height, depth, colour_type, interlace, palette, trns, idat


def _row_values(row, width, depth, channels):
    """Return a row's samples as a list of ints, ``channels`` for each of ``width`` pixels."""
    count = width * channels
    if depth == 8:
        return list(row[:count])
    if depth == 16:
        return [(row[2 * i] << 8) | row[2 * i + 1] for i in range(count)]
    mask = (1 << depth) - 1
    per_byte = 8 // depth
    return [(row[i // per_byte] >> (8 - depth * (i % per_byte + 1))) & mask for i in range(count)]


def png_alpha(data, width, height):
    """Read a PNG's transparency, one byte a pixel, or None if it has none.

    For a ``pngio`` that gives colour only. This walks the file's own chunks for the alpha
    channel of an RGBA or grey-with-alpha picture, the ``tRNS`` table of a palette picture of
    any depth, and the ``tRNS`` colour key of an RGB or grey picture.

    Args:
        data (bytes): The whole PNG file.
        width (int): Its width.
        height (int): Its height.

    Returns:
        (bytearray | None): ``width * height`` opacity bytes.
    """
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    _w, _h, depth, colour_type, interlace, _palette, trns, idat = _png_chunks(data)
    channels = _CHANNELS.get(colour_type)
    if channels is None or interlace:
        return None
    if colour_type in (0, 3):
        if depth not in (1, 2, 4, 8, 16) or (colour_type == 3 and depth == 16):
            return None
    elif depth not in (8, 16):
        return None
    if colour_type in (0, 2, 3) and not trns:
        return None
    if _Image is not None and (colour_type == 3 or (colour_type in (4, 6) and depth == 8)):
        found = _alpha_with_pillow(data)
        if found is not None:
            return found
    if depth == 8 and colour_type in (4, 6):
        raw = _inflate(b"".join(idat), height * (1 + width * channels))
        return _alpha_channel(raw, width, height, channels)
    raw = _inflate(b"".join(idat))
    bits = channels * depth
    stride = (width * bits + 7) // 8
    out = bytearray(width * height)
    table = None
    key = None
    if colour_type == 3:
        table = bytes(trns) + bytes([255]) * (256 - len(trns))
    elif colour_type == 0:
        key = (int.from_bytes(trns[0:2], "big"),)
    elif colour_type == 2:
        key = tuple(int.from_bytes(trns[i:i + 2], "big") for i in (0, 2, 4))
    for y, row in enumerate(_unfilter_rows(raw, 0, height, stride, max(1, bits // 8))):
        values = _row_values(row, width, depth, channels)
        if colour_type in (4, 6):
            shift = 8 if depth == 16 else 0
            line = [values[i] >> shift for i in range(channels - 1, len(values), channels)]
        elif colour_type == 3:
            line = [table[v] for v in values]
        else:
            line = []
            for i in range(0, len(values), channels):
                same = True
                for j in range(channels):
                    if values[i + j] != key[j]:
                        same = False
                line.append(0 if same else 255)
        base = y * width
        for x in range(width):
            out[base + x] = line[x]
    return out


def _alpha_channel(raw, width, height, step):
    """Return the alpha bytes of filtered 8-bit RGBA or grey-with-alpha rows, ``step`` bytes a pixel.

    A PNG filter predicts each byte from bytes of its own channel, so colour can stay filtered.
    """
    out = bytearray(width * height)
    prev = bytearray(width)
    at = 0
    for y in range(height):
        kind = raw[at]
        row = bytearray(width)
        i = at + step  # the first pixel's alpha, its last byte
        if kind == 1:
            a = 0
            for x in range(width):
                a = (raw[i] + a) & 255
                row[x] = a
                i += step
        elif kind == 2:
            for x in range(width):
                row[x] = (raw[i] + prev[x]) & 255
                i += step
        elif kind == 3:
            a = 0
            for x in range(width):
                a = (raw[i] + ((a + prev[x]) >> 1)) & 255
                row[x] = a
                i += step
        elif kind == 4:
            a = c = 0
            for x in range(width):
                b = prev[x]
                # Flat alpha is common, and then the predictor needs no arithmetic.
                if a == c:
                    pred = b
                elif b == c:
                    pred = a
                else:
                    p = a + b - c
                    pa = abs(p - a)
                    pb = abs(p - b)
                    pc = abs(p - c)
                    pred = a if pa <= pb and pa <= pc else b if pb <= pc else c
                a = (raw[i] + pred) & 255
                row[x] = a
                c = b
                i += step
        else:
            for x in range(width):
                row[x] = raw[i]
                i += step
        out[y * width:(y + 1) * width] = row
        prev = row
        at += 1 + width * step
    return out


def _alpha_with_pillow(data):
    """Return a palette, grey-alpha or RGBA PNG's opacity bytes read by Pillow, or None if it can't."""
    import io

    try:
        return bytearray(_Image.open(io.BytesIO(data)).convert("RGBA").getchannel("A").tobytes())
    except Exception:
        # Let the portable reader below try, and report a PNG it can't read.
        return None


def _unfilter_rows(raw, at, height, stride, channels):
    """Yield the ``height`` rows of ``stride`` bytes that PNG filtering hid in ``raw`` from ``at``."""
    prev = bytearray(stride)
    for _ in range(height):
        kind = raw[at]
        row = bytearray(raw[at + 1:at + 1 + stride])
        at += 1 + stride
        if kind == 1:
            for i in range(channels, stride):
                row[i] = (row[i] + row[i - channels]) & 255
        elif kind == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 255
        elif kind == 3:
            for i in range(stride):
                left = row[i - channels] if i >= channels else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 255
        elif kind == 4:
            for i in range(stride):
                a = row[i - channels] if i >= channels else 0
                b = prev[i]
                c = prev[i - channels] if i >= channels else 0
                p = a + b - c
                pa = abs(p - a)
                pb = abs(p - b)
                pc = abs(p - c)
                if pa <= pb and pa <= pc:
                    pred = a
                elif pb <= pc:
                    pred = b
                else:
                    pred = c
                row[i] = (row[i] + pred) & 255
        prev = row
        yield row


# Adam7: each pass's first column, first row, column step and row step.
_ADAM7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))


def load_interlaced_png(data):
    """Decode an 8-bit interlaced PNG to a `Bitmap`; ``pngio`` reads only plain ones."""
    pos = 8
    idat = []
    palette = trns = b""
    while pos + 8 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], "big")
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        if kind == b"IHDR":
            width = int.from_bytes(body[0:4], "big")
            height = int.from_bytes(body[4:8], "big")
            depth, colour_type = body[8], body[9]
        elif kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
        pos += 12 + length
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour_type)
    if depth != 8 or channels is None:
        raise ValueError("interlaced PNG needs 8 bits a channel")
    raw = _inflate(b"".join(idat))
    pix = bytearray(width * height * 2)
    alpha = bytearray(b"\xff" * (width * height))
    has_alpha = colour_type in (4, 6) or bool(trns)
    key = None
    if trns and colour_type == 0:
        key = (trns[1],)
    elif trns and colour_type == 2:
        key = (trns[1], trns[3], trns[5])
    at = 0
    for x0, y0, dx, dy in _ADAM7:
        pw = (width - x0 + dx - 1) // dx
        ph = (height - y0 + dy - 1) // dy
        if pw <= 0 or ph <= 0:
            continue
        stride = pw * channels
        y = y0
        for row in _unfilter_rows(raw, at, ph, stride, channels):
            for i in range(pw):
                px = row[i * channels:(i + 1) * channels]
                if colour_type == 6:
                    r, g, b, a = px
                elif colour_type == 2:
                    r, g, b = px
                    a = 0 if key == (r, g, b) else 255
                elif colour_type == 4:
                    r = g = b = px[0]
                    a = px[1]
                elif colour_type == 0:
                    r = g = b = px[0]
                    a = 0 if key == (r,) else 255
                else:
                    r, g, b = palette[px[0] * 3:px[0] * 3 + 3]
                    a = trns[px[0]] if px[0] < len(trns) else 255
                at_px = y * width + x0 + i * dx
                value = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
                pix[at_px * 2] = value & 255
                pix[at_px * 2 + 1] = value >> 8
                alpha[at_px] = a
            y += dy
        at += ph * (1 + stride)
    return Bitmap(width, height, pix, _drop_opaque_alpha(alpha) if has_alpha else None)


def load_bmp(data):
    """Decode a BMP of 8, 24 or 32 bits a pixel to a `Bitmap`, with alpha when it is 32-bit and uses it."""
    if data[:2] != b"BM":
        raise ValueError("not a BMP file")
    offset = int.from_bytes(data[10:14], "little")
    header = int.from_bytes(data[14:18], "little")
    width = int.from_bytes(data[18:22], "little")
    height = int.from_bytes(data[22:26], "little")
    if height >= 1 << 31:
        height -= 1 << 32
    bits = int.from_bytes(data[28:30], "little")
    compression = int.from_bytes(data[30:34], "little")
    if compression not in (0, 3) or bits not in (8, 24, 32):
        raise ValueError("BMP needs 8, 24 or 32 bits a pixel, uncompressed")
    top_down = height < 0
    height = abs(height)
    colours = int.from_bytes(data[46:50], "little") or (1 << bits if bits == 8 else 0)
    table = data[14 + header:14 + header + colours * 4]
    pix = bytearray(width * height * 2)
    alpha = bytearray(b"\xff" * (width * height))
    stride = ((width * bits + 31) // 32) * 4
    seen_alpha = False
    seen_opaque = False
    for row in range(height):
        y = row if top_down else height - 1 - row
        base = offset + row * stride
        for x in range(width):
            if bits == 8:
                i = data[base + x] * 4
                b, g, r = table[i], table[i + 1], table[i + 2]
                a = 255
            else:
                step = bits // 8
                b, g, r = data[base + x * step], data[base + x * step + 1], data[base + x * step + 2]
                a = data[base + x * step + 3] if bits == 32 else 255
            if a != 255:
                seen_alpha = True
            if a:
                seen_opaque = True
            at = y * width + x
            value = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
            pix[at * 2] = value & 255
            pix[at * 2 + 1] = value >> 8
            alpha[at] = a
    # A 32-bit BMP with every alpha byte 0 has a spare byte there, not a see-through picture.
    return Bitmap(width, height, pix, alpha if seen_alpha and seen_opaque else None)


def _svg_wrapper(data, w, h, degrees):
    """Return SVG text that draws ``data`` turned by ``degrees`` inside a canvas that holds it."""
    text = data.decode() if isinstance(data, (bytes, bytearray)) else data
    start = text.find("<svg")
    body = text[start:] if start >= 0 else text
    rad = math.radians(degrees)
    nw = abs(w * math.cos(rad)) + abs(h * math.sin(rad))
    nh = abs(w * math.sin(rad)) + abs(h * math.cos(rad))
    wrapped = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="%s" height="%s" viewBox="0 0 %s %s">'
        '<g transform="translate(%s %s) rotate(%s) translate(%s %s)">%s</g></svg>'
        % (nw, nh, nw, nh, nw / 2, nh / 2, -degrees, -w / 2, -h / 2, body)
    )
    return wrapped, nw, nh


_svg_angle = None


def _svg_has_angle():
    """Say whether this ``svgio`` turns a drawing itself: ``open(source, scale=, angle=)``."""
    global _svg_angle
    if _svg_angle is None:
        decoder = svgio.SvgDecoder()
        try:
            decoder.open(b'<svg xmlns="http://www.w3.org/2000/svg" width="2" height="2"/>', scale=1, angle=90)
            _svg_angle = True
        except (TypeError, ValueError):
            _svg_angle = False
        finally:
            decoder.close()
    return _svg_angle


class Art:
    """One named picture: its design size, and its bitmaps at the sizes a game asked for.

    Args:
        name (str): The name it was looked up by.
        logical (tuple): ``(w, h)`` in the game's own coordinates.
        svg (bytes | None): The vector source, when there is one.
        bitmap (Bitmap | None): The decoded source pixels of a PNG or JPEG.
    """

    def __init__(self, name, logical, svg=None, bitmap=None):
        self.name = name
        self.w, self.h = logical
        self.svg = svg
        self.source = bitmap

    @property
    def is_vector(self):
        return self.svg is not None

    def size_at(self, degrees):
        """Logical ``(w, h)`` of the picture turned by ``degrees``."""
        if not degrees:
            return (self.w, self.h)
        rad = math.radians(degrees)
        return (
            math.ceil(abs(self.w * math.cos(rad)) + abs(self.h * math.sin(rad)) - 1e-6),
            math.ceil(abs(self.w * math.sin(rad)) + abs(self.h * math.cos(rad)) - 1e-6),
        )

    def bitmap(self, scale, degrees=0, flip=None):
        """Return the picture for a canvas scale, turned to the nearest ``ROTATION_STEP``.

        Args:
            scale (float): The canvas's logical-to-device scale, times any actor scale.
            degrees (float): Counter-clockwise turn.
            flip (tuple | None): ``(horizontal, vertical)``.
        """
        step = round((degrees % 360) / ROTATION_STEP) * ROTATION_STEP % 360
        # Nearby scales can still ask for different pixel sizes of a large SVG.
        key = (self, scale if self.svg is not None else round(scale * 1000), step, flip)
        found = _variants.get(key)
        if found is None:
            found = self._make(scale, step, flip)
            _variants.put(key, found, 0 if found is self.source else _cost(found))
        return found

    def _make(self, scale, degrees, flip):
        if self.svg is not None:
            bm = self._draw_svg(scale, degrees)
        else:
            base = self.source
            nw = max(1, round(base.w * scale))
            nh = max(1, round(base.h * scale))
            bm = base.scaled(nw, nh)
            if degrees:
                bm = bm.rotated(degrees)
        if flip and (flip[0] or flip[1]):
            bm = bm.flipped(flip[0], flip[1])
        return bm

    def _draw_svg(self, scale, degrees):
        decoder = svgio.SvgDecoder()
        try:
            if degrees and _svg_has_angle():
                w, h = decoder.open(self.svg, scale=scale, angle=degrees)
            elif degrees:
                text, _nw, _nh = _svg_wrapper(self.svg, self.w, self.h, degrees)
                w, h = decoder.open(text.encode(), scale=scale)
            else:
                w, h = decoder.open(self.svg, scale=scale)
            pix = bytearray(w * h * 2)
            alpha = bytearray(w * h)
            decoder.decode(pix, alpha)
        finally:
            decoder.close()
        return Bitmap(w, h, pix, _drop_opaque_alpha(alpha))


def load_png(data):
    """Decode PNG bytes to a `Bitmap`, with alpha when the file carries it."""
    if data[28:29] == b"\x01":
        return load_interlaced_png(data)
    dec = pngio.PngDecoder()
    w, h = dec.open(data)
    pix = bytearray(w * h * 2)
    if _DECODES_ALPHA and data[24] <= 8:  # 16 bits a channel only opens on a desktop
        # A grey, RGB or palette file with no tRNS chunk is opaque: don't make a plane to fill.
        alpha = bytearray(w * h) if data[25] in (4, 6) or b"tRNS" in data else None
        dec.decode(pix, alpha=alpha)
    else:
        dec.decode(pix)
        alpha = png_alpha(data, w, h)
    return Bitmap(w, h, pix, _drop_opaque_alpha(alpha))


def load_jpeg(data):
    """Decode JPEG bytes to an opaque `Bitmap`."""
    dec = jpegio.JpegDecoder()
    w, h = dec.open(data)
    pix = bytearray(w * h * 2)
    dec.decode(pix)
    return Bitmap(w, h, pix, None)


def load_art(name, path):
    """Read one picture file into an `Art`.

    ``.svg`` files keep their vector source; ``.png`` and ``.jpg`` are decoded once.
    """
    data = read_bytes(path)
    lower = path.lower()
    if lower.endswith(".svg"):
        if svgio is None:
            raise ImportError("svgio is needed to draw %s" % path)
        dec = svgio.SvgDecoder()
        try:
            w, h = dec.open(data, scale=1)
        finally:
            dec.close()
        return Art(name, (w, h), svg=data)
    if lower.endswith(".bmp"):
        bm = load_bmp(data)
    elif lower.endswith(".png"):
        if pngio is None:
            raise ImportError("pngio is needed to read %s" % path)
        bm = load_png(data)
    else:
        if jpegio is None:
            raise ImportError("jpegio is needed to read %s" % path)
        bm = load_jpeg(data)
    return Art(name, (bm.w, bm.h), bitmap=bm)


class Images(Folder):
    """``images.<name>``: look a picture up in the game's ``images`` folder.

    An ``.svg`` of a name is preferred over a ``.png`` or ``.jpg`` of the same name.
    """

    kind = "image"
    folder = "images"
    extensions = (".svg", ".png", ".jpg", ".jpeg", ".bmp")

    def _load(self, name, path):
        return load_art(name, path)

    _pending = None

    def set_base(self, base):
        """Look in ``base/images`` from now on, and forget what was loaded."""
        Folder.set_base(self, base)
        self._pending = None

    def _prepare_next(self, scale):
        """Load and size the next picture nobody has asked for yet; say whether more are left.

        The first call lists the folder. A picture that can't be read is skipped here, and its
        normal lookup or draw still reports the error if the game uses it.
        """
        pending = self._pending
        if pending is None:
            pending = self._pending = self._unprepared()
        while pending:
            name = pending.pop()
            try:
                self.get(name).bitmap(scale)
            except Exception:
                # An unused image may be unreadable or require an optional decoder.
                import logging

                logging.getLogger(__name__).debug("Could not prepare image %s", name, exc_info=True)
            else:
                break
        return bool(pending)

    def _unprepared(self):
        """List the pictures in the folder that aren't loaded yet, the biggest last."""
        root = os.path.join(self._base, self.folder)
        found = {}
        for directory, _, files in os.walk(root):
            relative = os.path.relpath(directory, root).replace(os.sep, "/")
            prefix = "" if relative == "." else relative + "/"
            for filename in files:
                stem, ext = os.path.splitext(filename)
                name = prefix + stem
                if ext.lower() in self.extensions and name not in self._items:
                    found[name] = max(found.get(name, 0), os.path.getsize(os.path.join(directory, filename)))
        # `pop()` takes from the end, so the small sprites a game draws every frame come first.
        return sorted(found, key=lambda name: -found[name])

    def load(self, name):
        """Return the `Art` called ``name``, loading it if this is the first ask."""
        return self.get(name)

    def blank(self, size):
        """Return an `Art` of one transparent pixel stretched to ``size``, for ``Surface`` canvases."""
        w, h = size
        return Art("blank", (w, h), bitmap=Bitmap(w, h, bytearray(w * h * 2), bytearray(w * h)))


images = Images()
