# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""A computer's cameras as endpointkit ``camera`` endpoints, and a camera that gives JPEGs."""

from typing import Any, Callable

import endpointkit

RESCAN_MS: int
TAKE_TIMEOUT: int

class NoPicture(OSError):
    """`Camera.take` waited and no picture came; the camera is still running."""

def find_ffmpeg() -> str | None:
    """The path of ``ffmpeg``, or None where it isn't installed or this can't run it."""

def parse_dshow(text: str) -> list[str]:
    """The names of the video devices in ffmpeg's DirectShow listing, in order."""

def parse_avfoundation(text: str) -> list[tuple[str, str]]:
    """The ``(index, name)`` of the video devices in ffmpeg's AVFoundation listing."""

def list_v4l2(sysfs: str = ..., dev: str = ...) -> list[tuple[str, str]]:
    """The ``(node, name)`` of Video4Linux cameras: each one's capture node."""

def list_cameras(ffmpeg: str | None = None, backend: str | None = None) -> list[tuple[str, str]]:
    """The computer's cameras as ``(spec, label)``; empty without ffmpeg or a camera."""

class Cameras(endpointkit.Provider):
    """The computer's cameras under ``camera``."""

    lister: Callable[[], list[tuple[str, str]]]
    rescan_ms: int
    def __init__(self, lister: Callable[[], list[tuple[str, str]]] | None = None, rescan_ms: int | None = None) -> None: ...
    def scan(self) -> list[endpointkit.Endpoint]: ...
    def poll(self) -> list[endpointkit.Endpoint] | None: ...

def register(registry: endpointkit.Registry | None = None, lister: Callable[[], list[tuple[str, str]]] | None = None) -> Cameras:
    """Register the computer's cameras once, under ``camera``; returns the provider."""

def device(registry: endpointkit.Registry | None = None) -> str | None:
    """What `open_camera` takes for the chosen camera, or None for the first one."""

def ffmpeg_input(
    spec: str | None = None, size: tuple[int, int] | None = None, fps: int | None = None, ffmpeg: str | None = None
) -> list[str]:
    """ffmpeg's input arguments for a camera (the first one for None), for a program that runs ffmpeg on it."""

class Camera:
    """One camera, giving JPEGs."""

    size: tuple[int, int] | None
    fps: int
    def __init__(
        self,
        spec: str | None = None,
        size: tuple[int, int] | None = None,
        fps: int = 15,
        quality: int = 5,
        source: list[str] | None = None,
        ffmpeg: str | list[str] | None = None,
    ) -> None: ...
    def take(self, timeout: float | None = None) -> bytes:
        """The next picture as JPEG bytes; raises `NoPicture` if none came in time, ``OSError`` if the camera ended."""
    def capture_jpeg(self, quality: int | None = None) -> bytes:
        """`take`, under the name a board's camera uses."""
    def deinit(self) -> None:
        """Stop ffmpeg and let go of the camera."""
    def close(self) -> None: ...

class PanelCamera:
    """A computer's camera read the way cameraif reads a board's, Pillow decoding its pictures."""

    def __init__(
        self,
        spec: str | None = None,
        format: object = None,
        flip: bool = False,
        mirror: bool = False,
        fps: int = 15,
        camera: Camera | None = None,
    ) -> None: ...
    def size(self) -> tuple[int, int, int]:
        """``(width, height, bytes_per_frame)`` of the camera's picture, in RGB565."""
    def capture_scaled(
        self,
        dst: bytearray | memoryview,
        pic_w: int,
        pic_h: int,
        *,
        x: int = 0,
        y: int = 0,
        w: int = 0,
        h: int = 0,
        rotate: int = 0,
        mirror: bool = False,
        src_rect: tuple[int, int, int, int] | None = None,
        swap: bool = False,
        timeout: int = 1000,
    ) -> tuple[int, int] | None:
        """Scale the next picture into a block of a *pic_w* x *pic_h* RGB565 picture."""
    def capture_jpeg(self, quality: int = 80, timeout: int = 1000) -> bytes | None:
        """The next picture as a JPEG, at the camera's size; None when none came."""
    def flip(self, on: bool | None = None) -> bool:
        """Read or set the upside-down turn."""
    def mirror(self, on: bool | None = None) -> bool:
        """Read or set the left-to-right mirror."""
    def exposure(self, pct: int | None = None, raw: bool = False) -> None: ...
    def gain(self, pct: int | None = None, raw: bool = False) -> None: ...
    def reg(self, *args: Any) -> None: ...
    def close(self) -> None:
        """Stop the camera."""
    def deinit(self) -> None: ...
    def __enter__(self) -> PanelCamera: ...
    def __exit__(self, *exc: object) -> None: ...

def open_camera(spec: str | None = None, **kwargs: Any) -> Camera:
    """Open the camera *spec* (`device`'s answer, or None for the first one) as a `Camera`."""
