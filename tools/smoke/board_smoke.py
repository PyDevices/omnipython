# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""The board smoke test. It runs on the board (or a desktop interpreter).

It checks what a board package promises: ``board_config`` imports (or
``board_peripherals``, for a board with no display, which ships no
``board_config``), the display draws, touch reads, and each peripheral in ``PERIPHERALS`` answers
(its factory builds one without raising). A microSD card also takes a small
write and reads it back. Roles that would take the board
away, such as ``sleep``, are looked up but never called. It prints one line,
``SMOKE {json}``, for ``tools/mark_tested.py`` to read.

It runs on MicroPython and on CircuitPython, with the same checks: a
CircuitPython board config binds the same names, so the only difference is
the clock the checks are timed with.

``tools/mark_tested.py`` runs it for you. To run it by hand, copy it to the
board and run it; set ``SMOKE_SKIP`` (a list of roles) and ``SMOKE_PATH`` (a
folder to import the board package from) in front of it if you need to.
"""

import gc
import json
import sys
import time

try:
    _skip = set(SMOKE_SKIP)  # noqa: F821  (set by mark_tested.py)
except NameError:
    _skip = set()
try:
    sys.path.insert(0, SMOKE_PATH)  # noqa: F821
except NameError:
    pass

# Roles whose factory takes the board away (it sleeps, resets or powers off).
# A smoke test never calls these: it only proves the role is there and callable.
NEVER_CALL = frozenset({"sleep", "lightsleep", "deepsleep", "reset", "soft_reset", "bootloader", "poweroff", "power_off", "shutdown"})

_checks = []

if hasattr(time, "ticks_ms"):
    _ticks_ms = time.ticks_ms

    def _ticks_diff(end, start):
        return time.ticks_diff(end, start)

else:
    # CircuitPython has no time.ticks_ms.
    def _ticks_ms():
        return int(time.monotonic() * 1000)

    def _ticks_diff(end, start):
        return end - start


# A routed audio_out on a board with no speaker of its own raises this until
# one is chosen under Audio out (audiodev.endpoints.NOWHERE). That's a role
# with nothing to play on yet, not a fault, so it's recorded as skipped.
_NOWHERE = "this board has no speaker of its own: choose one under Audio out"
_unrouted = []


class _NothingConnected(Exception):
    pass


def _run(name, fn):
    started = _ticks_ms()
    try:
        detail = fn()
        ok = True
    except _NothingConnected as exc:
        _unrouted.append(exc.args[0])
        return True
    except Exception as exc:  # noqa: BLE001  (every failure is a result here)
        detail = "{}: {}".format(type(exc).__name__, exc)
        ok = False
    _checks.append({"check": name, "ok": ok, "detail": str(detail)[:120], "ms": _ticks_diff(_ticks_ms(), started)})
    return ok


def _close(obj):
    for name in ("deinit", "close", "stop"):
        method = getattr(obj, name, None)
        if callable(method):
            try:
                method()
            except Exception:  # noqa: BLE001
                pass
            return


def _import():
    try:
        import board_config  # noqa: F401
    except ImportError as exc:
        # A board with no display ships board_peripherals and no board_config.
        if "board_config" not in str(exc):
            raise
        import board_peripherals  # noqa: F401

        return "imported, no board_config"
    return "imported"


class _Lazy:
    """board_peripherals seen as board_config would bind it: a factory role is
    the factory itself, any other role is built on first access."""

    def __init__(self, mod):
        self._mod = mod
        self._factories = frozenset(getattr(mod, "FACTORY_ROLES", ()))
        self.PERIPHERALS = mod.PERIPHERALS

    def __getattr__(self, name):
        obj = getattr(self._mod, name)
        if name in self._factories or name in NEVER_CALL or not callable(obj):
            return obj
        return obj()


gc.collect()
_free_before = gc.mem_free() if hasattr(gc, "mem_free") else None
_run("board_config imports", _import)
bc = sys.modules.get("board_config")
if bc is None and "board_peripherals" in sys.modules:
    _checks[-1]["check"] = "board_peripherals imports"
    bc = _Lazy(sys.modules["board_peripherals"])

if bc is not None and getattr(bc, "display_drv", None) is not None:

    def _draw():
        display = bc.display_drv
        w, h = display.width, display.height
        display.fill_rect(0, 0, w, h, 0x0000)
        display.fill_rect(w // 4, h // 4, w // 2, h // 2, 0x07E0)
        show = getattr(display, "show", None)
        if callable(show):
            show()
        return "{}x{}, a green square".format(w, h)

    _run("display draws", _draw)

if bc is not None and callable(getattr(bc, "touch_read", None)):
    _run("touch reads", lambda: "read {!r}".format(bc.touch_read()))

_peripherals = sys.modules.get("board_peripherals")
_factories = set(getattr(_peripherals, "FACTORY_ROLES", ())) if _peripherals else set()
for _role in sorted(getattr(bc, "PERIPHERALS", ()) if bc is not None else ()):
    if _role in _skip:
        continue

    def _answer(role=_role):
        obj = getattr(bc, role)
        if role in NEVER_CALL:
            if not callable(obj):
                raise TypeError("{} is not callable".format(role))
            return "present, not called"
        if role in _factories:
            try:
                obj = obj()
            except OSError as exc:
                if str(exc) == _NOWHERE:
                    raise _NothingConnected(role)
                raise
            kind = type(obj).__name__
            _close(obj)
            return kind
        return type(obj).__name__

    _run(_role + " answers", _answer)

_SD_PROBE = b"board smoke write check\n"


def _sd_write_read(folder):
    import os

    path = folder + "/.smoke"
    with open(path, "wb") as f:
        f.write(_SD_PROBE)
    with open(path, "rb") as f:
        back = f.read()
    os.remove(path)
    if back != _SD_PROBE:
        raise OSError("read back {} bytes that differ".format(len(back)))
    return "wrote and read back {} bytes in {}".format(len(back), folder)


def _sd_writes():
    # A card that mounts can still fail every write (a slot's D1-D3 lines),
    # so write a small file and read it back. A card the board already
    # mounted on /sd is used where it is; otherwise the factory's card is
    # mounted on a folder of its own and unmounted after.
    import os

    try:
        if os.statvfs("/sd") != os.statvfs("/"):
            return _sd_write_read("/sd")
    except OSError:
        pass
    card = bc.sdcard
    if "sdcard" in _factories:
        card = card()
    try:
        import storage

        storage.mount(storage.VfsFat(card), "/smoke_sd")
        umount = storage.umount
    except ImportError:
        os.mount(os.VfsFat(card), "/smoke_sd")
        umount = os.umount
    try:
        return _sd_write_read("/smoke_sd")
    finally:
        umount("/smoke_sd")
        _close(card)


if "sdcard" in (getattr(bc, "PERIPHERALS", ()) if bc is not None else ()) and "sdcard" not in _skip:
    _run("sdcard writes", _sd_writes)

_skipped = sorted((_skip & set(getattr(bc, "PERIPHERALS", ()) if bc is not None else ())) | set(_unrouted))
gc.collect()
_result = {
    "board_ok": all(c["ok"] for c in _checks),
    "checks": _checks,
    "skipped": _skipped,
    "firmware": "{} {} ({})".format(
        sys.implementation.name,
        ".".join(str(n) for n in sys.implementation.version[:3]),
        getattr(sys.implementation, "_machine", sys.platform),
    ),
    "free_before": _free_before,
    "free_after": gc.mem_free() if hasattr(gc, "mem_free") else None,
}
try:
    import os

    _result["firmware"] += ", " + os.uname().version
except (ImportError, AttributeError):
    pass
print("SMOKE " + json.dumps(_result))
