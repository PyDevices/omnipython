# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Cast the screen a board already has, as well as showing it there.

`HlsDisplay` and `CastDisplay` are displays of their own: the app draws into
them and nowhere else. These two functions take a display you already have,
a panel that keeps its whole frame in memory (an `FBDisplay`: MIPI DSI,
RGB), and send what it shows::

    from castdisplay.mirror import mirror_hls

    hls = mirror_hls(display_drv)  # prints the URL to open in VLC

    from castdisplay.mirror import mirror_cast

    cast = mirror_cast(display_drv, "192.0.2.7", kind="windows")

    from castdisplay.mirror import mirror_scaled

    tv = mirror_scaled(display_drv, "192.0.2.8", kind="roku")

`mirror_scaled` fills the TV: the panel's picture is scaled up to 1280x720 on
the way to the encoder. The other two send it at the panel's own size.

The panel and the app carry on as before. Each frame the app finishes is
handed to the stream, which encodes it on its own: on an ESP32-P4 that is the
firmware's ``castio`` task, on CPython ffmpeg.
"""

import sys
import time

from multimer import every, ticks_diff, ticks_ms

try:
    import castio
except ImportError:
    castio = None

try:
    import uctypes
except ImportError:  # CPython
    uctypes = None


def _frame(display):
    bufs = display.framebuffers() if hasattr(display, "framebuffers") else None
    if bufs is None:
        raise ValueError("this display keeps no frame in memory to cast")
    w, h = display.width, display.height
    if w % 16 or h % 16:
        raise ValueError("casting needs a width and height in multiples of 16, not %dx%d" % (w, h))
    if bufs[3] != w * 2:
        raise ValueError("this panel pads its rows, which the encoder can't read")
    return bufs


def _front(display):
    bufs = display.framebuffers()
    # A double-buffered panel names the buffer on screen second.
    return bufs[1] if bufs[1] is not None else bufs[0]


def _watch(display, changed):
    # Call changed() after each drawing call the display gets.
    blit, fill, flush = display.blit_rect, display.fill_rect, display.flush_rect

    def blit_rect(buf, x, y, w, h):
        r = blit(buf, x, y, w, h)
        changed()
        return r

    def fill_rect(x, y, w, h, c):
        r = fill(x, y, w, h, c)
        changed()
        return r

    def flush_rect(x, y, w, h):
        r = flush(x, y, w, h)
        changed()
        return r

    display.blit_rect = blit_rect
    display.fill_rect = fill_rect
    display.flush_rect = flush_rect
    return blit, fill, flush


def _unwatch(display, saved):
    # Hand the display back the drawing calls `_watch` wrapped.
    display.blit_rect, display.fill_rect, display.flush_rect = saved


def _own_address():
    try:
        import network
    except ImportError:
        import socket

        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 53))
            return s.getsockname()[0]
        except OSError:
            return "localhost"
        finally:
            s.close()
    wlan = network.WLAN(network.STA_IF)
    # Wi-Fi power saving holds each packet up to a beacon interval, and a
    # player waiting on a segment skips.
    try:
        wlan.config(pm=wlan.PM_NONE)
    except (AttributeError, ValueError, OSError):
        pass
    return wlan.ifconfig()[0]


class HlsMirror:
    """Live HLS of a display's panel. Made by `mirror_hls`.

    Attributes:
        url (str): Where to point VLC or another HLS player.
    """

    def __init__(self, display, fps=20, bitrate=2_000_000, port=8090, segments=4, log=print):
        _frame(display)
        self.display = display
        w, h = display.width, display.height
        path = "/r%d" % (time.ticks_ms() & 0xFFFFFF if hasattr(time, "ticks_ms") else int(time.time() * 1000) & 0xFFFFFF)
        if castio is not None:
            self.hls = castio.Hls(w, h, fps=fps, bitrate=bitrate, port=port, path=path, segments=segments)
        else:
            import sys

            if sys.implementation.name != "cpython":
                raise RuntimeError("mirror_hls needs an ESP32-P4 (castio) or CPython with ffmpeg")
            from .hls_display import _FfmpegHls

            self.hls = _FfmpegHls(w, h, fps=fps, bitrate=bitrate, port=port, path=path, segments=segments)
        self.hls.start()
        self.url = "http://%s:%d%s/stream.m3u8" % (_own_address(), port, path)
        log("HLS at", self.url)
        self._dirty = True
        _watch(display, self._changed)
        self._timer = every(max(1, 1000 // fps), self._tick, name="hlsmirror")

    def _changed(self):
        self._dirty = True

    def _tick(self, _timer=None):
        if not self._dirty:
            return
        # The stream copies the frame it takes, and skips one while it is
        # still busy with the last: try again on the next tick.
        if self.hls.offer(_front(self.display)) is not False:
            self._dirty = False

    def stats(self):
        """The stream's counters: frames, offers, overruns, requests."""
        return self.hls.stats()

    def close(self):
        """Stop the stream. The panel carries on."""
        if self._timer is not None:
            self._timer.deinit()
            self._timer = None
        self.hls.close()


def mirror_hls(display, fps=20, bitrate=2_000_000, port=8090, segments=4, log=print):
    """Serve what ``display`` shows as live HLS, for VLC or any HLS player.

    HLS runs several seconds behind, so it suits watching rather than driving.

    Args:
        display: A display whose ``framebuffers()`` names the whole frame,
            with a width and height in multiples of 16.
        fps (int): Frames encoded a second at most. Default 20.
        bitrate (int): Bits a second. Default 2,000,000.
        port (int): The HTTP port. Default 8090.
        segments (int): How many one-second segments the playlist lists.
        log: Where the URL is printed. Default ``print``.

    Returns:
        HlsMirror: The stream; its ``url`` is where to look.

    Raises:
        ValueError: The display keeps no whole frame, or its size can't be
            encoded.
        RuntimeError: Neither ``castio`` nor ffmpeg is here.
    """
    return HlsMirror(display, fps=fps, bitrate=bitrate, port=port, segments=segments, log=log)


def mirror_cast(display, sink, kind="windows", **kwargs):
    """Cast what ``display`` shows over Miracast, about a frame behind.

    Args:
        display: A display with one frame buffer (not double-buffered), a
            width and height in multiples of 16, and unpadded rows.
        sink: The TV's or the PC's IP address.
        kind: ``"windows"`` (the Wireless Display app) or ``"roku"``.
        **kwargs: `CastDisplay`'s other options (``fps``, ``bitrate``,
            ``audio``, ``log``, ...).

    Returns:
        CastDisplay: The cast. Draw on ``display`` as before, not on this.

    Raises:
        ValueError: The display can't be cast as it is; a double-buffered
            panel can still use `mirror_hls`.
    """
    bufs = _frame(display)
    if bufs[1] is not None:
        raise ValueError("this panel flips between two buffers; Miracast reads one fixed buffer, so use mirror_hls")
    from .cast_display import CastDisplay

    cast = CastDisplay(sink, display.width, display.height, kind=kind, buffer=bufs[0], **kwargs)
    _watch(display, cast.show)
    return cast


def fit(src_w, src_h, out_w, out_h):
    """Where a ``src_w`` x ``src_h`` picture sits, scaled, on an ``out_w`` x
    ``out_h`` stream: ``(x, y, w, h)``, centred on black.

    The scale is the largest whole number of sixteenths that fits, the steps
    the ESP32-P4's scaler takes, and the block's corner and size are even, as
    a YUV 4:2:0 frame needs.
    """
    k = min(out_w * 16 // src_w, out_h * 16 // src_h)
    if k < 1:
        raise ValueError("a %dx%d picture can't fit a %dx%d stream" % (src_w, src_h, out_w, out_h))
    w = (src_w * k // 16) & ~1
    h = (src_h * k // 16) & ~1
    return ((out_w - w) // 2) & ~1, ((out_h - h) // 2) & ~1, w, h


class ScaledMirror:
    """What a panel shows, scaled to a TV's size and cast. Made by
    `mirror_scaled`.

    Each frame the app finishes, the ESP32-P4's scaler turns the panel's
    picture into a 1280x720 YUV frame, letterboxed on black, and hands it to
    the encoder. The panel and the app carry on as before.

    Attributes:
        kind (str): ``"roku"``, ``"windows"`` or ``"rtsp"``.
        url (str): For ``"rtsp"``, where to point VLC; else None.
        sessions (int): Miracast sessions joined so far.
    """

    def __init__(self, display, sink=None, kind="roku", width=1280, height=720, fps=25,
                 bitrate=4_000_000, port=8554, name=None, audio=None, audio_format=(24000, 2), log=None):
        if castio is None:
            raise RuntimeError("mirror_scaled needs an ESP32-P4 with castio")
        if kind not in ("roku", "windows", "rtsp"):
            raise ValueError("kind is 'roku', 'windows' or 'rtsp'")
        if kind != "rtsp" and not sink:
            raise ValueError("a Miracast mirror needs the sink's address")
        import pixelops

        self._pixelops = pixelops
        bufs = display.framebuffers() if hasattr(display, "framebuffers") else None
        if bufs is None:
            raise ValueError("this display keeps no frame in memory to cast")
        self.display = display
        self.kind = kind
        self.sink = sink
        self.name = name
        self.log = log or (lambda *a: None)
        self.width, self.height = width, height
        self._stride = bufs[3] // 2
        self._src_rect = None if self._stride == display.width else (0, 0, display.width, display.height)
        self._box = fit(display.width, display.height, width, height)
        self._black = bytearray(16 * 16 * 2)
        self._cleared = []
        self.audio = None
        self.url = None
        self.sessions = 0
        self._session = None
        self._stop = False
        self._running = False
        if kind == "rtsp":
            self.out = castio.Rtsp(width, height, fps=fps, bitrate=bitrate, port=port, yuv420=True)
            self.out.start()
            self.url = "rtsp://%s:%d/" % (_own_address(), port)
            self.log("RTSP at", self.url)
        else:
            from . import castfast

            self._castfast = castfast
            if audio:
                try:
                    self.audio = castfast.TapFeed(rate=audio_format[0], channels=audio_format[1], log=self.log)
                except Exception as e:  # firmware without the audio pump: a silent cast
                    self.log("cast sound off:", repr(e))
            self.out = castio.Cast(width, height, fps=fps, bitrate=bitrate,
                                   audio=self.audio is not None, yuv420=True)
            self._start()
        self._dirty = True
        self._saved = _watch(display, self._changed)
        # Scaling waits on the scaler about 25 ms a frame, with the
        # interpreter free: on a thread of its own, the app runs meanwhile.
        self._period = max(1, 1000 // fps)
        self._framing = True
        _thread_start(self._frames, 8)

    def _changed(self):
        self._dirty = True

    def _frames(self):
        try:
            while not self._stop:
                t = ticks_ms()
                try:
                    self._tick()
                except Exception as e:  # the stream closed under us
                    self.log("mirror:", repr(e))
                    break
                wait = self._period - ticks_diff(ticks_ms(), t)
                time.sleep((wait if wait > 1 else 1) / 1000)
        finally:
            self._framing = False

    def _tick(self):
        if not self._dirty:
            return
        buf = self.out.buffer()
        if buf is None:  # the encoder still has the last frame: next tick
            return
        pixelops = self._pixelops
        W, H = self.width, self.height
        # The stream's two buffers start out zero, which is green in YUV:
        # paint each black once. Only the picture's block is drawn after.
        addr = _address(buf)
        if addr not in self._cleared:
            pixelops.srm(self._black, 16, 16, buf, W, H, dst_fmt=pixelops.YUV420, limited=True)
            self._cleared.append(addr)
        x, y, w, h = self._box
        d = self.display
        self._dirty = False
        pixelops.srm(_front(d), self._stride, d.height, buf, W, H, dst_fmt=pixelops.YUV420,
                src_rect=self._src_rect, x=x, y=y, w=w, h=h, limited=True, approx=True)
        self.out.offer()

    def _start(self):
        self._running = True
        _thread_start(self._run, 32)

    def _run(self):
        from .micecast import Session

        castfast = self._castfast
        try:
            while not self._stop:
                if self.kind == "roku":
                    try:
                        from .roku_cast import RokuScreen

                        RokuScreen(self.sink, name=self.name, log=self.log).on()
                    except Exception as e:
                        self.log("roku power-on:", repr(e))
                s = Session(self.sink, name=self.name, log=self.log)
                s.session_request = 0 if self.kind == "roku" else None
                self.sessions += 1
                self._session = s

                def make(dst_ip, dst_port, server_port):
                    return castfast.CastifStreamer(self.out, None, dst_ip, dst_port, server_port,
                                                   24 * 3600, self.log, audio=self.audio)

                try:
                    self.log("cast session ended:", s.run(make, seconds=24 * 3600, idle_after_done=2,
                                                          stop=lambda: self._stop))
                except Exception as e:
                    self.log("cast session:", repr(e))
                self._session = None
                # the sink went away (closed, asleep, out of range): try again
                for _ in range(30):
                    if self._stop:
                        break
                    time.sleep(0.1)
        finally:
            self._running = False

    def stats(self):
        """The stream's counters, castio's names: frames, fps (in
        thousandths), offers, and the rest."""
        return self.out.stats()

    def close(self):
        """Stop the cast and give the encoder back. The panel carries on."""
        self._stop = True
        for _ in range(60):
            if not self._running and not self._framing:
                break
            time.sleep(0.1)
        _unwatch(self.display, self._saved)
        if self.audio is not None:
            self.audio.close()
        self.out.close()


def _thread_start(fn, kb):
    import _thread

    # The default thread stack is small for socket work on a board; on
    # CPython this little would be far too little.
    if sys.implementation.name != "cpython":
        try:
            _thread.stack_size(kb * 1024)
        except Exception:
            pass
    _thread.start_new_thread(fn, ())


def _address(buf):
    return uctypes.addressof(buf) if uctypes is not None else id(buf.obj)


def mirror_scaled(display, sink=None, kind="roku", **kwargs):
    """Cast what ``display`` shows at a TV's size, about a frame behind.

    Unlike `mirror_cast`, the picture is scaled up to fill as much of the
    stream as it can, so a 720x720 panel is a 720x720 square in the middle of
    a 1280x720 TV, and an 800x480 one fills 1200x720. Any panel that keeps its
    frame in memory works, double-buffered or padded too.

    Needs an ESP32-P4: its scaler does the work, and the app hardly slows.

    Args:
        display: A display whose ``framebuffers()`` names its frame.
        sink: The TV's or the PC's IP address; None for ``"rtsp"``.
        kind: ``"roku"``, ``"windows"`` (the Wireless Display app) or
            ``"rtsp"`` (served from the board, for VLC).
        **kwargs: ``width`` and ``height`` of the stream (1280x720 by
            default), ``fps`` (25), ``bitrate``, ``port`` (RTSP, 8554),
            ``name``, ``audio`` (True carries the board's sound on a
            Miracast cast) and ``log``.

    Returns:
        ScaledMirror: The cast. Draw on ``display`` as before.
    """
    return ScaledMirror(display, sink, kind=kind, **kwargs)
