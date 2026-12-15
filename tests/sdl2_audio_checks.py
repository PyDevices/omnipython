# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Open SDL output and capture through stock MicroPython's ffi binding."""

from audiodev import sdl2_audio


def check_open(stream):
    stream.open()
    try:
        assert stream.device
        print(type(stream).__name__, "opened device", stream.device)
    finally:
        stream.close()


check_open(sdl2_audio.pcm_out())
if sdl2_audio.list_audio_devices(capture=True):
    check_open(sdl2_audio.pcm_in())
else:
    print("SDL reported no capture devices")
