# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""A browser page's camera, read the way cameraio reads a board's.

In MicroPython's WebAssembly port, `Camera` opens the camera the browser
gives the page (``getUserMedia``) and hands out its frames as cameraio's
``Camera`` does: `Camera.capture_scaled` scales the next one into a block of
an RGB565 picture, such as a preview's buffer, and `Camera.capture_jpeg`
encodes one. A board's ``board_peripherals.camera()`` is this in a browser,
so a camera app runs unchanged::

    from displaydev.page_camera import Camera

    cam = Camera()
    w, h = cam.size()[:2]
    buf = bytearray(160 * 120 * 2)
    cam.capture_scaled(buf, 160, 120)

`Cameras` lists the page's cameras under ``camera`` in endpointkit
(`displaydev.endpoints.register` adds it in a browser). The one chosen there
is the one a `Camera` opens, and choosing another while one is open moves it
there. A browser names its cameras only once the person has let the page use
one; until then they're "Camera 1", "Camera 2" and so on, and ``camera`` has
one more endpoint, "Allow camera", a device to pair (``web:camera``) in
`endpointkit.devices`. Pairing it, a tap in applibs.app's picker or
`endpointkit.pair`, has the browser ask, then lets the camera go at once; the
names it then reports replace the numbers and the endpoint leaves. If the
person says no, it stays and its ``caps["why"]`` says so.

In MicroPython's page the frames come through the runtime's bridge
(``_wasm_bridge``); a runtime from before the camera has none, and `Camera`
says so. In Pyodide the same calls go to a few lines of JavaScript on the
page, through ``js``.
"""

import sys

import endpointkit

#: The local id of the endpoint that leaves the choice to the browser.
DEFAULT = "default"

# The local id of the endpoint that has the browser ask for the camera.
_ALLOW = "allow"

# Its label, and the id of the device it is.
_ALLOW_LABEL = "Allow camera"
_ALLOW_DEVICE = "web:camera"

#: How long, in milliseconds, `Camera` waits for the browser to open the
#: camera: the person may be answering the browser's question.
OPEN_MS = 30000

_STEP_MS = 5

#: How long, in milliseconds, `Camera` waits for the browser's list of
#: cameras, so a camera chosen before the page started is the one it opens.
LIST_MS = 2000

_listing = []  # every `Cameras` made, to wait for before a camera opens

# Why the camera didn't open, by the bridge's camera_state.
_WHY = {
    -1: "this page wasn't allowed to use the camera: allow it in the browser, then open the app again",
    -2: "the browser found no camera",
    -3: "this browser gives a page no camera",
    -4: "the camera wouldn't open",
}

_DEVICES = """() => {
    const media = globalThis.navigator && navigator.mediaDevices;
    const has = !!(media && media.enumerateDevices && media.getUserMedia);
    let text = '', changes = 0, listed = false, named = false, asking = false, refused = '';
    const refresh = () => media.enumerateDevices().then((found) => {
        listed = true;
        const lines = [];
        let labelled = false;
        for (const device of found) {
            if (device.kind !== 'videoinput') continue;
            if (device.label) labelled = true;
            lines.push(device.deviceId + '\\t' + (device.label || '').replace(/[\\t\\n]/g, ' '));
        }
        const next = lines.join('\\n');
        if (next !== text || labelled !== named) { text = next; named = labelled; changes++; }
    }, () => {});
    if (has) {
        refresh();
        if (media.addEventListener) media.addEventListener('devicechange', refresh);
    }
    return {
        has: () => has, list: () => text, changes: () => changes, listed: () => listed || !has, refresh,
        // Whether the page can ask for the camera and hasn't been given it: one is listed, and its label comes with the grant.
        needs: () => has && listed && !named && text !== '',
        refused: () => refused,
        // The browser's own question; the camera goes again as soon as it is answered.
        ask: () => {
            if (!has || asking) return;
            asking = true; refused = ''; changes++;
            media.getUserMedia({video: true}).then((stream) => {
                for (const track of stream.getTracks()) track.stop();
                asking = false; refresh();
                // Every provider lists the names the grant brings, as when a device comes or goes.
                if (media.dispatchEvent) media.dispatchEvent(new Event('devicechange'));
            }, (e) => {
                asking = false; changes++;
                refused = e && e.name === 'NotFoundError' ? 'No camera found'
                    : e && e.name === 'NotAllowedError' ? 'Blocked: change it in the site settings' : String(e && e.message || e);
            });
        },
    };
}"""

_ROUTE = """() => { const b = globalThis.Module && globalThis.Module.omnipythonBridge; return b && b.route ? b : null; }"""


# Pyodide's camera: what the MicroPython page's bridge does for it, as one
# object on the page. Opening asks the browser (getUserMedia) and returns at
# once; state() says how it went: 0 opening, 1 open, -1 not allowed, -2 no
# such camera, -3 no camera API here, -4 another error. route('camera', id)
# picks the camera, and reopens one that's open.
_PAGE = """() => {
    let cam = null, chosen = '';
    const stop = () => {
        if (!cam) return;
        cam.token++;
        if (cam.stream) for (const track of cam.stream.getTracks()) track.stop();
        if (cam.video) { try { cam.video.pause(); cam.video.srcObject = null; } catch (_) {} }
        cam = null;
    };
    const start = async () => {
        if (!cam) return;
        const token = ++cam.token, me = cam;
        const media = globalThis.navigator && navigator.mediaDevices;
        if (!media || !media.getUserMedia || typeof document === 'undefined') { me.status = -3; return; }
        try {
            const stream = await media.getUserMedia({video: chosen ? {deviceId: {exact: chosen}} : true, audio: false});
            if (token !== me.token) { for (const track of stream.getTracks()) track.stop(); return; }
            if (me.stream) for (const track of me.stream.getTracks()) track.stop();
            me.stream = stream;
            const video = me.video ||= document.createElement('video');
            video.muted = true; video.playsInline = true; video.srcObject = stream;
            if (!video.videoWidth) await new Promise((resolve) => video.addEventListener('loadedmetadata', resolve, {once: true}));
            await video.play();
            if (token !== me.token) return;
            me.readTime = -1;
            me.status = 1;
        } catch (error) {
            if (token !== me.token) return;
            const name = error && error.name;
            me.status = name === 'NotAllowedError' || name === 'SecurityError' ? -1
                : name === 'NotFoundError' || name === 'OverconstrainedError' ? -2 : -4;
            console.error('OmniPython camera:', error);
        }
    };
    const draw = (w, h, flags, fresh) => {
        if (!cam || cam.status !== 1) return null;
        const video = cam.video;
        if (video.readyState < 2) return null;
        if (fresh) {
            if (video.currentTime === cam.readTime) return null;
            cam.readTime = video.currentTime;
        }
        const canvas = cam.canvas ||= document.createElement('canvas');
        if (canvas.width !== w) canvas.width = w;
        if (canvas.height !== h) canvas.height = h;
        const context = cam.context ||= canvas.getContext('2d', {willReadFrequently: true});
        context.setTransform(flags & 2 ? -1 : 1, 0, 0, flags & 1 ? -1 : 1, flags & 2 ? w : 0, flags & 1 ? h : 0);
        context.drawImage(video, 0, 0, w, h);
        context.setTransform(1, 0, 0, 1, 0, 0);
        return {canvas, context};
    };
    return {
        open: () => { stop(); cam = {token: 0, status: 0, stream: null, video: null, canvas: null, context: null, readTime: -1}; start(); },
        state: () => (cam ? cam.status : -4),
        size: () => (cam && cam.status === 1 ? [cam.video.videoWidth, cam.video.videoHeight] : [0, 0]),
        // The next frame scaled to w x h, as RGB565 bytes (byte-swapped when
        // flags has 4); null when no new frame has come.
        read: (w, h, flags) => {
            const drawn = draw(w, h, flags, true);
            if (!drawn) return null;
            const rgba = drawn.context.getImageData(0, 0, w, h).data;
            const out = new Uint8Array(w * h * 2), swap = flags & 4;
            for (let i = 0, o = 0; o < out.length; i += 4, o += 2) {
                const value = ((rgba[i] >> 3) << 11) | ((rgba[i + 1] >> 2) << 5) | (rgba[i + 2] >> 3);
                out[o + (swap ? 1 : 0)] = value & 0xff;
                out[o + (swap ? 0 : 1)] = value >> 8;
            }
            return out;
        },
        // The current frame at the camera's size as a JPEG in base64, or null.
        jpeg: (quality, flags) => {
            if (!cam || cam.status !== 1) return null;
            const drawn = draw(cam.video.videoWidth, cam.video.videoHeight, flags, false);
            if (!drawn) return null;
            return drawn.canvas.toDataURL('image/jpeg', Math.max(1, Math.min(100, quality)) / 100).split(',')[1];
        },
        close: stop,
        route: (way, id) => {
            if (way !== 'camera' || id === chosen) return;
            chosen = id;
            if (cam) { cam.status = 0; start(); }
        },
    };
}"""


class _PyodideBridge:
    """The `_wasm_bridge` camera calls, in Pyodide, on `_PAGE`."""

    def __init__(self):
        import js

        self.page = js.eval(_PAGE)()

    def sleep_ms(self, ms):
        import time

        time.sleep(ms / 1000)  # Pyodide lets the page run meanwhile

    def camera_open(self):
        self.page.open()

    def camera_state(self):
        return int(self.page.state())

    def camera_size(self):
        w, h = self.page.size().to_py()
        return int(w), int(h)

    def camera_readinto(self, dst, pic_w, pic_h, x, y, w, h, flags):
        data = self.page.read(w, h, flags)
        if not data:  # no new frame: a JavaScript null, which is false
            return False
        block = data.to_py()
        if x == 0 and w == pic_w:
            start = y * pic_w * 2
            dst[start:start + len(block)] = block
            return True
        row = w * 2
        for r in range(h):
            at = ((y + r) * pic_w + x) * 2
            dst[at:at + row] = block[r * row:(r + 1) * row]
        return True

    def camera_jpeg(self, quality, flags):
        import binascii

        text = self.page.jpeg(quality, flags)
        return binascii.a2b_base64(text) if text else None

    def camera_close(self):
        self.page.close()


_pyodide = []


def _bridge():
    if sys.implementation.name != "micropython":
        if sys.platform != "emscripten":
            return None
        try:
            import js  # noqa: F401
        except ImportError:
            return None
        if not _pyodide:
            _pyodide.append(_PyodideBridge())
        return _pyodide[0]
    try:
        import _wasm_bridge
    except ImportError:
        return None
    return _wasm_bridge if hasattr(_wasm_bridge, "camera_open") else None


def _settle_choice(bridge, wait_ms=LIST_MS):
    """Wait for the browser to list its cameras, polling endpointkit so the
    camera chosen there (perhaps before the page started) is routed first."""
    if not _listing:
        return
    waited = 0
    while waited < wait_ms and any(not p.listed() for p in _listing):
        bridge.sleep_ms(20)
        waited += 20
    endpointkit.poll()


class Camera:
    """The page's camera, open: the one chosen in endpointkit, or the
    browser's choice.

    Waits up to `LIST_MS` for the browser's list of cameras, so the one
    chosen is routed first, then up to `OPEN_MS` for the browser to open it,
    since it may be asking the person.

    Args:
        format (object): taken for a board's camera mode, and ignored: the
            browser picks the camera's size.
        flip (bool): turn the picture upside down.
        mirror (bool): mirror it left to right.
        timeout (int): milliseconds to wait for the camera to open.
        bridge (object): the runtime's bridge; ``_wasm_bridge`` when None.

    Raises:
        OSError: the runtime has no camera, the browser has none, or the
            person didn't allow it; the message says which.
    """

    def __init__(self, format=None, flip=False, mirror=False, timeout=OPEN_MS, bridge=None):
        if bridge is None:
            bridge = _bridge()
        if bridge is None:
            raise OSError("this page's runtime has no camera")
        self._b = bridge
        self._flip = bool(flip)
        self._mirror = bool(mirror)
        self._open = False
        _settle_choice(bridge)
        bridge.camera_open()
        waited = 0
        while True:
            state = bridge.camera_state()
            if state == 1:
                break
            if state < 0:
                bridge.camera_close()
                raise OSError(_WHY.get(state, _WHY[-4]))
            if waited >= timeout:
                bridge.camera_close()
                raise OSError("the camera didn't open: allow it in the browser, then open the app again")
            bridge.sleep_ms(_STEP_MS * 10)
            waited += _STEP_MS * 10
        self._open = True

    def _flags(self, mirror=False):
        return (1 if self._flip else 0) | (2 if self._mirror != bool(mirror) else 0)

    def size(self):
        """``(width, height, bytes_per_frame)`` of the camera's picture, in RGB565."""
        w, h = self._b.camera_size()
        return (w, h, w * h * 2)

    def capture_scaled(self, dst, pic_w, pic_h, *, x=0, y=0, w=0, h=0, rotate=0, mirror=False, src_rect=None, swap=False, timeout=1000):
        """Scale the next frame into a block of a *pic_w* x *pic_h* RGB565 picture.

        Takes what cameraio's ``capture_scaled`` takes, but a browser's
        camera neither turns by 90 degrees nor crops.

        Args:
            dst: the picture's buffer.
            pic_w: its width.
            pic_h: its height.
            x: the block's left edge.
            y: its top edge.
            w: its width; 0 fills to the picture's edge.
            h: its height; 0 fills to the picture's edge.
            rotate: 0 or 180 degrees.
            mirror: mirror this frame, on top of the camera's mirror.
            src_rect: must be None.
            swap: swap each pixel's two bytes, for big-endian RGB565.
            timeout: milliseconds to wait for a new frame.

        Returns:
            The ``(width, height)`` written, or None when no frame came.
        """
        if rotate not in (0, 180) or src_rect is not None:
            raise ValueError("a browser camera turns by 180 degrees only, and doesn't crop")
        w = w or pic_w - x
        h = h or pic_h - y
        flags = self._flags(mirror) | (4 if swap else 0)
        if rotate == 180:
            flags ^= 3
        waited = 0
        while not self._b.camera_readinto(dst, pic_w, pic_h, x, y, w, h, flags):
            if waited >= timeout:
                return None
            self._b.sleep_ms(_STEP_MS)
            waited += _STEP_MS
        return (w, h)

    def capture_jpeg(self, quality=80, timeout=1000):
        """The current frame as a JPEG, at the camera's size; None when there's none.

        Args:
            quality: 1 to 100; higher is sharper and larger.
            timeout: milliseconds to wait for a frame.
        """
        waited = 0
        while True:
            jpeg = self._b.camera_jpeg(quality, self._flags())
            if jpeg is not None or waited >= timeout:
                return jpeg
            self._b.sleep_ms(_STEP_MS)
            waited += _STEP_MS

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
        """None: the browser keeps the camera's exposure to itself."""
        return None

    def gain(self, pct=None, raw=False):
        """None: the browser keeps the camera's gain to itself."""
        return None

    def reg(self, *args):
        """None: a browser camera has no sensor registers to write."""
        return None

    def close(self):
        """Let the camera go, so the browser stops showing it in use."""
        if self._open:
            self._open = False
            self._b.camera_close()

    deinit = close

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class Cameras(endpointkit.Provider):
    """The page's cameras under ``camera``.

    Args:
        devices (object): what lists the cameras, with ``has()``, ``list()``
            (lines of "id<TAB>label") and ``changes()``; the page's own when
            None.
        route (object): what moves the page's camera, with ``route(way,
            device_id)``; the runtime's when None.
        has_camera (bool): whether the runtime reads a camera; asked of it
            when None.
    """

    kind = "camera"
    name = "page-camera"
    transport = "web"
    pairs = True

    def __init__(self, devices=None, route=None, has_camera=None):
        endpointkit.Provider.__init__(self)
        if devices is None or route is None:
            import js
        if devices is None:
            devices = js.eval(_DEVICES)()
        if route is None:
            bridge = _bridge()
            if isinstance(bridge, _PyodideBridge):
                route = bridge.page
            else:
                route = js.eval(_ROUTE)() or None  # Pyodide: a false jsnull
        if has_camera is None:
            has_camera = _bridge() is not None
        self.devices = devices
        self.route = route
        self.has_camera = has_camera
        self._ids = {}  # local id -> the browser's deviceId
        self._changes = None
        self._seen = None
        _listing.append(self)

    def listed(self):
        """Whether the browser has answered with its cameras, so a choice
        made before the page started has been routed."""
        listed = getattr(self.devices, "listed", None)
        return listed() if listed is not None else self.devices.changes() > 0

    def _why(self):
        """Why only the browser's choice is listed, or None when cameras can be chosen."""
        if not self.has_camera or self.route is None:
            return "This page's runtime has no camera"
        if not self.devices.has():
            return "This browser gives a page no camera"
        return None

    def scan(self):
        self._changes = self.devices.changes()
        found = [self.endpoint(DEFAULT, "Browser's choice", caps={"page_device": ""})]
        ids = {}
        why = self._why()
        if why is None:
            text = str(self.devices.list())
            n = 0
            for line in text.split("\n") if text else ():
                device_id, label = line.split("\t", 1)
                n += 1
                label = label or "Camera %d" % n
                local = label
                k = 2
                while local in ids:  # two of the same camera
                    local = "%s #%d" % (label, k)
                    k += 1
                ids[local] = device_id
                found.append(self.endpoint(local, local, caps={"page_device": device_id}))
        else:
            found[0].caps["why"] = why
        if self.devices.needs():
            asked = str(self.devices.refused()) or "Tap to have the browser ask"
            found.append(self.endpoint(_ALLOW, _ALLOW_LABEL, endpointkit.NEEDS_PAIRING,
                                       caps={"why": asked, "grant": True}, device=_ALLOW_DEVICE))
        self._ids = ids
        self._seen = [(ep.id, ep.state, ep.caps.get("why")) for ep in found]
        return found

    def poll(self):
        if self.devices.changes() == self._changes:
            return None
        before = self._seen
        found = self.scan()
        return found if self._seen != before else None

    def pair(self, endpoint, secret=None):
        """Have the browser ask for the camera; what it reports next follows from `poll`."""
        if endpoint.local_id != _ALLOW:
            endpointkit.Provider.pair(self, endpoint, secret)
        self.devices.ask()

    def apply(self, endpoint, chosen):
        local = endpoint.local_id
        if chosen and local == _ALLOW:
            raise OSError(endpoint.caps.get("why") or "Tap to have the browser ask")
        if chosen and local != DEFAULT and local not in self._ids:
            raise OSError(self._why() or "%s isn't listed now" % endpoint.label)
        endpoint.state = endpointkit.CONNECTED if chosen else endpointkit.AVAILABLE
        if self.route is not None:
            self.route.route("camera", self._ids.get(local, "") if chosen else "")
