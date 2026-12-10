# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""A display that is live video over RTSP: what an app draws, for VLC, ffplay or a recorder.

On an ESP32-P4 the stream is castio's ``Rtsp``, a task on core 0 that
encodes H.264 and serves it without the interpreter::

    from castdisplay.rtsp_display import RtspDisplay

    display_drv = RtspDisplay()    # then open the URL it prints

RTSP runs about a second behind, much closer than HLS, and any RTSP viewer
takes it: VLC (Media > Open Network Stream), ``ffplay rtsp://...``, a
phone's player or a recorder. The encoder sends a new frame only while
someone watches. Video only, and an ESP32-P4 only: elsewhere it raises.
"""

try:
    import framebuf
except ImportError:  # CPython: pygraphics has the same FrameBuffer
    import pygraphics as framebuf
from displaydev.fbdisplay import FBDisplay

try:
    import castio
except ImportError:
    castio = None

from castdisplay.hls_display import HlsDisplay


class RtspDisplay(HlsDisplay):
    """An FBDisplay whose frames go out as live RTSP.

    It draws as `HlsDisplay` does; only the stream differs.

    Args:
        width, height: multiples of 16 (1280x720 by default).
        fps: frames encoded per second while someone watches.
        bitrate: bits per second, shared by every viewer.
        port: the RTSP port.
        clients: how many viewers may watch at once, 1 to 8.
        log: where messages go (default: print).

    Raises:
        RuntimeError: there's no castio here (only an ESP32-P4 has it).
        OSError: the H.264 encoder is busy with another stream.
    """

    def __init__(self, width=1280, height=720, fps=20, bitrate=2_000_000, port=8554, clients=4, log=print):
        if castio is None or not hasattr(castio, "Rtsp"):
            raise RuntimeError("RtspDisplay needs an ESP32-P4 with castio")
        self._buf = bytearray(width * height * 2)
        FBDisplay.__init__(self, self._buf, width=width, height=height, quiet=True)
        self._fbuf = framebuf.FrameBuffer(self._buf, width, height, framebuf.RGB565)
        self.log = log
        self.rtsp = castio.Rtsp(width, height, fps=fps, bitrate=bitrate, port=port, clients=clients)
        self.rtsp.start()
        self.ip = self._local_ip()
        self.url = "rtsp://%s:%d/" % (self.ip, port)
        log("RTSP at", self.url)

    def show(self, _timer=None):
        """The app finished a frame: hand it to the stream, which copies it
        only while someone watches and the encoder is free."""
        self.rtsp.offer(self._buf)

    def stats(self):
        return self.rtsp.stats()

    def close(self):
        if hasattr(self, "rtsp"):  # a constructor that raised made no stream
            self.rtsp.close()
