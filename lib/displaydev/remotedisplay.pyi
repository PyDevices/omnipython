# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
from typing import Any

from omnipython import ssdp

from displaydev import DisplayDriver
from displaydev.fbdisplay import FBDisplay

class RemoteServer:
    """Serves a display's frame to one browser or video player, and takes its input."""
    display: DisplayDriver
    port: int
    path: str
    url: str
    name_url: str | None
    entry: ssdp.Entry | None
    sent: int
    frames: int
    quality: int
    jpeg_changes: bool | None
    def __init__(self, display: DisplayDriver, port: int | None = None, period_ms: int = 40, sweep_ms: int = 2000, path: str = "/display", password: str | None = None, advertise: bool = True, quiet: bool = False) -> None: ...
    def note(self, x: int, y: int, w: int, h: int) -> None: ...
    def poll(self, _timer: Any = None) -> None: ...
    def read(self) -> list[Any]: ...
    @property
    def connected(self) -> bool: ...
    def close(self) -> None: ...

def mirror(display: FBDisplay, port: int | None = None, period_ms: int = 40, sweep_ms: int = 2000, password: str | None = None, advertise: bool = True) -> RemoteServer: ...

class RemoteDisplay(FBDisplay):
    """A display with no panel, shown and used in a web browser."""
    server: RemoteServer | None  # None only while the display is being made
    def __init__(self, width: int = 480, height: int = 320, port: int | None = None, period_ms: int = 40, sweep_ms: int = 2000, *, path: str = "/display", password: str | None = None, quiet: bool = False, advertise: bool = True) -> None: ...
    def get_events(self) -> list[Any]: ...
    @property
    def needs_refresh(self) -> bool: ...  # type: ignore[override]
