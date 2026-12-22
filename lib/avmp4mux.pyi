# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Write an MP4 file of H.264 video and 16-bit PCM sound."""

from array import array
from typing_extensions import Self

class Writer:
    width: int
    height: int
    fps_hint: float
    audio_rate: int
    audio_channels: int
    closed: bool

    def __init__(
        self,
        path: str,
        width: int,
        height: int,
        fps_hint: float = 25,
        audio_rate: int = 16000,
        audio_channels: int = 1,
        *,
        max_seconds: int = 600,
        fragment_ms: int = 0,
    ) -> None: ...
    def add_video(self, access_unit: bytes | bytearray | memoryview, pts_ms: int, keyframe: bool) -> bool: ...
    def add_audio(self, pcm: bytes | bytearray | memoryview | array[int], pts_ms: int) -> None: ...
    def flush(self) -> None: ...
    def close(self) -> None: ...
    def __enter__(self) -> Self: ...
    def __exit__(self, *exc: object) -> None: ...
    @property
    def duration_ms(self) -> int: ...
