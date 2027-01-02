# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Install an OmniPython package with one line, and everything it needs.

    import omip
    omip.install("bledev")
    omip.search("display")

That joins Wi-Fi first if the board is offline and has `wifi_manager`. Then it
looks for the package on the OmniPython index and then on micropython-lib, and
brings what it needs from both. On
CircuitPython it looks on a copy of Adafruit's library bundle between the two,
so `omip.install("adafruit_display_text")` works as `circup` would. It takes
the arguments of `mip.install`, and works on MicroPython, CircuitPython, desktop
Python and Pyodide in a browser. To get this one file onto a stock MicroPython board:

    import mip
    mip.install("github:PyDevices/omnipython/lib/omip.py")

A package names what it needs from micropython-lib under `upstream` in its JSON,
beside `deps`. `mip` and `mpremote` ignore that key, so they behave as they
always have: `mip` takes every file of a package from the one index it was given.
A `package.json` that stock `mip` reads from GitHub lists such a name under both,
so `mip` installs it, and omip on CircuitPython still skips it.
What a package needs from Adafruit's bundle on CircuitPython goes under
`circuitpython`, and only omip on CircuitPython reads it. What only MicroPython
should get, such as a driver built on `machine`, goes under `micropython`, in
the form `deps` takes, and only omip on MicroPython reads that.

A board config for CircuitPython is named for the MicroPython one with `cp-` in
front. On CircuitPython, `omip.install("qualia_tl040hds20")` installs
`cp-qualia_tl040hds20`, and stops with an error when there's no CircuitPython
config for that board, rather than install one that needs `machine`. On
MicroPython a `cp-` config stops the install the same way.

Packages from the OmniPython index come as compiled `.mpy` files, as `mip`
gives them: in the board's bytecode version on MicroPython, and on
CircuitPython 10 and 11 on a channel for its major version, since
CircuitPython's `.mpy` files are its own. `mpy=False` takes `.py` instead.

A package that is the pure-Python stand-in for a module some firmware has built in, as
pygraphics is for its C module, names that module under `stands_in_for`. `omip` skips it
on a firmware that has the module, since the firmware's copy would win the import
anyway, and installs it everywhere else. Named with `force=True`, it's installed regardless.

A package with a native module, as pygraphics has, carries one build of it for
each architecture and object representation under `native_v2` in its compiled
channel's JSON. On MicroPython omip installs a matching build in place of the
Python files and says so. An ARM board
takes a build for an older ARM architecture when there's none for its own, as
MicroPython loads it. With no build that fits, it installs the Python files and
says that instead. A package that is only a native module stops the install
when none fits, and is skipped, with a message, when another package needs it.

A package that isn't a library names its own folder under `target`, as an app
does with `"target": "apps/home"`. That folder sits beside the one libraries go
in, so it's `/apps/home` on a board whose libraries are in `/lib`, and what the
package needs still goes in `/lib`. Given a target that isn't a `lib` folder,
such as `/flash`, the package's folder goes inside it, `/flash/apps/home`, and
what it needs goes in `/flash/lib`.

`omnipython-stock` supplies packages for stock MicroPython and CircuitPython
firmware. When its installed files satisfy a dependency such as `omnipython`,
omip uses that copy. To request the indexed `omnipython` package explicitly,
use `omip.install("omnipython", force=True)`. This forces the named package
only. A dependency can still use a copy supplied by stock or frozen firmware.

omip keeps a record of what it installed, so a program can say which version a
board has and `uninstall` knows which files to take away. Each package gets a
small text file in the library folder's `.omip-installed` folder, named for the
package: its version on the first line, then the path of each file, one a line.
A firmware that freezes packages carries the same answer in a frozen
`firmware_info` module, so `versions()` tells which OmniPython a board runs
whether it came in the firmware or from an install:

    omip.versions().get("omnipython")

`outdated` lists the packages that have a newer release, finals only unless
asked for pre-releases, and `update` installs them, downloading every file
before it puts any in place::

    omip.update(*[p[0] for p in omip.outdated() if not p[3]])

On CircuitPython, `install` and `update` take the console off the board's
built-in screen, where drawing each line they print can take longer than the
download. The lines still reach the serial console. To put it back on the screen::

    board.DISPLAY.root_group = displayio.CIRCUITPYTHON_TERMINAL
"""

import builtins
import gc
import json
import os
import sys
import time

INDEX = "https://lib.omnipython.org"
# Adafruit's CircuitPython library bundle, refreshed from its releases, with a
# folder of .mpy files for each CircuitPython major version.
ADAFRUIT = "https://lib.omnipython.org/adafruit"
UPSTREAM = "https://micropython.org/pi/v2"
# A CircuitPython board config is named for its MicroPython one with this in front.
_CP_PREFIX = "cp-"
# What makes a package a board's: its config, or its peripherals alone, as a
# board package that several display configs build on has.
_BOARD_CONFIG_FILES = ("board_config.py", "board_config.mpy", "board_peripherals.py", "board_peripherals.mpy")
# The errnos a write gets when the drive is full.
_ENOSPC = 28
_EACCES = 13
# Fewer bytes free than this, and a refused write means the drive is full.
_NO_ROOM = 4096
# Seconds a connection may stay silent before a download gives up.
TIMEOUT = 30
# Tries for each request: a Wi-Fi link that stalls once usually answers the next time.
TRIES = 5
# Bytes a second a download must keep up, measured over TIMEOUT seconds. A
# weak link that trickles data never goes silent for long enough to time out,
# so this is what ends it.
MIN_RATE = 512
# The folder in each library folder that holds a record of each package omip installed there.
RECORDS = ".omip-installed"
# The note an install leaves in its library folder while it puts staged copies
# in place: a reset part way through, and the next run finishes the job.
_SWAP = ".omip-swap"

_MP = sys.implementation.name == "micropython"
_CP = sys.implementation.name == "circuitpython"
# CircuitPython's .mpy files change with its major version, so Adafruit's bundle
# has a channel for each major, and so does the OmniPython index.
_CP_CHANNEL = "%d.x" % sys.implementation.version[0] if _CP else None
# The CircuitPython majors the OmniPython index has compiled .mpy files for. Any
# other major takes .py from it.
CP_MPY_MAJORS = (10, 11)
# MicroPython's native architectures, by the number sys.implementation._mpy carries.
_ARCHS = ("", "x86", "x64", "armv6", "armv6m", "armv7m", "armv7em", "armv7emsp", "armv7emdp", "xtensa", "xtensawin", "rv32imc", "rv64imc")
# Where a board that carries its modules in a ROMFS image has them on `sys.path`.
_ROMFS = ("/rom", "/rom/lib")
_STOCK_ROMFS_MARKER = ".omip-stock-romfs"
_URL_PREFIXES = ("http://", "https://", "codeberg:", "github:", "gitlab:")
_HOSTS = {
    "codeberg:": "codeberg.org/api/v1/repos/{}/{}/raw/{p}?ref={}",
    "github:": "raw.githubusercontent.com/{}/{}/{}/{p}",
    "gitlab:": "gitlab.com/{}/{}/-/raw/{}/{p}",
}
_READ_ONLY = (
    "%s is read-only, usually because a computer has the CIRCUITPY drive mounted. Either put "
    'import storage; storage.remount("/", False) in boot.py and restart (the '
    "computer can't write to the drive then), or install from the computer with "
    "circup or mcuctl."
)


# Getting a URL. Each returns the HTTP status and hands the body to write().
# When it's given size, each calls it with the body's length, or -1 when the
# server doesn't say, before the first byte of a 200 reply is written.

if _MP:

    def _get(url, write, size=None):
        try:
            import requests
        except ImportError:
            raise OSError("This firmware has no network libraries: install from a computer with mcuctl")
        response = requests.get(url, timeout=TIMEOUT)
        try:
            if response.status_code == 200:
                left = -1  # -1: read until the server closes
                for key, value in (getattr(response, "headers", None) or {}).items():
                    if key.lower() == "content-length":
                        left = int(value)
                if size:
                    size(left)
                # In pieces, so an index larger than the free heap can still be searched.
                while left:
                    chunk = response.raw.read(512)
                    if not chunk:
                        break
                    write(chunk)
                    left -= len(chunk)
                if left > 0:
                    raise OSError("connection closed with %d bytes to come" % left)
            return response.status_code
        finally:
            response.close()

elif _CP:

    _pool = None

    def _header(head, name):
        for line in head.split(b"\r\n")[1:]:
            key, _, value = line.partition(b":")
            if key.strip().lower() == name:
                return value.strip().decode()
        return None

    def _get(url, write, size=None, hops=4):
        # CircuitPython's core has sockets and TLS but no HTTP client, and a
        # single file can't lean on adafruit_requests.
        global _pool
        try:
            import socketpool
            import ssl
            import wifi
        except ImportError:
            raise OSError("This board has no Wi-Fi: install from a computer with circup or mcuctl")
        if _pool is None:
            _pool = socketpool.SocketPool(wifi.radio)
        scheme, _, rest = url.partition("://")
        netloc, _, path = rest.partition("/")
        host, _, port = netloc.partition(":")
        port = int(port) if port else (443 if scheme == "https" else 80)
        raw = sock = _pool.socket(_pool.AF_INET, _pool.SOCK_STREAM)
        try:
            sock.settimeout(TIMEOUT)
            if scheme == "https":
                sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
            sock.connect((host, port))
            # HTTP/1.0, so the body can't come chunked.
            sock.send(("GET /%s HTTP/1.0\r\nHost: %s\r\nConnection: close\r\n\r\n" % (path, netloc)).encode())
            buf = bytearray(512)
            view = memoryview(buf)
            head = b""
            while b"\r\n\r\n" not in head:
                n = sock.recv_into(buf)
                if not n:
                    raise OSError("connection closed in the HTTP headers")
                head += bytes(view[:n])
            head, body = head.split(b"\r\n\r\n", 1)
            status = int(head.split(b" ", 2)[1])
            location = _header(head, b"location")
            if status in (301, 302, 303, 307, 308) and location and hops:
                sock.close()
                if not location.startswith("http"):
                    location = "%s://%s%s" % (scheme, netloc, location)
                return _get(location, write, size, hops - 1)
            if status != 200:
                return status
            length = _header(head, b"content-length")
            left = int(length) if length else -1  # -1: read until the server closes
            if size:
                size(left)
            while left:
                if not body:
                    n = sock.recv_into(buf)
                    if not n:
                        break
                    body = bytes(view[:n])
                write(body)
                left -= len(body)
                body = b""
            if left > 0:
                raise OSError("connection closed with %d bytes to come" % left)
            return status
        finally:
            sock.close()
            # A TLS socket whose handshake failed counts itself closed without
            # closing the socket under it, which would hold a socket till the next gc.
            raw.close()

elif sys.platform == "emscripten":

    def _get(url, write, size=None):
        # A page in the browser has no sockets, so Pyodide asks the browser.
        # A synchronous request only hands back text: asking for it as
        # x-user-defined gives one character per byte, with the byte in the
        # character's low eight bits.
        from js import XMLHttpRequest

        request = XMLHttpRequest.new()
        request.open("GET", url, False)
        request.overrideMimeType("text/plain; charset=x-user-defined")
        request.send(None)
        if not request.status:
            raise OSError("the browser refused the request (offline, or the server doesn't allow this page)")
        if request.status == 200:
            body = request.responseText.encode("utf-16-le")[::2]
            if size:
                size(len(body))
            write(body)
        return request.status

else:

    # The Python inside an Android app finds no CA store, so every https request
    # fails to verify. Android keeps its CA certificates in a folder, one file each.
    _ANDROID_CACERTS = "/system/etc/security/cacerts"
    _android_context = None

    def _context():
        """An SSL context trusting Android's CA folder, or None where Python already finds its own."""
        global _android_context
        import ssl

        paths = ssl.get_default_verify_paths()
        if (paths.cafile and os.path.isfile(paths.cafile)) or (paths.capath and os.path.isdir(paths.capath)):
            return None
        if not os.path.isdir(_ANDROID_CACERTS):
            return None
        if _android_context is None:
            context = ssl.create_default_context()
            for name in os.listdir(_ANDROID_CACERTS):
                try:
                    context.load_verify_locations(cafile=os.path.join(_ANDROID_CACERTS, name))
                except (ssl.SSLError, OSError):
                    pass
            _android_context = context
        return _android_context

    def _get(url, write, size=None):
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen

        try:
            # Some hosts refuse urllib's own user agent.
            with urlopen(Request(url, headers={"User-Agent": "omip"}), timeout=TIMEOUT, context=_context()) as response:
                if size:
                    length = response.headers.get("Content-Length")
                    size(int(length) if length else -1)
                while True:
                    chunk = response.read(4096)
                    if not chunk:
                        return response.status
                    write(chunk)
        except HTTPError as exc:
            return exc.code


def _request(url, write, size=None):
    """`_get`, with a failed connection's error naming the URL it was getting.

    An error from write or size, such as a full drive, comes through as it
    was raised, so the caller can tell it from a network error.
    """
    ours = []
    pace = [_now_ms(), 0]

    def guard(call):
        def guarded(arg):
            try:
                call(arg)
            except OSError as exc:
                ours.append(exc)
                raise

        return guarded

    def paced(chunk):
        pace[1] += len(chunk)
        seconds = _seconds_since(pace[0])
        if seconds >= TIMEOUT:
            if pace[1] < MIN_RATE * seconds:
                raise OSError("the link is too slow: %d bytes came in %d seconds" % (pace[1], seconds))
            pace[0] = _now_ms()
            pace[1] = 0
        put(chunk)

    put = guard(write)
    try:
        return _get(url, paced, size and guard(size))
    except OSError as exc:
        if ours:
            raise ours[0]
        # ETIMEDOUT is 110 on Linux and 116 in lwIP; CPython says "timed out".
        if (exc.args and exc.args[0] in (110, 116)) or "timed out" in str(exc):
            raise OSError("Couldn't get %s: nothing came for %d seconds" % (url, TIMEOUT))
        raise OSError("Couldn't get %s: %s" % (url, exc))


def _now_ms():
    if hasattr(time, "ticks_ms"):
        return time.ticks_ms()
    return int(time.monotonic() * 1000)


def _seconds_since(start):
    """Seconds since a `_now_ms` reading, across ticks_ms wrapping round."""
    if hasattr(time, "ticks_diff"):
        return time.ticks_diff(time.ticks_ms(), start) / 1000
    return (_now_ms() - start) / 1000


def _read_json(url):
    """The JSON at url, or None when it isn't there."""
    tries = TRIES
    while True:
        parts = []
        try:
            status = _request(url, parts.append)
            break
        except OSError as exc:
            tries -= 1
            if tries <= 0:
                raise
            print("Trying again (%s)" % exc)
    if status == 404:
        return None
    if status != 200:
        raise OSError("HTTP %d from %s" % (status, url))
    return json.loads(b"".join(parts))


def _is_url(spec):
    return spec.startswith(_URL_PREFIXES)


def _repository(url):
    """The `github:owner/repo` a forge URL is in, or None for any other URL."""
    for host in _HOSTS:
        if url.startswith(host):
            return host + "/".join(url[len(host) :].split("/")[:2])
    return None


def _rewrite_url(url, version):
    for host, form in _HOSTS.items():
        if url.startswith(host):
            parts = url[len(host) :].split("/")
            return "https://" + form.format(parts[0], parts[1], version or "HEAD", p="/".join(parts[2:]))
    return url


def _ref(plan, url, own, version):
    """The branch or tag to fetch url at.

    A version given for a package applies to its own repository only, so a file
    it lists from another repository comes from that one's default branch. Once
    a package has set the version of its repository, everything else from there
    takes it too, so an install from a branch stays on that branch throughout.
    """
    repository = _repository(url)
    if repository in plan.refs:
        return plan.refs[repository]
    # A package from an index or a plain web address has no repository of its
    # own to tell apart, so its version goes where it always went.
    return version if own is None or repository == own else None


class _Plan:
    """What a walk found: every file to fetch, and the package each one is for."""

    def __init__(self, channel, target, force, url_base=None):
        self.channel = channel
        self.target = target
        # Where libraries go: the target, unless the package asked for names
        # its own folder and the target isn't a library folder (see _walk).
        self.libs = target
        # Firmware and native files are overridden only for the package named.
        self.force = force
        self.forced = []
        self.url_base = url_base
        self.seen = []
        self.missing_features = set()
        # {repository: version}: the version the first package from each one asked for.
        self.refs = {}
        # [spec, index, version, folder, installed version]: the package asked
        # for, and each one that names its own folder; folder is None for the target.
        self.roots = []
        # (target path, index or URL, short hash or None, root, the package it's for)
        self.files = []
        # Packages with their own payload, or a deliberately empty one.
        self.records = []
        self.empty = []
        self.umbrella_move = False
        # (package, its version, the package it needs, the oldest version that will do)
        self.needs = []
        # {dependency: (owner, exact version)} for a release installed as a set.
        self.pins = {}
        # {package: (version, index)} for each package the walk read from an index.
        self.versions = {}
        # The packages the firmware has frozen in, whole or in part, where that copy runs.
        self.frozen = []
        # Versions of built-in modules whose Python stand-ins were skipped, by package.
        self.builtins = {}
        # The packages an update was asked for, and whether what they need stays off pre-releases.
        self.chosen = ()
        self.finals = False
        # {index: {package: newest final}} for the packages whose latest is a pre-release, read once per index.
        self.final_releases = {}

    def folder(self, root):
        """The folder root's files land in."""
        return root[3] or self.libs


def _beside(target, folder):
    """Where a package's own folder is.

    Beside a target named `lib`, inside any other target, and as written when
    it's absolute.
    """
    if folder.startswith("/"):
        return folder.rstrip("/")
    folder = folder.strip("/")
    head, slash, last = target.rpartition("/")
    # "/lib" gives "/apps/home", "/flash/lib" gives "/flash/apps/home", "lib" gives "apps/home".
    if last == "lib":
        return head + slash + folder
    # "/flash" gives "/flash/apps/home" and "/" gives "/apps/home": the package
    # stays on the drive it was sent to.
    return target.rstrip("/") + "/" + folder


def _libs_for_app(target):
    """The library folder for what an app needs, given the target it was sent to.

    A target named `lib` is one; any other holds one, so `/flash` gives
    `/flash/lib` and `/` gives `/lib`, where the app's `/flash/apps/...` or
    `/apps/...` finds them on the path.
    """
    if target.rpartition("/")[2] == "lib":
        return target
    return target.rstrip("/") + "/lib"


def _module_names(paths):
    """The modules a package's files would be imported as, leaving out those inside another of them."""
    names = []
    for path in paths:
        stem, dot, ext = path.rpartition(".")
        if not dot or ext not in ("py", "mpy"):
            continue
        if stem.endswith("/__init__"):
            stem = stem[: -len("/__init__")]
        names.append(stem.replace("/", "."))
    return [n for n in names if not any(n.startswith(other + ".") for other in names)]


def _in_firmware(name, versions=None):
    """Whether module name is "frozen" into this firmware, "built-in", or not there (None).

    Records a built-in module's version in versions when supplied.
    Imports it from the firmware alone, then forgets it. A module in the firmware's
    ROMFS image counts as frozen, since it comes ahead of a copy in the library folder too.
    The module stops at its first import statement, so a board_config that builds a
    display when imported doesn't build one here.
    """
    before = dict(sys.modules)
    path = sys.path[:]
    firmware = _firmware_paths(path)
    origins = firmware
    if not (_MP or _CP) and ".frozen" in firmware:
        # A desktop interpreter resolves a filesystem stand-in for .frozen to an absolute path.
        origins = firmware + [_in(os.getcwd(), ".frozen")]
    parts = name.split(".")
    names = [".".join(parts[:i]) for i in range(1, len(parts) + 1)]
    real_import = builtins.__import__
    at_swap = None
    cached = {}
    disk = False
    inspecting = False

    def origin(modname, module=None, namespace=None):
        nonlocal inspecting
        was_inspecting = inspecting
        inspecting = True
        try:
            if namespace is None:
                namespace = _module_namespace(module)
            # A relative filename on a cached module can come from the current folder.
            restricted = modname in names and (modname not in cached or sys.modules.get(modname) is not cached[modname])
            return _firmware_origin(modname, namespace.get("__file__"), namespace.get("__path__"), origins, restricted)
        finally:
            inspecting = was_inspecting

    def from_disk():
        nonlocal inspecting
        inspecting = True
        try:
            return disk or any(origin(key, sys.modules.get(key)) is False for key in names)
        finally:
            inspecting = False

    def under_cached_disk_package(key):
        parent = key.rpartition(".")[0]
        while parent and parent not in at_swap:
            parent = parent.rpartition(".")[0]
        return parent and origin(parent, sys.modules.get(parent)) is False

    def stop_at_first_import(module, globals=None, locals=None, fromlist=(), level=0):
        nonlocal disk
        if not inspecting and globals is not None:
            caller = globals.get("__name__")
            if caller in names:
                if origin(caller, namespace=globals) is False:
                    disk = True
                if caller == name and not from_disk():
                    raise _Found
        return real_import(module, globals, locals, fromlist, level)

    try:
        sys.path[:] = firmware
        at_swap = set(sys.modules)
        # A copy already imported, or a parent package, may have come from the filesystem.
        for key in names:
            if key in before:
                sys.modules.pop(key, None)
        cached.update((key, sys.modules.get(key)) for key in names if key in sys.modules)
        disk = from_disk()
        try:
            builtins.__import__ = stop_at_first_import
        except (AttributeError, TypeError):
            # A firmware that can't override builtins imports the module whole, as before.
            pass
        module = real_import(name)
        if from_disk() or origin(names[0], module) is False:
            return None
        for part, key in zip(parts[1:], names[1:]):
            module = sys.modules.get(key) or _module_namespace(module).get(part)
            if module is None or origin(key, module) is False:
                return None
        if origin(name, module) is True:
            return "frozen"
        if versions is not None:
            version = _module_namespace(module).get("__version__", "")
            versions[name] = version if isinstance(version, str) else ""
        return "built-in"
    except _Found:
        return "frozen"
    except ImportError as exc:
        if from_disk():
            return None
        message = str(exc)
        if "named " not in message:
            return None
        missing = message.rpartition("named ")[2].strip("'\"")
        # A missing dependency means the firmware module was found.
        return None if missing == name or name.startswith(missing + ".") else "frozen"
    except Exception:
        return None if from_disk() else "frozen"
    finally:
        try:
            _restore_import(real_import)
            if at_swap is not None:
                # A cached filesystem package can still load children via its own path.
                for key in list(sys.modules):
                    if key not in at_swap and not under_cached_disk_package(key):
                        sys.modules.pop(key, None)
            for key in names:
                if key in before:
                    sys.modules[key] = before[key]
        finally:
            sys.path[:] = path


_HAS_MODULE_DICT = hasattr(sys, "__dict__")


def _module_namespace(module):
    """Read a module's stored attributes without invoking its lazy imports."""
    if _HAS_MODULE_DICT and type(module) is type(sys):
        return module.__dict__
    # A class can also stand in for a built-in when probing on the desktop.
    if type(module) is type:
        return module.__dict__
    return {}


def _firmware_origin(name, filename, package_path, firmware, restricted=False):
    """True for firmware paths, False for other files, and None without a source path."""
    if package_path:
        paths = (package_path,) if isinstance(package_path, str) else package_path
        return any(p.startswith(root + "/") for p in paths for root in firmware)
    if isinstance(filename, str):
        if any(filename.startswith(root + "/") for root in firmware):
            return True
        # The embedded importers omit the .frozen prefix from a module's __file__.
        if (_MP or _CP) and ".frozen" in firmware:
            stem = name.replace(".", "/")
            if filename in (stem + ".py", stem + ".mpy"):
                parent = name.rpartition(".")[0]
                parent_path = _module_namespace(sys.modules.get(parent)).get("__path__")
                if parent_path:
                    return _firmware_origin(parent, None, parent_path, firmware)
                return restricted
        return False
    return None


class _Found(BaseException):
    """Raised inside a module `_in_firmware` found, to stop it running.

    A BaseException, so a module's own `except Exception` doesn't catch it.
    """


def _restore_import(real_import):
    """Put `__import__` back as it was before `_in_firmware` replaced it."""
    try:
        # MicroPython and CircuitPython drop the override and fall back to their own.
        del builtins.__import__
    except (AttributeError, KeyError, TypeError):
        pass
    if getattr(builtins, "__import__", None) is not real_import:
        builtins.__import__ = real_import


def _firmware_paths(paths=None):
    """The entries of paths (by default `sys.path`) that hold what the firmware carries: `.frozen` and the ROMFS folders."""
    return [p for p in (sys.path if paths is None else paths) if p == ".frozen" or p in _ROMFS]


def _ahead_of_frozen(folder, firmware=None):
    """Whether a module in folder would be imported ahead of a frozen or ROMFS one."""
    firmware = _firmware_paths() if firmware is None else firmware
    if not firmware:
        return True
    names = [folder]
    # The folder a board starts in, its root on most, is on the path as "".
    try:
        if os.getcwd() == folder:
            names.append("")
    except (AttributeError, OSError):
        pass
    frozen = min(sys.path.index(p) for p in firmware)
    return any(name in sys.path and sys.path.index(name) < frozen for name in names)


def _forced(plan, spec):
    """Whether `install` was told force=True for spec: the package named, and nothing it needs."""
    return plan.force and spec in plan.forced


def _frozen_wins(plan, spec):
    """Whether a frozen module would run ahead of a copy of spec in the target folder."""
    return not _forced(plan, spec) and not _ahead_of_frozen(plan.libs)


def _how_to_replace():
    """What to do to run a newer copy of a frozen module, said as advice."""
    try:
        here = os.getcwd()
    except (AttributeError, OSError):
        here = "/"
    for folder in (here, "/"):
        if _ahead_of_frozen(folder):
            return 'To run a newer copy, install it again with target="%s", which comes ahead of the frozen one' % folder
    return "To run a newer copy, rebuild the firmware with it"


def _left_out():
    """The modules a firmware left out of a package it froze, on purpose, to save flash.

    A build that freezes only part of a package names the rest in a frozen
    `_omip_left_out` module, and those count as there: installing them would
    fill the filesystem the build made room in.
    """
    path = sys.path[:]
    sys.path[:] = [".frozen"]
    try:
        import _omip_left_out

        return tuple(_omip_left_out.MODULES)
    except ImportError:
        return ()
    finally:
        sys.path[:] = path
        sys.modules.pop("_omip_left_out", None)


def _in_modules(path, names):
    """Whether the file at path belongs to one of the modules named."""
    stem, dot, ext = path.rpartition(".")
    dotted = (stem if dot and ext in ("py", "mpy") else path).replace("/", ".")
    return any(dotted == name or dotted.startswith(name + ".") for name in names)


def _frozen_part(plan, spec, paths):
    """What of a package not to install, as (modules, whole).

    The modules are the ones the firmware has frozen in, where they would win,
    and the ones it left out on purpose. whole is True when that is all of them,
    and the package is skipped. A package the firmware froze an older copy of,
    without a module added since, gets that module alone.
    """
    names = _module_names(paths)
    if not names or not _frozen_wins(plan, spec):
        return [], False
    found = [_in_firmware(name) for name in names]
    # A module the firmware has built in counts when the rest is frozen: CircuitPython's own
    # wifi, say, beside a frozen library. Built in alone doesn't, as a package may extend one.
    if "frozen" not in found:
        # SSDP can bring the umbrella's server even when neither is frozen.
        if spec == "omnipython-web" and "httpserver" in names and "httpserver" in _left_out():
            return ["httpserver"], False
        return [], False
    left_out = _left_out()
    missing = [n for n, f in zip(names, found) if f is None and n.split(".")[0] not in left_out]
    if not missing:
        print("Skipping %s: it's frozen into this firmware, and that copy runs ahead of one in %s." % (spec, plan.libs))
        print(_how_to_replace())
        return names, True
    print("Installing only %s of %s: the firmware has the rest frozen in." % (", ".join(missing), spec))
    return [n for n, f in zip(names, found) if f == "frozen" or (f is None and n not in missing)], False


def _skip_stand_in(plan, spec, module):
    """Whether spec is the Python stand-in for module, and the firmware has module already.

    A package names the module it stands in for when it exists for boards that lack that
    module: pygraphics' pure-Python package beside the firmware's C one. A built-in module
    always wins the import, so the copy would only take up flash.
    """
    if not module or _forced(plan, spec):
        return False
    versions = {}
    found = _in_firmware(module, versions)
    if found is None or (found == "frozen" and not _frozen_wins(plan, spec)):
        return False
    if found == "built-in":
        plan.builtins[spec] = versions[module]
    else:
        plan.frozen.append(spec)
    print("Skipping %s: it stands in for %s, which this firmware has %s." % (spec, module, found))
    return True


def _native_here():
    """(.mpy version, architecture number) of native code this MicroPython loads, as ("6.3", 10)."""
    mpy = getattr(sys.implementation, "_mpy", 0) if _MP else 0
    return "%d.%d" % (mpy & 0xFF, (mpy >> 8) & 3), (mpy >> 10) & 0x2F


def _object_repr_from_ids(small, qstrs):
    """Recognize stock MicroPython object tags, or return None."""
    if len(qstrs) != 2 or qstrs[0] == qstrs[1]:
        return None
    first, second = qstrs
    if small == (1, 3, 5):
        if first & 7 == second & 7 == 2:
            return "A"
        if first & 15 == second & 15 == 6 and ((first | second) >> 23) & 511 == 0:
            return "C"
    elif small == (1, 5, 9):
        if first & 7 == second & 7 == 3:
            return "B"
    else:
        try:
            tag = 1 << 48
            if small == (tag | 1, tag | 3, tag | 5):
                if first >> 48 == second >> 48 == 2 and first & second & 1:
                    return "D"
        except OverflowError:
            pass
    return None


def _object_repr():
    """Probe object tags on a stock MicroPython 1.29 or later; None elsewhere.

    The tags (id() of small integers and qstrs) say which representation the
    build uses, so a release needs no entry of its own. sys.version reads
    "3.4.0; MicroPython v1.30.0 on ...": after its "; ", the banner has to
    name the same release as sys.implementation.version, which leaves out
    forks and older releases.
    """
    if not _MP:
        return None
    try:
        version = sys.implementation.version
        if len(version) != 4 or version[0] != 1 or version[1] < 29:
            return None
        stem = "MicroPython v%d.%d.%d" % tuple(version[:3])
        text = sys.version.split("; ", 1)[-1]
        if text.startswith(stem) and text[len(stem):len(stem) + 1] in (" ", "-"):
            return _object_repr_from_ids((id(0), id(1), id(2)), (id("__name__"), id("__main__")))
    except (AttributeError, NameError, TypeError, ValueError, OverflowError):
        pass
    return None


def _pick_native(spec, native, hashes, urls, needed):
    """The files to install of a package that has native builds: the build that fits here, or its Python files.

    native is {".mpy version": {"architecture": {"representation": hashes}}}.
    needed says another package needs spec: one with no build that fits and
    no Python is then skipped, as what needs it works without it.
    """
    version, arch = _native_here()
    # RP2350 ARM and single-precision MIMXRT switched from softfp to hard-float
    # in 7dea2c1e and 7f2441933, first released in v1.30.0. The .mpy flags stayed the same.
    if arch == 7 and sys.platform in ("rp2", "mimxrt") and sys.implementation.version < (1, 30):
        arch = 4
    builds = native.get(version) or {}
    representation = _object_repr()
    # ARM loads native code built for armv6m up to its own architecture.
    for n in range(arch, 3, -1) if 4 <= arch <= 8 else (arch,):
        if representation and n and n < len(_ARCHS) and representation in builds.get(_ARCHS[n], {}):
            print("Selected %s native, built for %s (.mpy %s)" % (spec, _ARCHS[n], version))
            return builds[_ARCHS[n]][representation], ()
    if _MP:
        object_tag = ("object representation %s" % representation
                      if representation else "object representation unknown")
        here = "this MicroPython (%s, .mpy %s, %s)" % (
            _ARCHS[arch] if 0 < arch < len(_ARCHS) else "no native code", version, object_tag)
    else:
        here = "CircuitPython"
    if hashes or urls:
        print("No native %s for %s: installing the Python one" % (spec, here))
        return hashes, urls
    if needed:
        print("Skipping %s: no native build for %s, and it has no Python version" % (spec, here))
        return (), ()
    built = sorted("%s (.mpy %s, object representation %s)" % (arch, version, tag)
                   for version, builds in native.items()
                   for arch, representations in builds.items()
                   for tag in representations)
    available = "Verified builds: %s" % ", ".join(built) if built else "No verified native builds are listed"
    raise OSError("No native %s for %s, and it has no Python version. %s." % (spec, here, available))


_UMBRELLA_MODULES = (
    "avmp4mux", "backends", "boardssdp", "httpserver", "inputevents",
    "keycodes", "netsockets", "orientation",
)
_UMBRELLA_ALIASES = ("omnipython-core", "omnipython-mp4mux", "omnipython-web")

# The complete index packages carried by omnipython-stock.
_STOCK = dict.fromkeys(
    ("omnipython", "alarm", "appdev", "boarddev", "multimer", "wifi_manager", "canio") + _UMBRELLA_ALIASES,
    "omnipython-stock",
)


def _has_umbrella(paths):
    names = _module_names(path.rpartition("/")[2] for path in paths)
    return all(name in names for name in _UMBRELLA_MODULES)


def _stock_record(plan, spec):
    """Find a stock substitute that carries the package's current imports."""
    stock = _STOCK.get(spec)
    if not stock or _forced(plan, spec):
        return None
    record = _read_record(_record_path(plan.libs, stock))
    if spec in (("omnipython",) + _UMBRELLA_ALIASES) and record is not None and not _has_umbrella(record[1]):
        return None
    return record


def _has_httpserver(record):
    """Whether the stock copy carries the current server module."""
    return any(path.rpartition("/")[2] in ("httpserver.py", "httpserver.mpy") for path in record[1])


def _skip_for_stock(plan, spec):
    """Whether spec is met by the stock package for it, installed in the library folder."""
    if _stock_record(plan, spec) is None:
        return False
    print("Skipping %s: %s is installed in %s and stands in for it. force=True installs it anyway." % (spec, _STOCK[spec], plan.libs))
    return True


def _romfs_copy(spec, version, target):
    """The version and folder of a ROMFS package that would run ahead of target."""
    if "/" in spec or _is_url(spec):
        return None
    for folder in _firmware_paths():
        if folder in _ROMFS and not _ahead_of_frozen(target, [folder]):
            record = _read_record(_record_path(folder, spec))
            if record is not None and version in (None, "latest", record[0]):
                if spec == "omnipython-web" and _exists(_in(folder, _STOCK_ROMFS_MARKER)) and not _has_httpserver(record):
                    continue
                return record[0], folder
    return None


def _look_up(plan, spec, version, indexes):
    """spec's package JSON and the index it's on, the first of indexes that has it.

    Returns (None, None) when none has it, and (False, None) when it's frozen
    into the firmware and the index that lists its files didn't answer.
    """
    for index in indexes:
        channel = _CP_CHANNEL if index == ADAFRUIT and _CP else plan.channel
        try:
            body = _read_json("%s/package/%s/%s/%s.json" % (index, channel, spec, version or "latest"))
        except OSError:
            # A module the firmware has frozen in stays skipped when the host with
            # its list of files can't be reached. Reached, the list says whether
            # the firmware has all of it.
            if index != UPSTREAM or not _frozen_wins(plan, spec) or _in_firmware(spec) != "frozen":
                raise
            print("Skipping %s: it's frozen into this firmware, and %s didn't answer." % (spec, index))
            print(_how_to_replace())
            return False, None
        if body is not None:
            return body, index
    return None, None


def _is_board_config(body):
    """Whether a package JSON is a board's: it installs `board_config` or `board_peripherals`.

    A compiled channel lists them as `.mpy` files.
    """
    for path, _ in body.get("hashes", ()):
        if path in _BOARD_CONFIG_FILES:
            return True
    for path, _ in body.get("urls", ()):
        if path in _BOARD_CONFIG_FILES:
            return True
    return False


def _board_config_for_here(plan, spec, version, indexes, body):
    """The (name, JSON, index) of the CircuitPython board config to install for spec, or None.

    A CircuitPython config is named for its MicroPython one with `cp-` in front.
    On CircuitPython a board's plain name brings its `cp-` config, and when the
    plain name is only a MicroPython config, with no CircuitPython one to take
    its place, the install stops rather than put on a config that imports
    `machine`. On MicroPython a `cp-` config stops the install the same way.
    body is spec's JSON, or None when no index has spec.
    """
    if _MP and spec.startswith(_CP_PREFIX) and body is not None and _is_board_config(body):
        raise OSError(
            "%s is a board config for CircuitPython. On MicroPython, install %s" % (spec, spec[len(_CP_PREFIX) :])
        )
    if not _CP or spec.startswith(_CP_PREFIX) or (body is not None and not _is_board_config(body)):
        return None
    twin = _CP_PREFIX + spec
    found, where = _look_up(plan, twin, version, indexes)
    if found:
        if body is not None:
            print("Installing %s, the CircuitPython config for %s" % (twin, spec))
        return twin, found, where
    if body is None:
        return None
    named = "%s@%s" % (twin, version) if version else twin
    message = "%s is a board config for MicroPython, and there's no CircuitPython one, %s, on %s" % (
        spec,
        named,
        ", ".join(indexes),
    )
    raise OSError(message + _missing_hint(plan, twin, version, indexes))


def _missing_hint(plan, spec, version, indexes):
    """Suggest an untested board config or a prefixed app offered by the index."""
    if INDEX not in indexes:
        return ""
    for index, name in ((INDEX + "/untested", spec), (INDEX, "app-" + spec)):
        try:
            found, _ = _look_up(plan, name, version, (index,))
        except OSError:
            break
        if found:
            named = "%s@%s" % (name, version) if version else name
            if index == INDEX:
                return ". Try omip.install(%r)" % named
            return ". It's on the index of configs not yet tested on a board: omip.install(%r, index=%r)" % (named, index)
    return ""


# Where a pre-release sorts among the releases of one version: 0.8.3.dev4 < 0.8.3a1 < 0.8.3b1 < 0.8.3rc1 < 0.8.3.
_PRE = (("rc", 3), ("a", 1), ("b", 2))


def _version_key(text):
    """A key that sorts versions as Python packaging does, for the forms a release takes.

    Those are 0.8.3, 0.8.3.dev4, 0.8.3rc1 (or a1, b1) and 0.8.3.post1.

    Raises:
        ValueError: text isn't a version in one of those forms.
    """
    release = []
    pre = None
    post = -1
    dev = None
    for part in text.split("."):
        if part.startswith("dev") and part[3:].isdigit() and release:
            dev = int(part[3:])
            continue
        if part.startswith("post") and part[4:].isdigit() and release:
            post = int(part[4:])
            continue
        digits = 0
        while digits < len(part) and part[digits].isdigit():
            digits += 1
        if not digits or pre is not None or post >= 0 or dev is not None:
            raise ValueError("Not a version: %r" % text)
        release.append(int(part[:digits]))
        tail = part[digits:]
        if tail:
            for tag, rank in _PRE:
                if tail.startswith(tag) and tail[len(tag) :].isdigit():
                    pre = (rank, int(tail[len(tag) :]))
                    break
            else:
                raise ValueError("Not a version: %r" % text)
    while len(release) > 1 and release[-1] == 0:
        release.pop()
    if pre is None:
        # A dev release with no pre-release comes before them all.
        pre = (0, 0) if dev is not None and post < 0 else (4, 0)
    return tuple(release), pre, post, (1 << 30) if dev is None else dev


def _newer_than(have, need):
    """Whether version have is need or newer; False when have isn't a version omip can read."""
    try:
        return _version_key(have) >= _version_key(need)
    except ValueError:
        return False


def _check_needs(plan):
    """Stop the install, before anything lands, when a package needs a newer copy of another than would run.

    A package's deps can name the oldest version that will do, as
    ``["omnipython", ">=0.8.3"]``: a board config that passes `displaydev` an
    argument an older copy doesn't take says so. Check a copy already on
    `sys.path` ahead of the destination before considering what will be
    installed there. Firmware and stock substitutes can also meet a minimum.

    Raises:
        OSError: What needs what, which version would run, and what to do.
    """
    if not plan.needs:
        return
    firmware = {} if _ahead_of_frozen(plan.libs) else _firmware_packages()
    ahead = _what_runs(before=plan.libs)
    for who, who_version, spec, need in plan.needs:
        if spec in plan.missing_features:
            continue
        try:
            _version_key(need)
        except ValueError:
            raise OSError("%s %s needs %s %s, which isn't a version omip can read" % (who, who_version, spec, need))
        wanted = "%s %s needs %s %s or newer. " % (who, who_version, spec, need)
        flash = "Flash a firmware with %s %s or newer" % (spec, need)
        stock = _STOCK.get(spec)
        record = _stock_record(plan, spec)
        if spec in plan.builtins:
            have = plan.builtins[spec] or firmware.get(spec, "")
            if _newer_than(have, need):
                continue
            raise OSError(wanted + "This firmware has built-in %s %s. %s" % (spec, have or "of no known version", flash))
        name = _record_name(spec)
        if name in ahead and not ahead[name][1]:
            have = ahead[name][0]
            if _newer_than(have, need):
                continue
            raise OSError(
                wanted + "The installed %s %s runs ahead of a copy in %s. Update the copy that runs"
                % (spec, have or "of no known version", plan.libs)
            )
        if spec in firmware:
            if _newer_than(firmware[spec], need):
                continue
            raise OSError(
                wanted
                + "This firmware has %s %s frozen in, which runs ahead of a copy in %s. %s" % (spec, firmware[spec], plan.libs, flash)
            )
        if spec in plan.frozen:
            raise OSError(
                wanted
                + "This firmware has %s frozen in and doesn't say which version, and that copy runs ahead of one in %s. %s"
                % (spec, plan.libs, flash)
            )
        if record is not None:
            if _newer_than(record[0], need):
                continue
            raise OSError(
                wanted
                + "%s %s in %s stands in for it. Install %s again for a newer one" % (stock, record[0] or "of no known version", plan.libs, stock)
            )
        have, where = plan.versions.get(spec, ("", None))
        if where in _ROMFS:
            if _newer_than(have, need):
                continue
            raise OSError(wanted + "%s has %s %s. Deploy a newer ROMFS image" % (where, spec, have))
        if _newer_than(have, need):
            if plan.finals and _is_pre(have):
                kept = _read_record(_record_path(plan.libs, _record_name(spec)))
                if kept is None or kept[0] != have:
                    raise OSError(wanted + "%s is a pre-release. Run update with pre=True to allow it" % have)
            continue
        if plan.finals:
            wanted += "Run update with pre=True if a pre-release meets this requirement. "
        if not where:
            raise OSError(wanted + "Cannot determine which version of %s would run" % spec)
        raise OSError(wanted + "The newest %s on %s is %s" % (spec, where, have or "of no known version"))


def _pin(plan, owner, spec, version):
    """Require the same release even when more than one package needs it."""
    earlier = plan.pins.get(spec)
    if earlier and earlier[1] != version:
        raise OSError("%s needs %s exactly at %s, but %s needs it at %s" % (owner, spec, version, earlier[0], earlier[1]))
    plan.pins[spec] = (owner, version)


def _pinned_copy(plan, spec):
    """Skip a matching frozen or stock copy, or report a version mismatch."""
    owner, version = plan.pins[spec]
    name = _record_name(spec)
    if _frozen_wins(plan, spec):
        have = _firmware_packages().get(name)
        if have is not None:
            if have != version:
                raise OSError(
                    "%s needs %s exactly at %s. This firmware has %s %s frozen in. Flash a firmware with %s %s"
                    % (owner, name, version, name, have or "of no known version", name, version)
                )
            print("Skipping %s: %s is frozen into this firmware." % (name, version))
            return True
    stock = _STOCK.get(name)
    record = _stock_record(plan, name) if not _forced(plan, spec) else None
    if record is not None:
        if record[0] != version:
            raise OSError("%s needs %s exactly at %s. %s %s in %s stands in for it" % (owner, name, version, stock, record[0], plan.libs))
        return True
    return False


def _has_requirement(requirement):
    """Look for a firmware feature without importing a file from the install target."""
    name, _, attribute = requirement.partition(".")
    before = sys.modules.get(name)
    if before is None and name in sys.modules:
        return False
    if before is not None and not (hasattr(before, "__file__") or hasattr(before, "__path__")):
        return not attribute or hasattr(before, attribute)
    path = sys.path[:]
    sys.path[:] = _firmware_paths(path)
    if before is not None:
        del sys.modules[name]
    found = False
    try:
        module = __import__(name)
        found = not attribute or hasattr(module, attribute)
        return found
    except Exception:
        return False
    finally:
        sys.path[:] = path
        if not found:
            sys.modules.pop(name, None)
        if before is not None:
            sys.modules[name] = before


def _check_requirements(plan, spec, body, dependency):
    if not plan.force:
        for requirement in body.get("requires", ()):
            if not _has_requirement(requirement):
                if dependency:
                    print("Skipping %s: it needs %s, which this board lacks" % (spec, requirement))
                    return False
                raise OSError("%s needs %s, which this board lacks. Use force=True to install anyway" % (spec, requirement))
    needed = body.get("exec_heap")
    if needed and _MP and sys.platform == "esp32":
        try:
            import esp32

            largest = max((heap[2] for heap in esp32.idf_heap_info(esp32.HEAP_EXEC)), default=0)
        except (ImportError, AttributeError, OSError):
            return True
        if largest < needed:
            print("Warning: %s needs %d bytes of executable heap; largest free block is %d bytes" % (spec, needed, largest))
    return True


def _walk(plan, spec, version, indexes, owner=None, dependency=False):
    """Read spec's JSON and everything it needs into plan. Returns the index it was found on.

    owner is the root whose folder spec's files land in. A dependency can have
    a folder of its own.
    """
    if spec in plan.seen:
        return None
    romfs = _romfs_copy(spec, None, plan.libs) if plan.roots and not _forced(plan, spec) else None
    if romfs is not None:
        if spec in plan.pins and romfs[0] != version:
            raise OSError("%s needs %s exactly at %s. %s has %s. Deploy a matching ROMFS image"
                          % (plan.pins[spec][0], spec, version, romfs[1], romfs[0]))
        print("Skipping %s: %s is in %s" % (spec, romfs[0], romfs[1]))
        plan.versions[spec] = romfs
        plan.seen.append(spec)
        return None
    pinned_copy = spec in plan.pins and _pinned_copy(plan, spec)
    if spec not in plan.pins and plan.roots and _skip_for_stock(plan, spec):
        return None
    if not plan.seen:
        plan.forced += [spec, _CP_PREFIX + spec]
    plan.seen.append(spec)
    requested = spec
    entry = [spec, indexes[0], version, None, version or ""]
    if owner is None:
        owner = entry
        plan.roots.append(entry)
    base = None
    own = _repository(spec)
    if own and version and own not in plan.refs:
        plan.refs[own] = version
    if _is_url(spec):
        url = _rewrite_url(spec, _ref(plan, spec, own, version))
        if spec.endswith(".py") or spec.endswith(".mpy"):
            name = spec.rsplit("/", 1)[-1]
            if not _frozen_part(plan, spec, [name])[1]:
                plan.files.append((name, url, None, owner, entry))
                plan.records.append(entry)
            return indexes[0]
        if not spec.endswith(".json"):
            url = url.rstrip("/") + "/package.json"
        body = _read_json(url)
        if body is None:
            raise OSError("Package not found: %s" % url)
        base = plan.url_base or url.rpartition("/")[0]
    else:
        body, where = _look_up(plan, spec, version, indexes)
        if body is False:
            return None
        found = _board_config_for_here(plan, spec, version, indexes, body)
        if found:
            spec, body, where = found
            entry[0] = spec
            plan.seen.append(spec)
        elif body is None:
            raise OSError(
                "Package not found: %s%s (looked on %s)%s"
                % (spec, " " + version if version else "", ", ".join(indexes), _missing_hint(plan, spec, version, indexes))
            )
        entry[1] = where
        indexes = [where]
    entry[4] = body.get("version") or entry[4]
    if plan.finals and spec not in plan.chosen and spec not in plan.pins and _is_pre(entry[4]):
        # An update off pre-releases takes what a package needs at its newest
        # final, and leaves one with no newer final as it is.
        kept = _read_record(_record_path(plan.libs, _record_name(spec)))
        final = None if version not in (None, "latest") else _final_of(plan, spec, entry[1])
        if final and not (kept is not None and _newer_than(kept[0], final)):
            body, _ = _look_up(plan, spec, final, [entry[1]])
            if not body:
                raise OSError("Package not found: %s %s (looked on %s)" % (spec, final, entry[1]))
            entry[2] = final
            entry[4] = body.get("version") or final
        elif kept is not None:
            print("Keeping %s %s: %s is a pre-release" % (spec, kept[0], entry[4]))
            plan.versions[spec] = (kept[0], plan.libs)
            return None
    if body.get("desktop_only") and not plan.force and (_MP or _CP) and sys.platform not in (
        "unix", "linux", "darwin", "freebsd", "win32", "android", "webassembly", "emscripten",
    ):
        raise OSError("%s is desktop-only and cannot be installed on %s. Use force=True to allow it"
                      % (spec, sys.platform))
    hashes = body.get("hashes", ())
    urls = body.get("urls", ())
    if spec == "omnipython":
        plan.umbrella_move = _has_umbrella([path for path, _ in hashes] + [path for path, _ in urls])
    empty = not hashes and not urls and "native" not in body and "native_v2" not in body
    folder = body.get("target")
    if folder:
        # Its own folder: what it needs is a root of its own, bound for the library folder.
        if entry is not owner:
            plan.roots.append(entry)
            owner = entry
        entry[3] = _beside(plan.target, folder)
        if entry is plan.roots[0]:
            plan.libs = _libs_for_app(plan.target)
    elif pinned_copy or _skip_stand_in(plan, spec, body.get("stands_in_for")):
        hashes = urls = ()
    else:
        if "native" in body or "native_v2" in body:
            hashes, urls = _pick_native(spec, body.get("native_v2", {}), hashes, urls, entry is not plan.roots[0])
        drop, whole = _frozen_part(plan, spec, [path for path, _ in hashes] + [path for path, _ in urls])
        if drop or whole:
            plan.frozen.append(spec)
        if whole:
            hashes = urls = ()
        elif drop:
            hashes = [h for h in hashes if not _in_modules(h[0], drop)]
            urls = [u for u in urls if not _in_modules(u[0], drop)]
    if (_MP or _CP) and (hashes or urls or (empty and not pinned_copy)):
        optional = dependency and requested not in plan.chosen and spec not in plan.chosen
        if not _check_requirements(plan, spec, body, optional):
            plan.missing_features.update((requested, spec))
            if plan.roots[-1] is entry:
                plan.roots.pop()
            return None
    plan.versions[spec] = (entry[4], entry[1])
    if hashes or urls:
        plan.records.append(entry)
    elif empty and not pinned_copy:
        # Stage meta-packages after their payload owners have recorded their files.
        plan.empty.append(entry)
    for path, short in hashes:
        plan.files.append((path, "%s/file/%s/%s" % (entry[1], short[:2], short), short, owner, entry))
    # A URL file whose sha256 the package gives is left alone when the copy here matches.
    known = dict(body.get("url_hashes", ()))
    for path, url in urls:
        if base and not _is_url(url):
            url = "%s/%s" % (base.rstrip("/"), url[2:] if url.startswith("./") else url)
        plan.files.append((path, _rewrite_url(url, _ref(plan, url, own, version)), known.get(path), owner, entry))
    first = True
    upstream = body.get("upstream", ())
    for dep, dep_version in body.get("deps", ()):
        # Also under `upstream`: micropython-lib's, in `deps` too for stock mip.
        if _CP and not _is_url(dep) and any(dep == name for name, _ in upstream):
            continue
        if dep_version and dep_version.startswith(">="):
            # The oldest version that will do, not one to fetch: the newest is
            # looked up, and _check_needs holds the copy that runs to it.
            plan.needs.append((entry[0], entry[4], dep, dep_version[2:]))
            dep_version = None
        elif dep_version and dep_version != "latest" and not _is_url(dep) and dep not in plan.missing_features:
            _pin(plan, entry[0], dep, dep_version)
        found = _walk(plan, dep, dep_version, indexes, None if folder else owner, dependency=True)
        # mip looks up all of a package.json's named deps on the one index it is given.
        if base and first and found and not _is_url(dep):
            entry[1] = found
            first = False
    for dep, dep_version in upstream:
        # micropython-lib is for MicroPython: CircuitPython's own libraries
        # come from Adafruit's bundle, so only a URL means anything there.
        if _CP and not _is_url(dep):
            print("Skipping %s: it's for MicroPython" % dep)
        else:
            _walk(plan, dep, dep_version, [UPSTREAM], dependency=True)
    if _CP:
        # What it needs from Adafruit's bundle in place of those.
        for dep, dep_version in body.get("circuitpython", ()):
            _walk(plan, dep, dep_version, [ADAFRUIT], dependency=True)
    if _MP:
        # What only MicroPython takes, such as a bus driver built on `machine`.
        for dep, dep_version in body.get("micropython", ()):
            _walk(plan, dep, dep_version, indexes, None if folder else owner, dependency=True)
    return entry[1]


def _in(folder, path):
    return folder.rstrip("/") + "/" + path


# The folders this install made, so one that fails can take them away again.
_made = []


def _ensure_parent(path):
    parts = path.split("/")
    prefix = parts[0]
    for part in parts[1:]:
        if prefix:
            try:
                os.stat(prefix)
            except OSError:
                os.mkdir(prefix)
                _made.append(prefix)
        prefix += "/" + part


def _unmake():
    """Remove each folder this install made that's empty now, deepest first."""
    for folder in reversed(_made[:]):
        try:
            os.rmdir(folder)
            _made.remove(folder)
        except OSError:
            pass


def _matches(path, short):
    """Whether the file at path already has this short hash."""
    try:
        import binascii
        import hashlib

        digest = hashlib.sha256() if hasattr(hashlib, "sha256") else hashlib.new("sha256")
        with open(path, "rb") as f:
            while True:
                chunk = f.read(512)
                if not chunk:
                    break
                digest.update(chunk)
        return binascii.hexlify(digest.digest()).decode()[: len(short)] == short
    except (ImportError, OSError):
        return False


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _native_file(path):
    try:
        with open(path, "rb") as f:
            head = f.read(4)
    except OSError as exc:
        # Emscripten's filesystem can report its libc's ENOENT (44).
        if exc.args and (exc.args[0] == 2 or exc.args[0] == 44 and sys.platform in ("webassembly", "emscripten")):
            return False
        raise
    return len(head) == 4 and head[:1] == b"M" and bool((head[2] >> 2) & 0x2F)


def _protect_native(plan, entry, path, part=None, action="replace"):
    spec = entry[0]
    if not _forced(plan, spec) and _native_file(path) and (part is None or not _native_file(part)):
        raise OSError("Installing %s would %s native %s. Install %s with force=True to allow it"
                      % (spec, action, path, spec))


def _replace(part, dest):
    """Put part in dest's place, over any file already there."""
    try:
        os.rename(part, dest)
    except OSError:
        # Some filesystems won't rename over a file that exists.
        os.remove(dest)
        os.rename(part, dest)


def _fetch(path, url, short, target):
    """Download one file from url to a temporary name beside its place in target, and return that name.

    Returns None, and downloads nothing, when the file there already has the
    short hash. The caller puts the file in its place (`_swap`) once every
    file of the install is down, so a failed download leaves no empty or
    partial file behind, and the files it was replacing stay as they were.
    """
    dest = _in(target, path)
    if short and _matches(dest, short):
        print("Exists:", dest)
        return None
    print("Copying:", dest)
    _ensure_parent(dest)
    part = dest + ".part"
    folder = dest.rpartition("/")[0] or "/"
    free = _free(folder)
    length = [-1]

    def room(n):
        # Stop before the body comes when the server's length already says it won't fit.
        # A small file can still fit with nothing free, as littlefs keeps it in its folder's block.
        length[0] = n
        if free is not None and n > free + _NO_ROOM:
            raise OSError(_ENOSPC)

    try:
        tries = TRIES
        while True:
            try:
                with open(part, "wb") as f:
                    status = _request(url, f.write, room)
                break
            except OSError as exc:
                if _full(exc, target):
                    raise _NoRoom(_ENOSPC, _no_room(path, length[0], free))
                tries -= 1
                if tries <= 0:
                    raise OSError("%s (tried %d times)" % (exc, TRIES))
                print("Trying again (%s)" % exc)
        if status != 200:
            raise OSError("HTTP %d from %s" % (status, url))
    except BaseException:
        # KeyboardInterrupt too: a Ctrl-C mid-download leaves nothing behind.
        _remove(part)
        raise
    return part


def _free(folder):
    """The bytes free on folder's drive, or None when it can't say."""
    try:
        stat = os.statvfs(folder)
    except (AttributeError, OSError):
        return None
    return stat[1] * stat[4]


def _kb(n, up=False):
    return "%d KB" % ((n + 1023) // 1024 if up else n // 1024)


def _no_room(path, length, free):
    """What a file that didn't fit needed, and what was free."""
    if free is None:
        return "%s didn't fit" % path
    if length < 0:
        return "%s didn't fit in the %s free" % (path, _kb(free))
    return "%s needs %s and %s is free" % (path, _kb(length, True), _kb(free))


class _NoRoom(OSError):
    """A file `_fetch` couldn't fit, with what it needed and what was free."""


def _why(exc):
    """What a full-drive error says the file needed, or '' when it doesn't say."""
    return exc.args[1] if isinstance(exc, _NoRoom) else ""


def _full(exc, folder):
    """Whether an OSError says the drive folder is on is full.

    A full FAT drive refuses a new folder or file with EACCES, not ENOSPC, so
    that counts as full when the drive has no room left.
    """
    if not exc.args:
        return False
    if exc.args[0] == _ENOSPC:
        return True
    if exc.args[0] != _EACCES:
        return False
    try:
        stat = os.statvfs(folder)
    except (AttributeError, OSError):
        return False
    return stat[0] * stat[3] < _NO_ROOM


def _exists(path, directory=False):
    try:
        mode = os.stat(path)[0]
        return not directory or mode & 0xF000 == 0x4000
    except OSError:
        return False


def _default_target():
    for path in sys.path:
        if not path.startswith("/rom") and path.endswith("/lib"):
            return path
    return "lib"


def _console_off_screen():
    """Take CircuitPython's console off the board's built-in screen, as a displaydev driver does.

    CircuitPython redraws that console on every `print`, so on a big panel the
    lines an install prints take longer than the download. They still reach the
    serial console. A screen that shows a group of its own is left alone.
    """
    if not _CP:
        return
    try:
        import board
        import displayio

        if board.DISPLAY.root_group is displayio.CIRCUITPYTHON_TERMINAL:
            board.DISPLAY.root_group = None
    except Exception:  # noqa: BLE001 - no board.DISPLAY, or it was released
        pass


def _check_writable(target):
    """Say what to do about a read-only filesystem before anything is fetched."""
    probe = _in(target, ".omip")
    try:
        _ensure_parent(probe)
        with open(probe, "w") as f:
            f.write("")
        os.remove(probe)
    except OSError as exc:
        raise OSError(_READ_ONLY % target if _CP else "Can't write to %s: %s" % (target, exc))


# The record of what was installed.


def _record_name(spec):
    """The name a package's record goes by: its name on an index, or the last part of its URL."""
    if not _is_url(spec):
        return spec
    name = spec.rstrip("/")
    if name.endswith("/package.json"):
        name = name[: -len("/package.json")]
    name = name.rpartition("/")[2].rpartition(":")[2]
    for ext in (".json", ".py", ".mpy"):
        if name.endswith(ext):
            name = name[: -len(ext)]
    return name


def _record_path(libs, name):
    return "%s/%s/%s" % (libs.rstrip("/"), RECORDS, name)


def _record_file(path):
    """Give old and new records the same absolute spelling for a file."""
    if not (_MP or _CP):
        return os.path.abspath(path).replace(os.sep, "/")
    if sys.platform == "win32":
        path = path.replace("\\", "/")
    if not path.startswith("/") and path[1:3] != ":/":
        path = _in(os.getcwd().replace("\\", "/"), path)
    if "//" not in path and "/./" not in path and "/../" not in path:
        return path.rstrip("/")
    parts = []
    for part in path.split("/"):
        if part == ".." and parts:
            parts.pop()
        elif part not in ("", ".", ".."):
            parts.append(part)
    return ("/" if path.startswith("/") else "") + "/".join(parts)


def _read_record(path):
    """The (version, files) a record holds, or None when there is none."""
    try:
        with open(path) as f:
            version = f.readline().strip()
            files = [_record_file(line.strip()) for line in f if line.strip()]
    except OSError:
        return None
    return version, files


def _claims(libs, leave_out):
    """``{file: package}`` for each file a record in libs lists, leaving out the packages named in leave_out.

    Two packages can install the same file: each board package and
    http-display bring their own `board_config`. A file one of them goes
    without stays while the other still lists it.
    """
    folder = _in(libs, RECORDS)
    try:
        names = os.listdir(folder)
    except OSError:
        return {}
    found = {}
    for name in names:
        if name.endswith(".part") or name in leave_out:
            continue
        record = _read_record(_in(folder, name))
        for path in record[1] if record else ():
            found.setdefault(path, name)
    return found


def _stage_records(plan, skipped, staged):
    """Stage each package's record beside it, and list what an earlier version had that this one doesn't.

    Returns ``(records, stale)``: the staged records, and the files to remove.
    A package in skipped didn't fit, so it keeps whatever record it had. One
    whose record doesn't fit joins it, and the copies it staged go.
    """
    records = []
    replaced = {}
    entries = plan.records + plan.empty
    if plan.umbrella_move and not skipped:
        for umbrella in plan.records:
            if umbrella[0] != "omnipython":
                continue
            # Replacing the old payload records transfers their shared server
            # and removes the dotted files in the same transaction.
            entries += [
                [name, umbrella[1], None, None, umbrella[4]]
                for name in _UMBRELLA_ALIASES
                if name not in plan.seen and _exists(_record_path(plan.libs, name))
            ]
            break
    for entry in entries:
        if any(entry is p for p in skipped):
            continue
        if skipped and not any(entry is p for p in plan.records):
            # An old umbrella record still owns files a new family couldn't install.
            continue
        files = [
            _record_file(_in(plan.folder(owner), path))
            for path, _, _, owner, e in plan.files if e is entry
        ]
        path = _record_path(plan.libs, _record_name(entry[0]))
        try:
            _ensure_parent(path)
            with open(path + ".part", "w") as f:
                f.write(entry[4] + "\n")
                for name in files:
                    f.write(name + "\n")
        except OSError as exc:
            _remove(path + ".part")
            if not _full(exc, plan.libs):
                for part in records:
                    _remove(part)
                raise
            _skip(entry, skipped, staged)
            continue
        records.append(path + ".part")
        replaced[_record_name(entry[0])] = files
    claimed = _claims(plan.libs, replaced)
    for files in replaced.values():
        for name in files:
            claimed.setdefault(name, None)
    stale = []
    for name in replaced:
        old = _read_record(_record_path(plan.libs, name))
        if old:
            stale.extend(path for path in old[1] if path not in claimed)

    # A source sibling can take precedence over the compiled module just installed.
    installed = set(path for files in replaced.values() for path in files)
    siblings = set()
    for path in installed:
        if path.endswith(".mpy"):
            sibling = path[:-4] + ".py"
        elif path.endswith(".py"):
            sibling = path[:-3] + ".mpy"
        else:
            continue
        if sibling not in installed:
            siblings.add(sibling)
    owned = _claims(plan.libs, ())
    stale.extend(sibling for sibling in siblings if sibling in owned)
    for sibling in siblings:
        if sibling.endswith(".py") and sibling not in owned and _exists(sibling):
            print("Keeping %s: it will load ahead of the newly installed .mpy" % sibling)
    folder = _in(plan.libs, RECORDS)
    try:
        names = os.listdir(folder)
    except OSError:
        names = ()
    for name in names:
        if name.endswith(".part") or name in replaced:
            continue
        path = _in(folder, name)
        old = _read_record(path)
        if not old or not any(file in siblings for file in old[1]):
            continue
        files = [file for file in old[1] if file not in siblings]
        if not files:
            stale.append(path)
            continue
        try:
            with open(path + ".part", "w") as f:
                f.write(old[0] + "\n")
                for file in files:
                    f.write(file + "\n")
        except OSError as exc:
            _remove(path + ".part")
            for part in records:
                _remove(part)
            if not _full(exc, plan.libs):
                raise
            affected = set(old[1]) & siblings
            for entry in plan.records + plan.empty:
                if any(entry is p for p in skipped):
                    continue
                if any(
                    e is entry and (
                        (_record_file(_in(plan.folder(owner), file))[:-4] + ".py") in affected
                        if file.endswith(".mpy") else
                        (_record_file(_in(plan.folder(owner), file))[:-3] + ".mpy") in affected
                        if file.endswith(".py") else False
                    ) for file, _, _, owner, e in plan.files
                ):
                    _skip(entry, skipped, staged)
            return _stage_records(plan, skipped, staged)
        records.append(path + ".part")
    return records, stale


def _swap(libs, parts, stale):
    """Put each staged copy in its place and remove the stale files, so a reset leaves either all of them or none.

    The list goes in a note first, which only counts once it's whole, and
    `_finish_swap` carries it out. A reset before the note lands leaves every
    file as it was; one after it, and the next omip run finishes the job.
    """
    note = _in(libs, _SWAP)
    try:
        with open(note + ".part", "w") as f:
            for part in parts:
                f.write("+" + part + "\n")
            for path in stale:
                f.write("-" + path + "\n")
    except BaseException:
        _remove(note + ".part")
        for part in parts:
            _remove(part)
        raise
    _replace(note + ".part", note)
    _carry_out(note)


def _finish_swap(libs):
    """Carry out a note `_swap` left in libs, when a reset stopped it."""
    note = _in(libs or ".", _SWAP)
    if _exists(note):
        print("Finishing an install a reset stopped in %s" % (libs or "."))
        _carry_out(note)


def _carry_out(note):
    """Put staged copies in place and remove stale files and empty packages.

    Each step can run again: a copy already in place has no staged copy left,
    and a file or folder already removed is skipped. The note stays until
    the end so a reset during this finishes the next time too.
    """
    prefix = _record_file(note).rpartition("/")[0] + "/"
    folders = set()
    with open(note) as f:
        for line in f:
            path = line.rstrip("\n")[1:]
            if line[0] == "+":
                if _exists(path):
                    _replace(path, path[: -len(".part")])
            elif line[0] == "-":
                _remove(path)
                if path.endswith(("/__init__.py", "/__init__.mpy")):
                    folder = _record_file(path).rpartition("/")[0]
                    if folder.startswith(prefix) and folder != prefix + RECORDS:
                        folders.add(folder)
    # The initializer in the note still identifies the package on replay,
    # even if the reset happened after the file was removed.
    for folder in sorted(folders, reverse=True):
        if not (_MP or _CP):
            real_target = os.path.realpath(prefix).replace(os.sep, "/").rstrip("/") + "/"
            if not os.path.realpath(folder).replace(os.sep, "/").startswith(real_target):
                continue
        _prune(folder, folder.rpartition("/")[0])
    os.remove(note)


def _skip(entry, skipped, added, why=""):
    """Leave out a package that didn't fit, taking off the files it added, so the space goes to the ones after it."""
    skipped.append(entry)
    for path, e in added:
        if e is entry:
            _remove(path)
    print("Skipping %s: the drive is full%s" % (_record_name(entry[0]), " (%s)" % why if why else ""))


def _prune(folder, stop):
    """Remove folder, and each parent that leaves empty, up to stop or the top of the drive."""
    while folder not in ("", "/", stop):
        try:
            if os.listdir(folder):
                return
            os.rmdir(folder)
        except OSError:
            return
        folder = folder.rpartition("/")[0]


def uninstall(package, target=None):
    """Remove a package omip installed, using the record it kept.

    Its files go, and any folder that leaves empty. A file another installed
    package lists too stays, as each board package and http-display both
    bring `board_config`. What it needed stays, since another package may need
    it too.

    Args:
        package (str): The name it was installed by, or for a URL its last part,
            as `versions` lists it.
        target (str): The folder it was installed into, as given to `install`.
            By default the `lib` folder on `sys.path`.

    Raises:
        OSError: There's no record of it in that folder.
    """
    target = (target or _default_target()).rstrip("/") or "/"
    name = _record_name(package)
    # On CircuitPython a board's plain name installed its cp- config, so it uninstalls that too.
    asked = name
    names = [name, _CP_PREFIX + name] if _CP and not name.startswith(_CP_PREFIX) else [name]
    found = None
    for name in names:
        for libs in (target, _libs_for_app(target)):
            _finish_swap(libs)
            path = _record_path(libs, name)
            found = _read_record(path)
            if found is not None:
                break
        if found is not None:
            break
    else:
        raise OSError("No record of %s in %s: omip didn't install it there" % (asked, target))
    claimed = _claims(libs, [name])
    folders = []
    for file in found[1]:
        if file in claimed:
            print("Keeping %s: %s installed it too" % (file, claimed[file]))
            continue
        _remove(file)
        folder = file.rpartition("/")[0]
        if folder not in folders:
            folders.append(folder)
    # Deepest first, so a folder whose only content was another folder goes too.
    for folder in sorted(folders, key=lambda f: -f.count("/")):
        _prune(folder, libs)
    _remove(path)
    _prune(path.rpartition("/")[0], libs)
    print("Removed %s from %s" % (name, libs))


def _firmware_packages():
    """``{name: version}`` for what the firmware froze in, from its `firmware_info`; empty for a firmware without one."""
    path = sys.path[:]
    sys.path[:] = _firmware_paths(path)
    try:
        import firmware_info

        return dict(firmware_info.PACKAGES)
    except (ImportError, AttributeError):
        return {}
    finally:
        sys.path[:] = path


def versions():
    """The version of each package this board has, frozen in or installed by omip.

    Where a package is both, the copy that an import finds wins: the frozen one,
    unless a library folder comes before the firmware's on `sys.path`. A package
    whose version wasn't known when it was installed has an empty string.

    Returns:
        dict: ``{name: version}``. ``versions().get("omnipython")`` is the
        OmniPython this board runs, or None when nothing says.
    """
    return dict((name, found[0]) for name, found in _what_runs().items())


def _what_runs(paths=None, before=None):
    """``{name: (version, source)}`` for each package `versions` lists.

    source is False for a writable copy, "firmware" for a package carried by
    the firmware, or "stock ROMFS image" for one from a separate stock image.
    With before, only consider entries ahead of that folder on the path.
    """
    found = {}
    firmware = False
    stop = None if before is None else _record_file(_in(before, RECORDS))
    for folder in sys.path if paths is None else paths:
        is_firmware = folder == ".frozen" or folder in _ROMFS
        if is_firmware:
            if not firmware:
                firmware = True
                for name, version in _firmware_packages().items():
                    found.setdefault(name, (version, "firmware"))
            if folder == ".frozen":
                continue
        folder = folder.rstrip("/") if folder else "."
        source = "firmware" if is_firmware else False
        if is_firmware and _exists(_in(folder, _STOCK_ROMFS_MARKER)):
            source = "stock ROMFS image"
        records = _in(folder, RECORDS)
        if stop is not None and _record_file(records) == stop:
            break
        try:
            names = os.listdir(records)
        except (OSError, TypeError):
            continue
        for name in names:
            if name not in found and not name.endswith(".part"):
                record = _read_record(_in(records, name))
                if record is not None:
                    found[name] = (record[0], source)
    left_out = _left_out() if firmware else ()
    for name in left_out:
        for spelling in (name, name.replace("_", "-")):
            if spelling in found:
                found[spelling] = (found[spelling][0], "firmware")
    return found


# Finding and applying updates.


def _is_pre(version):
    """Whether version is a pre-release (aN, bN, rcN or .devN); False when it isn't a version omip can read."""
    try:
        _, pre, _, dev = _version_key(version)
    except ValueError:
        return False
    return pre[0] != 4 or dev != 1 << 30


def _newest(listed, pre):
    """The newest of the versions listed, leaving out pre-releases unless pre; None when none will do."""
    best = key = None
    for version in listed:
        try:
            this = _version_key(version)
        except ValueError:
            continue
        if (pre or not _is_pre(version)) and (key is None or this > key):
            best, key = version, this
    return best


def _read_index(index, seen):
    """Hand seen() each package of index's index.json, a package at a time."""
    url = index + "/index.json"
    tries = TRIES
    while True:
        try:
            status = _request(url, _each_package(seen))
            break
        except OSError as exc:
            tries -= 1
            if tries <= 0:
                raise
            print("Trying again (%s)" % exc)
    if status != 200:
        raise OSError("HTTP %d from %s" % (status, url))
    gc.collect()


def _final_of(plan, spec, index):
    """The newest final release of spec on index when its latest is a pre-release; None when there's none."""
    finals = plan.final_releases.get(index)
    if finals is None:
        finals = plan.final_releases[index] = {}
        channel = str(_CP_CHANNEL if index == ADAFRUIT and _CP else plan.channel)

        def seen(package):
            if _is_pre(package.get("version", "")):
                newest = _newest(package.get("versions", {}).get(channel, ()), False)
                if newest:
                    finals[package.get("name")] = newest

        _read_index(index, seen)
    return finals.get(spec)


def _available(names, pre, alongside=()):
    """``{name: (newest, index, latest, needs, pins)}`` for each package found.

    Each index's `index.json` is read a package at a time, in the order a bare
    name is looked for, and a name stays with the first index that lists it,
    as an install takes it from there. newest is its newest release, a
    pre-release only when pre, and latest the version the index gives first.
    The index gives minimums and exact pins for latest. For a retained final,
    use the latest release's same-version pins to find peers, then walk the
    final's own dependencies.
    """
    left = set(names).union(alongside)
    found = {}
    for index in _indexes():
        if not left.intersection(names):
            break
        channel = str(_CP_CHANNEL if index == ADAFRUIT and _CP else _channel(True))

        def seen(package):
            name = package.get("name")
            if name in left:
                left.remove(name)
                newest = _newest(package.get("versions", {}).get(channel, ()), pre)
                if newest:
                    latest = package.get("version")
                    needs = package.get("needs", ()) if newest == latest else ()
                    pins = package.get("pins", ())
                    if newest != latest:
                        pins = [(dep, newest) for dep, version in pins if version == latest] if alongside else ()
                    found[name] = (newest, index, latest, needs, pins)

        _read_index(index, seen)
    return found


def outdated(pre=False, prompt=True):
    """Every package on this board that has a newer release, frozen ones too.

    It reads the version of each package from `versions`, and the releases from
    each index's list of packages, so it fetches one file per index and
    downloads no package. It shows nothing and keeps nothing, so a program can
    call it whenever it likes and cache the answer::

        for package, have, newest, frozen in omip.outdated():
            print(package, have, "->", newest)

    Packages carried by the firmware need a firmware update. Packages from a
    stock ROMFS image need a newer image. If a release needs a different
    version of a dependency carried by either, frozen gives the reason, such
    as ``"needs endpointkit 0.9.1 or newer, and the stock ROMFS image's is 0.8.2"``.
    A dependency installed ahead of the default library folder can also hold
    back a release when its version is too old.
    Packages with no known version are omitted.

    Args:
        pre (bool): Offer pre-releases (aN, bN, rcN, .devN) too. By default
            only final releases are offered.
        prompt (bool): Whether `connect` may ask for Wi-Fi details.

    Returns:
        list: ``(package, have, newest, frozen)`` for each, sorted by name.
        frozen is False for a package `update` can install, and otherwise
        True, or the reason as a string.

    Raises:
        OSError: An index couldn't be read.
    """
    runs = _what_runs()
    connect(prompt)
    found = _available(sorted(runs), pre)
    ahead = _what_runs(before=_default_target()) if any(row[3] for row in found.values()) else {}
    result = []
    for name in sorted(runs):
        have, source = runs[name]
        if name in found and _version_key_or_none(have) is not None:
            newest, _, _, needs, pins = found[name]
            if _version_key(newest) > _version_key(have):
                result.append((name, have, newest, bool(source) or _held(needs, runs, pins, ahead)))
    return result


def _held(needs, runs, pins=(), ahead=()):
    """Why a dependency holds a release back, or False.

    Copies in the library folder can be updated along with the release.
    """
    for spec, version in pins:
        have, source = runs.get(spec, ("", False))
        if source and have != version:
            return "needs %s exactly at %s, and the %s's is %s" % (spec, version, source, have or "of no known version")
    for need in needs:
        try:
            spec, oldest = need
        except (TypeError, ValueError):
            continue
        have, source = runs.get(spec, ("", False))
        if source and not _newer_than(have, oldest):
            return "needs %s %s or newer, and the %s's is %s" % (spec, oldest, source, have or "of no known version")
        if spec in ahead and not source and not _newer_than(have, oldest):
            return "needs %s %s or newer, and the installed copy ahead of the library folder is %s" % (
                spec, oldest, have or "of no known version"
            )
    return False


def _version_key_or_none(text):
    try:
        return _version_key(text)
    except ValueError:
        return None


def _modules_loaded(files):
    """Whether any of these files is a module that's already imported."""
    try:
        here = os.getcwd()
    except (AttributeError, OSError):
        here = "/"
    folders = [_record_file(p or here) for p in sys.path if p != ".frozen" and p not in _ROMFS]
    for path in files:
        for folder in folders:
            prefix = folder.rstrip("/") + "/"
            if path.startswith(prefix):
                for name in _module_names([path[len(prefix) :]]):
                    if name in sys.modules:
                        return True
    return False


def update(*packages, pre=False, target=None, prompt=True):
    """Install the newest release of packages omip installed here, and what they need.

    Every file is downloaded before any is put in place, so a link that drops
    part way leaves every package as it was. A reset while they go in place
    is finished the next time omip is imported or runs, so a package is never
    left half old and half new. Before anything downloads, it checks the
    drive has room for the new copies beside the ones they replace.
    Exact dependencies come at the required release. Other dependencies
    come at their newest, or their newest final when pre is False. An
    installed copy with no newer final can still satisfy a minimum. Installed
    packages that need a shared dependency at its new version update together::

        omip.update(*[p[0] for p in omip.outdated() if not p[3]])

    Args:
        packages (str): Names as `versions` and `outdated` list them.
        pre (bool): Take pre-releases too, as `outdated` offers them.
        target (str): The library folder they were installed into, as given
            to `install`. By default the `lib` folder on `sys.path`.
        prompt (bool): Whether `connect` may ask for Wi-Fi details.

    Returns:
        list: ``(package, was, now, imported)`` for each package whose
        version changed, what they needed included. was is None for one that
        wasn't here before. imported says a module of the old copy is
        imported, so the program has to restart to run the new one.

    Raises:
        OSError: A package runs from the firmware or a stock ROMFS image,
            omip has no record of it in target, no index has a release of it, the drive lacks room,
            or a download failed. Nothing has changed then, except that a
            package that didn't fit is skipped while the others land, as
            `install` does. A set with exact dependencies never lands in part.
    """
    _console_off_screen()
    target = (target or _default_target()).rstrip("/") or "/"
    _finish_swap(target)
    runs = _what_runs()
    names = []
    for package in packages:
        name = _record_name(package)
        source = runs.get(name, ("", False))[1]
        if source == "stock ROMFS image":
            raise OSError(
                "%s runs from the stock ROMFS image ahead of %s. Deploy a newer ROMFS image to update it"
                % (name, target)
            )
        if source:
            raise OSError(
                "%s is frozen into this firmware, and its copy runs ahead of one in %s: a newer one comes with a firmware update"
                % (name, target)
            )
        if _read_record(_record_path(target, name)) is None:
            raise OSError("No record of %s in %s: omip didn't install it there, so it can't update it" % (name, target))
        if name not in names:
            names.append(name)
    if not names:
        return []
    _check_writable(target)
    if not connect(prompt) and _CP and (not prompt or _never_ask):
        raise OSError("Not online: the Wi-Fi join failed and this update may not ask for another network")
    installed = _what_runs([target])
    found = _available(names, pre, installed)
    plan = _Plan(_channel(True), target, False)
    plan.chosen = names
    plan.finals = not pre
    for name in names:
        if name not in found:
            raise OSError("No %srelease of %s on %s" % ("" if pre else "final ", name, ", ".join(_indexes())))
        newest, index, latest, _, _ = found[name]
        # The index's latest is the one it surely has a JSON for.
        _walk(plan, name, None if newest == latest else newest, [index])
        moving = {p[0]: p[4] for p in plan.records + plan.empty if installed.get(p[0], ("",))[0] != p[4]}
        names.extend(other for other, (wanted, _, _, _, pins) in found.items()
                     if other not in names and other in installed
                     and not runs.get(other, ("", False))[1] and installed[other][0] != wanted
                     and any(moving.get(dep) == pin for dep, pin in pins))
    left = _left_behind(plan, installed, found)
    before = {}
    loaded = {}
    for entry in plan.records + plan.empty:
        name = _record_name(entry[0])
        if name not in before:
            record = _read_record(_record_path(plan.libs, name))
            before[name] = record[0] if record else None
            loaded[name] = bool(record) and _modules_loaded(record[1])
    landed = _apply(plan)
    changed = []
    for name in sorted(before):
        record = _read_record(_record_path(plan.libs, name))
        if record is not None and record[0] != before[name]:
            changed.append((name, before[name], record[0], loaded[name]))
            print("%s: %s -> %s" % (name, before[name] or "new", record[0]))
    for name in left:
        print("%s stays at %s: no release of it goes with the libraries just updated, so it may not run" % (name, installed[name][0]))
    if not landed:
        raise OSError("Not everything fitted: what did is listed above, and the rest is as it was")
    return changed


def _left_behind(plan, installed, found):
    """The installed packages an update can't bring along with the pinned libraries it moves.

    A release can drop or rename a package. One the index still lists says
    which library version it pins. One it no longer lists is taken to belong
    with the library when the two are installed at the same version.
    """
    moving = {}
    for entry in plan.records + plan.empty:
        have = installed.get(entry[0], ("",))[0]
        if entry[0] in plan.pins and have and have != entry[4]:
            moving[entry[0]] = (have, entry[4])
    old = [have for have, _ in moving.values()]
    left = []
    for name in sorted(installed):
        if name in plan.seen:
            continue
        if name in found:
            if any(dep in moving and moving[dep][1] != pin for dep, pin in found[name][4]):
                left.append(name)
        elif installed[name][0] in old:
            left.append(name)
    return left


# Getting online.


def _online():
    """Check Wi-Fi without loading the join code. Hosts without Wi-Fi use their own network."""
    try:
        if _CP:
            import wifi

            radio = wifi.radio
        elif _MP:
            # Not boarddev.has_role: omip runs before boarddev is installed.
            try:
                from board_peripherals import PERIPHERALS
            except ImportError:
                PERIPHERALS = ("wlan",)
            if "wlan" not in PERIPHERALS:
                return True
            import network

            radio = network.WLAN(network.STA_IF)
        else:
            return True
    except (ImportError, AttributeError, RuntimeError):
        return True
    return bool(radio.ipv4_address if _CP else radio.isconnected())


# Set when a program has said it can't be asked, so a later install doesn't ask either.
_never_ask = False


def connect(prompt=True, timeout=30):
    """Join Wi-Fi with `wifi_manager`, if the board isn't on it already.

    Already connected, it does nothing. Otherwise `wifi_manager` uses the network
    in `settings.toml` or one the board remembered, then an old `secrets.py`, and
    failing those asks at the REPL. A typed password is only remembered if you
    say so. Without `wifi_manager` it prints how to get online and returns
    `False`. A board on Ethernet or USB networking can install anyway.

    Args:
        prompt (bool): Whether it may ask. A program with no one at the REPL
            passes `False`, because `input()` would wait forever on MicroPython.
            Once it has, `install` and `search` don't ask either.
        timeout (int): Seconds to wait for each network to answer.

    Returns:
        bool: Whether the board is online, as far as Wi-Fi can tell.
    """
    global _never_ask
    if not prompt:
        _never_ask = True
    if _online():
        return True
    try:
        import wifi_manager
    except ImportError as exc:
        if str(exc) != "no module named 'wifi_manager'" and getattr(exc, "name", None) != "wifi_manager":
            raise
        print(
            "Not on Wi-Fi, and wifi_manager isn't here to join it. Use network.WLAN (MicroPython) "
            "or wifi.radio (CircuitPython) first, or install from a computer with mcuctl."
        )
        return False
    ask = getattr(wifi_manager, "connect_repl", None)
    if ask is None:
        # An older one, frozen into the firmware, joins only networks it knows.
        return bool(wifi_manager.connect(setup=False, timeout=timeout))
    return ask(prompt=prompt and not _never_ask, timeout=timeout)


def _each_package(found):
    """A `write` for `_get` that hands found() each package of an index.json, one at a time."""
    depth = 0
    quoted = escaped = False
    package = bytearray()

    def write(chunk):
        nonlocal depth, quoted, escaped, package
        for byte in chunk:
            if depth:
                package.append(byte)
            if quoted:
                if escaped:
                    escaped = False
                elif byte == 92:  # backslash
                    escaped = True
                elif byte == 34:  # double quote
                    quoted = False
            elif byte == 34:
                quoted = True
            elif byte == 123:  # {
                depth += 1
                if depth == 2:
                    package = bytearray(b"{")
            elif byte == 125:  # }
                depth -= 1
                if depth == 1:
                    found(json.loads(package))
                    package = bytearray()

    return write


def _indexes():
    """Where a bare name is looked for, in order."""
    return [INDEX, ADAFRUIT, UPSTREAM] if _CP else [INDEX, UPSTREAM]


def search(*words, index=None, prompt=True):
    """Print the packages whose name or description has every one of the words.

    With no words, it prints every package. It reads the index a piece at a time,
    so it needs little memory, but on a board it takes as long as the download.

    Args:
        words (str): What to look for, in any case.
        index (str): The index to search. By default the OmniPython index, then
            Adafruit's bundle on CircuitPython, then micropython-lib.
        prompt (bool): Whether `connect` may ask for Wi-Fi details.

    Raises:
        OSError: An index couldn't be read.
    """
    connect(prompt)
    words = [word.lower() for word in words]

    def found(package):
        name, description = package["name"], package.get("description", "")
        text = (name + " " + description).lower()
        for word in words:
            if word not in text:
                return
        print("%s %s  %s" % (name, package.get("version", ""), description))

    for source in [index.rstrip("/")] if index else _indexes():
        url = source + "/index.json"
        status = _request(url, _each_package(found))
        if status != 200:
            raise OSError("HTTP %d from %s" % (status, url))
        gc.collect()


def _channel(mpy):
    """The channel of the OmniPython index this board takes: its bytecode version, or "py".

    MicroPython's is the .mpy version it reads. CircuitPython reads .mpy files
    of its own, which change with its major version, so its channel is named
    for the major, as Adafruit's bundle names them: "10.x".
    """
    if not mpy:
        return "py"
    if _MP and hasattr(sys.implementation, "_mpy"):
        return sys.implementation._mpy & 0xFF
    if _CP and sys.implementation.version[0] in CP_MPY_MAJORS:
        return _CP_CHANNEL
    return "py"


def install(package, index=None, target=None, version=None, mpy=True, prompt=True, force=False, url_base=None):
    """Install a package and everything it needs.

    A package recorded in ROMFS is skipped when that copy runs ahead of the
    target and satisfies the requested version. The stock ROMFS image provides
    the Python implementation of `pygraphics`, so the skip also bypasses native
    build selection. With ``force=True``, omip installs a copy that you can import
    from a target ahead of the ROMFS library folder on `sys.path`.

    A package the firmware has frozen in is skipped, with a message, because a
    frozen module runs ahead of a copy in `/lib`. What it needs is still checked
    and installed. When the target folder comes before `.frozen` on `sys.path`,
    the copy would run, so nothing is skipped.

    Of a package the firmware has only part of frozen in, just the modules it
    lacks are installed, leaving out any a frozen `_omip_left_out` names.

    Args:
        package (str): A name on an index, or a `github:`, `gitlab:`, `codeberg:`
            or `http(s):` URL, as for `mip.install`. A name may end in
            `@version`, as in `"pygraphics@0.3.1"`.
        index (str): The index to use for the package. By default it looks on
            the OmniPython index, then Adafruit's bundle on CircuitPython
            (`omip.ADAFRUIT`), then micropython-lib.
        target (str): The folder to install into. By default the `lib` folder on
            `sys.path`. A package that names its own folder, as an app does,
            goes in that folder beside this one when it's a `lib` folder, and
            inside it otherwise: `target="/flash"` puts an app in
            `/flash/apps/<name>` and what it needs in `/flash/lib`.
        version (str): A version on an index, or a branch or tag for a URL.
        mpy (bool): Take compiled `.mpy` files on MicroPython, and on the
            CircuitPython majors in `CP_MPY_MAJORS`. Other platforms always
            take `.py`.
        prompt (bool): Whether `connect` may ask for Wi-Fi details.
        force (bool): Allow desktop-only packages on a microcontroller and
            packages whose firmware requirements are missing. Also let the
            named package replace native files with Python and install
            even when the firmware has it or the module it stands in for.
            Name a dependency itself to override its native or firmware copy.
        url_base (str): Where a package JSON given by URL finds the files its
            `urls` name relatively, in place of the JSON's own folder. A web
            page passes its own address when its package files sit beside it.

    Returns:
        bool: `True` once every file has landed. `False` when a package it
        brings didn't fit on the drive: it's skipped, with a message saying
        what it needed and what was free, the packages after it still land,
        and the last line lists what was left out.

    Raises:
        OSError: The package or something it needs isn't there, the target can't
            be written, the package itself doesn't fit (nothing is installed
            then, and the drive is left as it was), or files are missing afterwards. Unlike `mip.install`,
            which prints and returns, a failed install doesn't pass quietly.
    """
    if version is None and "@" in package and not _is_url(package):
        package, _, version = package.partition("@")
    _console_off_screen()
    # "/" stays itself: mip would read an empty target as its default, /lib.
    target = (target or _default_target()).rstrip("/") or "/"
    romfs = None if force else _romfs_copy(package, version, target)
    if romfs is not None:
        print("Skipping %s: %s is in %s" % (package, romfs[0], romfs[1]))
        return True
    _check_writable(target)
    if not connect(prompt) and _CP and (not prompt or _never_ask):
        raise OSError("Not online: the Wi-Fi join failed and this install may not ask for another network")

    plan = _Plan(_channel(mpy), target, force, url_base)
    indexes = [index.rstrip("/")] if index else _indexes()
    _walk(plan, package, version, indexes)
    if not _apply(plan):
        return False
    if plan.files or plan.empty:
        print("Installed %s in %s" % (package, plan.folder(plan.roots[0])))
    else:
        print("Nothing to install: the firmware has %s frozen in. %s" % (package, _how_to_replace()))
    return True


def _apply(plan):
    """Fetch what a walk found and put it in place, then write the records. Returns `install`'s answer.

    Every file is downloaded first, under a temporary name, and only once all
    of them are down do they take their real names, so a link that drops
    part way leaves every package as it was. A reset while they take their
    names leaves a note the next run finishes from (`_swap`), so the set is
    never half old and half new.
    A package that doesn't fit is skipped, and the files it staged go, so the
    space goes to the packages after it. When the one asked for doesn't fit,
    the install stops and every staged file goes.
    """
    _check_needs(plan)
    for spec, (owner, version) in plan.pins.items():
        if spec in plan.missing_features:
            continue
        if spec in plan.frozen:
            frozen = _firmware_packages().get(_record_name(spec))
            if frozen != version:
                raise OSError("%s needs %s exactly at %s. This firmware has %s frozen in. %s"
                              % (owner, _record_name(spec), version, frozen or "an unversioned copy", _how_to_replace()))
            if not any(entry[0] == spec for entry in plan.records):
                # All of it is frozen, so what the index provides doesn't land.
                continue
        have, where = plan.versions.get(spec, ("", None))
        if have != version:
            raise OSError("%s needs %s exactly at %s, but %s provides %s"
                          % (owner, spec, version, where, have or "no version"))
    gc.collect()
    del _made[:]
    if plan.libs != plan.target:
        _check_writable(plan.libs)
    _finish_swap(plan.libs)
    for root in plan.roots:
        if root[3]:
            _check_writable(root[3])

    # SSDP carries the same server for standalone installs. When both packages
    # land together, the umbrella owns the one copy and stages it only once.
    servers = {
        (_in(plan.folder(owner), path), short)
        for path, _, short, owner, entry in plan.files
        if entry[0] == "omnipython" and path in ("httpserver.py", "httpserver.mpy") and short
    }
    if servers:
        plan.files[:] = [
            item for item in plan.files
            if item[4][0] != "omnipython-web" or (_in(plan.folder(item[3]), item[0]), item[2]) not in servers
        ]

    # What isn't there already, by hash. The copies it replaces stay until the
    # new ones are down, so there has to be room for both.
    todo = []
    replacing = 0
    for item in plan.files:
        path, _, short, owner, entry = item
        dest = _in(plan.folder(owner), path)
        if _MP:
            # MicroPython imports a directory first, even without an initializer.
            parent = path.rpartition("/")[0]
            while parent:
                _protect_native(plan, entry, _in(plan.folder(owner), parent + ".mpy"), action="shadow")
                parent = parent.rpartition("/")[0]
        if path.endswith(".py"):
            # The source would load first, and recording it can remove its compiled sibling.
            _protect_native(plan, entry, dest[:-3] + ".mpy")
        if short and _matches(dest, short):
            print("Exists:", dest)
            continue
        todo.append(item)
        replacing += _size(dest)
        # A reset part way through an earlier run leaves its staged copy.
        if _exists(dest + ".part"):
            _remove(dest + ".part")
    _check_room(plan.libs, replacing)

    # Every file is fetched here rather than by mip.install, which has no
    # timeout and leaves an empty file behind when it fails.
    skipped = []
    staged = []
    free = _free(plan.libs)
    try:
        for path, source, _, owner, entry in todo:
            if any(entry is p for p in skipped):
                continue
            try:
                part = _fetch(path, source, None, plan.folder(owner))
            except OSError as exc:
                if not _full(exc, plan.folder(owner)):
                    raise
                if entry is plan.roots[0]:
                    # What was asked for doesn't fit: stop, and leave the drive as it was.
                    why = _why(exc) or "the drive is full"
                    if free is not None:
                        down = sum(_size(part) for part, _ in staged)
                        why = "the drive had %s free, %s came down, then %s" % (_kb(free), _kb(down, True), why)
                    raise OSError(
                        "Not enough room for %s: %s. Nothing was installed. Free some space and run it again"
                        % (_record_name(plan.roots[0][0]), why)
                    )
                _skip(entry, skipped, staged, _why(exc))
                _unmake()
                gc.collect()
                continue
            if part:
                staged.append((part, entry))
                if path.endswith(".mpy"):
                    _protect_native(plan, entry, part[:-5], part)
    except BaseException:
        for part, _ in staged:
            _remove(part)
        _unmake()
        raise

    parts = [part for part, entry in staged if not any(entry is p for p in skipped)]
    missing = []
    for path, _, _, owner, entry in plan.files:
        if any(entry is p for p in skipped):
            continue
        dest = _in(plan.folder(owner), path)
        if dest + ".part" not in parts and not _exists(dest):
            missing.append(path)
    if missing:
        for part in parts:
            _remove(part)
        raise OSError("%s can't be installed. Missing: %s" % (plan.roots[0][0], ", ".join(missing)))
    try:
        records, stale = _stage_records(plan, skipped, staged)
    except OSError:
        for part, _ in staged:
            _remove(part)
        _unmake()
        raise
    parts = [part for part, entry in staged if not any(entry is p for p in skipped)]
    # An app that isn't here yet can be left out. A skipped library, or an app
    # left at its old release, would mix two releases.
    if plan.pins and any(
        not any(entry is r for r in plan.roots) or _exists(_record_path(plan.libs, _record_name(entry[0]))) for entry in skipped
    ):
        for part in parts + records:
            _remove(part)
        _unmake()
        raise OSError("Not enough room for %s and its required releases. Nothing was installed" % plan.roots[0][0])
    _swap(plan.libs, parts + records, stale)
    if _MP:
        # An older package's folder may have been pruned by the swap.
        for path, _, _, owner, entry in plan.files:
            if path.endswith(".mpy") and not any(entry is p for p in skipped):
                folder = _in(plan.folder(owner), path[:-4])
                if _exists(folder, directory=True):
                    print("Keeping %s: it will load ahead of the newly installed .mpy" % folder)
    if skipped:
        print(
            "Not installed, for want of space: %s. Free some space, or install less, and run it again"
            % ", ".join(_record_name(entry[0]) for entry in skipped)
        )
        return False
    return True


def _size(path):
    """The size of the file at path, or 0 when there's none."""
    try:
        return os.stat(path)[6]
    except OSError:
        return 0


def _check_room(folder, needed):
    """Stop before anything is fetched when folder's drive lacks needed bytes, which replaced copies take while their new ones download.

    A drive that can't say how full it is is left to the install, which skips
    a package that doesn't fit.
    """
    if not needed:
        return
    try:
        stat = os.statvfs(folder)
    except (AttributeError, OSError):
        return
    free = stat[1] * stat[4]
    if free < needed:
        raise OSError(
            "Not enough room in %s: the new copies download beside the %d KB of files they replace, and %d KB is free. "
            "Free some space, or update fewer at once" % (folder, (needed + 1023) // 1024, free // 1024)
        )


def _finish_swaps():
    """Finish any install a reset stopped while it put files in place, in each library folder on `sys.path`."""
    for folder in sys.path:
        if isinstance(folder, str) and folder != ".frozen" and folder not in _ROMFS:
            _finish_swap(folder)


# Before anything reads what's installed.
_finish_swaps()
