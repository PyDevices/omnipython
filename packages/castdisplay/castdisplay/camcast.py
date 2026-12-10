# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Cast a camera to a TV by Miracast, its frames straight into the encoder.

The TV shows the camera full screen and nothing else. Nothing is drawn on
the way: on an ESP32-P4 the camera's scaler writes each frame into the frame
the H.264 encoder reads next (``castio.Cast(yuv420=True)``), and on a
computer ffmpeg reads the camera and encodes it, so no frame passes through
Python at all::

    from castdisplay.camcast import CameraCast

    cast = CameraCast("192.0.2.10", camera, 1280, 720, fps=30)
    while True:
        cast.step()         # on a board: the next frame into the encoder
    cast.close()

On a board *camera* is a ``cameraio`` camera (``board_peripherals.camera()``),
and an app calls `step` from its loop. On CPython it's ffmpeg's input
arguments for a camera, as ``hostcamera.ffmpeg_input()`` makes them, and `step`
has nothing to do. The Miracast session runs on a thread, as `CastDisplay`'s
does, and joins the TV again by itself when it goes away. A Roku in standby
needs waking first (ECP's ``PowerOn``).
"""

import _thread
import sys
import time

from .micecast import Session

try:
    import castio
except ImportError:
    castio = None
    if sys.implementation.name != "cpython":
        raise RuntimeError("CameraCast needs an ESP32-P4 (castio) or CPython with ffmpeg")
    from . import pycast

#: The stream sizes a camera cast offers, widest first: each side a multiple
#: of 16, as the encoder needs.
SIZES = ((1280, 720), (960, 544), (640, 352))


def crop(cam_w, cam_h, w, h):
    """The middle block of a *cam_w* x *cam_h* frame with the shape of *w* x
    *h*, as ``(x, y, width, height)`` with even edges: the picture then fills
    the TV with nothing stretched."""
    if cam_w * h > cam_h * w:
        cw, ch = cam_h * w // h, cam_h
    else:
        cw, ch = cam_w, cam_w * h // w
    cw &= ~1
    ch &= ~1
    return ((cam_w - cw) // 2) & ~1, ((cam_h - ch) // 2) & ~1, cw, ch


def turn(flip, mirror):
    """``(rotate, mirror)`` for the scaler: upside down is a half turn and a
    mirror, so both together are just the half turn."""
    if flip:
        return 180, not mirror
    return 0, mirror


class _Offered:
    """micecast's streamer for a castio cast that takes offered frames."""

    idle_poll = True  # the task streams on core 0: the session loop can block

    def __init__(self, cast, dst_ip, dst_port, server_port, log):
        self.cast = cast
        self.done = False
        cast.start(None, dst_ip, dst_port, server_port)
        log("castio task -> %s:%d from :%d, offered frames" % (dst_ip, dst_port, server_port))

    def pump(self, budget_us):
        pass

    def force_idr(self):
        self.cast.force_idr()

    def close(self):
        self.cast.stop()


class CameraCast:
    """A camera on a Roku's Screen mirroring or a Windows PC's Wireless Display.

    Args:
        sink: the TV's or the PC's IP address.
        camera: on a board, a ``cameraio`` camera; on CPython, ffmpeg's input
            arguments for one (``hostcamera.ffmpeg_input()``).
        width, height: the stream, multiples of 16 (`SIZES` lists three).
        fps: frames a second at most.
        bitrate: the stream's bits a second.
        kind: "roku" (Screen mirroring on) or "windows" (Wireless Display).
        flip: turn the picture upside down.
        mirror: mirror it left to right.
        name: what the TV lists the cast as (default: the board's name).
        log: where session messages go (default: nowhere).
    """

    def __init__(self, sink, camera, width=1280, height=720, fps=30, bitrate=4_000_000,
                 kind="roku", flip=False, mirror=False, name=None, log=None):
        if kind not in ("windows", "roku"):
            raise ValueError("kind is 'windows' or 'roku'")
        self.sink = sink
        self.camera = camera
        self.width, self.height = width, height
        self.fps = fps
        self.kind = kind
        self.flip, self.mirror = flip, mirror
        self.name = name
        self.log = log or (lambda *a: None)
        self.sessions = 0
        self.frames = 0  # frames handed to the encoder by `step`
        self.result = None  # how the last session ended
        self._session = None
        self._stop = False
        self._running = False
        if castio is not None:
            self.cast = castio.Cast(width, height, fps=fps, gop=fps, bitrate=bitrate, yuv420=True)
            cw, ch = camera.size()[:2]
            self._src = crop(cw, ch, width, height)
        else:
            self.cast = pycast.FfmpegCaster(width, height, fps=fps, bitrate=bitrate)
            self.cast.video_source = list(camera)
            self.cast.video_filter = self._filter()
        self._start()

    def _filter(self):
        w, h = self.width, self.height
        vf = "scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d" % (w, h, w, h)
        if self.flip:
            vf += ",vflip"
        if self.mirror:
            vf += ",hflip"
        return vf

    def set_turn(self, flip, mirror):
        """Turn the picture over (*flip*) or mirror it. On a board it takes
        effect at the next frame; on a computer at the next session, so an
        app restarts the cast there."""
        self.flip, self.mirror = flip, mirror
        if castio is None:
            self.cast.video_filter = self._filter()

    def step(self, timeout=100):
        """On a board, the camera's next frame into the encoder, when it
        wants one: True when a frame went. False while it encodes the last
        one, before the TV is playing, or when the camera had none within
        *timeout* ms. On a computer, always False: ffmpeg reads the camera."""
        if castio is None:
            return False
        buf = self.cast.buffer()
        if buf is None:
            return False
        rotate, mirror = turn(self.flip, self.mirror)
        if self.camera.capture_scaled(buf, self.width, self.height, src_rect=self._src, rotate=rotate,
                                      mirror=mirror, yuv420=True, timeout=timeout) is None:
            return False
        self.cast.offer()
        self.frames += 1
        return True

    @property
    def playing(self):
        """True while the TV plays the stream."""
        s = self._session
        return s is not None and s.streamer is not None

    def stats(self):
        """How the cast is going: ``frames`` encoded and sent, ``fps``
        (measured by castio, or from ffmpeg's output on a computer),
        ``sessions`` joined, ``idr_requests`` (the keyframes the TV asked
        for: each is a glitch it showed) and ``playing``."""
        st = self.cast.stats()
        s = self._session
        return {"frames": st.get("frames", 0), "fps": st.get("fps", 0) / 1000.0, "sent": st.get("sent", 0),
                "sessions": self.sessions, "idr_requests": s.idr_requests if s is not None else 0,
                "playing": self.playing}

    def _start(self):
        if sys.implementation.name != "cpython":
            try:
                _thread.stack_size(32 * 1024)  # the session's socket work outgrows the default
            except Exception:
                pass
        self._running = True
        _thread.start_new_thread(self._run, ())

    def _make(self, dst_ip, dst_port, server_port):
        if castio is not None:
            return _Offered(self.cast, dst_ip, dst_port, server_port, self.log)
        return pycast.FfmpegStreamer(self.cast, None, dst_ip, dst_port, server_port, 24 * 3600, self.log)

    def _run(self):
        try:
            while not self._stop:
                s = Session(self.sink, name=self.name, log=self.log)
                s.session_request = 0 if self.kind == "roku" else None
                self.sessions += 1
                self._session = s
                try:
                    self.result = s.run(self._make, seconds=24 * 3600, idle_after_done=2, stop=lambda: self._stop)
                    self.log("cast session ended:", self.result)
                except Exception as e:
                    self.result = repr(e)
                    self.log("cast session:", self.result)
                self._session = None
                for _ in range(30):  # the TV went away (off, asleep, out of range): try again
                    if self._stop:
                        break
                    time.sleep(0.1)
        finally:
            self._running = False

    def close(self):
        """End the cast and give the encoder back."""
        self._stop = True
        for _ in range(60):
            if not self._running:
                break
            time.sleep(0.1)
        self.cast.close()
