# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""`alarm` for MicroPython: CircuitPython's sleep and wake API on `machine`."""

from typing import Any, Union

class TimeAlarm:
    """Wake at a time, given on the monotonic clock or as epoch seconds (one of the two)."""

    def __init__(self, *, monotonic_time: float | None = None, epoch_time: int | None = None) -> None: ...
    @property
    def monotonic_time(self) -> float: ...

class PinAlarm:
    """Wake when a pin is at a level. `pin` is a `machine.Pin` or a GPIO number; `boarddev.pin()` gives one for both interpreters."""

    def __init__(self, pin: Any, *, value: bool, edge: bool = False, pull: bool = False) -> None: ...
    @property
    def pin(self) -> Any: ...
    @property
    def value(self) -> bool | None: ...

class TouchAlarm:
    """Not available on MicroPython: raises `NotImplementedError`."""

    def __init__(self, pin: Any) -> None: ...

class time:
    TimeAlarm = TimeAlarm

class pin:
    PinAlarm = PinAlarm

class touch:
    TouchAlarm = TouchAlarm

class SleepMemory:
    """Bytes that survive deep sleep: index it, slice it, take its `len()`."""

    def __len__(self) -> int: ...
    def __bool__(self) -> bool: ...
    def __getitem__(self, index: Union[int, slice]) -> Union[int, bytearray]: ...
    def __setitem__(self, index: Union[int, slice], value: Union[int, bytes, bytearray]) -> None: ...

sleep_memory: SleepMemory
restore_usb: bool
wake_alarm: Union[TimeAlarm, PinAlarm, None]

def light_sleep_until_alarms(*alarms: Union[TimeAlarm, PinAlarm]) -> Union[TimeAlarm, PinAlarm, None]:
    """Sleep until one of `alarms` fires and return it; the program carries on afterwards."""

def exit_and_deep_sleep_until_alarms(*alarms: Union[TimeAlarm, PinAlarm], preserve_dios: tuple[Any, ...] = ()) -> None:
    """Deep sleep until one of `alarms` fires; the board restarts when it does."""
