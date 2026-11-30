# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Take a photo with your computer's camera and save it as a JPEG.

Registers hostcamera's provider, lists the cameras your computer has, then
opens the chosen one (or the first) and saves one picture. take() gives the
same JPEG bytes a board's camera does, so code that saves or sends pictures
runs the same on a computer.

Needs: CPython with omnipython-desktop, ffmpeg on the path, and a camera.

Run it:

    python hostcamera_simpletest.py

Tested on: CPython 3.14 on Windows 11, with a USB webcam (a 640x480 JPEG).
"""

import endpointkit
import hostcamera

# Change these to match your setup.
FILENAME = "photo.jpg"

# List the cameras.
hostcamera.register()
for endpoint in endpointkit.endpoints("camera"):
    print("Camera:", endpoint.label)

# Open the chosen camera, take one picture, and let the camera go.
camera = hostcamera.open_camera(hostcamera.device())
try:
    picture = camera.take()
finally:
    camera.deinit()

# Save it and say how big it is.
with open(FILENAME, "wb") as f:
    f.write(picture)
print("Saved %s, %d bytes" % (FILENAME, len(picture)))
