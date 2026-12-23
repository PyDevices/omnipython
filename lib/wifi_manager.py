# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""
wifi_manager.py - join a known Wi-Fi network, or ask for a new one on the screen.

Call it once near the top of ``main.py``, before the app touches the network::

    import wifi_manager
    ip = wifi_manager.connect()

``connect()`` joins the strongest network it already knows, scanning first
when it knows more than one.  It knows the network in ``settings.toml``
(``CIRCUITPY_WIFI_SSID`` / ``CIRCUITPY_WIFI_PASSWORD``), on MicroPython as on
CircuitPython, and every network it has joined before.  The one in ``settings.toml`` wins over a
remembered password.  Every network that works is remembered, so once a board
has joined, the lines can be deleted.

A ``secrets.py`` (``WIFI_SSID`` / ``WIFI_PASSWORD``) on the board is a last
resort: it is imported only when ``settings.toml`` and the remembered networks
have not joined, and a later release stops reading it.  ``connect()`` logs one
warning when it finds one; ``mcuctl convert-secrets secrets.py`` turns it into
``settings.toml`` (see
https://github.com/PyDevices/mcuctl/blob/main/docs/guides/connect-over-wifi.md#move-your-old-secrets-file).

When none of those is in range, the board starts its own access point and
says how to reach it, on the display from ``board_config.display_drv`` when
there is one and always on the REPL:

1. Join the access point named after the board (``omnipython-a1b2c3``, or
   the name given with ``boarddev.name()``) with the password shown.  A phone
   camera can join from the QR code.
2. If the phone offers to sign in to the network, open the setup page from
   that prompt.  You can also browse to the address shown on the board or in
   the REPL.
3. Pick your network, type its password, press Join.

The board remembers the network and carries on.  While it waits it rescans
every minute, so a board that booted before the router came back joins on its
own.  To move to a new network on purpose, call ``wifi_manager.run()``, which
waits for one.
``cancel()``, from a timer or another app, ends setup mode without a network.

Before it joins, ``connect()`` and ``run()`` make the board's name
(``boarddev.name()``) its hostname, so DHCP, mDNS and Bluetooth Classic see
it, unless they're given ``hostname=``.

Power saving lets the radio sleep between the access point's beacons.  It
saves battery, and every reply to the board then waits up to a couple of
seconds for the radio to wake: WebREPL, pings, your app's clients.  So
``connect()`` turns it off on a board with no battery and leaves it on for one
with a battery fitted (its ``battery`` role reads a voltage).
``set_power_save(True)`` or ``set_power_save(False)`` overrides that and is
remembered with the networks; ``set_power_save(None)`` goes back to the
default, and ``power_save()`` says which applies.  Bluetooth doesn't change
the choice: while it runs, the radio still shares its time between the two
whether Wi-Fi may sleep or not.

``connect(ntp=True)`` sets the clock from NTP once a network is joined.
``connect(wait=False)`` starts the join and returns at once, for an app that
can't stall: poll ``wifi.radio.connected``, or call it again after the link
drops.  A board with a fixed address (``ifconfig()`` set before the join) counts
as connected only once the station has a link, so it joins at boot and rejoins
after a drop.

``networks()`` lists the remembered SSIDs, ``forget(ssid)`` drops one and
``forget()`` drops them all.  ``remember(ssid, password)`` adds one that
another setup path joined, such as Improv over Bluetooth (``bledev.improv``).  A network that is still in ``settings.toml`` comes
back the next time it is joined.

The board can share a hotspot of its own too: ``start_hotspot()`` starts an
access point that a phone or a computer joins to reach the board (its WebREPL,
or a page it serves) at ``192.168.4.1``.  It doesn't pass on the internet.
The station stays on its network meanwhile, where the chip can run both (every
ESP32 can, the hotspot taking the network's channel; CircuitPython can't, because
a phone can't finish joining a password-protected hotspot while the station is
joined, so there it drops the station first), and ``hotspot_status()`` says
whether it did.  The hotspot's name is the board's
until ``set_hotspot(name=...)`` gives it another, and its password is made the
first time ``hotspot()`` is asked and kept with the networks, so a phone that
joined once joins again after a restart.  ``stop_hotspot()`` ends it, and
every phone on it drops.

Hidden networks: type the name into "Other" on the setup page.  The board then
tries it at every boot even though scans can't see it.

Install
-------
OmniPython firmware includes ``wifi_manager``. On other MicroPython or
CircuitPython firmware, connect to Wi-Fi and install it::

    import omip
    omip.install("wifi_manager")

``docs/guides/wifi.md`` shows it in three kinds of app: one that needs the
network, one that works without it, and one that turns Wi-Fi on only for
maintenance.

The screen
----------
With LVGL compiled in (``lvgl`` and ``appdev.lvgl``), the page is drawn in
LVGL with an ``lv.qrcode``.  Otherwise it is drawn with ``pygraphics`` straight
onto ``display_drv``, text scaled to the panel, and the QR code comes from
``adafruit_miniqr`` when that is installed (optional)::

    mip.install("github:adafruit/Adafruit_CircuitPython_miniQR/adafruit_miniqr.py")
    circup install adafruit_miniqr          # CircuitPython

The REPL prints the hotspot credentials and page address. Install
``adafruit_miniqr`` to scan them as QR codes from an ANSI terminal.

Where remembered networks live
------------------------------
CircuitPython keeps them in ``microcontroller.nvm``, which code can write even
while USB has CIRCUITPY mounted.  The record starts at ``NVM_OFFSET`` behind a
magic header; when ``NVM_OFFSET`` is 0, storage is capped at 1024 bytes (or half
of NVM on parts smaller than 2048 bytes) so ``nvs`` can use the second region.
Move ``NVM_OFFSET`` if your app keeps its own data in nvm.

MicroPython on ESP32 keeps them in ``esp32.NVS`` namespace ``"wifi_manager"``.
That survives a filesystem wipe, but not ``esptool erase_flash``.  Other
MicroPython ports use ``wifi_networks.json`` at the top of the board's writable
drive: ``/flash/wifi_networks.json`` where the port has a ``/flash``, such as
the Arduino GIGA's, whose ``/`` only holds the mounts, or ``/wifi_networks.json``.

Passwords are stored in plain text, as they are in ``settings.toml``, and the
hotspot's is kept the same way.
"""

import json
import os
import sys
import time

import boarddev

_CP = sys.implementation.name == "circuitpython"

# The setup access point's name. None: the board's name, ``boarddev.name()``.
AP_NAME = None
# CircuitPython: where the record starts in microcontroller.nvm.
NVM_OFFSET = 0


def _cache_file(platform=None):
    """Where MicroPython ports without esp32.NVS keep the networks: the top
    of the writable drive, ``/flash`` where the port has one."""
    return boarddev._drive(platform) + "/wifi_networks.json"


# MicroPython ports without esp32.NVS.
CACHE_FILE = _cache_file()
# Seconds to wait for one network to associate and hand out an address.
JOIN_TIMEOUT_S = 20
# Seconds between scans for a known network while setup mode waits.
RESCAN_S = 60
# Seconds to keep trying, with waits in between, when an access point turns
# away a password that has joined it before.  0 gives up after two rounds.
REFUSED_RETRY_S = 120
_RETRY_FIRST_S = 10
# The least a join gets when a deadline is shared among the known networks.
_SHARE_MIN_S = 5
_RETRY_MAX_S = 40
# A join that ended with one of these never reached the access point.
_NOT_FOUND = ("network not found", "No network with that ssid")
_WRONG_HOLD_MS = 8000  # how long esp32 must report a bad password before we believe it
_LEAVE_MS = 3000  # how long a station may take to say it has left a network

_MAX_NETWORKS = 16
_MAGIC = b"WSU1"
_NVS_NAMESPACE = "wifi_manager"
_NVS_KEY = "nets"
_NVS_MAX = 4000
# No 0/O, 1/l/i: the password is read off a screen and typed on a phone.
_PW_CHARS = "abcdefghjkmnpqrstuvwxyz23456789"
_MINIQR_INSTALL = (
    "circup install adafruit_miniqr"
    if _CP
    else 'mip.install("github:adafruit/Adafruit_CircuitPython_miniQR/adafruit_miniqr.py")'
)

try:
    from multimer import sleep_ms as _sleep_ms  # keeps LVGL and app timers running
except ImportError:
    if hasattr(time, "sleep_ms"):
        _sleep_ms = time.sleep_ms
    else:

        def _sleep_ms(ms):
            time.sleep(ms / 1000)


if hasattr(time, "ticks_ms"):
    _ticks_ms = time.ticks_ms
    _ticks_diff = time.ticks_diff
    _ticks_add = time.ticks_add
else:

    def _ticks_add(a, b):
        return a + b

    def _ticks_ms():
        return time.monotonic_ns() // 1000000

    def _ticks_diff(a, b):
        return a - b


# --------------------------------------------------------------- public calls


def connect(
    *,
    setup=True,
    hostname=None,
    display_drv=None,
    timeout=JOIN_TIMEOUT_S,
    wait=True,
    ntp=False,
    retry_s=None,
    deadline_s=None,
    camera_qr=None,
):
    """Join a known network, or run setup mode when none is in range.

    Args:
        setup (bool): Start setup mode when no known network is in range.
            ``False`` returns ``None`` instead.
        hostname (str): Set before joining, so DHCP and mDNS see it.
            Default: the board's name, ``boarddev.name()``.
        display_drv: Display for setup mode.  Default:
            ``board_config.display_drv`` when there is one.
        timeout (int): Seconds to wait for each network.
        wait (bool): ``False`` starts joining the first known network (an old
            ``secrets.py`` only when none is known) and returns ``None`` at
            once, without a scan or setup mode; poll ``wifi.radio.connected``
            (or call again after a drop). For an app that can't stall. On
            CircuitPython a join can't run in the background, so it waits as
            usual.
        ntp (bool): Set the clock from NTP once a network is joined. Skipped
            when the board was already connected.
        retry_s (int): Seconds to keep trying when a network turns away a
            password that has joined it before.  Default
            ``REFUSED_RETRY_S``; 0 gives up after two rounds.
        deadline_s (int): Seconds the whole join may take: the scan, every
            network and the retries.  With an old ``secrets.py`` on the board,
            it keeps a share of them for one join.  Default: no limit.  When it runs out on
            MicroPython, the board carries on joining the strongest known
            network in the background (unless setup mode runs next), so a
            ``boot.py`` can pass a short one and still end up on the network.
        camera_qr (tuple | None): An open camera, frame width, frame height
            and qrio pixel policy. Scan it during setup when given.

    Returns:
        str | None: The IPv4 address, or ``None`` when no network was joined
        (or, with ``wait=False``, when one was started).

    Raises:
        ValueError: Another service is already serving a setup portal path.
    """
    if setup and wait and display_drv is None:
        # Display first, then radio: on an S3 the panel needs a contiguous
        # block of internal RAM that a running radio no longer leaves.
        display_drv = _board_display()
    radio = _radio()
    _apply_power_save()
    _set_hostname(radio, hostname or boarddev.name())
    ip = radio.ip()
    if ip:
        boarddev.log("wifi_manager", "already connected, %s" % ip)
        return ip
    if not wait and not _CP:
        _start_join(radio)
        return None
    ip = _join_known(radio, timeout, retry_s, deadline_s, carry_on=not setup)
    if not ip and setup and wait:
        ip = _Setup(radio, display_drv, timeout, rescan=True, camera_qr=camera_qr).run()
    elif not ip:
        boarddev.log("wifi_manager", "couldn't join a known network")
    if ip and ntp:
        _sync_time()
    return ip


def connect_repl(*, prompt=True, timeout=JOIN_TIMEOUT_S):
    """Join from settings.toml, a remembered network or an old secrets.py, or ask at the REPL.

    Press Enter at the network prompt to skip Wi-Fi. A typed password is
    remembered only if you say yes, and settings.toml is never written.
    CircuitPython only asks with a serial console.

    Args:
        prompt (bool): Ask at the REPL if none of them joined.
        timeout (int): Seconds to wait for each network.

    Returns:
        bool: Whether the board joined or was already online.
    """
    radio = _radio()
    if radio.ip():
        return True
    for net in _known():
        if _join_repl(radio, net["ssid"], net["password"], timeout):
            return True
    # The last resort, only after settings.toml and the remembered networks have not joined.
    for net in _from_secrets():
        if _join_repl(radio, net["ssid"], net["password"], timeout):
            return True
    if not prompt:
        return False
    if _CP:
        import supervisor

        if not supervisor.runtime.serial_connected:
            return False
    try:
        ssid = input("Wi-Fi network (Enter to skip): ").strip()
        if not ssid:
            return False
        password = input("Password: ")
        if not _join_repl(radio, ssid, password, timeout):
            return False
        if input("Remember them on this board for next time? [y/N] ").strip().lower() == "y":
            _remember(ssid, password)
        return True
    except EOFError:
        return False


def _join_repl(radio, ssid, password, timeout):
    print("Connecting to", ssid)
    try:
        reason = radio.join(ssid, password, timeout)
    except OSError as exc:
        reason = exc
    if reason is None:
        return True
    print("Couldn't join %s: %s" % (ssid, reason))
    return False


def run(*, hostname=None, display_drv=None, timeout=JOIN_TIMEOUT_S, camera_qr=None):
    """Start setup mode now, even when a known network is in range.  It waits
    for a new network (or ``cancel()``) rather than going back to a known one.
    ``hostname``, ``display_drv`` and ``camera_qr`` are as in `connect`.

    Returns:
        str | None: The IPv4 address of the network joined, or ``None`` when
        ``cancel()`` ended it.
    """
    if display_drv is None:
        display_drv = _board_display()
    radio = _radio()
    _apply_power_save()
    _set_hostname(radio, hostname or boarddev.name())
    return _Setup(radio, display_drv, timeout, rescan=False, camera_qr=camera_qr).run()


def cancel():
    """End setup mode without a network: ``connect()`` or ``run()`` returns
    ``None``.  For a timer or event callback while setup mode waits."""
    global _cancelled
    _cancelled = True


_cancelled = False


def scan():
    """Find nearby Wi-Fi networks without dropping an established link.

    Returns:
        dict | None: The strongest RSSI in dBm for each visible SSID. An
        empty dict means the scan found nothing. If the radio reports a
        scan failure, log the reason and return ``None``.

    A background join is stopped if it would prevent the radio from scanning.
    """
    try:
        return _radio().scan()
    except (OSError, RuntimeError) as exc:
        boarddev.log("wifi_manager", "scan failed.", exc)
        return None


def join(ssid, password="", hidden=False, timeout=JOIN_TIMEOUT_S):
    """Join one Wi-Fi network and remember it once it has an IPv4 address.

    Args:
        ssid (str): The network to join.
        password (str): An empty string uses the known password for this
            SSID, if there is one. Otherwise it joins an open network.
        hidden (bool): Remember the network as hidden. A known hidden
            network keeps that setting when using its saved password.
        timeout (float): Seconds for one attempt, without the retry waits
            that `connect` can use. CircuitPython may finish a radio attempt
            already in progress after this time.

    Returns:
        str: The station's IPv4 address.

    Raises:
        OSError: The radio could not join the network.
        ValueError: The timeout is zero or negative.
    """
    if timeout <= 0:
        raise ValueError("timeout must be positive")
    if not password:
        for network in _known():
            if network["ssid"] == ssid:
                password = network.get("password", "")
                hidden = hidden or bool(network.get("hidden"))
                break
    known_good = (ssid, password) in _proven()
    address, reason = _join_one(_radio(), ssid, password, hidden, timeout, known_good=known_good)
    if not address:
        if reason == "wrong password" and known_good:
            reason = "access point refused a password that previously worked (radio reported wrong password)"
        raise OSError(reason or "no address")
    return address


def ip():
    """Return the station's IPv4 address, or ``None`` while disconnected."""
    return _radio().ip()


def networks():
    """The SSIDs of the remembered networks."""
    return [n["ssid"] for n in _load()]


def remember(ssid, password, hidden=False):
    """Remember a network another setup path joined (Improv over Bluetooth,
    say), first in the list, so the next boot joins it.  Writes flash only
    when something changed.  Returns True once it's saved."""
    return _remember(ssid, password, hidden)


def forget(ssid=None):
    """Forget one remembered network, or all of them when ``ssid`` is None."""
    nets = [] if ssid is None else [n for n in _load() if n["ssid"] != ssid]
    return _save(nets)


def power_save():
    """Whether the radio may sleep between beacons: the choice made with
    `set_power_save`, or else True when the board has a battery fitted.

    Returns:
        bool: True for power saving, False to keep the radio awake.
    """
    on = _settings().get("power_save")
    if on is None:
        return _has_battery()
    return bool(on)


def set_power_save(on):
    """Choose power saving, remember the choice across boots, and apply it now.

    Args:
        on (bool | None): True lets the radio sleep between beacons, which
            saves battery and slows every reply to the board.  False keeps it
            awake.  None forgets the choice and goes back to the default.
    """
    settings = _settings()
    if on is None:
        settings.pop("power_save", None)
    else:
        settings["power_save"] = bool(on)
    _write_record(_load(), settings)
    _apply_power_save()


# ------------------------------------------------------------------- hotspot

# The longest name a Wi-Fi network may have, in bytes, and the shortest and
# longest WPA2 password.
HOTSPOT_NAME_MAX = 32
HOTSPOT_PASSWORD_MIN = 8
HOTSPOT_PASSWORD_MAX = 63
_HOTSPOT_PASSWORD_LEN = 10


def hotspot():
    """The hotspot's name and password, as `start_hotspot` uses them.

    The name is the board's, ``boarddev.name()``, unless `set_hotspot` gave
    it another.  The first call makes a password and keeps it with the
    networks, so it's the same from one start to the next.

    Returns:
        dict: ``{"name": str, "password": str}``.
    """
    kept = _settings().get("hotspot") or {}
    password = kept.get("password")
    if not password:
        password = "".join(_PW_CHARS[b % len(_PW_CHARS)] for b in _random_bytes(_HOTSPOT_PASSWORD_LEN))
        _keep_hotspot(kept.get("name"), password)
    return {"name": kept.get("name") or AP_NAME or boarddev.name(), "password": password}


def set_hotspot(name=None, password=None):
    """Keep a new name or password for the hotspot, with the networks.

    A hotspot that's on keeps the old ones until it's started again.

    Args:
        name (str | None): What phones list it as.  None keeps the name it
            has; ``""`` goes back to the board's name.
        password (str | None): What joining it takes, 8 to 63 characters.
            None keeps the password it has.

    Raises:
        ValueError: The name is longer than 32 bytes, or the password isn't
            8 to 63 characters.
    """
    kept = _settings().get("hotspot") or {}
    if name is not None:
        name = name.strip()
        if len(name.encode()) > HOTSPOT_NAME_MAX:
            raise ValueError("a hotspot's name is at most %d bytes" % HOTSPOT_NAME_MAX)
    else:
        name = kept.get("name")
    if password is not None:
        if not HOTSPOT_PASSWORD_MIN <= len(password) <= HOTSPOT_PASSWORD_MAX:
            raise ValueError("a hotspot's password is %d to %d characters" % (HOTSPOT_PASSWORD_MIN, HOTSPOT_PASSWORD_MAX))
    else:
        password = kept.get("password")
    _keep_hotspot(name, password)


def _keep_hotspot(name, password):
    settings = _settings()
    entry = {}
    if name:
        entry["name"] = name
    if password:
        entry["password"] = password
    if entry:
        settings["hotspot"] = entry
    else:
        settings.pop("hotspot", None)
    if not _write_record(_load(), settings):
        raise OSError("wifi_manager: couldn't keep the hotspot's settings")


_captive_hotspot = None


def start_hotspot(*, captive=False):
    """Start the hotspot with the name and password `hotspot` gives.

    The station is left as it is.  On a chip that runs both at once (every
    ESP32 under MicroPython) it stays on its network, and the hotspot takes that
    network's channel; `hotspot_status` says whether it stayed.  On CircuitPython
    the station drops first, because a phone can't finish joining a
    password-protected hotspot while the station is joined; join again after
    `stop_hotspot`.

    Args:
        captive (bool): Offer the registered ``/setup`` page through captive
            DNS and HTTP redirects. Uses ``192.0.2.1`` on ESP32.

    Returns:
        str: The board's address on the hotspot. Plain hotspots usually use
        ``192.168.4.1``.

    Raises:
        ValueError: Captive mode needs a registered ``/setup`` route.
        RuntimeError: Captive mode cannot start while an access point is active.
    """
    global _captive_hotspot
    if not captive:
        info = hotspot()
        return _radio().start_ap(info["name"], info["password"])

    radio = _radio()
    if _captive_hotspot is not None or radio.ap_on():
        raise RuntimeError("an access point is already active")
    portal = _Setup(radio, None, 0, rescan=False)
    try:
        info = hotspot()
        ap_ip = portal._start_ap(info["name"], info["password"])
        portal._open_sockets(ap_ip, external=True)
    except BaseException:
        portal._close_hotspot()
        raise
    _captive_hotspot = portal
    return ap_ip


def stop_hotspot():
    """End the hotspot.  Every phone or computer on it drops."""
    global _captive_hotspot
    if _captive_hotspot is None:
        _radio().stop_ap()
    else:
        _captive_hotspot._close_hotspot()
        _captive_hotspot = None


def hotspot_status():
    """What the hotspot is doing now.

    Returns:
        dict: ``on`` (bool), ``address`` (the board's address on it, or
        None while it's off), ``joined`` (how many phones and computers are
        on it, or None where the firmware doesn't say) and ``station`` (the
        network the board itself is on, or None).
    """
    radio = _radio()
    on = radio.ap_on()
    return {
        "on": on,
        "address": radio.ap_address() if on else None,
        "joined": radio.ap_joined() if on else 0,
        "station": radio.ssid(),
    }


# ------------------------------------------------------------ known networks


def _from_settings():
    """The network in settings.toml, as a list of zero or one."""
    _warn_old_secrets()
    ssid = boarddev.env_get("CIRCUITPY_WIFI_SSID")
    if not ssid:
        return []
    password = boarddev.env_get("CIRCUITPY_WIFI_PASSWORD")
    return [{"ssid": str(ssid), "password": "" if password is None else str(password)}]


_secrets_warned = False
_secrets_faulted = False


def _secrets_path():
    """Where a secrets.py (or secrets.mpy) sits on the board's drive or in its
    lib folder, found by name, or None.  A desktop interpreter's own
    ``secrets`` module is never mistaken for it, since nothing here imports
    until a file is found."""
    drive = boarddev._drive()
    for folder in (drive, drive + "/lib"):
        for ext in (".py", ".mpy"):
            path = folder + "/secrets" + ext
            try:
                os.stat(path)
            except OSError:
                continue
            return path
    return None


def _warn_old_secrets():
    """Say once per boot that a secrets.py is there and how to move it."""
    global _secrets_warned
    if _secrets_warned:
        return
    path = _secrets_path()
    if path is None:
        return
    _secrets_warned = True
    boarddev.log(
        "wifi_manager",
        "%s is only read as a last resort, after settings.toml and the networks this board remembers, "
        "and a later release stops reading it. Run `mcuctl convert-secrets secrets.py` to move it into settings.toml: "
        "https://github.com/PyDevices/mcuctl/blob/main/docs/guides/connect-over-wifi.md#move-your-old-secrets-file" % path,
    )


def _complain(message):
    """Log a fault in the old file once per boot, since setup mode asks again every minute."""
    global _secrets_faulted
    if not _secrets_faulted:
        _secrets_faulted = True
        boarddev.log("wifi_manager", message)


def _from_secrets():
    """The last resort: the network in an old secrets.py, as a list of zero or
    one.  The file is found by name first and imported only then.  One that
    won't import, or has no ``WIFI_SSID``, is logged without its values."""
    path = _secrets_path()
    if path is None:
        return []
    _warn_old_secrets()
    try:
        s = __import__("secrets")
    except Exception as exc:
        # Not the exception itself: its message, or the source line it carries,
        # can hold the password, as with one typed without its quotes.
        _complain("%s failed to import: %s" % (path, _kind_and_line(exc)))
        return []
    table = getattr(s, "secrets", None)
    if not isinstance(table, dict):
        table = {}
    ssid = getattr(s, "WIFI_SSID", None) or getattr(s, "ssid", None) or table.get("ssid")
    password = getattr(s, "WIFI_PASSWORD", None) or getattr(s, "password", None) or table.get("password")
    if not ssid:
        _complain("%s has no WIFI_SSID, so it has no network to join" % path)
        return []
    return [{"ssid": ssid, "password": password or ""}]


def _kind_and_line(exc):
    """An exception's type and the file and line it came from, not its message."""
    import io

    out = io.StringIO()
    if hasattr(sys, "print_exception"):  # MicroPython and CircuitPython
        sys.print_exception(exc, out)
    else:
        import traceback

        traceback.print_exception(type(exc), exc, exc.__traceback__, file=out)
    where = ""
    for line in out.getvalue().split("\n"):
        parts = line.strip().split('"')
        if len(parts) == 3 and parts[0] == "File " and parts[2].startswith(", line "):
            number = parts[2][7:].split(",")[0].strip()
            if number.isdigit():
                where = " at %s, line %s" % (parts[1].replace("\\", "/").split("/")[-1], number)
    return type(exc).__name__ + where


def _known():
    """Every network we may join.  settings.toml wins over a remembered password."""
    nets = []
    seen = set()
    for n in _from_settings() + _load():
        if n["ssid"] not in seen:
            seen.add(n["ssid"])
            nets.append(n)
    return nets


def _remember(ssid, password, hidden=False):
    """Save a network that worked.  Writes flash only when something changed."""
    nets = _load()
    for n in nets:
        if n["ssid"] == ssid:
            if n.get("password") == password and bool(n.get("hidden")) == hidden:
                return True
            nets.remove(n)
            break
    entry = {"ssid": ssid, "password": password}
    if hidden:
        entry["hidden"] = True
    nets.insert(0, entry)
    return _save(nets)


def _record():
    """The saved list: a dict per network, and one ``{"settings": {...}}``
    entry, which has no ``ssid`` so that older versions pass over it."""
    try:
        raw = _store_read()
    except Exception as exc:
        boarddev.log("wifi_manager", "can't read saved networks.", exc)
        return []
    if not raw:
        return []
    try:
        entries = json.loads(raw.decode())
    except (ValueError, UnicodeError):
        boarddev.log("wifi_manager", "saved networks are unreadable; starting fresh")
        return []
    return entries if isinstance(entries, list) else []


def _load():
    return [n for n in _record() if isinstance(n, dict) and n.get("ssid")]


def _settings():
    for e in _record():
        if isinstance(e, dict) and isinstance(e.get("settings"), dict):
            return e["settings"]
    return {}


def _save(nets):
    return _write_record(nets, _settings())


def _write_record(nets, settings):
    nets = nets[:_MAX_NETWORKS]
    tail = [{"settings": settings}] if settings else []
    limit = _store_limit()
    dropped = 0
    while True:
        data = json.dumps(nets + tail).encode()
        if len(data) <= limit or not nets:
            break
        nets.pop()  # drop the oldest until it fits
        dropped += 1
    if dropped:
        boarddev.log(
            "wifi_manager",
            "dropped %d oldest network(s) to fit %d-byte storage limit." % (dropped, limit),
        )
    try:
        _store_write(data)
        return True
    except Exception as exc:
        boarddev.log("wifi_manager", "can't save networks.", exc)
        return False


def _store_kind():
    if _CP:
        try:
            import microcontroller

            if microcontroller.nvm is not None:
                return "nvm"
        except (ImportError, AttributeError):
            pass
        return "file"
    try:
        import esp32

        if hasattr(esp32, "NVS"):
            return "nvs"
    except ImportError:
        pass
    return "file"


def _store_limit():
    kind = _store_kind()
    if kind == "nvm":
        import microcontroller

        size = len(microcontroller.nvm)
        end = (1024 if size >= 2048 else size // 2) if NVM_OFFSET == 0 else size
        return max(0, end - NVM_OFFSET - len(_MAGIC) - 2)
    if kind == "nvs":
        return _NVS_MAX
    return 16384


def _store_read():
    kind = _store_kind()
    if kind == "nvm":
        import microcontroller

        nvm = microcontroller.nvm
        start = NVM_OFFSET + len(_MAGIC)
        if bytes(nvm[NVM_OFFSET:start]) != _MAGIC:
            return None
        n = nvm[start] | (nvm[start + 1] << 8)
        return bytes(nvm[start + 2 : start + 2 + n])
    if kind == "nvs":
        import esp32

        buf = bytearray(_NVS_MAX)
        try:
            n = esp32.NVS(_NVS_NAMESPACE).get_blob(_NVS_KEY, buf)
        except OSError:  # ESP_ERR_NVS_NOT_FOUND: nothing saved yet
            return None
        return bytes(buf[:n])
    try:
        with open(CACHE_FILE, "rb") as f:
            return f.read()
    except OSError as exc:
        if not exc.args or exc.args[0] not in (2, 44):  # ENOENT: nothing saved yet
            boarddev.log("wifi_manager", "can't read %s." % CACHE_FILE, exc, quiet=True)
        return None


def _store_write(data):
    kind = _store_kind()
    if kind == "nvm":
        import microcontroller

        nvm = microcontroller.nvm
        record = _MAGIC + bytes((len(data) & 0xFF, len(data) >> 8)) + data
        if len(data) > _store_limit():
            raise ValueError("nvm too small")
        nvm[NVM_OFFSET : NVM_OFFSET + len(record)] = record
    elif kind == "nvs":
        import esp32

        nvs = esp32.NVS(_NVS_NAMESPACE)
        nvs.set_blob(_NVS_KEY, data)
        nvs.commit()
    else:
        with open(CACHE_FILE, "wb") as f:
            f.write(data)


# --------------------------------------------------------------------- radio


# The channel each network was last joined on (CircuitPython), kept in RAM.
_channels = {}


def _radio():
    return _CPRadio() if _CP else _MPRadio()


def _set_hostname(radio, name):
    try:
        radio.set_hostname(name)
    except Exception as exc:
        boarddev.log("wifi_manager", "can't set hostname.", exc)


def _apply_power_save():
    """Put the radio in the power saving mode `power_save` gives."""
    try:
        import wifi

        on = power_save()
        # The same with Bluetooth running: ESP-IDF's coexistence gives Wi-Fi
        # and Bluetooth their own time slices, with power saving or without.
        mode = wifi.PowerManagement.MIN if on else wifi.PowerManagement.NONE
        if wifi.radio.power_management != mode:
            wifi.radio.power_management = mode
    except Exception as exc:
        boarddev.log("wifi_manager", "can't set power saving.", exc)


def _has_battery():
    """True when the board's ``battery`` role reads a fitted battery."""
    try:
        import board_peripherals
    except ImportError:
        return False
    if "battery" not in getattr(board_peripherals, "PERIPHERALS", ()):
        return False
    try:
        return board_peripherals.battery().voltage is not None
    except Exception as exc:
        boarddev.log("wifi_manager", "can't read the battery.", exc)
        return False


def _start_join(radio):
    """Begin joining the first known network and return without waiting."""
    known = _known() or _from_secrets()
    if not known:
        boarddev.log("wifi_manager", "no networks known yet")
        return
    n = known[0]
    boarddev.log("wifi_manager", "joining %s in the background" % n["ssid"])
    radio.start(n["ssid"], n.get("password", ""))


def _sync_time():
    """Set the clock from NTP.  Returns True when it worked."""
    try:
        import ntptime

        ntptime.settime()
        boarddev.log("wifi_manager", "ntp ok")
        return True
    except Exception as exc:
        boarddev.log("wifi_manager", "ntp failed.", exc)
        return False


def _join_known(radio, timeout, retry_s=None, deadline_s=None, carry_on=False):
    """Join the first known network that lets the board in, then, as a last
    resort, the one in an old secrets.py.  Returns the address, or None.

    ``secrets.py`` is imported only when ``settings.toml`` and the remembered
    networks have all failed, or there are none.  With *deadline_s* and a
    ``secrets.py`` on the board, the last resort keeps a share of the time,
    enough for one join (*timeout*, at most half of it), so it always gets its
    turn.  Without a ``secrets.py`` the known networks get all of it.  When
    nothing joins and *carry_on* is set, the network the first step would have
    carried on with goes on joining in the background, whether or not the old
    file could be used.
    """
    start = _ticks_ms()
    path = _secrets_path()
    known = _known()
    end = None if deadline_s is None else _ticks_add(start, int(deadline_s * 1000))
    if path is None:
        return _join_list(known, radio, timeout, retry_s, deadline_s, carry_on)
    held = {"order": known, "failed": ()}
    if known:
        first = None if deadline_s is None else max(deadline_s - min(timeout, deadline_s / 2), 0)
        ip = _join_list(known, radio, timeout, retry_s, first, carry_on, held)
        if ip:
            return ip
    last = _from_secrets()
    left = None if end is None else _left_ms(end) / 1000
    if last and (left is None or left > 0):
        boarddev.log("wifi_manager", "trying the network in %s" % path)
        ip = _join_list(last, radio, timeout, retry_s, left, False)
        if ip:
            return ip
    if not known and not last:
        boarddev.log("wifi_manager", "no networks known yet")
        return None
    return _gave_up(radio, held["order"] or last, end, carry_on, held["failed"])


def _join_list(known, radio, timeout, retry_s=None, deadline_s=None, carry_on=False, held=None):
    """Join the first of *known* that lets the board in.  Returns its
    address, or None.

    With *deadline_s*, everything here ends within that many seconds.  When
    it cuts the join short and *carry_on* is set, the strongest known
    network goes on joining in the background, where the radio can.

    An access point can refuse a board for minutes after the board reset
    without leaving the network: it still holds the old association, and
    esp32 reports the refusal as a wrong password.  So when a password that
    has joined a network before is turned away, the known networks are tried
    again after a wait that grows, for up to *retry_s* seconds
    (``REFUSED_RETRY_S``).  The waits leave the radio quiet, since joins
    that keep coming seem to make the refusal last longer.
    """
    if retry_s is None:
        retry_s = REFUSED_RETRY_S
    if not known:
        boarddev.log("wifi_manager", "no networks known yet")
        return None
    seen = None
    if len(known) > 1:
        # A scan only chooses among networks, and it holds the interpreter for
        # seconds, so one known network is joined without it.  A join finds a
        # hidden network or a missed one either way.
        try:
            seen = radio.scan()
        except Exception as exc:
            boarddev.log("wifi_manager", "scan failed.", exc)
    if seen is None:
        order = known
    else:
        # In range first, strongest first. Then the rest: a scan misses a weak
        # network about half the time, and a join searches harder than a scan.
        order = [n for n in known if n["ssid"] in seen]
        order.sort(key=lambda n: -seen[n["ssid"]])
        order += [n for n in known if n["ssid"] not in seen]
    proven = _proven()
    absent = set()
    failed = set()
    end = None if deadline_s is None else _ticks_add(_ticks_ms(), int(deadline_s * 1000))
    # Two rounds: on a weak link esp32 fails a join ("wrong password",
    # "network not found") that works a moment later.
    if held is not None:
        # The caller carries on from here, so this doesn't start a background join.
        held["order"], held["failed"] = order, failed
    ip, refused = _join_round(radio, order + order, timeout, seen, proven, absent, end, failed)
    if ip or _left_ms(end) <= 0 or not refused or retry_s <= 0:
        return ip or _finish(held, radio, order, end, carry_on, failed)
    t0 = _ticks_ms()
    wait = _RETRY_FIRST_S
    while _ticks_diff(_ticks_ms(), t0) + wait * 1000 <= retry_s * 1000 and wait * 1000 < _left_ms(end):
        boarddev.log("wifi_manager", "%s turned this board away; trying again in %d s" % (", ".join(refused), wait))
        _sleep_ms(wait * 1000)
        ip, refused = _join_round(radio, order, timeout, seen, proven, absent, end, failed)
        if ip or not refused:
            return ip or _finish(held, radio, order, end, carry_on, failed)
        wait = min(2 * wait, _RETRY_MAX_S)
    if _left_ms(end) > 0:
        boarddev.log(
            "wifi_manager",
            "%s still turned this board away. If its password changed, "
            "join it again with the new one" % ", ".join(refused),
        )
    return _finish(held, radio, order, end, carry_on, failed)


def _left_ms(end):
    """Milliseconds to *end*, or a day when there is no deadline."""
    return 86400000 if end is None else _ticks_diff(end, _ticks_ms())


def _finish(held, radio, order, end, carry_on, failed):
    """End of a join: hand the state to the caller that asked for it in *held*,
    or give up here."""
    if held is not None:
        return None
    return _gave_up(radio, order, end, carry_on, failed)


def _gave_up(radio, order, end, carry_on, failed=()):
    """After a join with a deadline (*end*) that found no network: with
    *carry_on*, a network goes on joining in the background, where the radio
    can.  That's the first of *order* the deadline left untried, or the first
    of *order* when every one of them has failed.  Returns None."""
    if end is None:
        return None
    if _left_ms(end) <= 0:
        boarddev.log("wifi_manager", "out of time without a network")
    start = getattr(radio, "start", None)
    if carry_on and start is not None and order:
        n = next((m for m in order if m["ssid"] not in failed), order[0])
        boarddev.log("wifi_manager", "joining %s in the background" % n["ssid"])
        start(n["ssid"], n.get("password", ""))
    return None


def _join_round(radio, order, timeout, seen, proven, absent, end=None, failed=None):
    """Try each network in *order* once, stopping at *end* (a ticks_ms
    value, or None for no deadline).  Returns the address, or None and the
    networks that refused a password they had taken before.  Each network
    that fails is added to *failed*, when given."""
    refused = []
    tried = set()
    for n in order:
        ssid = n["ssid"]
        if ssid in absent:
            continue
        left = _left_ms(end)
        if left <= 0:
            break
        wait_s = min(timeout, (left + 999) // 1000)
        if end is not None:
            # A network that turns the board away takes its whole timeout, so
            # each one not yet tried gets its share of what's left of the deadline.
            rest = len(set(m["ssid"] for m in order if m["ssid"] not in tried and m["ssid"] not in absent))
            if rest > 1:
                wait_s = min(wait_s, max(_SHARE_MIN_S, left // 1000 // rest))
        tried.add(ssid)
        password = n.get("password", "")
        known_good = (ssid, password) in proven
        ip, err = _attempt(radio, ssid, password, wait_s, seen, known_good)
        if ip:
            # A network from settings.toml lands in the cache here, which is
            # what lets its lines be deleted afterwards.
            _remember(ssid, password, bool(n.get("hidden")))
            return ip, []
        if failed is not None:
            failed.add(ssid)
        if getattr(radio, "absent", False):
            # CircuitPython searched every channel for it. The second round
            # would hold the interpreter for as long again to say the same.
            absent.add(ssid)
        elif known_good and err not in _NOT_FOUND and ssid not in refused:
            refused.append(ssid)
    return None, refused


def _proven():
    """``(ssid, password)`` for every network a join has worked with."""
    return {(n["ssid"], n.get("password", "")) for n in _load()}


def _join_one(radio, ssid, password, hidden, timeout, seen=None, private=False, known_good=False):
    if private:
        reason = radio.join(ssid, password, timeout)
        address = radio.ip() if reason is None else None
    else:
        address, reason = _attempt(radio, ssid, password, timeout, seen, known_good)
    if address:
        _remember(ssid, password, hidden)
    return address, reason


def _attempt(radio, ssid, password, timeout, seen=None, known_good=False):
    """One join.  Returns the address and None, or None and the reason."""
    rssi = seen.get(ssid) if seen else None
    boarddev.log("wifi_manager", "joining %s (%d dBm)" % (ssid, rssi) if rssi is not None else "joining %s" % ssid)
    err = radio.join(ssid, password, timeout)
    if err is None:
        ip = radio.ip()
        boarddev.log("wifi_manager", "connected to %s as %s" % (ssid, ip))
        return ip, None
    if known_good and err not in _NOT_FOUND:
        boarddev.log("wifi_manager", "%s - %s (this password has joined it before)" % (ssid, err))
    else:
        boarddev.log("wifi_manager", "%s - %s" % (ssid, err))
    return None, err


class _MPRadio:
    """MicroPython ``network.WLAN``: one STA and one AP interface."""

    # WLAN(STA_IF) is shared across radio instances, and status can still
    # report idle just after start() asks the driver to join.
    _background_join = False

    def __init__(self):
        import network

        self._net = network
        self.sta = network.WLAN(network.STA_IF)
        self.sta.active(True)
        self.ap = network.WLAN(network.AP_IF)

    def ip(self):
        # An address alone isn't a link: a static address set with ifconfig()
        # reads back before the station has associated and stays after a drop.
        try:
            linked = self.sta.isconnected()
        except Exception:
            linked = True  # a port without a usable isconnected(): the address is all we have
        if not linked:
            return None
        try:
            ip = self.sta.ifconfig()[0]
        except Exception:
            return None
        return ip if ip and ip != "0.0.0.0" else None

    def set_hostname(self, name):
        self._net.hostname(name)

    def make_default(self):
        """Have the station carry the board's traffic, where the firmware can choose.

        Firmware without ``ipconfig(default=...)`` routes by its own
        priorities, which already put the station first.
        """
        try:
            self.sta.ipconfig(default=True)
        except (AttributeError, TypeError, ValueError):
            pass

    def mac(self):
        return bytes(self.sta.config("mac"))

    def _records(self):
        # The esp32 port can't scan while the station is joining, and its
        # scan() then returns an empty list instead of raising. A join left
        # running in the background, as connect() with a deadline leaves one,
        # would hide every network, so it stops here: whoever scans is about
        # to choose a network anyway.
        if not self.ip():
            connecting = getattr(self._net, "STAT_CONNECTING", None)
            if _MPRadio._background_join or (connecting is not None and self.sta.status() == connecting):
                self._leave()
        return self.sta.scan()

    def scan(self):
        """``{ssid: best rssi}`` for every network in range."""
        best = {}
        for rec in self._records():
            try:
                ssid = rec[0].decode()
            except UnicodeError:
                continue
            if ssid and (ssid not in best or rec[3] > best[ssid]):
                best[ssid] = rec[3]
        return best

    def survey(self):
        """``{ssid: (best rssi, secured)}`` for every network in range."""
        best = {}
        for rec in self._records():
            try:
                ssid = rec[0].decode()
            except UnicodeError:
                continue
            if ssid and (ssid not in best or rec[3] > best[ssid][0]):
                best[ssid] = (rec[3], rec[4] != 0)
        return best

    def ssid(self):
        """The network the station is on, or None."""
        if not self.ip():
            return None
        try:
            return self.sta.config("ssid")
        except (OSError, ValueError):
            return self.sta.config("essid")

    def start(self, ssid, password):
        """Begin joining and return; ``ip()`` says when it has."""
        self._leave()
        self.sta.connect(ssid, password)
        _MPRadio._background_join = True

    def _leave(self, wait_ms=_LEAVE_MS):
        # Until the station has handled the disconnect, isconnected() and the
        # old address still read as a link, and a join that follows would
        # take them for the new network: a wrong password then passes.
        try:
            self.sta.disconnect()
        except OSError:
            return not self.ip()
        _MPRadio._background_join = False
        end = _ticks_add(_ticks_ms(), wait_ms)
        while True:
            try:
                if not self.sta.isconnected():
                    return True
            except Exception:
                return True
            left = _left_ms(end)
            if left <= 0:
                return False
            _sleep_ms(min(left, 50))

    def join(self, ssid, password, timeout):
        """None on success, else a short reason."""
        net = self._net
        # esp32 reports these while it retries, so they only end the wait
        # after a grace period.  15 and 204 are handshake timeouts, which is
        # how most WPA2 routers turn away a wrong password.  The first join
        # after a boot can sit in 202 for seconds and then connect, so the
        # status has to hold for _WRONG_HOLD_MS, not just show once.
        wrong = (getattr(net, "STAT_WRONG_PASSWORD", 202), 15, 204)
        no_ap = getattr(net, "STAT_NO_AP_FOUND", 201)
        t0 = _ticks_ms()
        budget = int(timeout * 1000)
        end = _ticks_add(t0, budget)
        if not self._leave(min(budget, _LEAVE_MS)):
            return "previous connection did not disconnect"
        reason = "timed out after %gs" % timeout
        if _left_ms(end) <= 0:
            return reason
        # `reconnects` stays at its default of 0, which in this port is retry
        # forever. -1 means give up after the first drop (network_wlan.c).
        self.sta.connect(ssid, password)
        wrong_at = None
        while _left_ms(end) > 0:
            if self.ip():
                return None
            if _ticks_diff(_ticks_ms(), t0) > 6000:
                st = self.sta.status()
                if st in wrong:
                    if wrong_at is None:
                        wrong_at = _ticks_ms()
                    if _ticks_diff(_ticks_ms(), wrong_at) >= _WRONG_HOLD_MS:
                        reason = "wrong password"
                        break
                else:
                    wrong_at = None
                if st == no_ap:
                    reason = "network not found"
                    break
            _sleep_ms(max(0, min(_left_ms(end), 200)))
        else:
            if wrong_at is not None:
                reason = "wrong password"
        try:
            self.sta.disconnect()
        except OSError:
            pass
        return reason

    def start_ap(self, ssid, password):
        self.ap.active(True)
        net = self._net
        auth = getattr(net, "AUTH_WPA2_PSK", None)
        if auth is None:
            auth = getattr(net.WLAN, "SEC_WPA2", 3)
        self.ap.config(essid=ssid, password=password, authmode=auth)
        return self.ap.ifconfig()[0]

    def stop_ap(self):
        self.ap.active(False)

    def ap_on(self):
        return bool(self.ap.active())

    def ap_address(self):
        return self.ap.ifconfig()[0]

    def ap_joined(self):
        try:
            return len(self.ap.status("stations"))
        except (OSError, ValueError, TypeError):
            return None  # a port whose AP doesn't list its stations


class _CPRadio:
    """CircuitPython ``wifi.radio``."""

    def __init__(self):
        import wifi

        self.r = wifi.radio
        self.r.enabled = True

    def ip(self):
        a = self.r.ipv4_address
        return str(a) if a else None

    def set_hostname(self, name):
        self.r.hostname = name

    def mac(self):
        return bytes(self.r.mac_address)

    def scan(self):
        best = {}
        found = self.r.start_scanning_networks()
        try:
            for n in found:
                if n.ssid and (n.ssid not in best or n.rssi > best[n.ssid]):
                    best[n.ssid] = n.rssi
        finally:
            self.r.stop_scanning_networks()
        return best

    def survey(self):
        import wifi

        best = {}
        try:
            for n in self.r.start_scanning_networks():
                if n.ssid and (n.ssid not in best or n.rssi > best[n.ssid][0]):
                    best[n.ssid] = (n.rssi, wifi.AuthMode.OPEN not in n.authmode)
        finally:
            self.r.stop_scanning_networks()
        return best

    def ssid(self):
        info = self.r.ap_info if self.ip() else None
        return info.ssid if info is not None else None

    def join(self, ssid, password, timeout):
        # A join with no channel scans all of them (about 5 s) before it
        # looks for the network; with the channel it last joined on, it
        # starts there and finds it in 1 to 3 s. The channel is a hint: the
        # radio still searches the others when the network isn't on it.
        self.absent = False
        try:
            # CircuitPython reuses a live link to this SSID without checking
            # the password. The credentials must work before we save them.
            if self.ip():
                self.r.stop_station()
            self.r.connect(ssid, password, channel=_channels.get(ssid, 0), timeout=timeout)
        except Exception as exc:  # ConnectionError carries the reason
            msg = str(exc) or type(exc).__name__
            self.absent = msg == "No network with that ssid"
            return msg
        if not self.ip():
            return "no address"
        info = self.r.ap_info
        if info is not None:
            _channels[ssid] = info.channel
        return None

    def start_ap(self, ssid, password):
        # A password-protected access point can't finish a phone's 4-way
        # handshake while the station is joined (the phone times out with
        # reason 15; an open one joins fine), so the station drops first.
        if self.ip():
            self.r.stop_station()
        self.r.start_ap(ssid, password)
        a = self.r.ipv4_address_ap
        return str(a) if a else "192.168.4.1"

    def stop_ap(self):
        self.r.stop_ap()

    def ap_on(self):
        return bool(self.r.ap_active)

    def ap_address(self):
        a = self.r.ipv4_address_ap
        return str(a) if a else None

    def ap_joined(self):
        stations = getattr(self.r, "stations_ap", None)
        return None if stations is None else len(stations)


# ---------------------------------------------------------------- setup mode


def _parse_wifi_qr(payload):
    """Read a Wi-Fi QR payload without exposing its credentials."""
    try:
        text = payload.decode("utf-8")
    except (UnicodeError, AttributeError):
        return None
    if not text.startswith("WIFI:"):
        return None
    body = text[5:]
    fields = {}
    field = ""
    escaped = False
    terminated = False
    for index, char in enumerate(body):
        if escaped:
            if char not in "\\;,:\"":
                return None
            field += char
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ";":
            if not field:
                terminated = index == len(body) - 1
                break
            if ":" not in field:
                return None
            key, value = field.split(":", 1)
            if key in fields:
                return None
            fields[key] = value
            field = ""
        else:
            field += char
    if not terminated or escaped or not fields.get("S"):
        return None
    ssid = fields["S"]
    kind = fields.get("T", "nopass")
    password = fields.get("P", "")
    hidden = fields.get("H", "false").lower()
    if kind not in ("WPA", "nopass") or hidden not in ("true", "false"):
        return None
    if (kind == "WPA" and not password) or (kind == "nopass" and password):
        return None
    if "\x00" in ssid or "\x00" in password or len(ssid.encode()) > 32 or len(password.encode()) > 64:
        return None
    return ssid, password, hidden == "true"


def _close_qr_decoder(decoder):
    if decoder is not None and hasattr(decoder, "deinit"):
        try:
            decoder.deinit()
        except Exception:
            pass


class _Setup:
    """The access point, the captive DNS, the setup page, and the screen."""

    def __init__(self, radio, display_drv, timeout, rescan, camera_qr=None):
        self.rescan = rescan  # rejoin a known network that comes into range
        self.radio = radio
        self.display_drv = display_drv
        self.timeout = timeout
        self.seen = {}
        self.message = ""
        self.pending = None
        self.joining_known = False
        self.dns = None
        self._socket_cleanup = []
        self._ap_started = False
        self._ap_config = None
        self.camera_qr = camera_qr

    def run(self):
        global _cancelled
        _cancelled = False
        radio = self.radio
        if _captive_hotspot is not None:
            stop_hotspot()  # Release the previous captive listener and subnet.
        try:
            self.seen = radio.scan()  # before the AP is up: a cleaner scan
        except Exception as exc:
            boarddev.log("wifi_manager", "scan failed.", exc)
        ap_name = AP_NAME or boarddev.name()
        ap_pass = "".join(_PW_CHARS[b % len(_PW_CHARS)] for b in _random_bytes(8))
        ui = decoder = None
        try:
            ap_ip = self._start_ap(ap_name, ap_pass)
            url = self._open_sockets(ap_ip)
            ui = _make_ui(self.display_drv)
            if self.camera_qr is not None:
                try:
                    import qrio

                    camera, width, height, policy = self.camera_qr
                    decoder = qrio.QRDecoder(width, height)
                except (ImportError, AttributeError, ValueError, TypeError, OSError, MemoryError):
                    boarddev.log("wifi_manager", "Camera QR scanning unavailable.")
            ui.show(ap_name, ap_pass, url)
            preview = None
            if decoder is not None and hasattr(ui, "camera_preview"):
                try:
                    preview = ui.camera_preview(self.display_drv, camera, width, height, policy, qrio)
                except Exception:
                    boarddev.log("wifi_manager", "Camera preview unavailable.")
            last_qr = None
            failed_qr = None
            from_qr = False
            last_scan = _ticks_ms()
            while not _cancelled:
                self._serve_dns(ap_ip)
                if not self.pending and self.rescan and _ticks_diff(_ticks_ms(), last_scan) > RESCAN_S * 1000:
                    ui.status("Looking for a known network...")
                    # No waits here: the setup page has to keep answering.
                    self.joining_known = True
                    try:
                        ip = _join_known(radio, self.timeout, retry_s=0)
                    finally:
                        self.joining_known = False
                    if ip:
                        ui.status("Connected  %s" % ip, ok=True)
                        _sleep_ms(2000)
                        return ip
                    try:
                        self.seen = radio.scan() or self.seen
                    except Exception as exc:
                        boarddev.log("wifi_manager", "scan failed.", exc, quiet=True)
                    ui.status(self.message or "Waiting for setup", error=bool(self.message))
                    last_scan = _ticks_ms()
                    if _cancelled:
                        break
                if decoder is not None and not self.pending and (
                    preview is not None or last_qr is None or _ticks_diff(_ticks_ms(), last_qr) >= 2000
                ):
                    try:
                        frame = camera.frame(20)
                        if frame is not None and preview is not None:
                            try:
                                preview(frame)
                            except Exception:
                                boarddev.log("wifi_manager", "Camera preview stopped.")
                                preview = None
                        if frame is not None and (last_qr is None or _ticks_diff(_ticks_ms(), last_qr) >= 2000):
                            last_qr = _ticks_ms()
                            for code in decoder.decode(frame, policy):
                                credentials = _parse_wifi_qr(code.payload)
                                if credentials and credentials != failed_qr:
                                    failed_qr = None
                                    ssid, password, hidden = credentials
                                    self.pending = (ssid, password, hidden or ssid not in self.seen)
                                    from_qr = True
                                    last_qr = _ticks_ms()
                                    break
                    except Exception:
                        boarddev.log("wifi_manager", "Camera QR scanning stopped.")
                        _close_qr_decoder(decoder)
                        decoder = None
                if self.pending:
                    ssid, password, hidden = self.pending
                    ui.status("Joining network...")
                    try:
                        ip, _ = _join_one(radio, ssid, password, hidden, self.timeout, self.seen, private=from_qr)
                    finally:
                        self.pending = None
                    if from_qr and not ip:
                        failed_qr = credentials
                    from_qr = False
                    if ip:
                        ui.status("Connected  %s" % ip, ok=True)
                        _sleep_ms(2000)
                        return ip
                    self.message = "Couldn't join. Check the password and try again."
                    ui.status(self.message, error=True)
                _sleep_ms(20)
            boarddev.log("wifi_manager", "setup cancelled")
            return None
        finally:
            _close_qr_decoder(decoder)
            self._close_hotspot()
            if ui is not None:
                ui.close()

    def _start_ap(self, name, password):
        radio = self.radio
        self._ap_started = True  # start_ap can fail after enabling the interface.
        ap_ip = radio.start_ap(name, password)
        # Android can skip its HTTP probe when DNS returns a private IP.
        # Use a documentation subnet for this isolated setup network.
        if _CP and sys.platform == "Espressif":
            from ipaddress import IPv4Address

            self._ap_config = (radio.r.ipv4_address_ap, radio.r.ipv4_subnet_ap, radio.r.ipv4_gateway_ap)
            addr = IPv4Address("192.0.2.1")
            radio.r.set_ipv4_address_ap(ipv4=addr, netmask=IPv4Address("255.255.255.0"), gateway=addr)
            ap_ip = radio.ap_address()
        elif not _CP and sys.platform == "esp32":
            self._ap_config = radio.ap.ifconfig()
            ap_ip = "192.0.2.1"
            radio.ap.ifconfig((ap_ip, "255.255.255.0", ap_ip, ap_ip))
        return ap_ip

    def _close_hotspot(self):
        try:
            self._close_sockets()
        finally:
            if self._ap_started:
                self._ap_started = False
                try:
                    self._stop_ap()
                except Exception as exc:
                    boarddev.log("wifi_manager", "stopping the setup access point failed.", exc, quiet=True)

    def _stop_ap(self):
        radio = self.radio
        try:
            radio.stop_ap()
        finally:
            if self._ap_config is not None:
                if _CP:
                    addr, mask, gateway = self._ap_config
                    radio.r.set_ipv4_address_ap(ipv4=addr, netmask=mask, gateway=gateway)
                else:
                    radio.ap.ifconfig(self._ap_config)
                self._ap_config = None

    def _open_sockets(self, ap_ip, external=False):
        import boardweb
        import netsockets

        web = boardweb.server()
        borrowed = False
        for route in web.routes if web is not None else ():
            if not external and route.path.startswith("/setup/"):
                handler = route.handler
                owner = route.title or getattr(handler, "__name__", type(handler).__name__)
                raise ValueError("Wi-Fi setup cannot start: %s is served by %s" % (route.path, owner))
            if route.path == "/setup":
                borrowed = True
        if external and not borrowed:
            raise ValueError("captive hotspot needs a registered /setup route")

        pool = netsockets.pool()
        self.dns = pool.socket(pool.AF_INET, pool.SOCK_DGRAM)
        self._socket_cleanup.append(self.dns.close)
        self.dns.bind(pool.getaddrinfo("0.0.0.0", 53)[0][-1])
        self.dns.setblocking(False)

        self.ap_prefix = ap_ip.rsplit(".", 1)[0] + "."
        created = web is None
        web = boardweb.start() if created else web
        if not borrowed:
            try:
                self._socket_cleanup.append(web.add("/setup", self._respond, max_body=2048).remove)
            except BaseException:
                if created:
                    web.close()
                raise
        self._portal_url = "http://%s%s/setup/" % (ap_ip, "" if web.port == 80 else ":%d" % web.port)
        self._socket_cleanup.append(web._temporary_captive(self._redirect if borrowed else self._respond))
        if external:
            from multimer import every

            timer = every(20, lambda timer: self._serve_dns(ap_ip), name="captive DNS")
            self._socket_cleanup.append(timer.deinit)
        if _CP:
            boarddev.log("wifi_manager", "Setup portal listening on port %d." % web.port)
        return self._portal_url

    def _redirect(self, req):
        req.redirect(self._portal_url, 302)

    def _close_sockets(self):
        while self._socket_cleanup:
            try:
                self._socket_cleanup.pop()()
            except Exception as exc:
                boarddev.log("wifi_manager", "captive setup cleanup failed.", exc, quiet=True)
        self.dns = None

    def _serve_dns(self, ap_ip):
        """Answer every name with the board, so phones open the setup page."""
        try:
            query, addr = _recvfrom(self.dns, 512)
        except OSError:
            return
        reply = _dns_reply(query, bytes(int(p) for p in ap_ip.split(".")))
        if reply:
            try:
                self.dns.sendto(reply, addr)
            except OSError as exc:
                boarddev.log("wifi_manager", "captive DNS reply failed.", exc, quiet=True)

    def _respond(self, req):
        no_store = {"Cache-Control": "no-store"}
        if req.method == "POST":
            action = req.path
            if action.startswith("/setup/"):
                action = req.subpath
            if action not in ("/join", "/forget", "/scan"):
                req.reply(status=404)
                return
            # On Unix MicroPython the peer is a raw IPv4 sockaddr.
            peer = req.peer
            if isinstance(peer, (bytes, bytearray)):
                host = ".".join(str(b) for b in peer[4:8])
            else:
                host = peer[0] if peer else ""
            # Only clients on the setup hotspot's /24 can change its networks.
            if not host.startswith(self.ap_prefix):
                req.reply(status=403)
                return
            if self.pending or self.joining_known:
                req.reply("A join is in progress. Try again when it finishes.", status=503)
                return
            try:
                form = req.form() if req.body else {}
            except UnicodeError:
                boarddev.log("wifi_manager", "page error: the request isn't valid UTF-8")
                req.reply(status=400)
                return
            ssid = form.get("ssid", "")
            if action == "/join":
                ssid = form.get("other", "").strip() or ssid
                if ssid:
                    req.reply(_page_trying(ssid), headers=no_store)
                    self.pending = (ssid, form.get("password", ""), ssid not in self.seen)
                    return
                self.message = "Pick a network first."
            elif action == "/forget":
                if ssid:
                    forget(ssid)
                    self.message = "Forgot %s." % ssid
            else:
                try:
                    self.seen = self.radio.scan() or self.seen
                except Exception as exc:
                    self.message = "Scan failed: %s" % exc
            req.redirect("/setup/")
            return
        # Give Android a sign-in URL on the board's own origin.
        if req.method == "GET" and req.path in ("/generate_204", "/gen_204"):
            self._redirect(req)
            return
        req.reply(_page_form(self.seen, networks(), self.message), headers=no_store)


def _random_bytes(n):
    try:
        import os

        return os.urandom(n)
    except (ImportError, AttributeError, NotImplementedError):
        import random

        return bytes(random.getrandbits(8) for _ in range(n))


def _recvfrom(sock, n):
    if hasattr(sock, "recvfrom"):
        return sock.recvfrom(n)
    buf = bytearray(n)
    k, addr = sock.recvfrom_into(buf)  # CircuitPython has only the _into forms
    return bytes(buf[:k]), addr


def _dns_reply(query, ip):
    if len(query) < 12:
        return None
    i = 12
    while i < len(query) and query[i]:
        i += query[i] + 1
    i += 5  # the name's zero byte, QTYPE, QCLASS
    if i > len(query):
        return None
    is_a = query[i - 4] == 0 and query[i - 3] == 1
    head = (
        query[:2]
        + b"\x81\x80\x00\x01"
        + (b"\x00\x01" if is_a else b"\x00\x00")
        + b"\x00\x00\x00\x00"
    )
    out = head + query[12:i]
    if is_a:
        out += b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04" + ip
    return out


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


_STYLE = (
    "<meta name=viewport content='width=device-width,initial-scale=1'>"
    "<style>body{font-family:sans-serif;max-width:28em;margin:1em auto;padding:0 1em}"
    "label{display:block;padding:.5em 0;border-bottom:1px solid #ddd}"
    "small{color:#888}input[type=text],input[type=password]{width:100%;font-size:1.1em;"
    "padding:.4em;box-sizing:border-box}button{font-size:1.1em;padding:.5em 1.2em;margin:.6em 0}"
    ".msg{color:#b00}.saved form{display:inline}</style>"
)


def _page_form(seen, saved, message):
    rows = []
    for ssid in sorted(seen, key=lambda s: -seen[s]):
        e = _esc(ssid)
        rows.append(
            '<label><input type=radio name=ssid value="%s"> %s <small>%d dBm%s</small></label>'
            % (e, e, seen[ssid], ", saved" if ssid in saved else "")
        )
    if not rows:
        rows.append("<p>No networks found. Press Rescan, or type the name below.</p>")
    forget_rows = "".join(
        '<li>%s <form method=post action=/setup/forget><input type=hidden name=ssid value="%s">'
        "<button>Forget</button></form></li>" % (_esc(s), _esc(s))
        for s in saved
    )
    return (
        "<!doctype html><html><head><title>Wi-Fi setup</title>%s</head><body>"
        "<h2>Wi-Fi setup</h2>%s"
        "<form method=post action=/setup/join>%s"
        "<label>Other (hidden network)<input type=text name=other autocapitalize=none></label>"
        "<label>Password<input type=password name=password id=pw autocapitalize=none></label>"
        "<label><input type=checkbox onclick=\"pw.type=this.checked?'text':'password'\"> Show password</label>"
        "<button>Join</button></form>"
        "<form method=post action=/setup/scan><button>Rescan</button></form>"
        "%s</body></html>"
        % (
            _STYLE,
            "<p class=msg>%s</p>" % _esc(message) if message else "",
            "".join(rows),
            "<div class=saved><h3>Saved networks</h3><ul>%s</ul></div>" % forget_rows
            if saved
            else "",
        )
    )


def _page_trying(ssid):
    return (
        "<!doctype html><html><head><title>Joining</title>%s</head><body>"
        "<h2>Joining %s</h2>"
        "<p>Watch the board's screen or REPL. If it works, the board's own network goes away "
        "and your phone goes back to its usual Wi-Fi.</p>"
        "<p>If it doesn't, the board's network comes back. Reopen this page to see why "
        "and try again.</p></body></html>" % (_STYLE, _esc(ssid))
    )


# -------------------------------------------------------------------- screens


def _board_display():
    try:
        import board_config
    except ImportError:
        return None
    except Exception as exc:
        boarddev.log("wifi_manager", "board_config failed.", exc)
        return None
    return getattr(board_config, "display_drv", None)


def _make_ui(display_drv):
    """LVGL when it is compiled in, else pygraphics on display_drv, else the REPL."""
    try:
        return _LvUI()
    except ImportError:
        pass
    except Exception as exc:
        boarddev.log("wifi_manager", "LVGL screen unavailable.", exc)
    if display_drv is not None:
        try:
            return _GfxUI(display_drv)
        except ImportError:
            pass
        except Exception as exc:
            boarddev.log("wifi_manager", "screen unavailable.", exc)
    return _ReplUI()


def _wifi_qr(ap_name, ap_pass):
    for char in '\\;,:"':
        ap_name = ap_name.replace(char, "\\" + char)
    return "WIFI:T:WPA;S:%s;P:%s;;" % (ap_name, ap_pass)


def _qr_matrix(miniqr, payload):
    qr = miniqr.QRCode(error_correct=miniqr.L)
    qr.add_data(payload.encode())
    qr.make()
    return qr.matrix


def _print_qr(matrix):
    # Pack two module rows into each terminal row with Unicode half blocks.
    blank = " " * (matrix.width + 8)
    print("\x1b[30;107m" + (blank + "\n") * 2, end="")
    for row in range(0, matrix.width, 2):
        line = []
        for col in range(matrix.width):
            top = bool(matrix[col, row])
            bottom = row + 1 < matrix.width and matrix[col, row + 1]
            line.append(" ▀▄█"[top + 2 * bool(bottom)])
        print("    " + "".join(line) + "    ")
    print((blank + "\n") * 2 + "\x1b[0m", end="")


class _ReplUI:
    qr_hint = False  # True when a QR code would show if adafruit_miniqr were installed

    def show(self, ap_name, ap_pass, url):
        self._show_instructions(ap_name, ap_pass, url)
        try:
            import adafruit_miniqr
        except ImportError:
            print("  For QR codes at the REPL, install adafruit_miniqr:")
            print("    " + _MINIQR_INSTALL)
            return
        for label, payload in (("Join Wi-Fi", _wifi_qr(ap_name, ap_pass)), ("Open setup", url)):
            print(label)
            _print_qr(_qr_matrix(adafruit_miniqr, payload))

    def _show_instructions(self, ap_name, ap_pass, url):
        print()
        print("wifi_manager: setup mode. To pick a network:")
        print("  1. Join Wi-Fi  %s  password  %s" % (ap_name, ap_pass))
        print("  2. Open %s if the setup page doesn't open by itself" % url)
        print("  3. Pick your network and type its password")
        if self.qr_hint:
            print("  For a QR code on the screen, install adafruit_miniqr:")
            print("    " + _MINIQR_INSTALL)
        print()

    def status(self, text, ok=False, error=False):
        boarddev.log("wifi_manager", text)

    def close(self):
        pass


def _encode(rgb, depth):
    r, g, b = rgb
    if depth == 16:
        return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
    if depth >= 24:
        return (r << 16) | (g << 8) | b
    if depth == 8:
        return (r & 0xE0) | ((g & 0xE0) >> 3) | (b >> 6)
    lum = (r * 77 + g * 151 + b * 28) >> 8
    if depth == 4:
        return lum >> 4
    if depth == 2:
        return lum >> 6
    return 1 if lum > 0x7F else 0


def _wrap(text, cols):
    """Greedy word wrap; words longer than a line are split."""
    cols = max(1, cols)
    out = []
    line = ""
    for word in text.split(" "):
        while len(word) > cols:
            if line:
                out.append(line)
                line = ""
            out.append(word[:cols])
            word = word[cols:]
        if not line:
            line = word
        elif len(line) + 1 + len(word) <= cols:
            line += " " + word
        else:
            out.append(line)
            line = word
    out.append(line)
    return out


class _GfxUI(_ReplUI):
    """pygraphics text, scaled to the panel, drawn straight onto display_drv."""

    _COLS = 22  # characters a line should hold before the scale steps down

    def __init__(self, display_drv):
        import pygraphics

        self.pg = pygraphics
        self.d = display_drv
        self.W = display_drv.width
        self.H = display_drv.height
        depth = getattr(display_drv, "color_depth", None) or 16
        self.fmt = {
            1: pygraphics.MONO_HMSB,
            2: pygraphics.GS2_HMSB,
            4: pygraphics.GS4_HMSB,
            8: pygraphics.GS8,
            16: pygraphics.RGB565,
            24: pygraphics.RGB888,
        }[depth]
        self.depth = depth
        self.bg = _encode((0, 0, 0), depth)
        self.fg = _encode((255, 255, 255), depth)
        self.accent = _encode((85, 255, 255), depth)
        self.muted = _encode((170, 170, 170), depth)
        self.good = _encode((85, 255, 85), depth)
        self.bad = _encode((255, 85, 85), depth)
        try:
            import adafruit_miniqr

            self.miniqr = adafruit_miniqr
        except ImportError:
            self.miniqr = None
            self.qr_hint = True
        self._strip = None
        self._strip_key = None

    def show(self, ap_name, ap_pass, url):
        self._show_instructions(ap_name, ap_pass, url)
        W, H = self.W, self.H
        pad = max(4, min(W, H) // 40)
        matrix = self._qr_matrix(_wifi_qr(ap_name, ap_pass))
        if matrix is not None:
            if W >= H:
                side = min(H - 2 * pad, W * 45 // 100)
                qr_box = (pad, (H - side) // 2, side)
                tx, ty, tw, th = side + 2 * pad, pad, W - side - 3 * pad, H - 2 * pad
            else:
                side = min(W - 2 * pad, H * 45 // 100)
                qr_box = ((W - side) // 2, H - side - pad, side)
                tx, ty, tw, th = pad, pad, W - 2 * pad, H - side - 3 * pad
        else:
            qr_box = None
            tx, ty, tw, th = pad, pad, W - 2 * pad, H - 2 * pad

        lines = [
            ("Wi-Fi setup", self.accent),
            ("", 0),
            ("1. Join Wi-Fi", self.fg),
            ("   " + ap_name, self.accent),
            ("   password " + ap_pass, self.accent),
            ("2. Open " + url, self.fg),
            ("3. Pick your network", self.fg),
        ]
        hint = "For a QR code: " + _MINIQR_INSTALL if self.qr_hint else ""
        # Rows: the lines, a blank, two of status, and the hint at half scale.
        rows = len(lines) + 3 + (2 if hint else 0)
        scale = max(1, min(tw // (8 * self._COLS), th // (18 * rows)))
        cols = tw // (8 * scale)

        self.d.fill_rect(0, 0, W, H, self.bg)
        y = ty
        lh = 18 * scale
        for text, color in lines:
            for part in _wrap(text, cols) if text else [""]:
                if part:
                    self._text(tx, y, tw, part, color, scale)
                y += lh
        y += lh // 2
        self._status_box = (tx, y, tw, 2 * lh, scale, cols)
        y += 2 * lh
        if hint:
            hs = max(1, scale // 2)
            for part in _wrap(hint, tw // (8 * hs)):
                if y + 16 * hs > H:
                    break
                self._text(tx, y, tw, part, self.muted, hs)
                y += 18 * hs
        if qr_box is not None:
            self._draw_qr(matrix, *qr_box)
        self._present()

    def status(self, text, ok=False, error=False):
        super().status(text, ok, error)
        x, y, w, h, scale, cols = self._status_box
        self.d.fill_rect(x, y, w, h, self.bg)
        color = self.good if ok else self.bad if error else self.muted
        for i, part in enumerate(_wrap(text, cols)[:2]):
            self._text(x, y + i * 18 * scale, w, part, color, scale)
        self._present()

    def close(self):
        self.d.fill_rect(0, 0, self.W, self.H, self.bg)
        self._present()
        self._strip = None

    def _present(self):
        show = getattr(self.d, "show", None)
        if show is not None:
            try:
                show()
            except Exception as exc:
                boarddev.log("wifi_manager", "display refresh failed.", exc, quiet=True)

    def _text(self, x, y, w, text, color, scale):
        """One opaque line: composed in a strip, sent in one blit."""
        h = 16 * scale
        key = (w, h)
        try:
            if self._strip_key != key:
                self._strip = None
                buf = bytearray((w * self.depth + 7) // 8 * h)
                self._strip = (buf, self.pg.FrameBuffer(buf, w, h, self.fmt))
                self._strip_key = key
            buf, fb = self._strip
            fb.fill(self.bg)
            fb.text16(text, 0, 0, color, scale)
            self.d.blit_rect(buf, x, y, w, h)
        except MemoryError:
            # Not enough RAM for a strip: draw glyph pixels straight on the panel.
            self._strip = self._strip_key = None
            self.d.fill_rect(x, y, w, h, self.bg)
            self.pg.text16(self.d, text, x, y, color, scale)

    def _qr_matrix(self, payload):
        if self.miniqr is None:
            return None
        try:
            return _qr_matrix(self.miniqr, payload)
        except Exception as exc:
            boarddev.log("wifi_manager", "QR code failed.", exc)
            return None

    def _draw_qr(self, matrix, x, y, side):
        border = 2
        n = matrix.width
        module = side // (n + 2 * border)
        if module < 1:
            return
        full = module * (n + 2 * border)
        x += (side - full) // 2
        y += (side - full) // 2
        light = _encode((255, 255, 255), self.depth)
        dark = _encode((0, 0, 0), self.depth)
        self.d.fill_rect(x, y, full, full, light)
        ox = x + border * module
        oy = y + border * module
        for row in range(n):
            col = 0
            while col < n:
                if matrix[col, row]:
                    start = col
                    while col < n and matrix[col, row]:
                        col += 1
                    self.d.fill_rect(
                        ox + start * module,
                        oy + row * module,
                        (col - start) * module,
                        module,
                        dark,
                    )
                else:
                    col += 1


class _LvUI(_ReplUI):
    """The same page in LVGL, with lv.qrcode."""

    def __init__(self):
        from appdev import lvgl
        lvgl.start()  # wires LVGL to board_config's display
        import lvgl as lv

        self.lv = lv
        self.prev = lv.screen_active()
        self.W = self.prev.get_width()
        self.H = self.prev.get_height()
        self.scr = None
        self.status_lbl = None

    def _font(self, target):
        for size in (48, 40, 36, 32, 28, 24, 22, 20, 18, 16, 14, 12):
            if size <= target:
                font = getattr(self.lv, "font_montserrat_%d" % size, None)
                if font is not None:
                    return font
        return None

    def _label(self, parent, text, color, font, width):
        lv = self.lv
        lbl = lv.label(parent)
        lbl.set_width(width)
        lm = getattr(lv.label, "LONG_MODE", None)
        mode = getattr(lm, "WRAP", None) if lm is not None else None
        if mode is not None:
            lbl.set_long_mode(mode)
        lbl.set_style_text_color(lv.color_hex(color), 0)
        if font is not None:
            lbl.set_style_text_font(font, 0)
        lbl.set_text(text)
        return lbl

    def show(self, ap_name, ap_pass, url):
        self._show_instructions(ap_name, ap_pass, url)
        lv = self.lv
        W, H = self.W, self.H
        pad = max(4, min(W, H) // 40)
        scr = lv.obj()
        scr.set_style_bg_color(lv.color_hex(0x000000), 0)
        flag = getattr(getattr(lv.obj, "FLAG", None), "SCROLLABLE", None)
        if flag is not None and hasattr(scr, "remove_flag"):
            scr.remove_flag(flag)
        has_qr = getattr(lv, "qrcode", None) is not None
        if has_qr and W >= H:
            side = min(H - 2 * pad, W * 45 // 100)
            qx, qy = pad, (H - side) // 2
            tx, ty, tw, th = side + 2 * pad, pad, W - side - 3 * pad, H - 2 * pad
        elif has_qr:
            side = min(W - 2 * pad, H * 45 // 100)
            qx, qy = (W - side) // 2, H - side - pad
            tx, ty, tw, th = pad, pad, W - 2 * pad, H - side - 3 * pad
        else:
            tx, ty, tw, th = pad, pad, W - 2 * pad, H - 2 * pad
        # Ten text rows should fit the column; montserrat line height ~1.2x size.
        font = self._font(min(th // 12, tw // 14))
        text = "1. Join Wi-Fi\n    %s\n    password  %s\n2. Open %s\n3. Pick your network" % (
            ap_name,
            ap_pass,
            url,
        )
        title = self._label(scr, "Wi-Fi setup", 0x55FFFF, font, tw)
        title.set_pos(tx, ty)
        body = self._label(scr, text, 0xFFFFFF, font, tw)
        body.align_to(title, lv.ALIGN.OUT_BOTTOM_LEFT, 0, pad)
        self.status_lbl = self._label(scr, "", 0xAAAAAA, font, tw)
        self.status_lbl.align_to(body, lv.ALIGN.OUT_BOTTOM_LEFT, 0, 2 * pad)
        if has_qr:
            try:
                border = max(2, side // 16)
                qr = lv.qrcode(scr)
                qr.set_size(side - 2 * border)
                qr.set_dark_color(lv.color_hex(0x000000))
                qr.set_light_color(lv.color_hex(0xFFFFFF))
                qr.set_style_border_color(lv.color_hex(0xFFFFFF), 0)
                qr.set_style_border_width(border, 0)
                data = _wifi_qr(ap_name, ap_pass).encode()
                qr.update(data, len(data))
                qr.set_pos(qx, qy)
                self.setup_qr = qr
            except Exception as exc:
                boarddev.log("wifi_manager", "lv.qrcode failed.", exc)
        lv.screen_load(scr)
        self.scr = scr
        self._refresh()

    def camera_preview(self, display, camera, width, height, policy, qrio):
        # The P4 framebuffer and pixel accelerator consume the same RGB565
        # frame as the decoder. A frame-only camera still scans without this.
        if display is None or policy != qrio.PixelPolicy.RGB565:
            return None
        import pixelops

        buffers = display.framebuffers()
        if not buffers:
            return None
        if len(buffers) < 4 or buffers[3] != display.width * 2:
            return None
        lv = self.lv
        pad = max(4, min(self.W, self.H) // 40)
        box_w = self.W * 45 // 100 - 2 * pad
        box_h = self.H - 150 - 2 * pad
        w = min(box_w, box_h * width // height) & ~1
        h = min(box_h, w * height // width) & ~1
        if w < 32 or h < 32:
            return None
        x, y = pad, pad
        # Replace the setup QR with the viewfinder; the phone can still use
        # the setup network and address printed on the other side.
        qr = getattr(self, "setup_qr", None)
        if qr is not None:
            qr.delete()
        self.setup_qr = None
        controls_y = y + h + 8
        for i, (name, caption) in enumerate((("flip", "Flip"), ("mirror", "Mirror"))):
            method = getattr(camera, name, None)
            if not callable(method):
                continue
            try:
                current = method()
                if current is None:
                    continue
            except Exception:
                continue
            button = lv.button(self.scr)
            button.set_size(100, 40)
            button.set_pos(x + i * 110, controls_y)
            label = lv.label(button)
            label.set_text("%s: %s" % (caption, "On" if current else "Off"))
            label.center()
            def toggle(event, method=method, label=label, caption=caption):
                try:
                    value = not method()
                    method(value)
                    label.set_text("%s: %s" % (caption, "On" if value else "Off"))
                except Exception:
                    pass
            button.add_event_cb(toggle, lv.EVENT.CLICKED, None)
        exposure = getattr(camera, "exposure", None)
        if callable(exposure):
            try:
                level = exposure()
                if level is not None:
                    label = self._label(self.scr, "Brightness", 0xFFFFFF, self._font(16), box_w)
                    label.set_pos(x, controls_y + 45)
                    slider = lv.slider(self.scr)
                    slider.set_size(min(box_w, 220), 15)
                    slider.set_pos(x, controls_y + 70)
                    slider.set_range(0, 100)
                    slider.set_value(int(level), 0)
                    def bright(event):
                        try:
                            exposure(slider.get_value())
                        except Exception:
                            pass
                    slider.add_event_cb(bright, lv.EVENT.VALUE_CHANGED, None)
            except Exception:
                pass
        self._refresh()

        def draw(frame):
            buffers = display.framebuffers()
            if not buffers or buffers[3] != display.width * 2:
                raise ValueError("Camera preview needs a packed framebuffer")
            fb = memoryview(buffers[0])
            pixelops.srm(frame, width, height, fb, display.width, display.height,
                         x=x, y=y, w=w, h=h, approx=True)
            if not display.flush_rect(x, y, w, h):
                display.show()
        return draw

    def status(self, text, ok=False, error=False):
        super().status(text, ok, error)
        if self.status_lbl is None:
            return
        color = 0x55FF55 if ok else 0xFF5555 if error else 0xAAAAAA
        try:
            self.status_lbl.set_style_text_color(self.lv.color_hex(color), 0)
            self.status_lbl.set_text(text)
        except Exception as exc:
            boarddev.log("wifi_manager", "LVGL status update failed.", exc, quiet=True)
            self.status_lbl = None  # deleted by an app switch: the REPL still gets it
            return
        self._refresh()

    def close(self):
        if self.scr is not None:
            # Give the screen back only if it is still ours: an app switch
            # while setup waited loads another, and may delete both.
            try:
                if self.lv.screen_active() == self.scr:
                    self.lv.screen_load(self.prev)
                self.scr.delete()
            except Exception as exc:
                boarddev.log("wifi_manager", "closing the LVGL setup screen failed.", exc, quiet=True)
            self.scr = self.status_lbl = None

    def _refresh(self):
        # Paint now: a CircuitPython join blocks in C and no timer runs meanwhile.
        try:
            self.lv.refr_now(None)
        except Exception as exc:
            boarddev.log("wifi_manager", "LVGL display refresh failed.", exc, quiet=True)
        _sleep_ms(10)
