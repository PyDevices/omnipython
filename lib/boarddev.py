# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Lazy end-device binding for board_peripherals -> board_config.

``board_peripherals.load_peripherals(globals())`` typically calls
``bind_lazy(ns, this_module)``. Apps normally use ``board_config.PERIPHERALS``
and attribute access instead of importing this module.

It also carries the one thing neither ``audiodev`` nor a board can answer on
its own: whether this machine's audio comes from a board or from a host
backend. See `pcm_out`.

And it is where the portable environment helpers live -- `env_get`,
`env_int`, `env_float`, `env_bool` and `env_set` --
because a board config, an app and every OmniPython package read their
``OMNIPYTHON_*`` settings through them, on interpreters where ``os.environ``
may not exist. A MicroPython board with no environment reads them from its
``settings.toml``, so one file configures a board on either interpreter::

    from boarddev import env_int, env_set

    env_set("OMNIPYTHON_WIDTH", 800)   # before board_config is imported
    period = env_int("OMNIPYTHON_REFRESH_MS", 0)

This module imports nothing at module scope, so any package -- ``displaydev``
included -- can import from it without a cycle. Keep it that way.
"""


_ENOENT = (2, 44)  # 44 in MicroPython's browser build

_log_hook = None
_hook_threads = []  # the threads running the hook now


def set_log(hook):
    """Set the library log hook and return the previous hook.

    Pass a callable taking (source, message, exc), or None to restore
    the default output.
    """
    global _log_hook
    previous = _log_hook
    _log_hook = hook
    return previous


def log(source, message, exc=None, quiet=False, trace=False):
    """Send a library message or a handled exception to the log hook.

    Without a hook, print it, with exc if there is one, and exc's traceback
    too if trace is true. Pass quiet=True for a failure the library works
    around: that prints only when OMNIPYTHON_LOG is on, but always reaches a
    hook. A message logged while the hook runs is printed, and so is one the
    hook fails on.
    """
    hook = _log_hook
    if hook is not None:
        try:
            import _thread

            me = _thread.get_ident()
        except (ImportError, AttributeError):  # an interpreter without threads
            me = 0
        if me not in _hook_threads:
            _hook_threads.append(me)
            try:
                hook(source, message, exc)
                return
            except Exception as error:
                _print_trace(error)
                print("boarddev: The log hook failed on the next message. %r" % error)
                quiet = False
            finally:
                _hook_threads.remove(me)
    if quiet and not env_bool("OMNIPYTHON_LOG"):
        return
    if exc is None:
        print("%s: %s" % (source, message))
        return
    if trace:
        _print_trace(exc)
    print("%s: %s %r" % (source, message, exc))


def _print_trace(exc):
    import sys

    if hasattr(sys, "print_exception"):  # MicroPython and CircuitPython
        sys.print_exception(exc)
    else:
        import traceback

        traceback.print_exception(type(exc), exc, exc.__traceback__)


def pin(ident):
    """Name a pin once for MicroPython and CircuitPython: the board's own pin object.

    Code that takes a pin object, such as ``alarm.pin.PinAlarm``, wants a
    ``machine.Pin`` on MicroPython and a ``microcontroller.Pin`` on
    CircuitPython. This returns whichever the running interpreter takes::

        from boarddev import pin

        crown = pin(21)

    Args:
        ident: A GPIO number, a pin name (a name from ``board`` or
            ``microcontroller.pin`` on CircuitPython, whichever name the port
            accepts on MicroPython), or a pin already of the right kind.

    Returns:
        A ``machine.Pin`` or a ``microcontroller.Pin``.

    Raises:
        ValueError: There's no such pin on this board.
        TypeError: *ident* isn't a number, a name or a pin.
    """
    import sys

    if sys.implementation.name != "circuitpython":
        import machine

        if isinstance(ident, machine.Pin):
            return ident
        if isinstance(ident, (int, str)):
            return machine.Pin(ident)
        kind = "machine"
    else:
        import board
        import microcontroller

        if isinstance(ident, microcontroller.Pin):
            return ident
        tail = "board or microcontroller.pin"
        if isinstance(ident, int):
            # CircuitPython names a GPIO "GPIO11"; Blinka's RP2040 bridges name it "GP11".
            for name in ("GPIO%d" % ident, "GP%d" % ident):
                found = getattr(microcontroller.pin, name, None)
                if found is not None:
                    return found
            raise ValueError("no pin GPIO%d on this board; pass a name from " % ident + tail)
        if isinstance(ident, str):
            found = getattr(board, ident, None) or getattr(microcontroller.pin, ident, None)
            if found is None:
                raise ValueError("no pin named %s in " % ident + tail)
            return found
        # machine.Pin from the CircuitPython shim carries its own pin as .id.
        inner = getattr(ident, "id", None)
        if isinstance(inner, microcontroller.Pin):
            return inner
        kind = "microcontroller"
    raise TypeError("a pin is a number, a name or a %s.Pin, not %r" % (kind, ident))


def status_light(light):
    """Set the board's light once and return its wiring for ``STATUS_LIGHT``.

    In ``board_peripherals``, pass a dict with ``kind`` ("neopixel" or "led")
    and ``pin``. Add ``power`` for a pin to drive high first. On MicroPython,
    use ``machine.Pin`` names or numbers. A plain LED uses 50% PWM duty.
    On CircuitPython, use ``board`` pin names such as ``"NEOPIXEL"``. Plain
    LEDs, and NeoPixels behind a power pin, stay untouched there.

    Set ``OMNIPYTHON_STATUS_LIGHT=0`` before importing either board module
    to leave the pins alone.
    """
    import sys

    try:
        # An app may change the colour between importing the two modules.
        if light.get("_done"):
            return light
        light["_done"] = True
        if not env_bool("OMNIPYTHON_STATUS_LIGHT", True):
            return light
        if sys.platform in _BROWSERS or sys.platform.startswith(_DESKTOPS):
            return light
        if sys.implementation.name == "micropython":
            from machine import Pin

            pin_id = light["pin"]
            power = light.get("power")
            kind = light["kind"]
            if kind == "neopixel":
                from neopixel import NeoPixel

                if power is not None:
                    Pin(power, Pin.OUT, value=1)
                pixel = NeoPixel(Pin(pin_id, Pin.OUT), 1)
                pixel[0] = (6, 0, 10)
                pixel.write()
            elif kind == "led":
                from machine import PWM

                if power is not None:
                    Pin(power, Pin.OUT, value=1)
                if hasattr(PWM, "duty_u16"):
                    PWM(Pin(pin_id), freq=1000, duty_u16=32768)
                else:
                    PWM(Pin(pin_id), freq=1000, duty=512)
        elif sys.implementation.name == "circuitpython" and light["kind"] == "neopixel":
            # Releasing a power pin would switch the pixel off again, and keeping it
            # would block user code, so a pixel behind a power pin stays dark here.
            if light.get("power") is None:
                import board
                from digitalio import DigitalInOut
                from neopixel_write import neopixel_write

                data = DigitalInOut(getattr(board, light["pin"]))
                try:
                    data.switch_to_output(value=False)
                    neopixel_write(data, bytearray((0, 6, 10)))  # green, red, blue
                finally:
                    data.deinit()
    except ImportError as exc:
        # The firmware may omit the driver; the board still loads.
        log("boarddev", "No driver for the status light.", exc, quiet=True)
    except Exception as exc:
        log("boarddev", "Could not set the status light on pin %r." % (light.get("pin"),), exc)
    return light


def configure_usb_device(peripherals_mod):
    """Save the ESP32-P4 device controller and PHY for the next boot.

    A board config declares `USB_DEVICE_MODE` as `"high"`, `"full"`, or `"full-phy0"`.
    The last mode connects the full-speed controller to GPIO24 and GPIO25.
    Generic ESP32-P4 MicroPython firmware reads the setting at startup.
    """
    import sys

    mode = getattr(peripherals_mod, "USB_DEVICE_MODE", None)
    if mode is None or sys.implementation.name != "micropython" or sys.platform != "esp32":
        return
    import esp32

    value = {"high": 0, "full": 1, "full-phy0": 2}[mode]
    nvs = esp32.NVS(_NVS_NAMESPACE)
    try:
        current = nvs.get_i32("usb_mode")
    except OSError:
        current = None
    if current != value:
        nvs.set_i32("usb_mode", value)
        nvs.commit()


def configure_hosted_sdio(peripherals_mod):
    """Save ESP-Hosted SDIO wiring before the coprocessor starts.

    If Wi-Fi or Bluetooth has already started, reset to apply the change.

    Args:
        peripherals_mod: A board module whose optional `HOSTED_SDIO` is a
            mapping of the slot and seven GPIOs, or ``"default"`` to clear the
            override and use the firmware defaults.

    Raises:
        ValueError: The mapping's keys, slot, or GPIOs are invalid.
    """
    import sys

    cfg = getattr(peripherals_mod, "HOSTED_SDIO", None)
    if cfg is None or sys.implementation.name != "micropython" or sys.platform != "esp32":
        return
    vals = None
    if cfg != "default":
        vals = bytearray(8)
        try:
            if len(cfg) != 8:
                raise ValueError
            for i, name in enumerate("slot clk cmd d0 d1 d2 d3 reset".split()):
                v = cfg[name]
                if type(v) is not int or v < 0 or v > (1 if i == 0 else 54):
                    raise ValueError
                vals[i] = v
            if len(set(vals[1:])) != 7:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise ValueError("invalid HOSTED_SDIO")
    import esp32

    key = "hosted_sdio"
    nvs = esp32.NVS(_NVS_NAMESPACE)
    if vals is None:
        try:
            nvs.erase_key(key)
        except OSError as exc:
            if exc.args and exc.args[0] == -0x1102:  # ESP_ERR_NVS_NOT_FOUND
                return
            raise
    else:
        buf = bytearray(8)
        try:
            if nvs.get_blob(key, buf) == 8 and buf == vals:
                return
        except OSError as exc:
            if not exc.args or exc.args[0] not in (-0x1102, -0x110c):
                raise
        nvs.set_blob(key, bytes(vals))
    nvs.commit()


def bind_lazy(ns, peripherals_mod):
    """Install module ``__getattr__`` / ``__dir__`` on *ns* for lazy roles.

    If ``peripherals_mod.STATUS_LIGHT`` is present, `status_light` sets it
    once, unless the board module already did so on import.

    Each name in ``peripherals_mod.PERIPHERALS`` maps to
    ``peripherals_mod.<name>``. Names in optional
    ``peripherals_mod.FACTORY_ROLES`` (a subset of ``PERIPHERALS``) are
    bound as the factory callable itself — first access does not invoke it.
    That is the audio pattern: ``board_config.audio_out(format=...)`` matches
    ``audiodev.auto.audio_out``. Every other role stays construct-on-getattr:
    first access calls the zero-arg factory, caches the object into
    ``ns[name]``, and further access hits the module dict (no ``__getattr__``).
    """
    configure_usb_device(peripherals_mod)
    configure_hosted_sdio(peripherals_mod)
    light = getattr(peripherals_mod, "STATUS_LIGHT", None)
    if light is not None:
        status_light(light)
    factory_roles = frozenset(getattr(peripherals_mod, "FACTORY_ROLES", ()))

    def __getattr__(name):
        # Read live: `withdraw_role` takes a name out of PERIPHERALS later.
        if name not in peripherals_mod.PERIPHERALS:
            raise AttributeError("module has no attribute {!r}".format(name))
        factory = getattr(peripherals_mod, name)
        if name in factory_roles:
            ns[name] = factory
            return factory
        obj = factory()
        ns[name] = obj
        return obj

    def __dir__():
        names = list(ns.keys())
        for role in peripherals_mod.PERIPHERALS:
            if role not in ns:
                names.append(role)
        return sorted(names)

    ns["__getattr__"] = __getattr__
    ns["__dir__"] = __dir__


def has_role(name):
    """Whether this board's ``board_peripherals`` lists the role *name*.

    True when there is no ``board_peripherals``, so a board that doesn't
    describe itself keeps trying everything. On MicroPython a firmware with
    Wi-Fi support raises after a long wait on a board without the radio, so
    network code asks ``has_role("wlan")`` before it calls ``network.WLAN()``.
    CircuitPython configs don't list ``wlan``; ask only on MicroPython.
    """
    try:
        from board_peripherals import PERIPHERALS
    except ImportError:
        return True
    return name in PERIPHERALS


def withdraw_role(peripherals_mod, name, reason):
    """Take role *name* away from the board, for every caller, for the rest of the run.

    Call it when something a board does makes a role unsafe to use. The
    ESP32-P4 dev kit's ``ethernet`` takes GPIO35, which is also the BOOT
    button, so it withdraws ``boot_button``. Afterwards:

    - *name* is out of ``PERIPHERALS``, so ``Board.has(name)`` is false,
      ``Board.get(name)`` is None and ``board_config.name`` raises
      ``AttributeError``. Code that looks for a role never finds it.
    - A button object already handed out stops delivering interrupts.
    - ``board_peripherals.name()`` raises ``RuntimeError`` saying *reason*,
      so code that calls the factory directly fails instead of reading a
      pin that now belongs to something else.

    Withdrawing a role that is already gone does nothing.

    Args:
        peripherals_mod: The board's ``board_peripherals`` module.
        name: The role to withdraw.
        reason: Why, in a sentence, for the error a direct caller gets.
    """
    import sys

    if name not in peripherals_mod.PERIPHERALS:
        return

    def withdrawn(*args, **kwargs):
        raise RuntimeError(reason)

    config = sys.modules.get("board_config")
    handed_out = config.__dict__.pop(name, None) if config is not None else None
    peripherals_mod.PERIPHERALS = frozenset(peripherals_mod.PERIPHERALS) - {name}
    if config is not None and hasattr(config, "PERIPHERALS"):
        config.PERIPHERALS = frozenset(config.PERIPHERALS) - {name}
    setattr(peripherals_mod, name, withdrawn)
    if handed_out is not None and hasattr(handed_out, "irq"):
        handed_out.irq(handler=None)


# The module constant each audio role publishes its capability as, beside
# ``role.capability``.
_CAPABILITY_NAMES = {"audio_out": "AUDIO_OUT", "pcm_out": "AUDIO_OUT", "pcm_in": "AUDIO_IN"}


def replace_role(peripherals_mod, name, role):
    """Put *role* in place of the board's *name* role, for every caller.

    Assigning ``board_peripherals.audio_out = ...`` already reaches code
    that calls ``board_peripherals.audio_out()``. This does that and keeps
    the rest of the board's story true, so code that discovers roles or
    reads a capability sees the replacement too:

    - *name* joins ``PERIPHERALS`` and ``FACTORY_ROLES``, so
      ``"audio_out" in board_config.PERIPHERALS`` is true and
      ``board_config.audio_out`` is *role* itself, never a call of it.
      Pass what callers should get: the factory for an audio role, the
      object for a constructed one such as ``sdcard``.
    - The board's ``AUDIO_OUT`` becomes ``role.capability``, or None when
      *role* has none, once neither ``audio_out`` nor ``pcm_out`` is the
      board's own; ``AUDIO_IN`` the same for ``pcm_in``. A capability with
      a ``wire`` describes the board's codec, and an app that drives that
      wire itself would otherwise keep playing there. Replace
      ``audio_out`` and ``pcm_out`` together: the board's own roles read
      ``AUDIO_OUT``, so it stays while either is left.
    - ``board_config`` gets the same changes when it's already imported.

    Call it in ``main.py`` before the app is imported, and before anything
    has opened the old role.

    Args:
        peripherals_mod: The board's ``board_peripherals`` module.
        name: The role's name, such as ``"audio_out"``.
        role: What callers get in its place.

    Example:
        import board_peripherals
        import boarddev
        from usbdev.host import audio

        boarddev.replace_role(board_peripherals, "audio_out", audio.audio_out)
    """
    import sys

    replaced = getattr(peripherals_mod, "_replaced_roles", None)
    if replaced is None:
        replaced = set()
        peripherals_mod._replaced_roles = replaced
    original = getattr(peripherals_mod, "PERIPHERALS", ())
    replaced.add(name)
    cap_name = _CAPABILITY_NAMES.get(name)
    if cap_name is not None:
        for other, other_cap in _CAPABILITY_NAMES.items():
            if other_cap == cap_name and other in original and other not in replaced:
                cap_name = None     # a board role still reads the constant
                break
    cap = getattr(role, "capability", None)
    targets = [peripherals_mod]
    config = sys.modules.get("board_config")
    if config is not None and config is not peripherals_mod:
        targets.append(config)
    for mod in targets:
        setattr(mod, name, role)
        for listing in "PERIPHERALS FACTORY_ROLES".split():
            names = getattr(mod, listing, None)
            if names is None and listing == "FACTORY_ROLES" and mod is peripherals_mod:
                names = frozenset()
            if names is not None and name not in names:
                setattr(mod, listing, frozenset(names) | {name})
        if cap_name is not None:
            setattr(mod, cap_name, cap)


# --- host-or-board audio resolution ---------------------------------------
#
# An app that runs on both a board and a desktop used to write this by hand::
#
#     try:
#         from audiodev.auto import audio_out
#         pcm = audio_out(fmt, latency="low")
#         pcm = getattr(pcm, "transport", pcm)     # which type did I get?
#     except (ImportError, OSError):
#         import board_config
#         pcm = board_config.audio_out.transport
#
# Both getattrs there are symptoms. The second is this question -- host or
# board -- and it cannot be answered inside ``audiodev``: importing board
# configs from there would cost audiodev its standalone-ness, and audiodev is
# meant to be usable with no OmniPython board tree at all. ``boarddev`` is
# already the seam between the two, so it answers here.
#
# Note it resolves to ``board_peripherals``, never ``board_config``. On some
# boards importing ``board_config`` initialises the display -- on the
# ESP32-P4 that means MIPI DSI, which stalls the VM -- and a headless audio
# app has no use for a display anyway. That is the whole point of the
# non-graphics idiom.


def audio_provider():
    """Return the module supplying this machine's audio factories.

    ``board_peripherals`` when this machine has one, else
    ``audiodev.auto``. A desktop ``board_peripherals`` forwards to
    ``audiodev.auto`` itself, so preferring the board module is right in
    both cases.
    """
    try:
        import board_peripherals

        return board_peripherals
    except ImportError:
        from audiodev import auto

        return auto


def _role(name, format, kwargs):
    provider = audio_provider()
    factory = getattr(provider, name, None)
    if factory is None:
        raise AttributeError(
            "{} provides no {!r} role".format(
                getattr(provider, "__name__", provider), name
            )
        )
    return factory(format, **kwargs)


def pcm_out(format=None, **kwargs):
    """Raw `PCMOutput <audiodev.PCMOutput>` from board or host, same call.

    Push bytes at it with ``write()``; no sample graph is pulled, so this
    needs no audiodsp in firmware.
    """
    return _role("pcm_out", format, kwargs)


def pcm_in(format=None, **kwargs):
    """Raw `PCMInput <audiodev.PCMInput>` from board or host, same call."""
    return _role("pcm_in", format, kwargs)


def audio_out(format=None, **kwargs):
    """`AudioOut <audiodev.sample_out.AudioOut>` sample player, board or host."""
    return _role("audio_out", format, kwargs)


# --- portable environment variables ---------------------------------------
#
# CPython has ``os.environ``; MicroPython and CircuitPython have ``getenv``
# and sometimes ``putenv``, and some ports have neither. ``env_set`` records
# every value in a process-local table as well as in whatever the host
# offers, so a value a page or a board config sets is visible to every
# reader in the same process, on every interpreter.

# Process-local overrides for ports without ``os.environ`` / ``os.putenv``.
_overrides = {}


def env_set(name, value):
    """Set an environment variable portably (CPython, MicroPython, CircuitPython).

    Always records a process-local override so ``env_bool`` sees the value even
    when the host ``os`` module has no ``environ``. When available, also updates
    ``os.environ`` or calls ``os.putenv``.
    """
    text = "" if value is None else str(value)
    _overrides[name] = text

    import os

    environ = getattr(os, "environ", None)
    if environ is not None:
        try:
            environ[name] = text
            return
        except Exception:
            pass
    putenv = getattr(os, "putenv", None)
    if putenv is not None:
        try:
            putenv(name, text)
        except Exception:
            pass


def env_bool(name, default=False):
    """Read a truthy/falsey environment variable with a portable fallback chain."""
    raw = _env_raw(name)
    if raw is None:
        return bool(default)
    text = str(raw).strip().lower()
    if text in "1 true yes on".split():
        return True
    if text in "0 false no off".split():
        return False
    return bool(default)


def env_get(name, default=None):
    """Read a string environment variable portably (honors ``env_set`` overrides).

    A value comes from `env_set`, else ``os.environ``, else ``os.getenv``
    (which CircuitPython answers from ``settings.toml``). A MicroPython board
    has neither, so it reads ``settings.toml`` itself, as CircuitPython does:
    ``KEY = "text"`` or ``KEY = 7`` lines, with comments, up to the first
    ``[table]``. A line it can't read is logged by number and skipped.
    """
    raw = _env_raw(name)
    return default if raw is None else raw


def _env_num(name, default, cast):
    raw = _env_raw(name)
    if raw is not None:
        try:
            return cast(str(raw).strip())
        except (TypeError, ValueError):
            pass
    return cast(default)


def env_int(name, default=0):
    """Read an integer environment variable portably (honors ``env_set`` overrides)."""
    return _env_num(name, default, int)


def env_float(name, default=0.0):
    """Read a floating-point environment variable portably."""
    return _env_num(name, default, float)


def _env_raw(name):
    if name in _overrides:
        return _overrides[name]

    import os

    environ = getattr(os, "environ", None)
    if environ is not None:
        try:
            value = environ.get(name)
        except Exception:
            value = None
        if value is not None:
            return value
    getenv = getattr(os, "getenv", None)
    if getenv is None:
        # A MicroPython board reads the file CircuitPython's getenv reads.
        return _settings_get(name) if environ is None else None
    try:
        return getenv(name)
    except Exception:
        return None


# --- settings.toml on MicroPython ------------------------------------------
#
# CircuitPython reads /settings.toml inside os.getenv. A MicroPython board has
# no os.getenv, so `_settings_get` reads the same subset of TOML the same way:
# `KEY = "string"` with escapes, or a bare value, one per line, comments, and
# nothing after the first `[table]`. The first line for a key wins. It keeps
# no copy of the file: each lookup reads it line by line.

_SPACE = " \t\r\v\f"
_SPACE_BYTES = b" \t\r\v\f"
_HEX = "0123456789abcdefABCDEF"
# sys.platform on the ports that mount the flash drive at /flash and leave / empty.
_FLASH_PORTS = "pyboard mimxrt nrf alif renesas-ra zephyr WiPy".split()
_bad_lines = set()  # (path, line number) already logged this boot


def _drive(platform=None):
    """Where a MicroPython board mounts its own flash: "" for the root, or "/flash"."""
    import sys

    return "/flash" if (platform or sys.platform) in _FLASH_PORTS else ""


def _settings_path(platform=None):
    return _drive(platform) + "/settings.toml"


def _settings_get(key):
    """The text of ``key`` in settings.toml, or None when it isn't set."""
    path = _settings_path()
    wanted = key.encode()
    try:
        # Bytes, so a comment saved in another encoding can't hide the lines after it.
        with open(path, "rb") as f:
            for number, line in enumerate(f, 1):
                text = line.lstrip(_SPACE_BYTES)
                if text[:1] in (b"", b"\n", b"#"):
                    continue
                if text[:1] == b"[":
                    break
                if text.startswith(wanted):
                    rest = text[len(wanted):].lstrip(_SPACE_BYTES)  # only "=" may follow: "k1" isn't "k10"
                    if rest[:1] == b"=":
                        try:
                            value = _toml_value(rest[1:].decode())
                        except UnicodeError:
                            value = None
                        if value is None and (path, number) not in _bad_lines:
                            # A password may be on the line, so the log gets the number and no text.
                            _bad_lines.add((path, number))
                            log("boarddev", "%s line %d has a value that can't be read." % (path, number))
                        return value
                if b"=" not in text and (path, number) not in _bad_lines:
                    _bad_lines.add((path, number))
                    log("boarddev", "%s line %d isn't a KEY = value line." % (path, number))
    except Exception as exc:
        if (not exc.args or exc.args[0] not in _ENOENT) and (path, 0) not in _bad_lines:  # no file: nothing set
            _bad_lines.add((path, 0))
            log("boarddev", "Reading %s failed." % path, exc)
    return None


def _toml_value(text):
    """A settings.toml value as CircuitPython reads it, or None if it's malformed."""
    text = text.lstrip(_SPACE)
    if text[:1] in ("", "\n"):
        return None
    if text[0] != '"':
        for stop in "#\n":
            at = text.find(stop)
            if at >= 0:
                text = text[:at]
        return text.rstrip(" \t\r")
    out = []
    i = 1
    size = len(text)
    while i < size:
        c = text[i]
        i += 1
        if c == "\n":
            return None
        if c == '"':
            tail = text[i:].lstrip(_SPACE)
            return "".join(out) if tail[:1] in ("", "\n", "#") else None
        if c == "\\":
            if i >= size or text[i] == "\n":
                return None
            c = text[i]
            i += 1
            at = "brntvf".find(c)
            if at >= 0:
                c = "\b\r\n\t\v\f"[at]
            elif c in "uU":
                count = 4 if c == "u" else 8
                digits = text[i:i + count]
                if len(digits) < count:
                    return None
                for d in digits:
                    if d not in _HEX:
                        return None
                i += count
                code = int(digits, 16)
                if code >= 0x110000:
                    return None
                c = chr(code)
        out.append(c)
    return None  # the closing quote is missing


# --- the board's name ------------------------------------------------------
#
# One name for everything a board shows: its hostname, its BLE and Bluetooth
# names, its mDNS services and its setup access point. A saved name lives
# where wifi_manager keeps networks, so the two survive the same things.

#: The environment variable (a desktop, a browser) and the ``settings.toml``
#: key (CircuitPython) that hold a saved name.
NAME_KEY = "OMNIPYTHON_BOARD_NAME"
#: What a board's default name starts with, before the last three bytes of
#: its unique ID in hex.
NAME_PREFIX = "omnipython-"
#: The longest name `name` takes.
NAME_MAX = 20

_NVS_NAMESPACE = "omnipython"
_NVS_KEY = "board_name"
_NAME_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-"
_DESKTOPS = tuple("linux darwin win32 cygwin freebsd openbsd netbsd".split())
_BROWSERS = ("webassembly", "emscripten")
_GET = object()  # name() with no argument
_random_name = None  # a browser's, made once per page load


def name(new=_GET):
    """The board's name, or give it a new one.

    Every stack that shows a name and is given none uses this one: the
    hostname `wifi_manager` sets before it joins (so DHCP, mDNS and
    Bluetooth Classic see it), the setup access point, bledev's services,
    medialink and hmilink.

    With no saved name, a board is ``omnipython-`` plus the last three bytes
    of its unique ID in hex (``omnipython-a1b2c3``; of its Wi-Fi MAC on an
    ESP32), an Android phone is ``omnipython-`` plus the last three bytes of
    its ``ANDROID_ID``, a desktop is the
    computer's name, and a browser is ``omnipython-`` plus six random hex
    digits, new on each page load.

    A new name is saved where `wifi_manager` keeps networks: ``esp32.NVS``
    on an ESP32, ``OMNIPYTHON_BOARD_NAME`` in ``settings.toml`` on
    a CircuitPython board, ``/omnipython.json`` on other boards (in ``/flash`` on
    an STM32, i.MX RT, nRF or Alif), and ``omnipython.json`` in the app's own files
    folder on an Android phone, whose root is read-only. On those MicroPython boards a name written in ``settings.toml``
    wins over the saved one: ``name(new)`` then changes that line, and
    ``name(None)`` removes it and the saved copy. On a desktop or in a
    browser it sets the ``OMNIPYTHON_BOARD_NAME`` environment variable for
    this process only;
    it never renames the computer. Stacks that already started keep the old
    name until the next start.

    Example::

        import boarddev

        boarddev.name()            # "omnipython-a1b2c3"
        boarddev.name("kitchen")   # saved; the board is "kitchen" from the next start
        boarddev.name(None)        # back to the default

    Args:
        new (str): The new name: one label of letters, digits and hyphens,
            not starting or ending with a hyphen, 1 to 20 characters, so it
            works unchanged as a hostname and as a BLE name. None forgets a
            saved name.

    Returns:
        str: The name, when called with no argument. Otherwise None.

    Raises:
        ValueError: The new name breaks one of the rules above.
        OSError: ``settings.toml`` can't be written; CircuitPython can't
            while a computer has the CIRCUITPY drive mounted. On an Android
            phone, ``ANDROID_PRIVATE`` isn't set, so there's no files folder
            to keep the name in.
    """
    import sys

    store = _name_store(sys.implementation.name, sys.platform)
    if new is _GET:
        return _name_read(store) or _name_default(sys.implementation.name, sys.platform)
    if new is not None:
        check_name(new)
    _name_write(store, new)
    return None


def check_name(text):
    """Raise `ValueError` unless ``text`` can be a board's name (see `name`)."""
    p = "a board name "
    if not isinstance(text, str):
        raise ValueError(p + "is a string, not %r" % (text,))
    if not text:
        raise ValueError(p + "can't be empty")
    if len(text) > NAME_MAX:
        raise ValueError(p + "is at most %d characters: %r has %d" % (NAME_MAX, text, len(text)))
    for c in text:
        if c not in _NAME_CHARS:
            raise ValueError(p + "holds only letters, digits and hyphens: %r has %r" % (text, c))
    if text[0] == "-" or text[-1] == "-":
        raise ValueError(p + "can't start or end with a hyphen: %r" % (text,))


def _name_store(impl, platform):
    """Where a saved name lives here: "env", "toml", "nvs" or "file" (an Android phone's is in the app's files folder)."""
    if platform in _BROWSERS or platform.startswith(_DESKTOPS):
        return "env"  # includes CircuitPython's unix port, which has no CIRCUITPY drive
    if impl == "circuitpython":
        return "toml"
    try:
        import esp32

        if hasattr(esp32, "NVS"):
            return "nvs"
    except ImportError:
        pass
    return "file"


def _name_file(platform=None):
    import sys

    if (platform or sys.platform) == "android":
        # The Runner's root is read-only: its own files folder is the place to write.
        folder = env_get("ANDROID_PRIVATE")
        if not folder:
            raise OSError("no files folder to keep the board name in: ANDROID_PRIVATE isn't set")
        return folder + "/omnipython.json"
    return _drive(platform) + "/omnipython.json"


def _name_read(store):
    if store in ("nvs", "file"):
        saved = _settings_get(NAME_KEY)  # a name in settings.toml wins
        if saved:
            return saved
    if store == "env":
        return env_get(NAME_KEY) or None
    if store == "toml":
        import os

        return os.getenv(NAME_KEY) or None
    if store == "nvs":
        import esp32

        buf = bytearray(NAME_MAX)
        try:
            n = esp32.NVS(_NVS_NAMESPACE).get_blob(_NVS_KEY, buf)
        except OSError:  # ESP_ERR_NVS_NOT_FOUND: nothing saved
            return None
        return bytes(buf[:n]).decode() or None
    import json

    try:
        with open(_name_file()) as f:
            return json.load(f).get(_NVS_KEY) or None
    except OSError as exc:
        if not exc.args or exc.args[0] not in _ENOENT:  # no saved name yet
            log("boarddev", "Reading the saved board name failed.", exc, quiet=True)
        return None
    except (ValueError, AttributeError) as exc:
        log("boarddev", "The saved board name could not be read.", exc, quiet=True)
        return None


def _name_write(store, new):
    if store in ("nvs", "file") and _settings_get(NAME_KEY):
        _toml_write(_settings_path(), NAME_KEY, new)
        if new is not None:
            return
        # Forgetting the name also clears the saved copy below.
    if store == "env":
        env_set(NAME_KEY, new)
        return
    if store == "toml":
        _toml_write("/settings.toml", NAME_KEY, new)
        return
    if store == "nvs":
        import esp32

        nvs = esp32.NVS(_NVS_NAMESPACE)
        if new is None:
            try:
                nvs.erase_key(_NVS_KEY)
            except OSError:
                pass
        else:
            nvs.set_blob(_NVS_KEY, new.encode())
        nvs.commit()
        return
    import json

    path = _name_file()
    if new is None:
        import os

        try:
            os.remove(path)
        except OSError as exc:
            if not exc.args or exc.args[0] not in _ENOENT:  # no saved name to remove
                log("boarddev", "Removing the saved board name failed.", exc, quiet=True)
        return
    with open(path, "w") as f:
        json.dump({_NVS_KEY: new}, f)


def _toml_write(path, key, value):
    """Set or remove ``key = "value"`` in a settings.toml, keeping every other line."""
    # Bytes, so lines in another encoding come through unchanged.
    try:
        with open(path, "rb") as f:
            lines = f.read().split(b"\n")
    except OSError as e:
        if not e.args or e.args[0] not in _ENOENT:
            raise  # there is a file: don't replace what can't be read
        lines = []
    wanted = key.encode()
    kept = []
    at = None  # the first [table]: a line after it would never be read
    for line in lines:
        if at is None:
            if line.lstrip()[:1] == b"[":
                at = len(kept)
            elif line.split(b"=", 1)[0].strip() == wanted:
                continue
        kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    if value is not None:
        kept.insert(len(kept) if at is None else at, ('%s = "%s"' % (key, value)).encode())
    try:
        with open(path, "wb") as f:
            f.write(b"\n".join(kept) + b"\n")
    except OSError as e:
        import sys

        hint = ": is CIRCUITPY mounted on a computer?" if sys.implementation.name == "circuitpython" else ""
        raise OSError("can't save the board name in %s%s (%s)" % (path, hint, e))


def _name_default(impl, platform):
    global _random_name
    if platform.startswith(_DESKTOPS):  # CircuitPython's unix port too: no microcontroller module
        text = None
        try:
            import socket

            text = socket.gethostname()
        except (ImportError, AttributeError, OSError):
            pass
        if not text:
            # MicroPython's unix and Windows ports have no gethostname().
            text = env_get("COMPUTERNAME") or env_get("HOSTNAME")
        if not text:
            for path in ("/proc/sys/kernel/hostname", "/etc/hostname"):
                try:
                    with open(path) as f:
                        text = f.read().strip()
                except OSError:
                    continue
                if text:
                    break
        if text:
            return text.split(".")[0]
    if platform in _BROWSERS or platform.startswith(_DESKTOPS):
        if _random_name is None:
            import random

            _random_name = NAME_PREFIX + "%06x" % random.getrandbits(24)
        return _random_name
    if platform == "android":
        # The phone's ANDROID_ID as bytes: the same on every start, different on each phone.
        from jnius import autoclass

        activity = autoclass("org.kivy.android.PythonActivity").mActivity
        secure = autoclass("android.provider.Settings$Secure")
        uid = bytes.fromhex(str(secure.getString(activity.getContentResolver(), secure.ANDROID_ID)))
    elif impl == "circuitpython":
        import microcontroller

        uid = microcontroller.cpu.uid
    else:
        uid = None
        if platform == "esp32" and has_role("wlan"):
            # On a chip with an 802.15.4 radio (C6, H2, S31) unique_id() is the
            # 8-byte EUI-64 cut to six bytes, ending ff:fe and one byte of the
            # MAC, so boards from one batch would share a name. The station's MAC
            # is the base MAC, which is unique_id() on every other ESP32.
            try:
                import network

                uid = network.WLAN(network.STA_IF).config("mac")
            except (ImportError, AttributeError, OSError, RuntimeError):
                pass  # the firmware may support a radio this board doesn't have
        if uid is None:
            import machine

            uid = machine.unique_id()
    out = NAME_PREFIX
    for b in bytes(uid)[-3:]:
        out += "%02x" % b
    return out
