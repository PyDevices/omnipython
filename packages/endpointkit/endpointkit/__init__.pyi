# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Choose where audio goes, which MIDI ports are in, which network carries traffic."""

from collections.abc import Callable, Iterable
from typing import Any, TypeAlias

ONE: int
MANY: int
KINDS: dict[str, int]
NAMES: dict[str, tuple[str, str]]
OTHER_ICON: str
GROUPS: tuple[str, ...]
SETTINGS: str
OTHER_GROUP: str
USE: str
OFFER: str
# Screen uses cast.target and has no offer kinds.
SERVICES: dict[str, dict[str, tuple[str, ...]]]
GROUP: dict[str, str]
AVAILABLE: str
CONNECTED: str
NEEDS_PAIRING: str
UNAVAILABLE: str
PASSWORD: str
PIN: str
ENDPOINTS: str
DEVICES: str
AUTO: str
STATE: str
SELECTION: str
ERROR: str

_Ids = str | Iterable[str] | None
_Callback = Callable[[str, str], object]

def add_kind(name: str, count: int = ..., title: str | None = None, icon: str | None = None, group: str | None = None) -> None:
    """Make a new kind known, choosing `ONE` or `MANY` endpoints at a time, with what it's called, its icon and its group."""
def kinds() -> list[str]:
    """Every kind known, in the order they became known."""
def title(kind: str) -> str:
    """What a person calls `kind`, or the kind's own name."""
def icon(kind: str) -> str:
    """`kind`'s icon, a Material Symbols name; `OTHER_ICON` when it has none."""
def group(kind: str) -> str:
    """Where a person finds `kind`: one of `GROUPS`, `SETTINGS`, or `OTHER_GROUP`."""
def service_of(kind: str) -> str | None:
    """The service name for a kind, or None if it has no service."""
def grouped(group_name: str) -> list[str]:
    """The kinds known in `group_name`, in the order `kinds` lists them."""

class Conflict(Exception):
    """A choice would stop endpoints that are using the same resources."""

    kind: str
    stops: list[Endpoint]
    resources: list[str]
    def __init__(self, kind: str, stops: list[Endpoint], resources: list[str]) -> None: ...

class Endpoint:
    """Something a provider found that the device can connect to."""

    provider: Provider
    local_id: str
    id: str
    kind: str
    label: str
    state: str
    caps: dict[str, Any]
    resources: tuple[str, ...]
    error: str | None
    asks: str | None
    device: str | None
    def __init__(
        self,
        provider: Provider,
        local_id: str,
        label: str,
        state: str = ...,
        caps: dict[str, Any] | None = None,
        resources: Iterable[str] | None = None,
        asks: str | None = None,
        device: str | None = None,
    ) -> None: ...

class Device:
    """A device found through one or more endpoints in the registry."""

    id: str
    name: str
    transport: str
    state: str
    services: list[Service]
    def __init__(self, id: str, name: str, transport: str, state: str, services: list[Service]) -> None: ...

class Service:
    """One endpoint's service on a device."""

    key: str
    role: str
    kind: str
    endpoint: Endpoint
    enabled: bool
    state: str
    def __init__(self, key: str, role: str, kind: str, endpoint: Endpoint, enabled: bool, state: str) -> None: ...

class _Batch:
    def __init__(self, registry: Registry) -> None: ...
    def __enter__(self) -> Registry: ...
    def __exit__(self, *exc: Any) -> None: ...

class Provider:
    """One transport for one kind."""

    scan_on_register: bool
    kind: str | None
    name: str | None
    resources: tuple[str, ...]
    resource_group: str | None
    remember: bool
    transport: str | None
    role: str | None
    pairs: bool
    def __init__(self, kind: str | None = None, name: str | None = None, resources: Iterable[str] | None = None) -> None: ...
    def keeps(self, local_id: str) -> bool: ...
    def endpoint(
        self,
        local_id: str,
        label: str,
        state: str = ...,
        caps: dict[str, Any] | None = None,
        resources: Iterable[str] | None = None,
        asks: str | None = None,
        device: str | None = None,
    ) -> Endpoint:
        """An `Endpoint` of this provider, for `scan` and `poll` to return."""
    def scan(self) -> list[Endpoint]:
        """The endpoints known now."""
    def poll(self) -> list[Endpoint] | None:
        """A new list of endpoints when something changed, or None."""
    def discover(self, on: bool) -> None:
        """Start or stop scanning for peers to pair."""
    def apply(self, endpoint: Endpoint, chosen: bool) -> None:
        """Start using *endpoint* when *chosen* is True, stop when False."""
    def settled(self) -> None: ...
    def pair(self, endpoint: Endpoint, secret: str | None = None) -> None:
        """Pair with or join *endpoint*; raise to refuse."""
    def forget(self, local_id: str) -> None: ...
    def recall(self, local_id: str) -> Endpoint | None:
        """An endpoint for a choice kept from before that a scan hasn't found, or None."""
    def stop(self) -> None:
        """Release whatever the provider holds."""

_Device: TypeAlias = Device
_Service: TypeAlias = Service

class Registry:
    """Every provider's endpoints, the device's choices, the pins and the subscribers."""

    Device: TypeAlias = _Device
    Service: TypeAlias = _Service
    DEVICES: str
    AUTO: str
    USE: str
    OFFER: str
    SERVICES: dict[str, dict[str, tuple[str, ...]]]
    @staticmethod
    def service_of(kind: str) -> str | None: ...
    def __init__(self, store: str | None = None) -> None: ...
    def register(self, provider: Any) -> Any: ...
    def unregister(self, provider: Provider) -> None: ...
    def providers(self, kind: str | None = None) -> list[Provider]: ...
    def poll(self, spread: int = 1) -> bool: ...
    def refresh(self, kind: str | None = None) -> None: ...
    def discover(self, on: bool) -> None:
        """Start or stop discovery on providers that set ``pairs``."""
    def pair(self, endpoint_id: str, secret: str | None = None) -> Endpoint: ...
    def pair_device(self, id: str, secret: str | None = None) -> None:
        """Pair a device and leave its services off."""
    def endpoints(self, kind: str) -> list[Endpoint]: ...
    def find(self, endpoint_id: str) -> Endpoint | None: ...
    def devices(self, transport: str | None = None, *, include_saved: bool = False) -> list[Device]:
        """Append absent devices with an enabled endpoint, setting or name when requested."""
    def find_device(self, id: str, *, include_saved: bool = False) -> Device | None:
        """Include an absent device with an enabled endpoint, setting or name when requested."""
    def services(self, device_id: str) -> list[Service]: ...
    def enable(self, device_id: str, service: str, role: str, on: bool = True, confirm: bool = False) -> None: ...
    def auto(self, kind: str) -> bool: ...
    def set_auto(self, kind: str, on: bool) -> None: ...
    def last_auto(self, kind: str) -> tuple[str, list[str]] | None: ...
    def enabled(self, kind: str) -> list[str]: ...
    def forget(self, device_id: str) -> None:
        """Clear a live or absent device's saved name, settings, ticks and choices in one save."""
    def chosen(self, kind: str) -> list[str]: ...
    def pinned(self, kind: str) -> tuple[str, list[str]] | None: ...
    def selection(self, kind: str) -> list[str]: ...
    def selected(self, kind: str) -> list[Endpoint]: ...
    def conflicts(self, kind: str, ids: _Ids) -> tuple[list[Endpoint], list[str]]: ...
    def batch(self) -> _Batch: ...
    def select(self, kind: str, ids: _Ids, confirm: bool = False) -> None: ...
    def pin(self, kind: str, ids: _Ids, owner: str, confirm: bool = False) -> None: ...
    def unpin(self, owner: str, kind: str | None = None) -> None: ...
    def subscribe(self, kind: str | None, callback: _Callback) -> _Callback: ...
    def unsubscribe(self, callback: _Callback) -> None: ...
    def device_setting(self, device_id: str, key: str, default: Any = None) -> Any: ...
    def set_device_setting(self, device_id: str, key: str, value: Any) -> None: ...
    def set_store(self, path: str | dict[str, Any], *, on_save: Callable[[dict[str, Any]], None] | None = None) -> None: ...

registry: Registry

def register(provider: Any) -> Any: ...
def unregister(provider: Provider) -> None: ...
def poll(spread: int = 1) -> bool: ...
def refresh(kind: str | None = None) -> None: ...
def pair(endpoint_id: str, secret: str | None = None) -> Endpoint: ...
def endpoints(kind: str) -> list[Endpoint]: ...
def find(endpoint_id: str) -> Endpoint | None: ...
def devices(transport: str | None = None, *, include_saved: bool = False) -> list[Device]:
    """Append absent devices with an enabled endpoint, setting or name when requested."""
def find_device(id: str, *, include_saved: bool = False) -> Device | None:
    """Include an absent device with an enabled endpoint, setting or name when requested."""
def services(device_id: str) -> list[Service]: ...
def enable(device_id: str, service: str, role: str, on: bool = True, confirm: bool = False) -> None: ...
def enabled(kind: str) -> list[str]: ...
def forget(device_id: str) -> None:
    """Clear a live or absent device's saved name, settings, ticks and choices in one save."""
def chosen(kind: str) -> list[str]: ...
def pinned(kind: str) -> tuple[str, list[str]] | None: ...
def selection(kind: str) -> list[str]: ...
def selected(kind: str) -> list[Endpoint]: ...
def conflicts(kind: str, ids: _Ids) -> tuple[list[Endpoint], list[str]]: ...
def batch() -> _Batch: ...
def select(kind: str, ids: _Ids, confirm: bool = False) -> None: ...
def pin(kind: str, ids: _Ids, owner: str, confirm: bool = False) -> None: ...
def unpin(owner: str, kind: str | None = None) -> None: ...
def subscribe(kind: str | None, callback: _Callback) -> _Callback: ...
def unsubscribe(callback: _Callback) -> None: ...
def set_store(path: str | dict[str, Any], *, on_save: Callable[[dict[str, Any]], None] | None = None) -> None: ...
