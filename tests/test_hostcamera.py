# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""hostcamera on CPython: the listings it reads, the provider, a camera that
gives JPEGs, and the camera read the way cameraif reads a board's.

The camera runs the real ffmpeg on a test pattern where ffmpeg is installed,
and skips the rest. ``HOSTCAMERA_PLANT=<name>`` breaks one thing from `PLANTS`
and the checks must then fail; `Planted` runs each one.

    python -m unittest tests.test_hostcamera
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in ("utils", "packages/endpointkit"):
    sys.path.insert(0, os.path.join(ROOT, _p))

import endpointkit  # noqa: E402
import hostcamera  # noqa: E402

PLANTS = ("audio_listed", "no_split", "stale_picture", "leaves_ffmpeg", "one_node", "duplicates_merge",
          "poll_blind", "chosen_ignored", "stale_on_timeout", "panel_unmirrored", "panel_block_misplaced")
NEEDS_FFMPEG = ("no_split", "stale_picture", "leaves_ffmpeg", "stale_on_timeout", "panel_unmirrored",
                "panel_block_misplaced")
PLANT = os.environ.get("HOSTCAMERA_PLANT")
FFMPEG = shutil.which("ffmpeg")
PATTERN = ["-f", "lavfi", "-i", "testsrc=size=320x240:rate=10"]
# Colour bars that stand still, light on the left and dark on the right.
BARS = ["-f", "lavfi", "-i", "smptebars=size=320x240:rate=10"]
try:
    import PIL  # noqa: F401  (PanelCamera decodes with Pillow)
except ImportError:
    PIL = None

DSHOW_NEW = """\
[in#0 @ 000001c35f8bf900] "Logi Webcam C920e" (video)
[in#0 @ 000001c35f8bf900]   Alternative name "@device_pnp_\\\\?\\usb#vid_046d&pid_08b6#global"
[in#0 @ 000001c35f8bf900] "HP 5MP Camera" (video)
[in#0 @ 000001c35f8bf900]   Alternative name "@device_pnp_\\\\?\\usb#vid_04f2#global"
[in#0 @ 000001c35f8bf900] "Microphone (Logi Webcam C920e)" (audio)
[in#0 @ 000001c35f8bf900]   Alternative name "@device_cm_{33D9A762}\\wave_{780E48BC}"
Error opening input file dummy.
"""

DSHOW_OLD = """\
[dshow @ 0000020] DirectShow video devices (some may be both video and audio devices)
[dshow @ 0000020]  "Integrated Camera"
[dshow @ 0000020]     Alternative name "@device_pnp_\\\\?\\usb#vid_0c45"
[dshow @ 0000020] DirectShow audio devices
[dshow @ 0000020]  "Microphone Array"
[dshow @ 0000020]     Alternative name "@device_cm_{33D9A762}"
"""

AVFOUNDATION = """\
[AVFoundation indev @ 0x7f] AVFoundation video devices:
[AVFoundation indev @ 0x7f] [0] FaceTime HD Camera
[AVFoundation indev @ 0x7f] [1] Capture screen 0
[AVFoundation indev @ 0x7f] AVFoundation audio devices:
[AVFoundation indev @ 0x7f] [0] MacBook Pro Microphone
"""


def plant():
    """Break one thing, as ``HOSTCAMERA_PLANT`` says."""
    if PLANT == "audio_listed":
        hostcamera.parse_dshow = lambda text: [line.split('"')[1] for line in text.splitlines() if '"' in line and "Alternative" not in line]
    elif PLANT == "no_split":
        hostcamera._EOI = b"\xff\xff\xff\xff"
    elif PLANT == "stale_picture":
        real = hostcamera.Camera.take

        def take(self, timeout=None):
            if self._taken:
                return self._frame
            return real(self, timeout)

        hostcamera.Camera.take = take
    elif PLANT == "stale_on_timeout":
        real = hostcamera.Camera.take

        def take(self, timeout=None):
            try:
                return real(self, timeout)
            except hostcamera.NoPicture:
                return self._frame

        hostcamera.Camera.take = take
    elif PLANT == "leaves_ffmpeg":
        hostcamera.Camera.deinit = lambda self: None
    elif PLANT == "one_node":
        real = hostcamera.list_v4l2

        def list_v4l2(*args, **kwargs):
            return [(node, name) for node, name in real(*args, **kwargs)][:1]

        hostcamera.list_v4l2 = list_v4l2
    elif PLANT == "duplicates_merge":
        hostcamera.Cameras.scan = _merging_scan
    elif PLANT == "poll_blind":
        hostcamera.Cameras.poll = lambda self: None
    elif PLANT == "chosen_ignored":
        hostcamera.device = lambda registry=None: None
    elif PLANT == "panel_unmirrored":
        hostcamera.PanelCamera.mirror = lambda self, on=None: False
        real_init = hostcamera.PanelCamera.__init__

        def init(self, *args, **kwargs):
            real_init(self, *args, **kwargs)
            self._mirror = False

        hostcamera.PanelCamera.__init__ = init
    elif PLANT == "panel_block_misplaced":
        real = hostcamera.PanelCamera.capture_scaled

        def capture_scaled(self, dst, pic_w, pic_h, **kw):
            kw["x"] = kw["y"] = 0
            return real(self, dst, pic_w, pic_h, **kw)

        hostcamera.PanelCamera.capture_scaled = capture_scaled


def _merging_scan(self):
    found = {}
    for spec, label in self.lister():
        found[label] = self.endpoint(label, label, caps={"device": spec})
    self._seen = list(found)
    return list(found.values())


plant()


class Listings(unittest.TestCase):
    def test_dshow_new_format(self):
        self.assertEqual(hostcamera.parse_dshow(DSHOW_NEW), ["Logi Webcam C920e", "HP 5MP Camera"])

    def test_dshow_old_format(self):
        self.assertEqual(hostcamera.parse_dshow(DSHOW_OLD), ["Integrated Camera"])

    def test_avfoundation(self):
        self.assertEqual(hostcamera.parse_avfoundation(AVFOUNDATION),
                         [("0", "FaceTime HD Camera"), ("1", "Capture screen 0")])

    def test_v4l2_lists_each_cameras_capture_node(self):
        with tempfile.TemporaryDirectory() as sysfs:
            for node, name, index in (("video0", "Integrated Camera", "0"), ("video1", "Integrated Camera", "1"),
                                      ("video2", "USB Webcam", "0"), ("video10", "Capture card", "0")):
                os.mkdir(os.path.join(sysfs, node))
                for field, value in (("name", name), ("index", index)):
                    with open(os.path.join(sysfs, node, field), "w") as f:
                        f.write(value + "\n")
            self.assertEqual(hostcamera.list_v4l2(sysfs, "/dev"),
                             [("/dev/video0", "Integrated Camera"), ("/dev/video2", "USB Webcam"),
                              ("/dev/video10", "Capture card")])

    def test_v4l2_with_no_cameras(self):
        self.assertEqual(hostcamera.list_v4l2("/nonexistent/video4linux"), [])


class Provider(unittest.TestCase):
    def setUp(self):
        self.found = [("Logi Webcam C920e", "Logi Webcam C920e"), ("HP 5MP Camera", "HP 5MP Camera")]
        self.registry = endpointkit.Registry()
        self.provider = hostcamera.Cameras(lambda: list(self.found), rescan_ms=0)
        self.registry.register(self.provider)

    def test_cameras_are_listed_under_camera(self):
        self.assertEqual([ep.id for ep in self.registry.endpoints("camera")],
                         ["host-camera:Logi Webcam C920e", "host-camera:HP 5MP Camera"])

    def test_two_of_one_camera_stay_two(self):
        self.found.append(("Logi Webcam C920e", "Logi Webcam C920e"))
        self.registry.poll()
        self.assertEqual([ep.local_id for ep in self.registry.endpoints("camera")],
                         ["Logi Webcam C920e", "HP 5MP Camera", "Logi Webcam C920e #2"])

    def test_a_camera_plugged_in_later_is_found(self):
        self.found.append(("/dev/video2", "USB Webcam"))
        self.assertTrue(self.registry.poll())
        self.assertIn("host-camera:USB Webcam", [ep.id for ep in self.registry.endpoints("camera")])

    def test_device_is_the_chosen_cameras(self):
        self.assertIsNone(hostcamera.device(self.registry))
        self.registry.select("camera", "host-camera:HP 5MP Camera")
        self.assertEqual(hostcamera.device(self.registry), "HP 5MP Camera")

    def test_no_lister_result_lists_nothing(self):
        r = endpointkit.Registry()
        r.register(hostcamera.Cameras(lambda: []))
        self.assertEqual(r.endpoints("camera"), [])


@unittest.skipIf(FFMPEG is None, "no ffmpeg here")
class Pictures(unittest.TestCase):
    def test_take_gives_whole_jpegs_one_after_another(self):
        camera = hostcamera.Camera(source=PATTERN, fps=10)
        try:
            pictures = [camera.take(timeout=15) for _ in range(4)]
        finally:
            camera.deinit()
        for jpeg in pictures:
            self.assertTrue(jpeg.startswith(b"\xff\xd8") and jpeg.endswith(b"\xff\xd9"), jpeg[:4] + jpeg[-2:])
            self.assertEqual(jpeg.count(b"\xff\xd8\xff"), 1)
        self.assertGreater(len(set(pictures)), 1, "each take is a new picture")

    def test_a_picture_is_the_size_asked_for(self):
        camera = hostcamera.Camera(source=PATTERN)
        try:
            jpeg = camera.capture_jpeg()
        finally:
            camera.deinit()
        # A baseline JPEG's frame header says its height and width.
        at = jpeg.find(b"\xff\xc0")
        self.assertGreater(at, 0)
        height, width = int.from_bytes(jpeg[at + 5 : at + 7], "big"), int.from_bytes(jpeg[at + 7 : at + 9], "big")
        self.assertEqual((width, height), (320, 240))

    def test_deinit_ends_ffmpeg(self):
        camera = hostcamera.Camera(source=PATTERN)
        camera.take(timeout=15)
        proc = camera._proc
        camera.deinit()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            self.fail("ffmpeg is still running after deinit")

    def test_a_camera_that_ends_says_why(self):
        camera = hostcamera.Camera(source=["-i", "/nonexistent/camera.mp4"])
        try:
            with self.assertRaises(OSError) as caught:
                camera.take(timeout=15)
        finally:
            camera.deinit()
        self.assertIn("nonexistent", str(caught.exception))

    def test_a_slow_camera_gives_no_picture_without_ending(self):
        # One picture a second: a take() that waits a third of that gives up, and the camera still runs.
        camera = hostcamera.Camera(source=["-re", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=1"])
        try:
            camera.take(timeout=15)
            with self.assertRaises(hostcamera.NoPicture):
                camera.take(timeout=0.3)
            self.assertIsNone(camera._proc.poll())
        finally:
            camera.deinit()

    def test_no_ffmpeg_is_an_error_not_a_hang(self):
        with self.assertRaises(OSError):
            hostcamera.Camera(source=PATTERN, ffmpeg=["/nonexistent/ffmpeg"])


def _pixel(buf, pic_w, x, y):
    at = (y * pic_w + x) * 2
    return int.from_bytes(buf[at : at + 2], "little")


@unittest.skipIf(FFMPEG is None or PIL is None, "no ffmpeg or Pillow here")
class PanelPictures(unittest.TestCase):
    def open(self, **kwargs):
        camera = hostcamera.PanelCamera(camera=hostcamera.Camera(source=BARS), **kwargs)
        self.addCleanup(camera.close)
        return camera

    def test_size_is_the_cameras(self):
        self.assertEqual(self.open().size(), (320, 240, 320 * 240 * 2))

    def test_a_block_lands_where_asked_and_nowhere_else(self):
        camera = self.open()
        buf = bytearray(100 * 80 * 2)
        self.assertEqual(camera.capture_scaled(buf, 100, 80, x=10, y=5, w=50, h=40, timeout=15000), (50, 40))
        self.assertNotEqual(_pixel(buf, 100, 12, 7), 0, "the block's top-left is drawn")
        self.assertEqual(_pixel(buf, 100, 5, 2), 0, "above and left of the block stays as it was")
        self.assertEqual(_pixel(buf, 100, 70, 60), 0, "below and right of the block stays as it was")

    def test_mirror_turns_the_picture_left_to_right(self):
        plain = bytearray(64 * 48 * 2)
        mirrored = bytearray(64 * 48 * 2)
        self.open().capture_scaled(plain, 64, 48, timeout=15000)
        self.open(mirror=True).capture_scaled(mirrored, 64, 48, timeout=15000)
        self.assertNotEqual(_pixel(plain, 64, 2, 10), _pixel(plain, 64, 61, 10), "the bars differ left and right")
        self.assertEqual(_pixel(mirrored, 64, 2, 10), _pixel(plain, 64, 61, 10))
        self.assertEqual(_pixel(mirrored, 64, 61, 10), _pixel(plain, 64, 2, 10))

    def test_capture_jpeg_gives_a_whole_jpeg(self):
        jpeg = self.open(mirror=True).capture_jpeg(80, timeout=15000)
        self.assertTrue(jpeg.startswith(b"\xff\xd8") and jpeg.endswith(b"\xff\xd9"))


class Planted(unittest.TestCase):
    """Each plant makes the checks above fail."""

    def test_each_plant_fails_them(self):
        if PLANT:
            self.skipTest("this is a planted run")
        for name in PLANTS:
            with self.subTest(plant=name):
                if FFMPEG is None and name in NEEDS_FFMPEG:
                    self.skipTest("%s only breaks the picture checks, which need ffmpeg" % name)
                env = dict(os.environ, HOSTCAMERA_PLANT=name)
                result = subprocess.run([sys.executable, "-m", "unittest", "tests.test_hostcamera.Listings",
                                         "tests.test_hostcamera.Provider", "tests.test_hostcamera.Pictures",
                                         "tests.test_hostcamera.PanelPictures"],
                                        cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
                self.assertNotEqual(result.returncode, 0, name + " passed\n" + result.stderr)


if __name__ == "__main__":
    unittest.main()
