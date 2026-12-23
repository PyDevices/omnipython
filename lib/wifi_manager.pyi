# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Join a known Wi-Fi network, or ask for a new one on the screen."""

from typing import Any

AP_NAME: str | None
NVM_OFFSET: int
CACHE_FILE: str
JOIN_TIMEOUT_S: int
RESCAN_S: int
REFUSED_RETRY_S: int
HOTSPOT_NAME_MAX: int
HOTSPOT_PASSWORD_MIN: int
HOTSPOT_PASSWORD_MAX: int

def connect(
    *,
    setup: bool = True,
    hostname: str | None = None,
    display_drv: Any = None,
    timeout: int = ...,
    wait: bool = True,
    ntp: bool = False,
    retry_s: int | None = None,
    deadline_s: float | None = None,
    camera_qr: tuple[Any, int, int, Any] | None = None,
) -> str | None:
    """Join a known network, or run setup mode when none is in range.

    Args:
        setup: Start setup mode when no known network is in range. `False` returns `None` instead.
        hostname: Set before joining, so DHCP and mDNS see it. Default: the board's name, `boarddev.name()`.
        display_drv: Display for setup mode. Default: `board_config.display_drv` when there is one.
        timeout: Seconds to wait for each network.
        wait: `False` starts joining the first known network (an old `secrets.py` only when none is known) and returns `None` at once.
        ntp: Set the clock from NTP once a network is joined.
        retry_s: Seconds to keep trying when a network turns away a password that has joined it before. Default `REFUSED_RETRY_S`; 0 gives up after two rounds.
        deadline_s: Seconds the whole join may take: the scan, every network and the retries. With an old `secrets.py` on the board, it keeps a share of them for one join. Default: no limit. When it runs out on MicroPython, the strongest known network goes on joining in the background (unless setup mode runs next).
        camera_qr: An open camera, frame width, frame height and qrio pixel policy, for scanning during setup.

    Returns:
        The IPv4 address, or `None` when no network was joined (or, with `wait=False`, when one was started).
    """
    ...

def connect_repl(*, prompt: bool = True, timeout: int = ...) -> bool:
    """Join from settings.toml, a remembered network or an old secrets.py, or ask at the REPL, where Enter skips Wi-Fi."""
    ...

def run(*, hostname: str | None = None, display_drv: Any = None, timeout: int = ..., camera_qr: tuple[Any, int, int, Any] | None = None) -> str | None:
    """Start setup mode now, even when a known network is in range.

    Returns:
        The IPv4 address of the network joined, or `None` when `cancel()` ended it.
    """
    ...

def cancel() -> None:
    """End setup mode without a network."""
    ...

def scan() -> dict[str, int] | None:
    """The strongest RSSI in dBm for each visible SSID, or `None` when the radio reports a scan failure."""
    ...

def join(ssid: str, password: str = "", hidden: bool = False, timeout: float = 20) -> str:
    """Join and remember one network, returning its IPv4 address. An empty password uses known credentials for the SSID if available. A failed join raises `OSError`."""
    ...

def ip() -> str | None:
    """The station's IPv4 address, or `None` while disconnected."""
    ...

def networks() -> list[str]:
    """The SSIDs of the remembered networks."""
    ...

def remember(ssid: str, password: str, hidden: bool = False) -> bool:
    """Remember a network another setup path joined, first in the list."""
    ...

def forget(ssid: str | None = None) -> bool:
    """Forget one remembered network, or all of them when `ssid` is `None`."""
    ...

def power_save() -> bool:
    """Whether the radio may sleep between beacons: the choice made with
    `set_power_save`, or else `True` when the board has a battery fitted.
    """
    ...

def set_power_save(on: bool | None) -> None:
    """Choose power saving, remember the choice across boots, and apply it now.

    Args:
        on: `True` lets the radio sleep between beacons, which saves battery and slows every reply to the board. `False` keeps it awake. `None` forgets the choice and goes back to the default.
    """
    ...

def hotspot() -> dict[str, str]:
    """The hotspot's name and password, as `start_hotspot` uses them: `{"name", "password"}`.

    The name is the board's unless `set_hotspot` gave it another. The first call makes a password and keeps it with the networks.
    """
    ...

def set_hotspot(name: str | None = None, password: str | None = None) -> None:
    """Keep a new name or password for the hotspot, with the networks.

    Args:
        name: What phones list it as. `None` keeps the name it has; `""` goes back to the board's name.
        password: What joining it takes, 8 to 63 characters. `None` keeps the password it has.

    Raises:
        ValueError: The name is longer than 32 bytes, or the password isn't 8 to 63 characters.
    """
    ...

def start_hotspot(*, captive: bool = False) -> str:
    """Start the hotspot with the name and password `hotspot` gives. Under MicroPython the station stays on its network; on CircuitPython it drops first.

    Args:
        captive: Offer the registered ``/setup`` page through captive DNS and
            HTTP redirects. Uses ``192.0.2.1`` on ESP32.

    Returns:
        The board's address on the hotspot. Plain hotspots usually use ``192.168.4.1``.

    Raises:
        ValueError: Captive mode needs a registered ``/setup`` route.
        RuntimeError: Captive mode cannot start while an access point is active.
    """
    ...

def stop_hotspot() -> None:
    """End the hotspot. Every phone or computer on it drops."""
    ...

def hotspot_status() -> dict[str, Any]:
    """What the hotspot is doing now: `on`, `address`, `joined` (phones and computers on it, or `None` where the firmware doesn't say) and `station` (the network the board is on, or `None`)."""
    ...
