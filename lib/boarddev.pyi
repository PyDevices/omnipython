# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Lazy end-device binding for board_peripherals -> board_config, host-or-board audio, portable env helpers."""

from types import ModuleType
from typing import Any, Callable, overload

def log(source: str, message: str, exc: BaseException | None = None, quiet: bool = False, trace: bool = False) -> None:
    """Send a library message or a handled exception to the log hook."""
    ...

def set_log(
    hook: Callable[[str, str, BaseException | None], None] | None,
) -> Callable[[str, str, BaseException | None], None] | None:
    """Set the library log hook and return the previous hook."""
    ...

def pin(ident: Any) -> Any:
    """Name a pin once for MicroPython and CircuitPython: a `machine.Pin` or a `microcontroller.Pin`."""
    ...

def status_light(light: dict[str, Any]) -> dict[str, Any]:
    """Set the board's light once and return its wiring for `STATUS_LIGHT`."""
    ...

def configure_usb_device(peripherals_mod: ModuleType | None) -> None:
    """Save the ESP32-P4 USB device route for the next boot."""
    ...

def configure_hosted_sdio(peripherals_mod: ModuleType | None) -> None:
    """Save ESP-Hosted SDIO wiring before the coprocessor starts."""
    ...

def bind_lazy(ns: dict[str, Any], peripherals_mod: ModuleType) -> None:
    """Install module `__getattr__` / `__dir__` on `ns` for lazy roles."""
    ...

def has_role(name: str) -> bool: ...
def withdraw_role(peripherals_mod: ModuleType, name: str, reason: str) -> None:
    """Take role `name` away from the board, for every caller, for the rest of the run."""
    ...

def replace_role(peripherals_mod: ModuleType, name: str, role: Any) -> None:
    """Put `role` in place of the board's `name` role, for every caller."""
    ...

def audio_provider() -> ModuleType:
    """Return the module supplying this machine's audio factories."""
    ...

def pcm_out(format: Any = None, **kwargs: Any) -> Any:
    """Raw PCM output from board or host, same call."""
    ...

def pcm_in(format: Any = None, **kwargs: Any) -> Any:
    """Raw PCM input from board or host, same call."""
    ...

def audio_out(format: Any = None, **kwargs: Any) -> Any:
    """Sample player, board or host."""
    ...

def env_set(name: str, value: object) -> None:
    """Set an environment variable portably (CPython, MicroPython, CircuitPython)."""
    ...

def env_bool(name: str, default: bool = False) -> bool:
    """Read a truthy/falsey environment variable with a portable fallback chain."""
    ...

def env_get(name: str, default: str | None = None) -> str | None:
    """Read a string environment variable portably (honors `env_set` overrides).

    A MicroPython board with no environment reads `/settings.toml` (`/flash/settings.toml`
    where the port mounts its flash at `/flash`, such as an STM32 or i.MX RT), as CircuitPython's `os.getenv` does: `KEY = "text"` or `KEY = 7`
    lines and comments, up to the first `[table]`. A line it can't read is logged
    by number and skipped.
    """
    ...

def env_int(name: str, default: int = 0) -> int:
    """Read an integer environment variable portably."""
    ...

def env_float(name: str, default: float = 0.0) -> float:
    """Read a floating-point environment variable portably."""
    ...

NAME_KEY: str
NAME_PREFIX: str
NAME_MAX: int

@overload
def name() -> str: ...
@overload
def name(new: str | None) -> None:
    """The board's name, or give it a new one.

    With no argument, the name: a saved one, else `omnipython-` and the last
    three bytes of the unique ID on a board (of the Wi-Fi MAC on an ESP32, of the
    `ANDROID_ID` on an Android phone), the computer's name on a desktop, or `omnipython-` and six random hex digits
    in a browser. With a string,
    save it as the new name; with None, forget a saved one. On a MicroPython board a name in
    `settings.toml` wins over a saved one: a new name then replaces that line, and None removes it
    along with the saved copy.

    Raises:
        ValueError: The new name isn't one label of letters, digits and hyphens, 1 to 20 characters.
        OSError: settings.toml can't be written; CircuitPython can't while CIRCUITPY is mounted.
    """
    ...

def check_name(text: object) -> None:
    """Raise `ValueError` unless `text` can be a board's name."""
    ...
