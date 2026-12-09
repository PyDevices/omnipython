# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Install an OmniPython package with one line, and everything it needs."""

INDEX: str
ADAFRUIT: str
UPSTREAM: str
TIMEOUT: int
TRIES: int
MIN_RATE: int
RECORDS: str
CP_MPY_MAJORS: tuple[int, ...]

def connect(prompt: bool = True, timeout: int = 30) -> bool:
    """Get the board online, if it isn't already. Returns whether it is online."""

def search(*words: str, index: str | None = None, prompt: bool = True) -> None:
    """Print the packages whose name or description has every one of the words."""

def install(
    package: str,
    index: str | None = None,
    target: str | None = None,
    version: str | None = None,
    mpy: bool = True,
    prompt: bool = True,
    force: bool = False,
    url_base: str | None = None,
) -> bool:
    """Install a package and everything it needs. Returns `True` once every file has landed."""

def uninstall(package: str, target: str | None = None) -> None:
    """Remove a package omip installed, using the record it kept."""

def versions() -> dict[str, str]:
    """The version of each package this board has, frozen in or installed by omip."""

def outdated(pre: bool = False, prompt: bool = True) -> list[tuple[str, str, str, bool | str]]:
    """Every package here with a newer release, as `(package, have, newest, frozen)`; pre-releases only when `pre`. frozen is True, or why as a string, when that release comes with a firmware update."""

def update(
    *packages: str, pre: bool = False, target: str | None = None, prompt: bool = True
) -> list[tuple[str, str | None, str, bool]]:
    """Install the newest release of packages omip installed, whole or not at all. Returns `(package, was, now, imported)` for each that changed."""
