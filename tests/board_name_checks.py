# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""``boarddev.name()``'s checks, runnable on CPython and unix MicroPython.

    python tests/board_name_checks.py           # from the repo root, or
    micropython tests/board_name_checks.py

A board's stores, IDs and ``settings.toml`` are fakes or scratch files put in ``sys.modules`` (``esp32``,
``machine``, ``microcontroller``), so every store runs on a desktop. Prints
``OK`` at the end; any failed check raises.
"""

import os
import sys

try:
    _here = __file__
except NameError:  # pragma: no cover
    _here = sys.argv[0]
_sep = "\\" if "\\" in _here else "/"
_dir = _here.rsplit(_sep, 1)[0] if _sep in _here else "."
sys.path.insert(0, _dir + _sep + ".." + _sep + "lib")

import boarddev  # noqa: E402

_TMP = os.getenv("TMPDIR") or "/tmp"


def check(cond, what):
    if not cond:
        raise AssertionError(what)


def raises(fn, *args):
    try:
        fn(*args)
    except ValueError as e:
        return str(e)
    raise AssertionError("no ValueError for %r" % (args,))


def test_rules():
    for good in ("kitchen", "Kitchen-2", "a", "x" * 20, "omnipython-a1b2c3", "123"):
        boarddev.check_name(good)
    check("at most 20" in raises(boarddev.check_name, "x" * 21), "21 characters")
    check("empty" in raises(boarddev.check_name, ""), "empty")
    check("letters, digits and hyphens" in raises(boarddev.check_name, "kitchen speaker"), "a space")
    check("letters, digits and hyphens" in raises(boarddev.check_name, "my_board"), "an underscore")
    check("letters, digits and hyphens" in raises(boarddev.check_name, "board.local"), "a dot")
    check("hyphen" in raises(boarddev.check_name, "-board"), "leading hyphen")
    check("hyphen" in raises(boarddev.check_name, "board-"), "trailing hyphen")
    check("string" in raises(boarddev.check_name, 42), "not a string")
    # name() refuses before it saves anything.
    raises(boarddev.name, "kitchen speaker")


def test_desktop():
    """This interpreter is a desktop: the env store and the computer's name."""
    boarddev.name(None)
    computer = boarddev.name()
    check(computer, "a desktop has a name")
    check("." not in computer, "the domain is cut off: %r" % computer)
    boarddev.name("kitchen")
    check(boarddev.name() == "kitchen", "set, then read")
    check(boarddev.env_get("OMNIPYTHON_BOARD_NAME") == "kitchen", "kept in the environment variable")
    boarddev.name(None)
    check(boarddev.name() == computer, "None goes back to the computer's name")


def test_browser():
    first = boarddev._name_default("micropython", "webassembly")
    check(first.startswith("omnipython-") and len(first) == 17, "omnipython- and six hex digits: %r" % first)
    int(first[11:], 16)
    check(boarddev._name_default("cpython", "emscripten") == first, "the same name for the whole page load")
    check(boarddev._name_store("cpython", "emscripten") == "env", "a browser keeps a saved name in the environment")


def test_android():
    """A phone has no machine module: its name comes from its ANDROID_ID, the same on every start."""

    class _Secure:
        ANDROID_ID = "android_id"

        @staticmethod
        def getString(resolver, key):
            check(resolver == "resolver" and key == "android_id", "asked for ANDROID_ID")
            return "9774d56d682e549c"

    class _Activity:
        @staticmethod
        def getContentResolver():
            return "resolver"

    def autoclass(name):
        if name == "org.kivy.android.PythonActivity":
            return type("PythonActivity", (), {"mActivity": _Activity})
        if name == "android.provider.Settings$Secure":
            return _Secure
        raise AssertionError("asked for %s" % name)

    _fake("jnius", autoclass=autoclass)
    sys.modules.pop("machine", None)  # Android has none
    try:
        first = boarddev._name_default("cpython", "android")
        check(first == "omnipython-2e549c", "the ANDROID_ID's last three bytes: %r" % first)
        check(boarddev._name_default("cpython", "android") == first, "the same name on every start")
    finally:
        _unfake("jnius")


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _exists(path):
    try:
        os.stat(path)
    except OSError:
        return False
    return True


def test_android_keeps_a_name():
    """A phone's root is read-only: a saved name goes in the app's files folder and survives a restart."""
    folder = _TMP + "/omnipython-android-private"
    try:
        os.mkdir(folder)
    except OSError:
        pass  # left by an earlier run
    path = folder + "/omnipython.json"
    _remove(path)
    saved_file, saved_env = boarddev._name_file, boarddev.env_get("ANDROID_PRIVATE")
    boarddev._name_file = lambda: saved_file("android")  # this interpreter's sys.platform can't be changed
    boarddev.env_set("ANDROID_PRIVATE", folder)
    try:
        check(boarddev._name_store("cpython", "android") == "file", "a phone keeps it in a file")
        check(saved_file("android") == path, "in the app's files folder: %r" % saved_file("android"))
        check(boarddev._name_read("file") is None, "nothing saved yet")
        boarddev._name_write("file", "kitchen")
        check(_exists(path), "written to the files folder")
        # A restart reads the same file with nothing else kept.
        check(boarddev._name_read("file") == "kitchen", "read back")
        boarddev._name_write("file", None)
        check(boarddev._name_read("file") is None, "forgotten")
        boarddev.env_set("ANDROID_PRIVATE", None)
        try:
            boarddev._name_write("file", "kitchen")
        except OSError as exc:
            check("ANDROID_PRIVATE" in str(exc), "says what is missing: %s" % exc)
        else:
            raise AssertionError("no OSError without a files folder")
    finally:
        boarddev._name_file = saved_file
        boarddev.env_set("ANDROID_PRIVATE", saved_env)
        _remove(path)
        os.rmdir(folder)


class _NVS:
    blobs = {}

    def __init__(self, namespace):
        self.ns = namespace

    def get_blob(self, key, buf):
        data = _NVS.blobs.get((self.ns, key))
        if data is None:
            raise OSError(-0x1102)  # ESP_ERR_NVS_NOT_FOUND
        buf[: len(data)] = data
        return len(data)

    def set_blob(self, key, data):
        _NVS.blobs[(self.ns, key)] = bytes(data)

    def erase_key(self, key):
        if (self.ns, key) not in _NVS.blobs:
            raise OSError(-0x1102)
        del _NVS.blobs[(self.ns, key)]

    def commit(self):
        pass


class _Module:
    pass


def _fake(name, **attrs):
    m = _Module()
    for k, v in attrs.items():
        setattr(m, k, v)
    sys.modules[name] = m


def _unfake(*names):
    for n in names:
        sys.modules.pop(n, None)


def test_esp32():
    _fake("esp32", NVS=_NVS)
    _fake("machine", unique_id=lambda: b"\x24\x6f\x28\xa1\xb2\xc3")
    try:
        store = boarddev._name_store("micropython", "esp32")
        check(store == "nvs", "an ESP32 keeps it in NVS, not %r" % store)
        check(boarddev._name_read(store) is None, "nothing saved yet")
        check(boarddev._name_default("micropython", "esp32") == "omnipython-a1b2c3", "the unique ID's last three bytes")
        boarddev._name_write(store, "kitchen")
        check(_NVS.blobs[("omnipython", "board_name")] == b"kitchen", "namespace omnipython, key board_name")
        check(boarddev._name_read(store) == "kitchen", "read back")
        boarddev._name_write(store, None)
        check(boarddev._name_read(store) is None, "forgotten")
        boarddev._name_write(store, None)  # forgetting twice is fine
    finally:
        _unfake("esp32", "machine")


class _WLAN:
    STA_IF = 0
    mac = b""

    def __init__(self, interface):
        pass

    def config(self, key):
        return _WLAN.mac


def test_esp32_mac():
    """A C6, H2 or S31 reads an EUI-64 cut to six bytes from unique_id(): the name comes from the station's MAC."""
    _fake("esp32", NVS=_NVS)
    _fake("board_peripherals", PERIPHERALS=("wlan",))
    _fake("network", WLAN=_WLAN, STA_IF=0)
    try:
        for mac, eui in ((b"\x1c\x29\x04\xd0\xa2\x3a", b"\x1c\x29\x04\xff\xfe\xd0"), (b"\x1c\x29\x04\xd0\x1d\x00", b"\x1c\x29\x04\xff\xfe\xd0")):
            _WLAN.mac = mac
            _fake("machine", unique_id=lambda eui=eui: eui)
            want = "omnipython-" + "".join("%02x" % b for b in mac[3:])
            got = boarddev._name_default("micropython", "esp32")
            check(got == want, "the MAC's last three bytes, not the EUI-64's: %r" % got)
        _unfake("network")
        check(boarddev._name_default("micropython", "esp32") == "omnipython-fffed0", "without Wi-Fi, the unique ID")
    finally:
        _unfake("esp32", "machine", "network", "board_peripherals")


def test_esp32_without_radio():
    probes = []

    def wlan(interface):
        probes.append(interface)
        raise RuntimeError("Wifi Unknown Error 0xffffffff")

    _fake("machine", unique_id=lambda: b"\x24\x6f\x28\xa1\xb2\xc3")
    _fake("network", WLAN=wlan, STA_IF=0)
    _fake("board_peripherals", PERIPHERALS=("ethernet",))
    try:
        check(boarddev._name_default("micropython", "esp32") == "omnipython-a1b2c3", "an Ethernet board names itself before Wi-Fi")
        check(not probes, "an Ethernet board never probes WLAN")
        _fake("board_peripherals", PERIPHERALS=("wlan",))
        check(boarddev._name_default("micropython", "esp32") == "omnipython-a1b2c3", "a failed Wi-Fi probe uses the unique ID")
        check(probes == [0], "the failed WLAN probe runs once")
    finally:
        _unfake("machine", "network", "board_peripherals")


def test_other_ports():
    _fake("machine", unique_id=lambda: b"\xe6\x61\x41\x04\x03\x5a\x2b\x2c")
    saved = boarddev._name_file
    path = _TMP + "/omnipython-name-check.json"
    boarddev._name_file = lambda: path
    try:
        store = boarddev._name_store("micropython", "rp2")
        check(store == "file", "an rp2 keeps it in a file, not %r" % store)
        check(boarddev._name_default("micropython", "rp2") == "omnipython-5a2b2c", "the unique ID's last three bytes")
        boarddev._name_write(store, None)
        check(boarddev._name_read(store) is None, "nothing saved yet")
        boarddev._name_write(store, "garage")
        check(boarddev._name_read(store) == "garage", "read back")
        boarddev._name_write(store, None)
        check(boarddev._name_read(store) is None, "forgotten")
    finally:
        boarddev._name_file = saved
        _unfake("machine")
    check(saved().endswith("/omnipython.json"), "the file is omnipython.json")


def test_circuitpython():
    class _Cpu:
        uid = bytearray(b"\x01\x02\x03\x0a\x0b\x0c")

    _fake("microcontroller", cpu=_Cpu())
    try:
        check(boarddev._name_store("circuitpython", "Espressif") == "toml", "CircuitPython keeps it in settings.toml")
        check(boarddev._name_store("circuitpython", "linux") == "env", "CircuitPython's unix port has no drive: the environment")
        check(boarddev._name_default("circuitpython", "Espressif") == "omnipython-0a0b0c", "cpu.uid's last three bytes")
    finally:
        _unfake("microcontroller")
    path = _TMP + "/omnipython-settings-check.toml"
    with open(path, "w") as f:
        f.write('CIRCUITPY_WIFI_SSID = "home"\nOMNIPYTHON_BOARD_NAME = "old"\nCIRCUITPY_WEB_API_PORT = 80\n')
    boarddev._toml_write(path, "OMNIPYTHON_BOARD_NAME", "kitchen")
    with open(path) as f:
        text = f.read()
    check(text == 'CIRCUITPY_WIFI_SSID = "home"\nCIRCUITPY_WEB_API_PORT = 80\nOMNIPYTHON_BOARD_NAME = "kitchen"\n', "replaced: %r" % text)
    boarddev._toml_write(path, "OMNIPYTHON_BOARD_NAME", None)
    with open(path) as f:
        text = f.read()
    check(text == 'CIRCUITPY_WIFI_SSID = "home"\nCIRCUITPY_WEB_API_PORT = 80\n', "removed: %r" % text)
    os.remove(path)
    boarddev._toml_write(path, "OMNIPYTHON_BOARD_NAME", "fresh")
    with open(path) as f:
        check(f.read() == 'OMNIPYTHON_BOARD_NAME = "fresh"\n', "a new settings.toml")
    # The same key under a [table] is another setting, and other bytes are kept as they are.
    tail = b'# caf\xe9\n[t]\nOMNIPYTHON_BOARD_NAME = "keep"\n'
    with open(path, "wb") as f:
        f.write(b'OMNIPYTHON_BOARD_NAME = "a"\n' + tail)
    boarddev._toml_write(path, "OMNIPYTHON_BOARD_NAME", "new")
    with open(path, "rb") as f:
        data = f.read()
    check(data == b'# caf\xe9\nOMNIPYTHON_BOARD_NAME = "new"\n[t]\nOMNIPYTHON_BOARD_NAME = "keep"\n', "above the table: %r" % data)
    os.remove(path)


def _read(path):
    with open(path) as f:
        return f.read()


def test_settings_name():
    """On a MicroPython board a name in settings.toml wins, and name(None) clears both places."""
    path = _TMP + "/omnipython-name-settings-check.toml"
    saved = (boarddev._settings_path, boarddev._name_file)
    boarddev._settings_path = lambda platform=None: path
    json_path = _TMP + "/omnipython-name-settings-check.json"
    boarddev._name_file = lambda: json_path
    _fake("esp32", NVS=_NVS)
    _NVS.blobs.clear()
    start = '# the network\nSSID = "home"\nOMNIPYTHON_BOARD_NAME = "fromfile"  # mine\nPORT = 80\n'
    try:
        for store in ("nvs", "file"):
            with open(path, "w") as f:
                f.write(start)
            if store == "nvs":
                _NVS.blobs[("omnipython", "board_name")] = b"stale"
            else:
                with open(json_path, "w") as f:
                    f.write('{"board_name": "stale"}')
            check(boarddev._name_read(store) == "fromfile", "%s: the file's name wins over the saved one" % store)
            boarddev._name_write(store, "renamed")
            text = _read(path)
            check(text == '# the network\nSSID = "home"\nPORT = 80\nOMNIPYTHON_BOARD_NAME = "renamed"\n', "%s: other lines kept: %r" % (store, text))
            check(boarddev._name_read(store) == "renamed", "%s: read back" % store)
            boarddev._name_write(store, None)
            check(_read(path) == '# the network\nSSID = "home"\nPORT = 80\n', "%s: the line is gone, the rest kept" % store)
            check(boarddev._name_read(store) is None, "%s: the stale name can't come back" % store)
        # Without a name in the file, a new name goes where it always did, and the file isn't made.
        os.remove(path)
        boarddev._name_write("nvs", "kitchen")
        check(boarddev._name_read("nvs") == "kitchen", "saved in NVS")
        try:
            open(path).close()
            raise AssertionError("settings.toml was made for a name that didn't need it")
        except OSError:
            pass
        boarddev._name_write("nvs", None)
        # A table after the name's line: the new line stays above it.
        with open(path, "w") as f:
            f.write('OMNIPYTHON_BOARD_NAME = "a"\n[wifi]\nssid = "x"\n')
        boarddev._name_write("nvs", "b")
        check(_read(path) == 'OMNIPYTHON_BOARD_NAME = "b"\n[wifi]\nssid = "x"\n', "above the table: %r" % _read(path))
        check(boarddev._name_read("nvs") == "b", "still read")
        # A file that can't be written says so without naming CIRCUITPY.
        boarddev._settings_path = lambda platform=None: _TMP + "/no-such-folder/settings.toml"
        try:
            boarddev._toml_write(boarddev._settings_path(), "OMNIPYTHON_BOARD_NAME", "x")
            raise AssertionError("no OSError for an unwritable settings.toml")
        except OSError as e:
            check("CIRCUITPY" not in str(e) and "settings.toml" in str(e), "the message: %s" % e)
    finally:
        boarddev._settings_path, boarddev._name_file = saved
        _unfake("esp32")
        _NVS.blobs.clear()
        for leftover in (path, json_path):
            try:
                os.remove(leftover)
            except OSError:
                pass


def main():
    test_rules()
    test_desktop()
    test_browser()
    test_android()
    test_android_keeps_a_name()
    test_esp32()
    test_esp32_mac()
    test_esp32_without_radio()
    test_other_ports()
    test_circuitpython()
    test_settings_name()
    print("OK")


main()
