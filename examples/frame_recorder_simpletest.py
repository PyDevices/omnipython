# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Record a desktop display to an MP4 video.

Opens a recorder on the desktop display, moves a box across the window for
a few seconds, and closes the recorder. Each show() adds one frame to the
video, which ffmpeg writes as an MP4. Success is a video of the moving box.

Needs: CPython with omnipython-desktop, a desktop display window (pygame
or SDL2), and ffmpeg on the path (or the imageio-ffmpeg package).

Run it:

    python frame_recorder_simpletest.py

Tested on: CPython 3.12 on Linux with pygame-ce: 36 frames, 3 seconds.
"""

import time

from board_config import display_drv
from displaydev import color565

# Change these to match your setup.
FILENAME = "recording.mp4"
FPS = 12  # frames a second in the video
SECONDS = 3

# Start recording: every show() from here on is a frame.
display_drv.open_frame_recorder(FILENAME, fps=FPS)

# Move a box across the window, one frame at a time.
width, height = display_drv.width, display_drv.height
box = min(width, height) // 4
frames = FPS * SECONDS
for frame in range(frames):
    x = (width - box) * frame // (frames - 1)
    display_drv.fill(color565(0, 0, 64))
    display_drv.fill_rect(x, (height - box) // 2, box, box, color565(255, 160, 0))
    display_drv.show()
    time.sleep(1 / FPS)

# Finish the file.
display_drv.close_frame_recorder()
print("Saved %d frames to %s" % (frames, FILENAME))
