# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""A computer's cameras as endpointkit ``camera`` endpoints, and a camera that gives JPEGs.

Register the provider and the cameras the computer has appear under
``camera``; open the one that's chosen and ask it for pictures::

    import endpointkit
    import hostcamera

    hostcamera.register()
    for ep in endpointkit.endpoints("camera"):
        print(ep.label)
    camera = hostcamera.open_camera(hostcamera.device())   # the chosen one, or the first
    jpeg = camera.take()                            # one picture, as bytes
    camera.deinit()

`take` returns what ``medialink.FileCamera.take`` and a board's
``camera.capture_jpeg`` do, so a program that sends or saves pictures runs
the same on a computer. `PanelCamera` goes further and reads the camera the
way cameraio reads a board's, ``capture_scaled`` into an RGB565 picture
included, so a camera app with a live preview runs unchanged (it needs
Pillow); it's the desktop's ``board_peripherals.camera()`` on CPython.

This runs on CPython only, and needs ``ffmpeg`` on the path: it lists the
cameras with it and keeps one running while a camera is open, reading the
pictures it makes. MicroPython has no ``subprocess``, so there `register`
adds a provider that lists no camera and `open_camera` raises ``OSError``; the
unix and Windows ports can't reach a camera from Python.

ffmpeg reaches a camera by what the system offers: DirectShow on Windows
(the cameras it lists, by name), Video4Linux on Linux (``/dev/video*``, found
without ffmpeg) and AVFoundation on macOS. A Linux under Windows (WSL) sees
none of the PC's cameras; run Windows' Python for those.

`endpointkit.poll` lists the cameras again every ``rescan_ms``, so one
plugged in later appears. Choosing one changes nothing by itself: a program
reads the choice with `device`, and opens that camera again when it moves.
"""

import sys
import time

import endpointkit

try:
    import subprocess
    import threading
except ImportError:  # MicroPython
    subprocess = None
    threading = None

try:
    import io

    from PIL import Image, ImageChops
except ImportError:  # MicroPython, or CPython without Pillow: no PanelCamera
    Image = None

#: How often, in milliseconds, `endpointkit.poll` lists the cameras again.
RESCAN_MS = 3000

#: How long, in seconds, `Camera.take` waits for a picture before it gives up.
TAKE_TIMEOUT = 10

class NoPicture(OSError):
    """`Camera.take` waited and no picture came; the camera is still running."""


_SOI = b"\xff\xd8"
_EOI = b"\xff\xd9"

_ticks_ms = getattr(time, "ticks_ms", None)
_ticks_diff = getattr(time, "ticks_diff", None)
if _ticks_ms is None:

    def _ticks_ms():
        return int(time.monotonic() * 1000)

    def _ticks_diff(a, b):
        return a - b


def _backend():
    """The ffmpeg input device this system offers for cameras, or None."""
    platform = sys.platform
    if platform == "win32":
        return "dshow"
    if platform == "darwin":
        return "avfoundation"
    if platform.startswith("linux"):
        return "v4l2"
    return None


def find_ffmpeg():
    """The path of ``ffmpeg``, or None where it isn't installed or this can't run it."""
    if subprocess is None:
        return None
    import shutil

    return shutil.which("ffmpeg")


# -- listing ---------------------------------------------------------------------


def parse_dshow(text):
    """The names of the video devices in ffmpeg's DirectShow listing, in order.

    Newer ffmpeg marks each device ``"Name" (video)``; older ones list the
    names under a "DirectShow video devices" heading.
    """
    names = []
    section = None
    for line in text.splitlines():
        if "Alternative name" in line:
            continue
        if "DirectShow video devices" in line:
            section = "video"
            continue
        if "DirectShow audio devices" in line:
            section = "audio"
            continue
        first = line.find('"')
        last = line.rfind('"')
        if first < 0 or last <= first:
            continue
        name = line[first + 1 : last]
        tail = line[last + 1 :].strip()
        if tail == "(video)" or (section == "video" and tail == ""):
            names.append(name)
    return names


def parse_avfoundation(text):
    """The ``(index, name)`` of the video devices in ffmpeg's AVFoundation listing."""
    found = []
    section = None
    for line in text.splitlines():
        if "AVFoundation video devices" in line:
            section = "video"
            continue
        if "AVFoundation audio devices" in line:
            section = "audio"
            continue
        if section != "video":
            continue
        close = line.rfind("] [")
        if close < 0:
            continue
        rest = line[close + 3 :]
        end = rest.find("]")
        if end < 0:
            continue
        index = rest[:end]
        name = rest[end + 1 :].strip()
        if index.isdigit() and name:
            found.append((index, name))
    return found


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def list_v4l2(sysfs="/sys/class/video4linux", dev="/dev"):
    """The ``(node, name)`` of Video4Linux cameras: each one's capture node.

    A camera shows several nodes (its picture, its metadata); only the first
    of them, index 0, gives pictures.
    """
    import os

    found = []
    try:
        entries = os.listdir(sysfs)
    except OSError:
        return found
    for entry in sorted(entries, key=lambda e: (len(e), e)):
        if not entry.startswith("video"):
            continue
        index = _read("%s/%s/index" % (sysfs, entry))
        if index not in (None, "0"):
            continue
        name = _read("%s/%s/name" % (sysfs, entry)) or entry
        found.append(("%s/%s" % (dev, entry), name))
    return found


def _run_listing(ffmpeg, backend):
    """ffmpeg's listing of *backend*'s devices: it prints it on stderr and then fails."""
    result = subprocess.run(
        [ffmpeg, "-hide_banner", "-list_devices", "true", "-f", backend, "-i", "dummy"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=15,
    )
    return result.stderr.decode("utf-8", "replace")


def list_cameras(ffmpeg=None, backend=None):
    """The computer's cameras as a list of ``(spec, label)``, spec being what
    ffmpeg opens: a name (DirectShow), a node (``/dev/video0``) or an index
    (AVFoundation). Empty where there's no ffmpeg or no camera."""
    if subprocess is None:
        return []
    backend = backend or _backend()
    if backend == "v4l2":
        return list_v4l2()
    ffmpeg = ffmpeg or find_ffmpeg()
    if backend is None or ffmpeg is None:
        return []
    try:
        text = _run_listing(ffmpeg, backend)
    except (OSError, subprocess.SubprocessError):
        return []
    if backend == "dshow":
        return [(name, name) for name in parse_dshow(text)]
    return [(index, name) for index, name in parse_avfoundation(text)]


# -- the provider ----------------------------------------------------------------


class Cameras(endpointkit.Provider):
    """The computer's cameras under ``camera``.

    Args:
        lister (callable): returns the ``(spec, label)`` of each camera; default
            the computer's own (`list_cameras`).
        rescan_ms (int): how often `poll` lists them again. Default: `RESCAN_MS`.
    """

    kind = "camera"
    name = "host-camera"

    def __init__(self, lister=None, rescan_ms=None):
        endpointkit.Provider.__init__(self)
        self.lister = lister if lister is not None else list_cameras
        self.rescan_ms = RESCAN_MS if rescan_ms is None else rescan_ms
        self._seen = None
        self._at = None

    def scan(self):
        self._at = _ticks_ms()
        found = []
        labels = {}
        for spec, label in self.lister():
            local = label
            k = 2
            while local in labels:  # two of the same camera
                local = "%s #%d" % (label, k)
                k += 1
            labels[local] = spec
            found.append(self.endpoint(local, local, caps={"device": spec}))
        self._seen = [ep.id for ep in found]
        return found

    def poll(self):
        if self._at is not None and _ticks_diff(_ticks_ms(), self._at) < self.rescan_ms:
            return None
        before = self._seen
        found = self.scan()
        return found if self._seen != before else None


_provider = []


def register(registry=None, lister=None):
    """Register the computer's cameras once, under ``camera``; returns the provider.

    Where there's no ffmpeg, or no ``subprocess`` (MicroPython), it lists no
    camera. Registering again returns the provider already there.
    """
    if _provider and registry is None:
        return _provider[0]
    provider = Cameras(lister)
    (registry if registry is not None else endpointkit).register(provider)
    if registry is None:
        _provider.append(provider)
    return provider


def device(registry=None):
    """What `open_camera` takes for the chosen camera, or None for the first one.

    Reads ``camera`` in *registry* (the device's by default): the first
    chosen camera that's found.
    """
    registry = registry if registry is not None else endpointkit.registry
    for ep in registry.selected("camera"):
        return ep.caps.get("device")
    return None


# -- the camera ------------------------------------------------------------------


def _input_args(backend, spec, size, fps):
    args = ["-f", backend]
    if fps:
        args += ["-framerate", str(fps)]
    if size:
        args += ["-video_size", "%dx%d" % size]
    if backend == "dshow":
        return args + ["-i", "video=%s" % spec]
    return args + ["-i", spec]


def ffmpeg_input(spec=None, size=None, fps=None, ffmpeg=None):
    """ffmpeg's input arguments for a camera, for a program that runs ffmpeg
    on it itself (``castdisplay.camcast`` encodes one to a TV).

    Args:
        spec (str): the camera: what `device` returns, or None for the first
            one found.
        size (tuple): ``(width, height)`` to ask the camera for. Default: its own.
        fps (int): frames a second to ask for. Default: the camera's own.
        ffmpeg (str): the ffmpeg that lists the cameras. Default: the one on
            the path.

    Raises:
        OSError: on MicroPython, without ffmpeg, or when no camera is found.
    """
    if subprocess is None:
        raise OSError("A camera needs CPython and ffmpeg: this interpreter has no subprocess")
    backend = _backend()
    if backend is None:
        raise OSError("No camera support for %s" % sys.platform)
    if spec is None:
        ffmpeg = ffmpeg or find_ffmpeg()
        if ffmpeg is None:
            raise OSError("A camera needs ffmpeg, and it isn't installed")
        cameras = list_cameras(ffmpeg, backend)
        if not cameras:
            raise OSError("No camera found")
        spec = cameras[0][0]
    return _input_args(backend, spec, size, fps)


class Camera:
    """One camera, giving JPEGs.

    ffmpeg runs while it's open and makes about *fps* pictures a second;
    `take` returns the newest one that it hasn't returned yet, waiting for
    one to arrive. Closing it (`deinit`) ends ffmpeg.

    Args:
        spec (str): the camera to open: what `device` returns, or None for the
            first one found.
        size (tuple): ``(width, height)`` to ask the camera for. Default: its own.
        fps (int): pictures a second. Default 15.
        quality (int): ffmpeg's JPEG quality, 2 (best) to 31. Default 5.
        source (list): ffmpeg's input arguments instead of a camera's (``["-i",
            "rtsp://..."]``, or a test pattern); *spec* is then ignored.
        ffmpeg (str or list): the ffmpeg to run, a path or a command's words.
            Default: the one on the path.

    Raises:
        OSError: on MicroPython, without ffmpeg, or when no camera is found.
    """

    def __init__(self, spec=None, size=None, fps=15, quality=5, source=None, ffmpeg=None):
        if subprocess is None:
            raise OSError("A camera needs CPython and ffmpeg: this interpreter has no subprocess")
        words = ffmpeg if isinstance(ffmpeg, (list, tuple)) else [ffmpeg or find_ffmpeg()]
        if words[0] is None:
            raise OSError("A camera needs ffmpeg, and it isn't installed")
        if source is None:
            source = ffmpeg_input(spec, size, fps, words[0])
        cmd = list(words) + ["-hide_banner", "-loglevel", "error"] + list(source)
        cmd += ["-an", "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", str(quality), "-"]
        self.size = size
        self.fps = fps
        self._lock = threading.Condition()
        self._frame = None
        self._serial = 0
        self._taken = 0
        self._closed = False
        self._why = []
        self._proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0
        )
        self._readers = [
            threading.Thread(target=self._read_frames, daemon=True),
            threading.Thread(target=self._read_errors, daemon=True),
        ]
        for reader in self._readers:
            reader.start()

    def _read_frames(self):
        pending = b""
        out = self._proc.stdout
        while True:
            chunk = out.read(65536)
            if not chunk:
                break
            pending += chunk
            while True:
                end = pending.find(_EOI)
                if end < 0:
                    break
                frame, pending = pending[: end + 2], pending[end + 2 :]
                start = frame.find(_SOI)
                if start < 0:
                    continue
                with self._lock:
                    self._frame = frame[start:]
                    self._serial += 1
                    self._lock.notify_all()
        with self._lock:
            self._closed = True
            self._lock.notify_all()

    def _read_errors(self):
        for line in self._proc.stderr:
            text = line.decode("utf-8", "replace").strip()
            if text:
                self._why = (self._why + [text])[-5:]

    def take(self, timeout=None):
        """The next picture as JPEG bytes. Raises `NoPicture` if none came
        within *timeout* seconds (default `TAKE_TIMEOUT`), and ``OSError`` if
        the camera ended (busy, unplugged)."""
        deadline = time.time() + (TAKE_TIMEOUT if timeout is None else timeout)
        with self._lock:
            while self._serial == self._taken:
                if self._closed:
                    raise OSError("The camera stopped: %s" % (" / ".join(self._why) or "ffmpeg ended"))
                left = deadline - time.time()
                if left <= 0:
                    raise NoPicture("No picture from the camera in time")
                self._lock.wait(left)
            self._taken = self._serial
            return self._frame

    def capture_jpeg(self, quality=None):
        """`take`, under the name a board's camera uses."""
        return self.take()

    def deinit(self):
        """Stop ffmpeg and let go of the camera."""
        proc = self._proc
        if proc is None:
            return
        self._proc = None
        try:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        except OSError:
            pass
        for stream in (proc.stdout, proc.stderr):
            try:
                stream.close()
            except OSError:
                pass

    close = deinit


def _rgb565(image, swap):
    """RGB565 bytes of a Pillow image, little-endian unless *swap*."""
    r, g, b = image.convert("RGB").split()
    # Each byte is built from disjoint bits, so adding them never clips.
    hi = ImageChops.add(r.point(lambda v: v & 0xF8), g.point(lambda v: v >> 5))
    lo = ImageChops.add(g.point(lambda v: (v & 0x1C) << 3), b.point(lambda v: v >> 3))
    return Image.merge("LA", (hi, lo) if swap else (lo, hi)).tobytes()


class PanelCamera:
    """A computer's camera read the way cameraio reads a board's.

    `capture_scaled` scales the next picture into a block of an RGB565
    picture, such as a preview's buffer or a panel's framebuffer, and
    `capture_jpeg` returns one as a JPEG, so a camera app runs on a
    computer as it does on a board. Pictures come from a `Camera`; Pillow
    decodes and scales them.

    Args:
        spec (str): the camera: what `device` returns, or None for the first one.
        format (object): a board's camera mode, and ignored: a computer's
            camera keeps its own size.
        flip (bool): turn the picture upside down.
        mirror (bool): mirror it left to right.
        fps (int): pictures a second. Default 15.
        camera (Camera): the `Camera` to read instead of opening *spec*.

    Raises:
        OSError: without Pillow, or as `Camera` does: on MicroPython, without
            ffmpeg, or when no camera is found or it gives no picture.
    """

    def __init__(self, spec=None, format=None, flip=False, mirror=False, fps=15, camera=None):
        if Image is None:
            raise OSError("A camera preview on a computer needs Pillow: pip install pillow")
        self._cam = camera if camera is not None else Camera(spec, fps=fps, quality=3)
        self._flip = bool(flip)
        self._mirror = bool(mirror)
        self._jpeg = None
        try:
            self._size = self._decode(self._cam.take()).size
        except OSError:
            self.close()
            raise

    def _decode(self, jpeg):
        self._jpeg = jpeg
        image = Image.open(io.BytesIO(jpeg))
        image.load()
        return image

    def size(self):
        """``(width, height, bytes_per_frame)`` of the camera's picture, in RGB565."""
        w, h = self._size
        return (w, h, w * h * 2)

    def capture_scaled(self, dst, pic_w, pic_h, *, x=0, y=0, w=0, h=0, rotate=0, mirror=False, src_rect=None, swap=False, timeout=1000):
        """Scale the next picture into a block of a *pic_w* x *pic_h* RGB565 picture.

        Takes what cameraio's ``capture_scaled`` takes.

        Args:
            dst: the picture's buffer.
            pic_w: its width.
            pic_h: its height.
            x: the block's left edge.
            y: its top edge.
            w: its width; 0 fills to the picture's edge.
            h: its height; 0 fills to the picture's edge.
            rotate: 0, 90, 180 or 270 degrees, clockwise.
            mirror: mirror this picture, on top of the camera's mirror.
            src_rect: ``(x, y, w, h)`` of the camera's picture to take, or
                None for all of it.
            swap: swap each pixel's two bytes, for big-endian RGB565.
            timeout: milliseconds to wait for a new picture.

        Returns:
            The ``(width, height)`` written, or None when no picture came.
        """
        if rotate not in (0, 90, 180, 270):
            raise ValueError("rotate is 0, 90, 180 or 270")
        w = w or pic_w - x
        h = h or pic_h - y
        try:
            image = self._decode(self._cam.take(timeout / 1000))
        except NoPicture:
            return None
        if src_rect is not None:
            sx, sy, sw, sh = src_rect
            image = image.crop((sx, sy, sx + sw, sy + sh))
        if self._flip:
            image = image.transpose(Image.FLIP_TOP_BOTTOM)
        if self._mirror != bool(mirror):
            image = image.transpose(Image.FLIP_LEFT_RIGHT)
        if rotate:
            image = image.rotate(-rotate, expand=True)
        block = _rgb565(image.resize((w, h), Image.BILINEAR), swap)
        row = w * 2
        if x == 0 and w == pic_w:
            at = y * pic_w * 2
            dst[at : at + len(block)] = block
        else:
            for r in range(h):
                at = ((y + r) * pic_w + x) * 2
                dst[at : at + row] = block[r * row : (r + 1) * row]
        return (w, h)

    def capture_jpeg(self, quality=80, timeout=1000):
        """The next picture as a JPEG, at the camera's size; None when none came.

        A flip or a mirror is applied, re-encoding at *quality*; without
        either, the camera's own JPEG comes back as it is.
        """
        try:
            jpeg = self._cam.take(timeout / 1000)
        except NoPicture:
            return None
        if not (self._flip or self._mirror):
            return jpeg
        image = self._decode(jpeg)
        if self._flip:
            image = image.transpose(Image.FLIP_TOP_BOTTOM)
        if self._mirror:
            image = image.transpose(Image.FLIP_LEFT_RIGHT)
        out = io.BytesIO()
        image.convert("RGB").save(out, "JPEG", quality=quality)
        return out.getvalue()

    def flip(self, on=None):
        """Read or set the upside-down turn."""
        if on is not None:
            self._flip = bool(on)
        return self._flip

    def mirror(self, on=None):
        """Read or set the left-to-right mirror."""
        if on is not None:
            self._mirror = bool(on)
        return self._mirror

    def exposure(self, pct=None, raw=False):
        """None: ffmpeg leaves the camera's exposure to the camera."""
        return None

    def gain(self, pct=None, raw=False):
        """None: ffmpeg leaves the camera's gain to the camera."""
        return None

    def reg(self, *args):
        """None: a computer's camera has no sensor registers to write."""
        return None

    def close(self):
        """Stop the camera."""
        self._cam.deinit()

    deinit = close

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def open_camera(spec=None, **kwargs):
    """Open the camera *spec* (`device`'s answer, or None for the first one) as a `Camera`."""
    return Camera(spec, **kwargs)
