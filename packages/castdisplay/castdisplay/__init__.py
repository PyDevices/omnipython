# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Show what an app draws on a screen across the room: a TV, a PC or a video player.

Each display is an ``FBDisplay``, so a board config can make one its
``display_drv`` and any app runs on it unchanged:

- ``castdisplay.cast_display.CastDisplay``: Miracast to a Roku's Screen
  mirroring or a Windows PC's Wireless Display app, about a frame behind, with
  the PC's mouse and keyboard coming back as touches and keys.
- ``castdisplay.hls_display.HlsDisplay``: live HLS for VLC or any HLS player,
  about ten seconds behind.
- ``castdisplay.rtsp_display.RtspDisplay``: live RTSP for VLC, ffplay or a
  recorder, about a second behind (ESP32-P4 only).
- ``castdisplay.mirror``: ``mirror_hls`` and ``mirror_cast`` send what a board's
  own panel shows, beside the panel.

``castdisplay.dlna`` plays a link, or an ``HlsDisplay``, on a DLNA TV or speaker,
and ``castdisplay.fileserve`` gives this device's own files a link to play.
``castdisplay.mediaserver`` offers this device's music, videos and photos as a
DLNA media server, which a TV's media player lists and plays from.

On an ESP32-P4 the stream is the firmware's ``castio`` task; on CPython,
ffmpeg encodes. Each module is imported on its own, so this package imports
nothing until you name one.
"""
