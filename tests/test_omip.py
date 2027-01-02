# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""lib/omip.py installs across two indexes, on each interpreter it runs on.

Two small index trees are served from this machine: "ours", whose packages name
what they need from the other under `upstream`, and a stand-in for
micropython-lib. CircuitPython runs get a third, a stand-in for the copy of
Adafruit's bundle. Nothing reaches the internet. CircuitPython's unix build has no
sockets, so its run replaces socketpool, ssl and wifi with fakes that answer from
the same trees: that proves omip's HTTP parsing and file handling, not a real TLS
connection or a real radio.
"""

import ast
import contextlib
import hashlib
import http.server
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

_TESTS = Path(__file__).resolve().parent
if str(_TESTS) not in sys.path:
    sys.path.insert(0, str(_TESTS))
import _mprun  # noqa: E402

LIB = _TESTS.parent / "lib"
MPY_CHANNEL = "6"
# The CircuitPython .mpy channels the OmniPython index has, one per major.
CP_CHANNELS = ("10.x", "11.x")
STOCK_UMBRELLA = dict.fromkeys(
    ("avmp4mux.py", "backends.py", "boardssdp.py", "inputevents.py",
     "keycodes.py", "netsockets.py", "orientation.py"),
    "",
)


class PackageJsonSpec(unittest.TestCase):
    def test_each_key_omip_reads_is_in_the_spec(self):
        source = ast.parse((LIB / "omip.py").read_text(encoding="utf-8"))
        spec = (LIB.parent / "docs/reference/omip-package-json.md").read_text(encoding="utf-8")
        keys = set()
        # Package JSON is held in body. Include get(), subscripts and membership tests.
        for node in ast.walk(source):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
                obj, key = node.func.value, node.args[0]
            elif isinstance(node, ast.Subscript):
                obj, key = node.value, node.slice
            elif isinstance(node, ast.Compare) and isinstance(node.ops[0], (ast.In, ast.NotIn)):
                obj, key = node.comparators[0], node.left
            else:
                continue
            if isinstance(obj, ast.Name) and obj.id == "body" and isinstance(key, ast.Constant):
                keys.add(key.value)
        self.assertEqual(sorted(key for key in keys if f"`{key}`" not in spec), [])


class NativeRepresentation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("omip_native_test", LIB / "omip.py")
        cls.omip = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.omip)

    def test_stock_tag_fixtures_and_unknowns(self):
        probe = self.omip._object_repr_from_ids
        for small, qstrs, expected in (
            ((1, 3, 5), (186, 170), "A"),
            ((1, 5, 9), (19, 27), "B"),
            ((1, 3, 5), (0x16, 0x26), "C"),
            ((0x1000000000001, 0x1000000000003, 0x1000000000005),
             (0x2000000000001, 0x2000000000003), "D"),
            ((1, 3, 5), (186, 186), None),
            ((1, 3, 5), (186, 171), None),
            ((1, 3, 5), (1, 3), None),
            ((1, 3, 5), (0x2000000000001, 0x2000000000003), None),
        ):
            self.assertEqual(probe(small, qstrs), expected)

    def test_unsupported_identity_is_unknown(self):
        with mock.patch.object(self.omip, "_MP", False):
            self.assertIsNone(self.omip._object_repr())
        identity = type("Identity", (), {"version": (1, 30, 0)})()
        with mock.patch.object(self.omip, "_MP", True), mock.patch.object(self.omip.sys, "implementation", identity):
            self.assertIsNone(self.omip._object_repr())

    def object_repr(self, version, banner):
        identity = type("Identity", (), {"version": version})()
        with mock.patch.object(self.omip, "_MP", True), mock.patch.object(self.omip.sys, "implementation", identity), \
                mock.patch.object(self.omip.sys, "version", banner), \
                mock.patch.object(self.omip, "_object_repr_from_ids", return_value="A") as probe:
            result = self.omip._object_repr()
            self.assertEqual(probe.called, result is not None)
            return result

    def test_releases_from_1_29_are_probed(self):
        # sys.version as the boards and bin/micropython print it.
        for version, banner in (
            ((1, 29, 0, ""), "3.4.0; MicroPython v1.29.0 on 2026-12-01"),
            ((1, 30, 0, ""), "3.4.0; MicroPython v1.30.0 on 2026-12-31"),
            ((1, 30, 0, "preview"), "3.4.0; MicroPython v1.30.0-preview.395.gced2dfa37c on 2026-12-31"),
            ((1, 30, 0, "preview"), "3.4.0; MicroPython v1.30.0-preview.478.g2c0bd59892 on 2026-12-21"),
            ((1, 30, 1, ""), "3.4.0; MicroPython v1.30.1 on 2027-01-10"),
            ((1, 31, 0, ""), "3.4.0; MicroPython v1.31.0 on 2027-03-01"),
        ):
            with self.subTest(banner=banner):
                self.assertEqual(self.object_repr(version, banner), "A")

    def test_other_identities_are_not_probed(self):
        for version, banner in (
            ((1, 28, 0, ""), "3.4.0; MicroPython v1.28.0 on 2026-06-01"),
            ((2, 0, 0, ""), "3.4.0; MicroPython v2.0.0 on 2027-06-01"),
            ((1, 30, 0, ""), "3.4.0; MicroPython v1.29.0 on 2026-12-01"),
            ((1, 30, 0, ""), "3.4.0; MicroPython v1.30.00 on 2026-12-31"),
            ((1, 30, 0, ""), "3.4.0; Fork of MicroPython v1.30.0 on 2026-12-31"),
            ((1, 30, 0, ""), "Fork of MicroPython v1.30.0 on 2026-12-31"),
            ((1, 30, 0, ""), "3.4.0; CircuitPython v1.30.0 on 2026-12-31"),
            ((1, 30, 0), "3.4.0; MicroPython v1.30.0 on 2026-12-31"),
        ):
            with self.subTest(banner=banner):
                self.assertIsNone(self.object_repr(version, banner))

    def test_soft_float_arm_firmware_uses_armv6m_when_available(self):
        newer = {"armv7emsp": {"A": [["hard.mpy", "1"]]}, "armv7em": {"A": [["other.mpy", "2"]]}}
        builds = {"6.3": {**newer, "armv6m": {"A": [["portable.mpy", "3"]]}}}
        identity = type("Identity", (), {"_mpy": (7 << 10) | (3 << 8) | 6})()
        cases = (
            ("rp2", (1, 29, 0, ""), "v1.29.0", "portable.mpy"),
            ("mimxrt", (1, 29, 0, ""), "v1.29.0", "portable.mpy"),
            ("stm32", (1, 29, 0, ""), "v1.29.0", "hard.mpy"),
            ("rp2", (1, 30, 0, "preview"), "v1.30.0-preview.478.g2c0bd59892", "hard.mpy"),
            ("mimxrt", (1, 30, 0, "preview"), "v1.30.0-preview.395.gced2dfa37c", "hard.mpy"),
        )
        with mock.patch.object(self.omip, "_MP", True), mock.patch.object(self.omip.sys, "implementation", identity):
            for port, version, banner, expected in cases:
                identity.version = version
                with self.subTest(port=port, version=version), \
                        mock.patch.object(self.omip.sys, "platform", port), \
                        mock.patch.object(self.omip.sys, "version", "3.4.0; MicroPython " + banner + " on 2026-12-31"), \
                        mock.patch.object(self.omip, "_object_repr_from_ids", return_value="A"):
                    files, _ = self.omip._pick_native("gfx", builds, (), (), False)
                    self.assertEqual(files[0][0], expected)
                    if expected == "portable.mpy":
                        with self.assertRaisesRegex(OSError, r"No native gfx.*Verified builds:.*armv7emsp"):
                            self.omip._pick_native("gfx", {"6.3": newer}, (), (), False)

    def test_matching_representation_is_required_for_each_arm_candidate(self):
        builds = {"6.3": {"armv7emsp": {"A": [["exact.mpy", "1"]]},
                           "armv6m": {"A": [["fallback.mpy", "2"]]}}}
        with mock.patch.object(self.omip, "_MP", True), mock.patch.object(self.omip, "_native_here", return_value=("6.3", 7)):
            with mock.patch.object(self.omip, "_object_repr", return_value="C"):
                self.assertEqual(self.omip._pick_native("gfx", builds, [["gfx.py", "3"]], (), False)[0], [["gfx.py", "3"]])
                self.assertEqual(self.omip._pick_native("gfx", builds, (), (), True), ((), ()))
                with self.assertRaisesRegex(OSError, "object representation C.*Verified builds:.*object representation A"):
                    self.omip._pick_native("gfx", builds, (), (), False)
            with mock.patch.object(self.omip, "_object_repr", return_value="A"):
                self.assertEqual(self.omip._pick_native("gfx", builds, (), (), False)[0], [["exact.mpy", "1"]])
                del builds["6.3"]["armv7emsp"]
                self.assertEqual(self.omip._pick_native("gfx", builds, (), (), False)[0], [["fallback.mpy", "2"]])
        with mock.patch.object(self.omip, "_MP", True), mock.patch.object(self.omip, "_native_here", return_value=("6.3", 4)), mock.patch.object(self.omip, "_object_repr", return_value="A"):
            self.assertEqual(self.omip._pick_native("gfx", builds, (), (), False)[0], [["fallback.mpy", "2"]])
        with mock.patch.object(self.omip, "_MP", True), mock.patch.object(self.omip, "_native_here", return_value=("6.3", 4)), mock.patch.object(self.omip, "_object_repr", return_value=None):
            with mock.patch("builtins.print") as show:
                self.assertEqual(self.omip._pick_native("gfx", builds, [["gfx.py", "3"]], (), False)[0], [["gfx.py", "3"]])
                self.assertEqual(self.omip._pick_native("gfx", builds, (), (), True), ((), ()))
            self.assertIn("object representation unknown", show.call_args_list[0].args[0])
            self.assertIn("installing the Python one", show.call_args_list[0].args[0])
            self.assertIn("object representation unknown", show.call_args_list[1].args[0])
            self.assertIn("Skipping gfx", show.call_args_list[1].args[0])
            with self.assertRaisesRegex(OSError, "object representation unknown.*No verified native builds"):
                self.omip._pick_native("gfx", {}, (), (), False)


def write_package(root, name, files, channels=("py", MPY_CHANNEL) + CP_CHANNELS, **keys):
    """Add a package to an index tree, on the py and bytecode channels unless told others."""
    hashes = []
    for path, text in files.items():
        data = text.encode()
        short = hashlib.sha256(data).hexdigest()[:8]
        out = root / "file" / short[:2] / short
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        hashes.append([path, short])
    body = dict(v=1, version="1.0", hashes=hashes)
    body.update(keys)
    for channel in channels:
        folder = root / "package" / channel / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "latest.json").write_text(json.dumps(body), encoding="utf-8")


def write_native(root, name, python_files, builds, channels=(MPY_CHANNEL,) + CP_CHANNELS):
    """A package with a native module: builds is {".mpy version": {"arch": {path: text}}}."""
    native = {}
    for version, archs in builds.items():
        native[version] = {}
        for arch, files in archs.items():
            listed = []
            for path, text in files.items():
                data = text.encode()
                short = hashlib.sha256(data).hexdigest()[:8]
                out = root / "file" / short[:2] / short
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(data)
                listed.append([path, short])
            native[version][arch] = {"A": listed}
    write_package(root, name, python_files, channels=channels, native_v2=native)


# MicroPython's native architectures, by the number sys.implementation._mpy carries.
ARCHS = ("", "x86", "x64", "armv6", "armv6m", "armv7m", "armv7em", "armv7emsp", "armv7emdp", "xtensa", "xtensawin", "rv32imc", "rv64imc")


def write_micropython_config(root, name, text, module="board_config", **keys):
    """A MicroPython board config as the index has one: source on py, compiled on the others."""
    write_package(root, name, {module + ".py": text}, channels=["py"], **keys)
    write_package(root, name, {module + ".mpy": text}, channels=(MPY_CHANNEL,) + CP_CHANNELS, **keys)


def files_in(folder):
    """The files under folder, as sorted relative paths, leaving out omip's records of what it installed."""
    return sorted(
        p.relative_to(folder).as_posix()
        for p in Path(folder).rglob("*")
        if p.is_file() and ".omip-installed" not in p.relative_to(folder).parts
    )


def records_in(folder):
    """``{name: [version, file, ...]}`` for each record omip keeps in a library folder."""
    found = {}
    for path in sorted((Path(folder) / ".omip-installed").glob("*")):
        found[path.name] = path.read_text(encoding="utf-8").splitlines()
    return found


def write_index(root, *packages):
    """Write an index.json as the real indexes do, with nested versions in each package."""
    rows = [
        {"name": name, "version": "1.0", "description": text, "versions": {"py": ["1.0"]}, "path": name}
        for name, text in packages
    ]
    (root / "index.json").write_text(json.dumps({"v": 2, "packages": rows}, indent=2), encoding="utf-8")


KIT = b"RIFF" + bytes(range(256)) * 8


def build_indexes(scratch):
    """Returns the (ours, upstream) index trees. `drop_upstream` tests plant faults in them."""
    ours = scratch / "ours"
    upstream = scratch / "upstream"
    write_package(
        upstream,
        "aioble",
        {"aioble/__init__.py": "from .core import NAME\n", "aioble/core.py": 'NAME = "aioble"\n'},
    )
    write_package(upstream, "sdcard", {"sdcard.py": "CARD = True\n"})
    write_package(upstream, "only-upstream", {"only_upstream.py": "HERE = True\n"})
    write_package(
        ours,
        "bledev",
        {"bledev/__init__.py": "import aioble\n"},
        upstream=[["aioble", "latest"]],
        circuitpython=[["asyncio", "latest"]],
    )
    write_package(ours, "needs-only-upstream", {"needs_only.py": "N = True\n"}, upstream=[["only-upstream", "latest"]])
    write_package(ours, "gt911", {"gt911.py": "TOUCH = True\n"})
    write_package(ours, "core", {"core.py": "CORE = True\n"})
    write_package(
        ours,
        "board",
        {"board_config.py": "BOARD = True\n"},
        deps=[["core", "latest"], ["gt911", "latest"]],
        upstream=[["sdcard", "latest"]],
    )
    # Its upstream need sits on a dep, not on the package you asked for.
    write_package(ours, "wrapper", {"wrapper.py": "W = True\n"}, deps=[["bledev", "latest"]])
    # asyncio is frozen into every unix MicroPython, so these test skipping what the firmware froze.
    write_package(upstream, "asyncio", {"asyncio/__init__.py": "COPY = True\n", "asyncio/core.py": "COPY = True\n"})
    write_package(ours, "async-user", {"async_user.py": "import asyncio\n"}, upstream=[["asyncio", "latest"]])
    # Its one module is in the firmware's ROMFS folder in the tests that make one.
    write_package(ours, "rom-user", {"romonly.py": "COPY = True\n"})
    write_package(ours, "frozen-core", {"asyncio/__init__.py": "COPY = True\n"})
    # micropython is built into every unix MicroPython: beside a frozen module it counts, alone it doesn't.
    write_package(ours, "frozen-and-built-in", {"asyncio/__init__.py": "COPY = True\n", "micropython.py": "COPY = True\n"})
    write_package(ours, "built-in-only", {"micropython.py": "COPY = True\n"})
    # asyncio frozen and left_out not: only left_out lands, unless the firmware left it out on purpose.
    write_package(ours, "partly-frozen", {"asyncio/__init__.py": "COPY = True\n", "left_out.py": "COPY = True\n"})
    # The stand-in for a module: skipped where the firmware has it, installed where it doesn't.
    write_package(ours, "stand-in-built-in", {"micropython.py": "COPY = True\n"}, stands_in_for="micropython")
    write_package(ours, "stand-in-frozen", {"asyncio/__init__.py": "COPY = True\n"}, stands_in_for="asyncio")
    write_package(ours, "stand-in-absent", {"absent.py": "COPY = True\n"}, stands_in_for="no_such_module")
    write_package(ours, "needs-stand-in", {"needs.py": "N = True\n"}, deps=[["stand-in-built-in", "latest"]])
    write_package(ours, "on-frozen", {"on_frozen.py": "F = True\n"}, deps=[["frozen-core", "latest"], ["gt911", "latest"]])
    # An app that needs a frozen package twice over: once itself, once through another of its needs.
    write_package(
        ours, "frozen-app", {"__init__.py": "A = True\n"}, target="apps/frozen_app",
        deps=[["frozen-core", "latest"], ["on-frozen", "latest"]],
    )
    # A spibus-like need that only MicroPython should get.
    write_package(ours, "mp-only-need", {"mp_only.py": "M = True\n"}, micropython=[["gt911", "latest"]])
    # omnipython-stock stands in for omnipython once installed: a board's dep on it is met.
    write_package(ours, "omnipython", {"omnipython_full.py": "FULL = True\n", "httpserver.py": "STOCK = False\n"})
    write_package(ours, "omnipython-stock", {"httpserver.py": "STOCK = True\n", **STOCK_UMBRELLA})
    write_package(ours, "stock-board", {"board_config.py": "B = True\n"}, deps=[["omnipython", "latest"], ["gt911", "latest"]])
    # A board config that needs a newer omnipython than some boards carry, as one
    # that passes displaydev an argument an older copy doesn't take.
    write_package(ours, "needs-new-core", {"board_config.py": "B = True\n"}, deps=[["omnipython", ">=0.8.3.dev4"], ["gt911", "latest"]])
    # asyncio is frozen into every unix MicroPython: a need on the package that holds it.
    write_package(ours, "needs-new-frozen", {"needs_frozen.py": "N = True\n"}, deps=[["frozen-core", ">=2.0"]])
    # A board with a config for each interpreter, one with only MicroPython's (its
    # CircuitPython one only on the untested index), and one with only CircuitPython's.
    write_micropython_config(ours, "twin-board", "import machine\nKIND = 'mp'\n", deps=[["core", "latest"]])
    write_package(ours, "cp-twin-board", {"board_config.py": "KIND = 'cp'\n"}, deps=[["core", "latest"]])
    write_micropython_config(ours, "mp-only-board", "import machine\n")
    write_package(ours / "untested", "cp-mp-only-board", {"board_config.py": "KIND = 'cp'\n"})
    write_package(ours, "cp-solo-board", {"board_config.py": "KIND = 'cp'\n"})
    # A board whose package is its peripherals only, with no board_config, for each interpreter.
    write_micropython_config(ours, "twin-peripherals", "import machine\nKIND = 'mp'\n", module="board_peripherals")
    write_package(ours, "cp-twin-peripherals", {"board_peripherals.py": "KIND = 'cp'\n"})
    write_package(ours, "broken-dep", {"broken_dep.py": "B = True\n"}, deps=[["no-such-dep", "latest"]])
    write_package(ours, "broken-upstream", {"broken_up.py": "B = True\n"}, upstream=[["no-such-upstream", "latest"]])
    (ours / "repo" / "pkg").mkdir(parents=True)
    (ours / "repo" / "pkg" / "pkg.py").write_text("PKG = True\n", encoding="utf-8")
    (ours / "repo" / "single.py").write_text("SINGLE = True\n", encoding="utf-8")
    (ours / "repo" / "pkg" / "package.json").write_text(
        json.dumps({"urls": [["pkg.py", "pkg.py"]], "deps": [["core", "latest"]], "upstream": [["sdcard", "latest"]]}),
        encoding="utf-8",
    )
    # A GitHub package.json names micropython-lib's in deps, for stock mip, and under upstream.
    # micropython-lib has no CircuitPython channels.
    write_package(upstream, "mp-driver", {"mp_driver.py": "D = True\n"}, channels=("py", MPY_CHANNEL))
    (ours / "repo" / "driven").mkdir(parents=True)
    (ours / "repo" / "driven" / "driven.py").write_text("DRIVEN = True\n", encoding="utf-8")
    (ours / "repo" / "driven" / "package.json").write_text(
        json.dumps(
            {"urls": [["driven.py", "driven.py"]], "deps": [["mp-driver", "latest"], ["core", "latest"]], "upstream": [["mp-driver", "latest"]]}
        ),
        encoding="utf-8",
    )
    # A file fetched by URL, as a SoundFont is: one entry gives its sha256, one doesn't.
    (ours / "repo" / "kit").mkdir(parents=True)
    (ours / "repo" / "kit" / "kit.sf2").write_bytes(KIT)
    (ours / "repo" / "kit" / "loose.sf2").write_bytes(KIT)
    (ours / "repo" / "kit" / "package.json").write_text(
        json.dumps(
            {
                "urls": [["kit.sf2", "kit.sf2"], ["loose.sf2", "loose.sf2"]],
                "url_hashes": [["kit.sf2", hashlib.sha256(KIT).hexdigest()]],
            }
        ),
        encoding="utf-8",
    )
    # An app: its own files in a folder of its own, what it needs in the library folder.
    (ours / "repo" / "app").mkdir(parents=True)
    (ours / "repo" / "app" / "__init__.py").write_text("APP = True\n", encoding="utf-8")
    (ours / "repo" / "app" / "app.json").write_text('{"name": "app"}\n', encoding="utf-8")
    (ours / "repo" / "app" / "package.json").write_text(
        json.dumps(
            {
                "target": "apps/app",
                "urls": [["__init__.py", "__init__.py"], ["app.json", "app.json"]],
                "deps": [["bledev", "latest"], ["gt911", "latest"]],
            }
        ),
        encoding="utf-8",
    )
    write_index(ours, ("bledev", "Bluetooth for boards"), ("gt911", 'Touch, with {braces} and a "quote"'))
    write_index(upstream, ("aioble", "Asyncio Bluetooth"), ("sdcard", "SD cards"))
    return ours, upstream


ADAFRUIT_MAJORS = ("9.x", "10.x", "11.x", "12.x")


def build_adafruit(scratch):
    """A stand-in for the copy of Adafruit's bundle: one channel per CircuitPython major version.

    Each channel's adafruit_ticks says which channel it came from.
    """
    root = scratch / "adafruit"
    for channel in ADAFRUIT_MAJORS:
        write_package(root, "adafruit_ticks", {"adafruit_ticks.py": "CHANNEL = %r\n" % channel}, channels=[channel])
    write_package(
        root,
        "asyncio",
        {"asyncio/__init__.py": "from adafruit_ticks import CHANNEL\n"},
        channels=ADAFRUIT_MAJORS,
        deps=[["adafruit_ticks", "latest"]],
    )
    write_package(
        root,
        "adafruit_display_text",
        {"adafruit_display_text/__init__.py": "from adafruit_ticks import CHANNEL\n"},
        channels=ADAFRUIT_MAJORS,
        deps=[["adafruit_ticks", "latest"]],
    )
    # A name both have: ours is the one a bare name gets.
    write_package(root, "gt911", {"gt911.py": "ADAFRUITS = True\n"}, channels=ADAFRUIT_MAJORS)
    write_index(root, ("adafruit_ticks", "Work with intervals and deadlines"), ("asyncio", "Cooperative multitasking"))
    return root


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        self.server.requests.append(self.path)


def serve(directory):
    def handler(*args, **kwargs):
        return _Quiet(*args, directory=str(directory), **kwargs)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.requests = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, "http://127.0.0.1:%d" % server.server_address[1]


class _Stall(http.server.BaseHTTPRequestHandler):
    """Sends the start of a file, then nothing, as a download that stalls."""

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "1000")
        self.end_headers()
        self.wfile.write(b"PART = 1\n")
        self.wfile.flush()
        self.server.release.wait(10)

    def log_message(self, *args):
        pass


class _StallOnce(_Stall):
    """Stalls on the first request, then sends the whole file, as a Wi-Fi link that recovers."""

    def do_GET(self):
        self.server.seen += 1
        if self.server.seen == 1:
            _Stall.do_GET(self)
            return
        body = b'{"urls": []}' if self.path.endswith(".json") else b"WHOLE = 1\n"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _Trickle(http.server.BaseHTTPRequestHandler):
    """Sends a large file 512 bytes at a time, five times a second, as a weak link does."""

    def do_GET(self):
        self.server.seen += 1
        self.send_response(200)
        self.send_header("Content-Length", "1000000")
        self.end_headers()
        try:
            for _ in range(50):
                if self.server.release.wait(0.2):
                    return
                self.wfile.write(b"#" * 512)
                self.wfile.flush()
        except OSError:
            pass

    def log_message(self, *args):
        pass


def serve_stall(test, handler=_Stall):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.release = threading.Event()
    server.seen = 0
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def stop():
        server.release.set()
        server.shutdown()
        server.server_close()

    test.addCleanup(stop)
    return "http://127.0.0.1:%d/stalled.py" % server.server_address[1]


class Indexes(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp(prefix="omip-test-"))
        self.ours_dir, self.upstream_dir = build_indexes(self.scratch)
        self.ours, self.ours_url = serve(self.ours_dir)
        self.upstream, self.upstream_url = serve(self.upstream_dir)
        # Named lib, as on a board: a package's own folder goes beside it.
        self.target = self.scratch / "lib"
        self.home = self.scratch / "cwd"
        self.home.mkdir()
        # omip.py alone on the path, as it is on a board that got this one file.
        shutil.copy(LIB / "omip.py", self.home / "omip.py")
        self.addCleanup(self._stop)

    def _stop(self):
        self.ours.shutdown()
        self.upstream.shutdown()
        self.ours.server_close()
        self.upstream.server_close()
        for path in self.scratch.rglob("*"):
            if path.is_dir():
                path.chmod(path.stat().st_mode | stat.S_IWUSR)
        shutil.rmtree(self.scratch, ignore_errors=True)

    def landed(self):
        return files_in(self.target)

    def assert_frozen_probe(self, run, name, setup=None):
        if setup is None:
            setup = """
saved_path = sys.path[:]
preflight_modules = dict(sys.modules)
sys.path[:] = [".frozen"]
present = False
try:
    __import__(name)
    module = sys.modules.get(name)
    present = module is not None and "__file__" in module.__dict__
except ImportError as exc:
    missing = str(exc).rpartition("named ")[2].strip("'\\"")
    if missing != name and not name.startswith(missing + "."):
        raise
finally:
    sys.path[:] = saved_path
    sys.modules.clear()
    sys.modules.update(preflight_modules)
if not present:
    print("FROZEN MODULE UNAVAILABLE")
    sys.exit()
"""
        out = run(
            f"""
import sys
sys.path.insert(0, {str(self.home)!r})
import omip

name = {name!r}
{setup}
expected_cache = dict(sys.modules)
print("FIRMWARE", omip._in_firmware(name))
print("CACHE UNCHANGED", sys.modules == expected_cache)
print("NEW MODULES", sorted(set(sys.modules) - set(expected_cache)))
"""
        )
        if "FROZEN MODULE UNAVAILABLE" in out:
            self.skipTest("%s is not frozen in this interpreter" % name)
        self.assertIn("FIRMWARE frozen", out)
        self.assertIn("CACHE UNCHANGED True", out)
        self.assertNotIn("Traceback", out)
        return out


class CPythonInstall(Indexes):
    def setUp(self):
        super().setUp()
        spec = importlib.util.spec_from_file_location("omip_under_test", LIB / "omip.py")
        self.omip = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.omip)
        self.omip.INDEX = self.ours_url
        self.omip.UPSTREAM = self.upstream_url

    def install(self, *args, **kwargs):
        kwargs.setdefault("target", str(self.target))
        kwargs.setdefault("prompt", False)
        return self.omip.install(*args, **kwargs)

    def test_cpython_ignores_firmware_requirements(self):
        write_package(self.ours_dir, "tool", {"tool.py": ""}, requires=["_omip_missing"])
        self.assertTrue(self.install("tool"))
        self.assertEqual(self.landed(), ["tool.py"])

    def test_a_requirement_checks_the_builtin_instead_of_the_stand_in(self):
        write_package(self.ours_dir, "pyg", {"pyg.py": ""}, stands_in_for="pygmod")
        write_package(self.ours_dir, "meter", {"meter.py": ""}, deps=[["pyg", ">=0.1.7.dev0"]])
        real_import = __import__

        def load(name, *args):
            return module if name == "pygmod" else real_import(name, *args)

        with mock.patch("builtins.__import__", load):
            for version in ("0.1", None):
                module = type("Builtin", (), {"__version__": version})
                with self.assertRaisesRegex(OSError, "firmware.*built-in.*Flash a firmware with pyg 0.1.7.dev0"):
                    self.install("meter")
                self.assertEqual(self.landed(), [])
            module = type("Builtin", (), {"__version__": "0.3.1rc1"})
            self.assertTrue(self.install("meter"))
            self.assertEqual(self.landed(), ["meter.py"])

    def test_a_package_brings_what_it_needs_from_upstream(self):
        self.assertTrue(self.install("bledev"))
        self.assertEqual(self.landed(), ["aioble/__init__.py", "aioble/core.py", "bledev/__init__.py"])

    def test_what_only_micropython_takes_stays_off_cpython(self):
        self.assertTrue(self.install("mp-only-need"))
        self.assertEqual(self.landed(), ["mp_only.py"])

    def test_nothing_is_skipped_where_nothing_is_frozen(self):
        self.assertTrue(self.install("async-user"))
        self.assertEqual(self.landed(), ["async_user.py", "asyncio/__init__.py", "asyncio/core.py"])

    def add_sized(self):
        write_package(self.ours_dir, "small", {"small.py": "S = 1\n"})
        write_package(self.ours_dir, "big", {"big/a.py": "A = 1\n", "big/kit.sf2": "KIT\n"})
        write_package(self.ours_dir, "after", {"after.py": "F = 1\n"})
        write_package(self.ours_dir, "suite", {"suite.py": "X = 1\n"}, deps=[["small", "latest"], ["big", "latest"], ["after", "latest"]])
        real = open

        def full_for_the_kit(path, *args, **kwargs):
            if "kit.sf2" in str(path):
                raise OSError(28, "No space left on device")
            return real(path, *args, **kwargs)

        self.omip.open = full_for_the_kit

    def test_a_package_that_doesnt_fit_is_skipped_and_the_rest_land(self):
        self.add_sized()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertFalse(self.install("suite"))
        self.assertEqual(self.landed(), ["after.py", "small.py", "suite.py"])
        self.assertIn("Skipping big: the drive is full", out.getvalue())
        self.assertIn("Not installed, for want of space: big.", out.getvalue())
        self.assertNotIn("Trying again", out.getvalue())
        self.assertEqual(sorted(records_in(self.target)), ["after", "small", "suite"])

    def refuse_new_folders(self, free):
        """New folders refused as a FAT drive refuses them, with this much free."""
        real_os = self.omip.os

        class FullOs:
            def __getattr__(self, name):
                return getattr(real_os, name)

            def mkdir(self, path):
                raise OSError(13, "Permission denied")

            def statvfs(self, path):
                return (1024, 1024, 2475, free // 1024, free // 1024, 0, 0, 0, 0, 255)

        self.omip.os = FullOs()
        self.addCleanup(setattr, self.omip, "os", real_os)

    def test_a_full_drive_that_refuses_a_new_folder_skips_the_package(self):
        self.add_sized()
        (self.target / ".omip-installed").mkdir(parents=True)
        self.refuse_new_folders(free=0)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertFalse(self.install("suite"))
        self.assertEqual(self.landed(), ["after.py", "small.py", "suite.py"])
        self.assertIn("Skipping big: the drive is full", out.getvalue())

    def test_a_folder_refused_with_room_to_spare_stops_the_install(self):
        self.add_sized()
        (self.target / ".omip-installed").mkdir(parents=True)
        self.refuse_new_folders(free=1 << 20)
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(OSError, "Permission denied"):
            self.install("suite")

    def test_a_record_that_doesnt_fit_skips_its_package(self):
        self.add_sized()
        self.target.mkdir(parents=True)
        self.refuse_new_folders(free=0)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertFalse(self.install("small"))
        self.assertEqual(self.landed(), [])
        self.assertIn("Skipping small: the drive is full", out.getvalue())

    def test_a_file_that_doesnt_fit_leaves_the_one_it_was_replacing(self):
        self.add_sized()
        (self.target / "big").mkdir(parents=True)
        (self.target / "big" / "kit.sf2").write_text("OLD KIT\n")
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(OSError, "Not enough room for big"):
            self.install("big")
        self.assertEqual(self.landed(), ["big/kit.sf2"])
        self.assertEqual((self.target / "big" / "kit.sf2").read_text(), "OLD KIT\n")

    def fill_the_drive_while_writing(self, name):
        """Writes to name's download fail as a full drive fails them, after the file has opened."""
        real = open

        class Full:
            def __init__(self, f):
                self.f = f

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.f.close()

            def write(self, data):
                raise OSError(28, "No space left on device")

        def opener(path, *args, **kwargs):
            f = real(path, *args, **kwargs)
            return Full(f) if str(path).endswith(name + ".part") else f

        self.omip.open = opener

    def test_a_drive_that_fills_during_a_download_stops_at_once(self):
        self.add_sized()
        self.fill_the_drive_while_writing("kit.sf2")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaisesRegex(OSError, r"Not enough room for big: the drive had \d+ KB free, 1 KB came down, then big/kit\.sf2 needs 1 KB and \d+ KB is free\. Nothing was installed"):
            self.install("big")
        self.assertNotIn("Trying again", out.getvalue())
        kit = hashlib.sha256(b"KIT\n").hexdigest()[:8]
        self.assertEqual(sum(r.endswith("/" + kit) for r in self.ours.requests), 1)
        self.assertFalse(self.target.exists() and self.landed())

    def test_a_package_that_fills_the_drive_during_a_download_is_skipped_and_the_rest_land(self):
        self.add_sized()
        self.fill_the_drive_while_writing("kit.sf2")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertFalse(self.install("suite"))
        self.assertEqual(self.landed(), ["after.py", "small.py", "suite.py"])
        self.assertIn("Skipping big: the drive is full (big/kit.sf2 needs 1 KB and ", out.getvalue())
        self.assertNotIn("Trying again", out.getvalue())

    def test_a_file_longer_than_the_space_free_is_refused_before_its_body_is_written(self):
        write_package(self.ours_dir, "bank", {"bank/drums.sf2": "x" * 20000})
        real_os = self.omip.os

        class SmallDrive:
            def __getattr__(self, name):
                return getattr(real_os, name)

            def statvfs(self, path):
                return (1024, 1024, 64, 4, 4, 0, 0, 0, 0, 255)

        self.omip.os = SmallDrive()
        self.addCleanup(setattr, self.omip, "os", real_os)
        written = []
        real = open

        def opener(path, *args, **kwargs):
            f = real(path, *args, **kwargs)
            if str(path).endswith("drums.sf2.part"):
                written.append(path)
            return f

        self.omip.open = opener
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaisesRegex(OSError, r"Not enough room for bank: the drive had 4 KB free, 0 KB came down, then bank/drums\.sf2 needs 20 KB and 4 KB is free"):
            self.install("bank")
        self.assertEqual(len(written), 1)
        self.assertNotIn("Trying again", out.getvalue())
        self.assertFalse(self.target.exists() and self.landed())

    def search(self, *words, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.omip.search(*words, prompt=False, **kwargs)
        return out.getvalue().splitlines()

    def test_search_with_no_words_lists_both_indexes_in_order(self):
        self.assertEqual(
            [line.split()[0] for line in self.search()],
            ["bledev", "gt911", "aioble", "sdcard"],
        )

    def test_search_needs_every_word_in_the_name_or_description(self):
        self.assertEqual(self.search("bluetooth", "ASYNCIO"), ["aioble 1.0  Asyncio Bluetooth"])
        self.assertEqual(self.search("sdcard"), ["sdcard 1.0  SD cards"])
        self.assertEqual(self.search("nothing-has-this"), [])

    def test_search_survives_braces_and_quotes_in_a_description(self):
        self.assertEqual(self.search("braces"), ['gt911 1.0  Touch, with {braces} and a "quote"'])

    def test_search_of_one_index(self):
        self.assertEqual([line.split()[0] for line in self.search(index=self.upstream_url)], ["aioble", "sdcard"])

    def test_search_with_no_index_file_raises(self):
        (self.ours_dir / "index.json").unlink()
        with self.assertRaisesRegex(OSError, "HTTP 404"):
            self.search()

    def test_upstream_on_a_dep_is_found_too(self):
        self.install("wrapper")
        self.assertIn("aioble/core.py", self.landed())

    def test_a_stalled_download_times_out_and_keeps_the_old_file(self):
        self.target.mkdir()
        (self.target / "stalled.py").write_text("OLD = 1\n")
        self.omip.TIMEOUT = 1
        with self.assertRaisesRegex(OSError, "nothing came for 1 seconds"):
            self.install(serve_stall(self))
        self.assertEqual(self.landed(), ["stalled.py"])
        self.assertEqual((self.target / "stalled.py").read_text(), "OLD = 1\n")

    def test_a_download_that_stalls_once_is_tried_again(self):
        self.omip.TIMEOUT = 1
        self.install(serve_stall(self, _StallOnce))
        self.assertEqual(self.landed(), ["stalled.py"])
        self.assertEqual((self.target / "stalled.py").read_text(), "WHOLE = 1\n")

    def test_a_download_that_trickles_ends_after_its_tries(self):
        self.target.mkdir()
        (self.target / "stalled.py").write_text("OLD = 1\n")
        self.omip.TIMEOUT = 1
        self.omip.MIN_RATE = 100000
        out = io.StringIO()
        url = serve_stall(self, _Trickle)
        with contextlib.redirect_stdout(out), self.assertRaisesRegex(OSError, r"Couldn't get .*: the link is too slow: \d+ bytes came in \d+ seconds \(tried 5 times\)"):
            self.install(url)
        self.assertEqual(out.getvalue().count("Trying again"), 4)
        self.assertEqual(self.landed(), ["stalled.py"])
        self.assertEqual((self.target / "stalled.py").read_text(), "OLD = 1\n")

    def test_a_package_json_that_stalls_once_is_tried_again(self):
        self.omip.TIMEOUT = 1
        url = serve_stall(self, _StallOnce).replace("stalled.py", "stalled.json")
        self.assertTrue(self.install(url))

    def test_a_missing_file_leaves_nothing_behind(self):
        with self.assertRaisesRegex(OSError, "HTTP 404"):
            self.install(self.ours_url + "/repo/not-there.py")
        self.assertEqual(self.landed(), [])

    def test_a_failed_update_keeps_the_file_it_was_replacing(self):
        self.target.mkdir()
        (self.target / "not-there.py").write_text("OLD = 1\n")
        with self.assertRaises(OSError):
            self.install(self.ours_url + "/repo/not-there.py")
        self.assertEqual(self.landed(), ["not-there.py"])
        self.assertEqual((self.target / "not-there.py").read_text(), "OLD = 1\n")

    def test_deps_stay_on_the_index_and_upstream_goes_upstream(self):
        self.install("board", index=self.ours_url)
        self.assertEqual(self.landed(), ["board_config.py", "core.py", "gt911.py", "sdcard.py"])

    def test_a_name_only_upstream_has_is_found_there(self):
        self.install("only-upstream")
        self.assertEqual(self.landed(), ["only_upstream.py"])

    def test_a_given_index_is_the_only_place_it_looks_for_the_package(self):
        with self.assertRaisesRegex(OSError, "Package not found: only-upstream"):
            self.install("only-upstream", index=self.ours_url)

    def test_a_missing_dep_stops_it_before_a_file_is_written(self):
        with self.assertRaisesRegex(OSError, "no-such-dep"):
            self.install("broken-dep")
        self.assertEqual(self.landed(), [])

    def test_a_missing_upstream_stops_it_before_a_file_is_written(self):
        with self.assertRaisesRegex(OSError, "no-such-upstream"):
            self.install("broken-upstream")
        self.assertEqual(self.landed(), [])

    def test_a_package_json_by_url_finds_its_deps_and_upstream(self):
        self.install(self.ours_url + "/repo/pkg")
        self.assertEqual(self.landed(), ["core.py", "pkg.py", "sdcard.py"])

    def test_a_name_in_deps_and_upstream_is_installed(self):
        self.install(self.ours_url + "/repo/driven")
        self.assertEqual(self.landed(), ["core.py", "driven.py", "mp_driver.py"])

    def test_a_version_on_a_github_install_stays_in_its_own_repository(self):
        bodies = {
            "https://raw.githubusercontent.com/Org/repo/my-branch/pkg/package.json": {
                "urls": [["a.py", "github:Org/repo/a.py"], ["b.py", "github:Other/lib/b.py"], ["c.py", "c.py"]],
                "deps": [["github:Org/repo/dep.py", "main"], ["github:Other/tool", "v2"]],
            },
            "https://raw.githubusercontent.com/Other/tool/v2/package.json": {"urls": [["tool.py", "github:Other/tool/tool.py"]]},
        }
        plan = self.omip._Plan("py", str(self.target), False)
        with mock.patch.object(self.omip, "_read_json", side_effect=lambda url: bodies[url]):
            self.omip._walk(plan, "github:Org/repo/pkg", "my-branch", [self.ours_url])
        self.assertEqual(
            {path: url for path, url, _, _, _ in plan.files},
            {
                "a.py": "https://raw.githubusercontent.com/Org/repo/my-branch/a.py",
                "b.py": "https://raw.githubusercontent.com/Other/lib/HEAD/b.py",
                "c.py": "https://raw.githubusercontent.com/Org/repo/my-branch/pkg/c.py",
                "dep.py": "https://raw.githubusercontent.com/Org/repo/my-branch/dep.py",
                "tool.py": "https://raw.githubusercontent.com/Other/tool/v2/tool.py",
            },
        )

    def test_github_apps_use_their_own_init_and_the_exact_index_bundle(self):
        repo = "github:Org/repo/"
        raw = "https://raw.githubusercontent.com/Org/repo/"
        version = "1.2.3"
        app = {
            "target": "apps/demo",
            "urls": [["main.py", "main.py"]],
            "deps": [[repo + "apps/apps-init.json", "main"], ["applibs", version]],
        }
        bundle = self.ours_url + "/package/py/applibs/" + version + ".json"
        init = {"target": "apps", "urls": [["__init__.py", "__init__.py"]]}
        for ref in (None, "v" + version):
            with self.subTest(ref=ref):
                root = raw + (ref or "HEAD") + "/"
                own = raw + (ref or "main") + "/"
                bodies = {root + "apps/demo/package.json": app, own + "apps/apps-init.json": init}
                plan = self.omip._Plan("py", str(self.target), False)
                with mock.patch.object(self.omip, "_read_json", side_effect=bodies.get):
                    with self.assertRaisesRegex(OSError, "Package not found: applibs 1.2.3"):
                        self.install(repo + "apps/demo", version=ref)
                self.assertEqual(self.landed(), [])
                bodies[bundle] = {"version": version, "hashes": [["applibs/ui/__init__.py", "abc12345"]]}
                with mock.patch.object(self.omip, "_read_json", side_effect=bodies.get):
                    self.omip._walk(plan, repo + "apps/demo", ref, [self.ours_url])
                self.assertEqual({url for _, url, *_ in plan.files}, {
                    root + "apps/demo/main.py", own + "apps/__init__.py", self.ours_url + "/file/ab/abc12345",
                })

    def test_a_single_file_by_url(self):
        self.install(self.ours_url + "/repo/single.py")
        self.assertEqual(self.landed(), ["single.py"])

    def test_a_file_missing_from_the_index_raises_and_leaves_no_stub(self):
        body = json.loads((self.ours_dir / "package" / "py" / "gt911" / "latest.json").read_text())
        short = body["hashes"][0][1]
        (self.ours_dir / "file" / short[:2] / short).unlink()
        with self.assertRaisesRegex(OSError, "HTTP 404"):
            self.install("gt911")
        self.assertEqual(self.landed(), [])

    def test_a_missing_bare_app_name_suggests_the_indexed_name(self):
        write_package(self.ours_dir, "app-midiengine", {"__init__.py": ""}, target="apps/midiengine")
        app = self.ours_dir / "package" / "py" / "app-midiengine"
        shutil.copyfile(app / "latest.json", app / "1.0.json")

        for name, suggestion in (("midiengine", "app-midiengine"), ("midiengine@1.0", "app-midiengine@1.0")):
            with self.subTest(name=name):
                with self.assertRaises(OSError) as raised:
                    self.install(name)
                self.assertIn("Package not found: midiengine", str(raised.exception))
                self.assertIn("omip.install(%r)" % suggestion, str(raised.exception))
        with self.assertRaises(OSError) as raised:
            self.install("midiengine@0.1")
        self.assertNotIn("omip.install(", str(raised.exception))
        installed = self.target.parent / "apps" / "midiengine" / "__init__.py"
        self.assertFalse(installed.exists())
        self.assertTrue(self.install("app-midiengine@1.0"))
        self.assertTrue(installed.is_file())

    def test_a_second_run_downloads_nothing_again(self):
        self.install("bledev")
        before = [r for r in self.ours.requests + self.upstream.requests if "/file/" in r]
        self.assertEqual(len(before), 3)
        self.install("bledev")
        after = [r for r in self.ours.requests + self.upstream.requests if "/file/" in r]
        self.assertEqual(after, before)

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs a real permission check")
    def test_a_target_it_cant_write_is_named_before_any_request(self):
        self.target.mkdir()
        self.target.chmod(0o555)
        with self.assertRaisesRegex(OSError, "Can't write to"):
            self.install("bledev")
        self.assertEqual(self.ours.requests, [])

    def test_a_name_can_carry_its_version(self):
        write_package(self.ours_dir, "versioned", {"versioned.py": "V = 2\n"})
        folder = self.ours_dir / "package" / "py" / "versioned"
        (folder / "latest.json").rename(folder / "2.0.json")
        self.install("versioned@2.0")
        self.assertEqual((self.target / "versioned.py").read_text(), "V = 2\n")

    def apps_landed(self):
        apps = self.scratch / "apps"
        return files_in(apps)

    def test_a_package_with_its_own_folder_lands_there_and_its_needs_in_lib(self):
        self.install(self.ours_url + "/repo/app")
        self.assertEqual(self.apps_landed(), ["app/__init__.py", "app/app.json"])
        self.assertEqual(self.landed(), ["aioble/__init__.py", "aioble/core.py", "bledev/__init__.py", "gt911.py"])

    def test_a_target_that_isnt_a_library_folder_gets_the_app_inside_it(self):
        # An Arduino GIGA's drive is /flash, its libraries in /flash/lib.
        drive = self.scratch / "flash"
        self.install(self.ours_url + "/repo/app", target=str(drive))
        landed = files_in(drive)
        self.assertEqual(
            landed,
            ["apps/app/__init__.py", "apps/app/app.json", "lib/aioble/__init__.py", "lib/aioble/core.py",
             "lib/bledev/__init__.py", "lib/gt911.py"],
        )
        self.assertFalse((self.scratch / "apps").exists())

    def test_with_no_target_an_app_goes_beside_the_library_folder_on_the_path(self):
        # The same install with the target left off, as the GIGA's guide has it.
        drive = self.scratch / "flash"
        libs = drive / "lib"
        libs.mkdir(parents=True)
        sys.path.insert(0, str(libs))
        self.addCleanup(sys.path.remove, str(libs))
        self.install(self.ours_url + "/repo/app", target=None)
        landed = files_in(drive)
        self.assertEqual(
            landed,
            ["apps/app/__init__.py", "apps/app/app.json", "lib/aioble/__init__.py", "lib/aioble/core.py",
             "lib/bledev/__init__.py", "lib/gt911.py"],
        )

    def test_a_library_sent_to_a_target_that_isnt_a_library_folder_lands_in_it(self):
        drive = self.scratch / "flash"
        self.install("bledev", target=str(drive))
        landed = files_in(drive)
        self.assertEqual(landed, ["aioble/__init__.py", "aioble/core.py", "bledev/__init__.py"])

    def test_own_folder_beside_the_library_folder(self):
        beside = self.omip._beside
        self.assertEqual(beside("/lib", "apps/home"), "/apps/home")
        self.assertEqual(beside("/flash/lib", "apps/home"), "/flash/apps/home")
        self.assertEqual(beside("lib", "apps/home/"), "apps/home")
        self.assertEqual(beside("/lib", "/sd/apps/home/"), "/sd/apps/home")

    def test_own_folder_inside_a_target_that_isnt_a_library_folder(self):
        # An Arduino GIGA's writable drive is /flash; beside it is the
        # read-only root, which refuses the write with ENODEV.
        beside = self.omip._beside
        self.assertEqual(beside("/flash", "apps/home"), "/flash/apps/home")
        self.assertEqual(beside("/flash/", "apps/home"), "/flash/apps/home")
        self.assertEqual(beside("/", "apps/home"), "/apps/home")
        self.assertEqual(beside("/sd", "/apps/home"), "/apps/home")

    # A board config on top of omnipython-stock.

    def test_a_board_on_omnipython_stock_leaves_omnipython_out(self):
        self.install("omnipython-stock")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.install("stock-board")
        self.assertEqual(self.landed(), sorted(["board_config.py", "httpserver.py", "gt911.py", *STOCK_UMBRELLA]))
        self.assertEqual((self.target / "httpserver.py").read_text(), "STOCK = True\n")
        self.assertIn("Skipping omnipython: omnipython-stock is installed", out.getvalue())

    def test_a_board_without_omnipython_stock_brings_omnipython(self):
        self.install("stock-board")
        self.assertEqual(self.landed(), ["board_config.py", "gt911.py", "httpserver.py", "omnipython_full.py"])

    def test_a_board_on_legacy_omnipython_stock_gets_the_top_level_server(self):
        write_package(self.ours_dir, "omnipython-stock", {"omnipython/webserver.py": "OLD = True\n"})
        self.install("omnipython-stock")
        self.install("stock-board")
        self.assertEqual((self.target / "httpserver.py").read_text(), "STOCK = False\n")

    def test_stock_romfs_only_supplies_the_web_family_when_it_has_httpserver(self):
        write_package(self.ours_dir, "omnipython-web", {"httpserver.py": "NEW = True\n"}, version="2.0")
        rom = self.scratch / "rom" / "lib"
        record = rom / ".omip-installed" / "omnipython-web"
        record.parent.mkdir(parents=True)
        (rom / ".omip-stock-romfs").touch()
        with mock.patch.object(self.omip, "_ROMFS", (str(rom),)), mock.patch.object(sys, "path", [str(rom)] + sys.path):
            record.write_text("2.0\n%s\n" % (rom / "httpserver.mpy"))
            with mock.patch.object(self.omip, "_read_json", side_effect=AssertionError("install contacted the index")):
                self.assertTrue(self.install("omnipython-web"))
            self.assertEqual(self.landed(), [])

            record.write_text("1.0\n%s\n" % (rom / "omnipython/webserver.mpy"))
            self.assertTrue(self.install("omnipython-web"))
            self.assertEqual((self.target / "httpserver.py").read_text(), "NEW = True\n")

    # A package that needs a newer copy of another than the board would run.

    def test_a_need_the_index_meets_installs(self):
        write_package(self.ours_dir, "omnipython", {"omnipython_full.py": "FULL = True\n"}, version="0.8.3")
        self.install("needs-new-core")
        self.assertEqual(self.landed(), ["board_config.py", "gt911.py", "omnipython_full.py"])

    def test_a_need_newer_than_the_index_has_stops_before_anything_lands(self):
        write_package(self.ours_dir, "omnipython", {"omnipython_full.py": "FULL = True\n"}, version="0.8.3.dev3")
        with self.assertRaises(OSError) as raised:
            self.install("needs-new-core")
        message = str(raised.exception)
        self.assertIn("needs-new-core 1.0 needs omnipython 0.8.3.dev4 or newer", message)
        self.assertIn("The newest omnipython on %s is 0.8.3.dev3" % self.ours_url, message)
        self.assertEqual(self.landed(), [])

    def test_a_need_newer_than_the_frozen_copy_stops_the_install(self):
        write_package(self.ours_dir, "omnipython", {"omnipython_full.py": "FULL = True\n"}, version="0.8.3")
        self.firmware({"omnipython": "0.8.2"})
        with mock.patch.object(sys, "path", [".frozen", str(self.target)] + sys.path):
            with self.assertRaises(OSError) as raised:
                self.install("needs-new-core")
        message = str(raised.exception)
        self.assertIn("needs-new-core 1.0 needs omnipython 0.8.3.dev4 or newer", message)
        self.assertIn("This firmware has omnipython 0.8.2 frozen in", message)
        self.assertIn("Flash a firmware with omnipython 0.8.3.dev4 or newer", message)
        self.assertEqual(self.landed(), [])

    def test_a_need_the_frozen_copy_meets_installs(self):
        self.firmware({"omnipython": "0.8.3"})
        with mock.patch.object(sys, "path", [".frozen", str(self.target)] + sys.path):
            self.install("needs-new-core")
        self.assertIn("board_config.py", self.landed())

    def test_a_copy_ahead_of_the_frozen_one_is_the_one_that_counts(self):
        write_package(self.ours_dir, "omnipython", {"omnipython_full.py": "FULL = True\n"}, version="0.8.3")
        self.firmware({"omnipython": "0.8.2"})
        with mock.patch.object(sys, "path", [str(self.target), ".frozen"] + sys.path):
            self.install("needs-new-core")
        self.assertIn("omnipython_full.py", self.landed())

    def test_a_need_newer_than_omnipython_stock_stops_the_install(self):
        write_package(self.ours_dir, "omnipython-stock", {"httpserver.py": "STOCK = True\n", **STOCK_UMBRELLA}, version="0.8.2")
        self.install("omnipython-stock")
        with self.assertRaises(OSError) as raised:
            self.install("needs-new-core")
        self.assertIn("omnipython-stock 0.8.2 in %s stands in for it" % self.target, str(raised.exception))
        self.assertEqual(self.landed(), sorted(["httpserver.py", *STOCK_UMBRELLA]))

    def test_versions_sort_as_releases_do(self):
        order = ["0.8.2", "0.8.3.dev3", "0.8.3.dev4", "0.8.3a1", "0.8.3b2", "0.8.3rc1", "0.8.3", "0.8.3.0", "0.8.3.post1", "0.9", "1.0.0"]
        keys = [self.omip._version_key(v) for v in order]
        self.assertEqual(keys, sorted(keys))
        self.assertEqual(self.omip._version_key("0.8.3"), self.omip._version_key("0.8.3.0"))
        self.assertLess(keys[0], keys[1])
        for bad in ("", "latest", "0.8.x", "dev4"):
            with self.assertRaises(ValueError):
                self.omip._version_key(bad)

    def test_force_on_a_board_leaves_omnipython_stock_standing_in(self):
        self.install("omnipython-stock")
        self.install("stock-board", force=True)
        self.assertEqual(self.landed(), sorted(["board_config.py", "httpserver.py", "gt911.py", *STOCK_UMBRELLA]))
        self.assertEqual((self.target / "httpserver.py").read_text(), "STOCK = True\n")

    def test_omnipython_asked_for_by_name_installs_over_omnipython_stock(self):
        self.install("omnipython-stock")
        self.install("omnipython")
        self.assertIn("omnipython_full.py", self.landed())

    # The record of what was installed.

    def test_each_package_gets_a_record_of_its_version_and_files(self):
        self.install("bledev")
        lib = self.target.as_posix()
        self.assertEqual(
            records_in(self.target),
            {
                "aioble": ["1.0", lib + "/aioble/__init__.py", lib + "/aioble/core.py"],
                "bledev": ["1.0", lib + "/bledev/__init__.py"],
            },
        )

    def test_replacing_a_module_updates_a_partial_record(self):
        write_package(self.ours_dir, "old", {"pkg/module.py": "OLD = 1\n", "pkg/keep.py": "KEEP = 1\n"})
        write_package(self.ours_dir, "new", {"pkg/module.mpy": "compiled", "unowned.mpy": "compiled"})
        self.install("old")
        (self.target / "unowned.py").write_text("old source\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.install("new")
        self.assertEqual(self.landed(), ["pkg/keep.py", "pkg/module.mpy", "unowned.mpy", "unowned.py"])
        self.assertEqual((self.target / "unowned.py").read_text(), "old source\n")
        self.assertIn("Keeping %s/unowned.py: it will load ahead" % self.target, out.getvalue())
        self.assertEqual(records_in(self.target)["old"], ["1.0", self.target.as_posix() + "/pkg/keep.py"])

    def test_a_partial_record_that_fills_the_drive_skips_the_replacement(self):
        write_package(self.ours_dir, "old", {"pkg/module.py": "OLD = 1\n", "pkg/keep.py": "KEEP = 1\n"})
        write_package(self.ours_dir, "new", {"pkg/module.mpy": "compiled"})
        self.install("old")
        self.fill_the_drive_while_writing("old")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertFalse(self.install("new"))
        self.assertIn("Skipping new: the drive is full", out.getvalue())
        self.assertEqual(self.landed(), ["pkg/keep.py", "pkg/module.py"])
        self.assertEqual(records_in(self.target)["old"], ["1.0", self.target.as_posix() + "/pkg/module.py", self.target.as_posix() + "/pkg/keep.py"])
        self.assertFalse(list(self.target.rglob("*.part")))

    def test_reinstall_with_an_absolute_target_keeps_files_installed_relative_to_cwd(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.scratch)
        self.install("bledev", target="./lib")
        first = records_in(self.target)["bledev"][1]
        # Earlier versions wrote the target as supplied.
        record = self.target / ".omip-installed" / "bledev"
        record.write_text("1.0\n./lib//bledev/__init__.py\n", encoding="utf-8")
        self.install("bledev")
        self.assertEqual(self.landed(), ["aioble/__init__.py", "aioble/core.py", "bledev/__init__.py"])
        self.assertEqual(first, self.target.as_posix() + "/bledev/__init__.py")

    def test_a_record_says_the_version_the_index_gave(self):
        write_package(self.ours_dir, "versioned", {"versioned.py": "V = 2\n"})
        folder = self.ours_dir / "package" / "py" / "versioned"
        body = json.loads((folder / "latest.json").read_text())
        body["version"] = "2.0"
        (folder / "2.0.json").write_text(json.dumps(body))
        self.install("versioned@2.0")
        self.assertEqual(records_in(self.target)["versioned"][0], "2.0")

    def test_a_url_file_with_its_sha256_is_fetched_once(self):
        self.install(self.ours_url + "/repo/kit")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.install(self.ours_url + "/repo/kit")
        self.assertIn("Exists: %s/kit.sf2" % self.target, out.getvalue())
        # Without a sha256, as in a package.json from before, it's fetched each time.
        self.assertIn("Copying: %s/loose.sf2" % self.target, out.getvalue())
        self.assertEqual(self.ours.requests.count("/repo/kit/kit.sf2"), 1)
        self.assertEqual(self.ours.requests.count("/repo/kit/loose.sf2"), 2)

    def test_a_url_file_that_differs_from_its_sha256_is_fetched_again(self):
        self.install(self.ours_url + "/repo/kit")
        (self.target / "kit.sf2").write_bytes(b"RIFF damaged")
        self.install(self.ours_url + "/repo/kit")
        self.assertEqual(self.ours.requests.count("/repo/kit/kit.sf2"), 2)
        self.assertEqual((self.target / "kit.sf2").read_bytes(), KIT)

    def test_a_url_install_is_recorded_under_its_last_part(self):
        self.install(self.ours_url + "/repo/single.py")
        self.install(self.ours_url + "/repo/pkg")
        records = records_in(self.target)
        self.assertEqual(records["single"], ["", self.target.as_posix() + "/single.py"])
        self.assertEqual(records["pkg"], ["", self.target.as_posix() + "/pkg.py"])
        self.assertIn("core", records)

    def test_an_app_is_recorded_in_the_library_folder_and_uninstalls_whole(self):
        self.install(self.ours_url + "/repo/app")
        app = (self.scratch / "apps" / "app").as_posix()
        self.assertEqual(records_in(self.target)["app"], ["", app + "/__init__.py", app + "/app.json"])
        self.omip.uninstall("app", target=str(self.target))
        self.assertFalse((self.scratch / "apps" / "app").exists())
        self.assertNotIn("app", records_in(self.target))
        # What it needed stays.
        self.assertEqual(self.landed(), ["aioble/__init__.py", "aioble/core.py", "bledev/__init__.py", "gt911.py"])

    def test_uninstall_takes_the_files_their_folders_and_the_record(self):
        self.install("bledev")
        self.omip.uninstall("bledev", target=str(self.target))
        self.assertEqual(self.landed(), ["aioble/__init__.py", "aioble/core.py"])
        self.assertFalse((self.target / "bledev").exists())
        self.assertEqual(list(records_in(self.target)), ["aioble"])
        self.omip.uninstall("aioble", target=str(self.target))
        self.assertEqual(self.landed(), [])
        self.assertFalse((self.target / ".omip-installed").exists())
        self.assertTrue(self.target.is_dir())

    def two_board_configs(self):
        """A board's own config and http-display, which both install board_config.py, as each board package does."""
        write_package(self.ours_dir, "board-a", {"board_config.py": "A = 1\n", "board_peripherals.py": "P = 1\n"})
        write_package(self.ours_dir, "http-display", {"board_config.py": "R = 1\n"})
        self.install("board-a")
        self.install("http-display")

    def test_uninstall_keeps_a_file_another_package_installed_too(self):
        self.two_board_configs()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.omip.uninstall("http-display", target=str(self.target))
        self.assertEqual(self.landed(), ["board_config.py", "board_peripherals.py"])
        self.assertEqual(list(records_in(self.target)), ["board-a"])
        self.assertIn("Keeping %s/board_config.py: board-a installed it too" % self.target, out.getvalue())
        # Installing the board again puts its own copy back.
        self.install("board-a")
        self.assertEqual((self.target / "board_config.py").read_text(), "A = 1\n")
        self.omip.uninstall("board-a", target=str(self.target))
        self.assertEqual(self.landed(), [])

    def test_a_new_version_keeps_a_file_it_dropped_that_another_package_installed(self):
        self.two_board_configs()
        write_package(self.ours_dir, "http-display", {"http_display.py": "R = 2\n"})
        self.install("http-display")
        self.assertEqual(self.landed(), ["board_config.py", "board_peripherals.py", "http_display.py"])

    def test_uninstall_without_a_record_raises(self):
        self.target.mkdir()
        (self.target / "handmade.py").write_text("H = 1\n")
        with self.assertRaises(OSError) as raised:
            self.omip.uninstall("handmade", target=str(self.target))
        self.assertIn("No record of handmade", str(raised.exception))
        self.assertTrue((self.target / "handmade.py").exists())

    def test_a_new_version_with_fewer_files_takes_the_old_ones_away(self):
        write_package(self.ours_dir, "shrinks", {"shrinks/__init__.py": "A = 1\n", "shrinks/old.py": "O = 1\n"})
        self.install("shrinks")
        write_package(self.ours_dir, "shrinks", {"shrinks/__init__.py": "A = 2\n"})
        self.install("shrinks")
        self.assertEqual(self.landed(), ["shrinks/__init__.py"])
        self.assertEqual(records_in(self.target)["shrinks"], ["1.0", self.target.as_posix() + "/shrinks/__init__.py"])

    def versions_with_path(self, *path):
        saved = sys.path[:]
        sys.path[:0] = list(path)
        try:
            return self.omip.versions()
        finally:
            sys.path[:] = saved

    def test_versions_lists_what_the_library_folders_on_the_path_hold(self):
        self.install("bledev")
        self.assertEqual(self.versions_with_path(str(self.target)), {"aioble": "1.0", "bledev": "1.0"})

    def firmware(self, packages):
        """A .frozen folder in the working folder holding a firmware_info, as a firmware build freezes one."""
        frozen = self.home / ".frozen"
        frozen.mkdir()
        (frozen / "firmware_info.py").write_text("PACKAGES = %r\n" % (packages,))
        cwd = os.getcwd()
        os.chdir(self.home)
        self.addCleanup(os.chdir, cwd)
        self.addCleanup(sys.modules.pop, "firmware_info", None)
        # CPython keeps a finder per path entry, and ".frozen" names a new folder in each test.
        sys.path_importer_cache.pop(".frozen", None)
        self.addCleanup(sys.path_importer_cache.pop, ".frozen", None)

    def test_versions_takes_the_frozen_copy_when_it_comes_first(self):
        self.firmware({"omnipython": "0.8.2", "bledev": "0.9"})
        self.install("bledev")
        found = self.versions_with_path(".frozen", str(self.target))
        self.assertEqual(found, {"omnipython": "0.8.2", "bledev": "0.9", "aioble": "1.0"})

    def test_versions_takes_the_installed_copy_when_its_folder_comes_first(self):
        self.firmware({"omnipython": "0.8.2", "bledev": "0.9"})
        self.install("bledev")
        found = self.versions_with_path(str(self.target), ".frozen")
        self.assertEqual(found, {"omnipython": "0.8.2", "bledev": "1.0", "aioble": "1.0"})

    def _android(self, cafile=None, capath=None, folder=True):
        """Make the omip under test see Android: no CA store of Python's own, a folder of CA files."""
        certs = self.scratch / "cacerts"
        certs.mkdir(exist_ok=True)
        for name in ("a1b2c3d4.0", "e5f6a7b8.0"):
            (certs / name).write_text("pem\n", encoding="utf-8")
        self.omip._ANDROID_CACERTS = str(certs if folder else self.scratch / "missing")
        self.omip._android_context = None
        paths = mock.Mock(cafile=cafile, capath=capath)
        patch = mock.patch("ssl.get_default_verify_paths", return_value=paths)
        patch.start()
        self.addCleanup(patch.stop)

    def test_android_https_trusts_the_folder_of_ca_files(self):
        self._android()
        fake = mock.Mock()
        with mock.patch("ssl.create_default_context", return_value=fake):
            context = self.omip._context()
            self.assertIs(self.omip._context(), context)
        self.assertIs(context, fake)
        loaded = sorted(Path(call.kwargs["cafile"]).name for call in fake.load_verify_locations.call_args_list)
        self.assertEqual(loaded, ["a1b2c3d4.0", "e5f6a7b8.0"])

    def test_one_unreadable_ca_file_doesnt_stop_the_rest(self):
        self._android()
        fake = mock.Mock()
        fake.load_verify_locations.side_effect = [__import__("ssl").SSLError("bad pem"), None]
        with mock.patch("ssl.create_default_context", return_value=fake):
            self.assertIs(self.omip._context(), fake)
        self.assertEqual(fake.load_verify_locations.call_count, 2)

    def test_a_python_with_its_own_ca_store_is_left_alone(self):
        self._android(capath=str(self.scratch))
        self.assertIsNone(self.omip._context())

    def test_no_android_folder_means_the_default_context(self):
        self._android(folder=False)
        self.assertIsNone(self.omip._context())

    def test_the_context_reaches_the_request(self):
        self._android()
        sentinel = object()
        with mock.patch.object(self.omip, "_context", return_value=sentinel), mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = b""
            self.omip._get("https://lib.omnipython.org/index.json", lambda chunk: None)
        self.assertIs(urlopen.call_args.kwargs["context"], sentinel)

    def test_url_base_is_where_relative_urls_are_found(self):
        site = self.ours_dir / "site"
        (site / "src").mkdir(parents=True)
        (site / "src" / "hello.py").write_text("HELLO = True\n", encoding="utf-8")
        (site / "packages").mkdir()
        (site / "packages" / "demo.json").write_text(json.dumps({"urls": [["hello.py", "./src/hello.py"]]}), encoding="utf-8")
        manifest = self.ours_url + "/site/packages/demo.json"
        with self.assertRaisesRegex(OSError, "HTTP 404"):
            self.install(manifest)
        self.install(manifest, url_base=self.ours_url + "/site/")
        self.assertEqual(self.landed(), ["hello.py"])

    def test_giga_representation_c_rejects_arm_representation_a_fallbacks(self):
        # Arduino Giga: armv7emdp (arch index 8), .mpy 6.3, object representation C.
        giga_mpy = (8 << 10) | (3 << 8) | 6
        # RP2040: armv6m (arch index 4), .mpy 6.3, object representation A.
        rp2040_mpy = (4 << 10) | (3 << 8) | 6
        self.assertEqual(giga_mpy, 8966)
        cases = (
            ("armv7emsp-and-armv6m", {"6.3": {"armv7emsp": {"pngcodec.mpy": "v7"}, "armv6m": {"pngcodec.mpy": "v6"}}}),
            ("armv6m-only", {"6.3": {"armv6m": {"pngcodec.mpy": "v6"}}}),
        )
        with mock.patch.object(self.omip, "_MP", True):
            for name, builds in cases:
                with self.subTest(case=name):
                    write_native(self.ours_dir, "pngcodec", {}, builds, channels=(MPY_CHANNEL,))
                    with mock.patch.object(self.omip.sys.implementation, "_mpy", giga_mpy, create=True), \
                            mock.patch.object(self.omip, "_object_repr", return_value="C"):
                        with self.assertRaisesRegex(
                            OSError,
                            r"armv7emdp, \.mpy 6\.3, object representation C.*Verified builds:.*object representation A",
                        ):
                            self.install("pngcodec")
                    self.assertEqual(self.landed(), [])
            with mock.patch.object(self.omip.sys.implementation, "_mpy", rp2040_mpy, create=True), \
                    mock.patch.object(self.omip, "_object_repr", return_value="A"):
                self.assertTrue(self.install("pngcodec"))
            self.assertEqual(self.landed(), ["pngcodec.mpy"])
            self.assertEqual((self.target / "pngcodec.mpy").read_text(encoding="utf-8"), "v6")


# What a browser hands Pyodide for a request made as x-user-defined: one
# character per byte, the bytes from 0x80 up moved to U+F780 and on.
FAKE_JS = """
from urllib.error import HTTPError
from urllib.request import urlopen
class XMLHttpRequest:
    @classmethod
    def new(cls):
        return cls()
    def open(self, method, url, asynchronous):
        assert method == "GET" and asynchronous is False
        self.url = url
    def overrideMimeType(self, mime):
        self.mime = mime
    def send(self, body):
        try:
            with urlopen(self.url) as response:
                data = response.read()
                self.status = response.status
        except HTTPError as exc:
            data, self.status = b"", exc.code
        if self.mime == "text/plain; charset=x-user-defined":
            self.responseText = "".join(chr(b) if b < 0x80 else chr(0xF700 + b) for b in data)
        else:
            self.responseText = data.decode("utf-8", "replace")
"""


class BrowserInstall(Indexes):
    """omip under Pyodide, where the browser makes the requests."""

    def setUp(self):
        super().setUp()
        fake = Path(tempfile.mkdtemp(prefix="omip-js-"))
        self.addCleanup(shutil.rmtree, fake, ignore_errors=True)
        (fake / "js.py").write_text(FAKE_JS, encoding="utf-8")
        sys.path.insert(0, str(fake))
        self.addCleanup(sys.path.remove, str(fake))
        self.addCleanup(sys.modules.pop, "js", None)
        # The fake keeps the real urlopen; Pyodide's own can't open a socket.
        importlib.import_module("js")
        refuse = mock.patch("urllib.request.urlopen", side_effect=OSError("no sockets in a browser"))
        refuse.start()
        self.addCleanup(refuse.stop)
        platform = sys.platform
        sys.platform = "emscripten"
        try:
            spec = importlib.util.spec_from_file_location("omip_in_browser", LIB / "omip.py")
            self.omip = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.omip)
        finally:
            sys.platform = platform
        self.omip.INDEX = self.ours_url
        self.omip.UPSTREAM = self.upstream_url

    def test_every_byte_arrives_through_the_browser(self):
        data = bytes(range(256)) * 4
        short = hashlib.sha256(data).hexdigest()[:8]
        (self.ours_dir / "file" / short[:2]).mkdir(parents=True, exist_ok=True)
        (self.ours_dir / "file" / short[:2] / short).write_bytes(data)
        folder = self.ours_dir / "package" / "py" / "blob"
        folder.mkdir(parents=True)
        (folder / "latest.json").write_text(json.dumps({"hashes": [["blob.bin", short]]}), encoding="utf-8")
        self.omip.install("blob", target=str(self.target), prompt=False)
        self.assertEqual((self.target / "blob.bin").read_bytes(), data)

    def test_a_package_and_its_upstream_need(self):
        self.omip.install("bledev", target=str(self.target), prompt=False)
        self.assertEqual(self.landed(), ["aioble/__init__.py", "aioble/core.py", "bledev/__init__.py"])

    def test_not_found_says_so(self):
        with self.assertRaisesRegex(OSError, "Package not found: nothing-here"):
            self.omip.install("nothing-here", target=str(self.target), prompt=False)

    def test_a_config_only_on_the_untested_index_says_where_it_is(self):
        # A board config with no tested.json is published under /untested, so the
        # main index answers 404 for it: the message points to the other index.
        write_package(self.ours_dir / "untested", "new-board", {"board_config.py": "B = True\n"})
        with self.assertRaisesRegex(OSError, r"Package not found: new-board .*omip\.install\('new-board', index='[^']*/untested'\)"):
            self.omip.install("new-board", target=str(self.target), prompt=False)
        self.assertEqual(self.landed(), [])
        self.omip.install("new-board", index=self.ours_url + "/untested", target=str(self.target), prompt=False)
        self.assertEqual(self.landed(), ["board_config.py"])


MP_INSTALL = """
import sys
import omip
omip.UPSTREAM = {upstream!r}
# Ahead of .frozen, so a firmware that froze bledev or aioble still installs them here.
sys.path.insert(0, {target!r})
print("RESULT", omip.install({package!r}, index={index!r}, target={target!r}, prompt=False))
import aioble
print("IMPORTED", aioble.NAME)
"""

MP_FROZEN = """
import sys
import omip
omip.UPSTREAM = {upstream!r}
{before}
print("RESULT", omip.install({package!r}, index={index!r}, target={target!r}, prompt=False{extra}))
import asyncio
print("ASYNCIO", getattr(asyncio, "COPY", "frozen"))
"""

# The board's root as the folder it started in: os itself can't be patched on MicroPython.
MP_AT_ROOT = """
sys.path.insert(0, "")
class AtRoot:
    def __getattr__(self, name):
        return getattr(omip_os, name)
    def getcwd(self):
        return "/"
omip_os = omip.os
omip.os = AtRoot()
"""

MP_STOCK = """
import mip
mip.install({package!r}, index={index!r}, target={target!r})
"""

# A radio with a script: what it answers, and a log of what it was told.
FAKE_NETWORK = """
STA_IF = 0
AP_IF = 1
class WLAN:
    connected = {connected}
    joins = {joins}
    def __init__(self, kind): self.kind = kind
    def active(self, on=None):
        if self.kind == AP_IF and on:
            raise AssertionError("started hotspot")
        return True
    def ifconfig(self): return ("10.0.0.2",)
    def disconnect(self): pass
    def isconnected(self): return WLAN.connected
    def connect(self, ssid, password):
        print("JOIN", ssid)
        if ssid in WLAN.joins and password == "fake-pass":
            WLAN.connected = True
"""

MP_CONNECT = """
import omip
print("ONLINE", omip.connect(timeout=1))
"""


# A 64 KB littlefs drive in RAM at /ram, as a small board's filesystem is, and a
# walk that lists every file on it.
SMALL_DRIVE = """
import os, vfs

class Blocks:
    def __init__(self, size, count):
        self.size = size
        self.data = bytearray(size * count)

    def readblocks(self, n, buf, offset=0):
        start = n * self.size + offset
        buf[:] = self.data[start:start + len(buf)]

    def writeblocks(self, n, buf, offset=None):
        start = n * self.size + (offset or 0)
        self.data[start:start + len(buf)] = buf

    def ioctl(self, op, arg):
        if op == 4:
            return len(self.data) // self.size
        if op == 5:
            return self.size
        if op == 6:
            return 0

blocks = Blocks(512, 128)
vfs.VfsLfs2.mkfs(blocks)
vfs.mount(vfs.VfsLfs2(blocks), "/ram")
os.mkdir("/ram/lib")

def walk(folder):
    for name, kind, *_ in os.ilistdir(folder):
        path = folder + "/" + name
        if kind == 0x4000:
            yield from walk(path)
        yield path
"""


MP_SEARCH = """
import omip
omip.INDEX = {ours!r}
omip.UPSTREAM = {upstream!r}
omip.search(*{words!r}, prompt=False)
print("DONE")
"""


def copy_wifi_manager(home):
    for name in ("wifi_manager.py", "boarddev.py"):
        shutil.copy(LIB / name, home / name)


class MicroPythonRun(Indexes):
    def run_mp(self, script, *, stdin="", env=None):
        # These stand in for a board with nothing of ours in its firmware.
        interpreter = _mprun.need_stock_micropython(self)
        env = dict(os.environ, MICROPYPATH="%s:.frozen" % self.home, **(env or {}))
        env.pop("MICROPYINSPECT", None)
        result = subprocess.run(
            [interpreter, "-c", script],
            cwd=str(self.home),
            env=env,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=60,
        )
        return result.stdout + result.stderr

    def script(self, template, package="bledev", index=None):
        return template.format(
            upstream=self.upstream_url,
            package=package,
            index=index or self.ours_url,
            target=str(self.target),
        )

    def test_install_lands_both_and_import_works(self):
        out = self.run_mp(self.script(MP_INSTALL))
        self.assertIn("RESULT True", out)
        self.assertIn("IMPORTED aioble", out)
        self.assertEqual(self.landed(), ["aioble/__init__.py", "aioble/core.py", "bledev/__init__.py"])

    def test_a_board_online_without_wifi_installs_though_its_station_is_down(self):
        # Ethernet or USB networking: there is a radio, it isn't joined, and wifi_manager isn't installed.
        (self.home / "network.py").write_text(FAKE_NETWORK.format(connected=False, joins=[]), encoding="utf-8")
        for prompt in (False, True):
            with self.subTest(prompt=prompt):
                shutil.rmtree(self.target, ignore_errors=True)
                self.target.mkdir()
                out = self.run_mp(self.script(MP_INSTALL).replace("prompt=False", "prompt=%r" % prompt))
                self.assertIn("wifi_manager isn't here", out)
                self.assertIn("RESULT True", out, out)
                self.assertEqual(self.landed(), ["aioble/__init__.py", "aioble/core.py", "bledev/__init__.py"])

    def test_an_ethernet_only_board_installs_without_probing_wlan(self):
        (self.home / "board_peripherals.py").write_text('PERIPHERALS = ("ethernet",)\n', encoding="utf-8")
        (self.home / "network.py").write_text(
            'STA_IF = 0\ndef WLAN(interface):\n    raise AssertionError("WLAN probed")\n',
            encoding="utf-8",
        )
        out = self.run_mp(self.script(MP_INSTALL))
        self.assertIn("RESULT True", out, out)
        self.assertEqual(self.landed(), ["aioble/__init__.py", "aioble/core.py", "bledev/__init__.py"])

    def test_an_older_wifi_manager_joins_what_it_knows_and_a_failure_stops_nothing(self):
        # Older firmware freezes in a wifi_manager with no connect_repl().
        (self.home / "network.py").write_text(FAKE_NETWORK.format(connected=False, joins=[]), encoding="utf-8")
        for joined in ("None", "'10.0.0.2'"):
            for prompt in (False, True):
                with self.subTest(joined=joined, prompt=prompt):
                    (self.home / "wifi_manager.py").write_text(
                        "def connect(*, setup=True, timeout=20):\n    print('OLD', setup)\n    return %s\n" % joined, encoding="utf-8"
                    )
                    shutil.rmtree(self.target, ignore_errors=True)
                    self.target.mkdir()
                    out = self.run_mp(self.script(MP_INSTALL).replace("prompt=False", "prompt=%r" % prompt))
                    self.assertIn("OLD False", out)
                    self.assertIn("RESULT True", out, out)
                    self.assertEqual(self.landed(), ["aioble/__init__.py", "aioble/core.py", "bledev/__init__.py"])

    def test_the_record_versions_and_uninstall_on_micropython(self):
        out = self.run_mp(
            self.script(MP_INSTALL)
            + "print('VERSIONS', sorted(omip.versions().items()))\n"
            "omip.uninstall('bledev', target={target!r})\n"
            "print('AFTER', sorted(omip.versions().items()))\n".format(target=str(self.target))
        )
        self.assertIn("RESULT True", out, out)
        self.assertIn("VERSIONS [('aioble', '1.0'), ('bledev', '1.0')]", out, out)
        self.assertIn("AFTER [('aioble', '1.0')]", out, out)
        self.assertEqual(self.landed(), ["aioble/__init__.py", "aioble/core.py"])
        self.assertEqual(list(records_in(self.target)), ["aioble"])

    def test_a_version_and_a_url_base(self):
        write_package(self.ours_dir, "versioned", {"versioned.py": "V = 2\n"})
        folder = self.ours_dir / "package" / MPY_CHANNEL / "versioned"
        (folder / "latest.json").rename(folder / "2.0.json")
        site = self.ours_dir / "site"
        (site / "src").mkdir(parents=True)
        (site / "src" / "hello.py").write_text("HELLO = True\n", encoding="utf-8")
        (self.ours_dir / "demo.json").write_text(json.dumps({"urls": [["hello.py", "./src/hello.py"]]}), encoding="utf-8")
        out = self.run_mp(
            "import omip\n"
            "omip.install('versioned@2.0', index=%r, target=%r, prompt=False)\n"
            "omip.install(%r, url_base=%r, target=%r, prompt=False)\n"
            % (self.ours_url, str(self.target), self.ours_url + "/demo.json", self.ours_url + "/site", str(self.target))
        )
        self.assertNotIn("Traceback", out, out)
        self.assertEqual(self.landed(), ["hello.py", "versioned.py"])

    def test_a_need_on_a_frozen_package_of_no_known_version_stops_the_install(self):
        out = self.run_mp(
            "import omip\nomip.INDEX = %r\nomip.UPSTREAM = %r\n"
            "try:\n    omip.install('needs-new-frozen', target=%r, prompt=False)\nexcept OSError as exc:\n    print('REFUSED', exc)\n"
            "print('KEY', omip._version_key('0.8.3.dev4') < omip._version_key('0.8.3rc1') < omip._version_key('0.8.3'))\n"
            % (self.ours_url, self.upstream_url, str(self.target))
        )
        self.assertIn("REFUSED needs-new-frozen 1.0 needs frozen-core 2.0 or newer. This firmware has frozen-core frozen in and doesn't say which version", out, out)
        self.assertIn("KEY True", out, out)
        self.assertEqual(self.landed(), [])

    def test_a_url_file_with_its_sha256_is_fetched_once_on_micropython(self):
        script = "import omip\nomip.install(%r, target=%r, prompt=False)\n" % (self.ours_url + "/repo/kit", str(self.target))
        self.run_mp(script)
        out = self.run_mp(script)
        self.assertIn("Exists: %s/kit.sf2" % self.target, out)
        self.assertEqual(self.ours.requests.count("/repo/kit/kit.sf2"), 1)

    def test_a_package_with_its_own_folder_on_micropython(self):
        out = self.run_mp(
            # The target ahead of .frozen, as in MP_INSTALL.
            "import sys\nimport omip\nomip.INDEX = %r\nomip.UPSTREAM = %r\nsys.path.insert(0, %r)\n"
            "print('RESULT', omip.install(%r, target=%r, prompt=False))\n"
            % (self.ours_url, self.upstream_url, str(self.target), self.ours_url + "/repo/app", str(self.target))
        )
        self.assertIn("RESULT True", out)
        self.assertIn("Installed %s/repo/app in %s" % (self.ours_url, self.scratch / "apps" / "app"), out)
        apps = self.scratch / "apps"
        landed = files_in(apps)
        self.assertEqual(landed, ["app/__init__.py", "app/app.json"])
        self.assertEqual(self.landed(), ["aioble/__init__.py", "aioble/core.py", "bledev/__init__.py", "gt911.py"])

    def board_install(self, package):
        # The target ahead of .frozen, since a desktop firmware freezes a board_config of its own.
        return self.run_mp(
            "import sys\nsys.path.insert(0, %r)\nimport omip\n"
            "print('RESULT', omip.install(%r, index=%r, target=%r, prompt=False))\n"
            % (str(self.target), package, self.ours_url, str(self.target))
        )

    def test_a_boards_plain_name_brings_its_micropython_config(self):
        out = self.board_install("twin-board")
        self.assertIn("RESULT True", out, out)
        self.assertEqual(self.landed(), ["board_config.mpy", "core.py"], out)
        self.assertEqual((self.target / "board_config.mpy").read_text(), "import machine\nKIND = 'mp'\n")

    def test_a_boards_peripherals_by_plain_name_are_micropythons(self):
        out = self.board_install("twin-peripherals")
        self.assertIn("RESULT True", out, out)
        self.assertEqual(self.landed(), ["board_peripherals.mpy"], out)

    def test_a_circuitpython_boards_peripherals_stop_before_a_file_is_written(self):
        out = self.board_install("cp-twin-peripherals")
        self.assertIn("cp-twin-peripherals is a board config for CircuitPython. On MicroPython, install twin-peripherals", out)
        self.assertNotIn("RESULT", out)
        self.assertFalse(self.target.exists() and self.landed())

    def test_a_circuitpython_config_stops_before_a_file_is_written(self):
        out = self.board_install("cp-twin-board")
        self.assertIn("cp-twin-board is a board config for CircuitPython. On MicroPython, install twin-board", out)
        self.assertNotIn("RESULT", out)
        self.assertFalse(self.target.exists() and self.landed())

    def test_the_root_folder_stays_the_root(self):
        # An empty target would read as the default, /lib: "/" has to stay "/".
        out = self.run_mp(
            "import omip\nomip._check_writable = lambda folder: None\n"
            "omip._fetch = lambda path, source, short, target: print('FETCH', target, path)\n"
            "try:\n    omip.install(%r, target='/', prompt=False)\nexcept OSError as exc:\n    print('NOT THERE', exc)\n"
            % (self.ours_url + "/repo/single.py")
        )
        self.assertIn("FETCH / single.py\n", out)

    def test_a_stalled_download_times_out_on_micropython(self):
        self.target.mkdir()
        (self.target / "stalled.py").write_text("OLD = 1\n")
        out = self.run_mp(
            "import omip\nomip.TIMEOUT = 1\n"
            "try:\n    omip.install(%r, target=%r, prompt=False)\nexcept OSError as exc:\n    print('FAILED', exc)\n"
            % (serve_stall(self), str(self.target))
        )
        self.assertIn("FAILED Couldn't get", out)
        self.assertIn("nothing came for 1 seconds", out)
        self.assertEqual(self.landed(), ["stalled.py"])
        self.assertEqual((self.target / "stalled.py").read_text(), "OLD = 1\n")

    def test_a_download_that_trickles_ends_after_its_tries_on_micropython(self):
        self.target.mkdir()
        (self.target / "stalled.py").write_text("OLD = 1\n")
        out = self.run_mp(
            "import omip\nomip.TIMEOUT = 1\nomip.MIN_RATE = 100000\n"
            "try:\n    omip.install(%r, target=%r, prompt=False)\nexcept OSError as exc:\n    print('FAILED', exc)\n"
            % (serve_stall(self, _Trickle), str(self.target))
        )
        self.assertRegex(out, r"FAILED Couldn't get .*: the link is too slow: \d+ bytes came in \d+ seconds \(tried 5 times\)")
        self.assertEqual(out.count("Trying again"), 4)
        self.assertEqual(self.landed(), ["stalled.py"])
        self.assertEqual((self.target / "stalled.py").read_text(), "OLD = 1\n")

    def test_a_download_that_stalls_once_is_tried_again_on_micropython(self):
        out = self.run_mp(
            "import omip\nomip.TIMEOUT = 1\nprint('RESULT', omip.install(%r, target=%r, prompt=False))\n"
            % (serve_stall(self, _StallOnce), str(self.target))
        )
        self.assertIn("Trying again", out)
        self.assertIn("RESULT True", out)
        self.assertEqual((self.target / "stalled.py").read_text(), "WHOLE = 1\n")

    def run_on_a_small_drive(self, package):
        """Install package into a 64 KB littlefs drive in RAM; print what it said, then what the drive holds."""
        return self.run_mp(
            SMALL_DRIVE
            + "import omip\nomip.INDEX = %r\nomip.UPSTREAM = %r\n" % (self.ours_url, self.upstream_url)
            + "free = os.statvfs('/ram')[3]\n"
            "try:\n    print('RESULT', omip.install(%r, target='/ram/lib', prompt=False))\n"
            "except OSError as exc:\n    print('FAILED', exc)\n"
            "print('FILES', sorted(walk('/ram')))\n"
            "print('FREE BACK', os.statvfs('/ram')[3] == free)\n" % package
        )

    def test_a_file_too_big_for_the_drive_is_refused_on_micropython(self):
        write_package(self.ours_dir, "bank", {"bank/drums.sf2": "x" * 100000})
        out = self.run_on_a_small_drive("bank")
        # littlefs versions differ in what a folder costs, so the space free isn't pinned.
        self.assertRegex(out, r"FAILED Not enough room for bank: the drive had \d+ KB free, 0 KB came down, then bank/drums\.sf2 needs 98 KB and \d+ KB is free\. Nothing was installed")
        self.assertNotIn("Trying again", out)
        self.assertEqual(sum(r.endswith("/" + hashlib.sha256(b"x" * 100000).hexdigest()[:8]) for r in self.ours.requests), 1)
        self.assertIn("FILES ['/ram/lib']", out)
        self.assertIn("FREE BACK True", out)

    def test_a_drive_that_fills_during_a_download_stops_at_once_on_micropython(self):
        # Within a few KB of the space free, so the write itself runs out of room.
        write_package(self.ours_dir, "bank", {"bank/drums.sf2": "x" * 64000})
        out = self.run_on_a_small_drive("bank")
        # littlefs versions differ in what a folder costs, so the space free isn't pinned.
        self.assertRegex(out, r"FAILED Not enough room for bank: the drive had \d+ KB free, 0 KB came down, then bank/drums\.sf2 needs 63 KB and \d+ KB is free\. Nothing was installed")
        self.assertNotIn("Trying again", out)
        self.assertEqual(sum(r.endswith("/" + hashlib.sha256(b"x" * 64000).hexdigest()[:8]) for r in self.ours.requests), 1)
        self.assertIn("FILES ['/ram/lib']", out)
        self.assertIn("FREE BACK True", out)

    def test_search_reads_both_indexes(self):
        out = self.run_mp(MP_SEARCH.format(ours=self.ours_url, upstream=self.upstream_url, words=("BLUETOOTH",)))
        self.assertIn("bledev 1.0  Bluetooth for boards", out)
        self.assertIn("aioble 1.0  Asyncio Bluetooth", out)
        self.assertNotIn("sdcard", out)
        self.assertIn("DONE", out)

    def test_it_asks_for_the_bytecode_channel(self):
        self.run_mp(self.script(MP_INSTALL))
        self.assertIn("/package/%s/bledev/latest.json" % MPY_CHANNEL, self.ours.requests)
        self.assertIn("/package/%s/aioble/latest.json" % MPY_CHANNEL, self.upstream.requests)

    def test_stock_mip_ignores_the_key_as_it_always_has(self):
        out = self.run_mp(self.script(MP_STOCK))
        self.assertIn("Done", out)
        self.assertNotIn("partially", out)
        self.assertEqual(self.landed(), ["bledev/__init__.py"])
        self.assertEqual(self.upstream.requests, [])

    def frozen(self, package, before="", extra=""):
        script = MP_FROZEN.format(
            upstream=self.upstream_url, package=package, index=self.ours_url, target=str(self.target),
            before=before, extra=extra,
        )
        return self.run_mp(script)

    def test_an_import_during_the_firmware_probe_keeps_its_filesystem_package(self):
        package = self.home / "omip_probe_app"
        package.mkdir()
        (package / "__init__.py").write_text("ON_DISK = True\n", encoding="utf-8")
        (package / "screen.py").write_text("import sys\n", encoding="utf-8")
        script = """
import builtins, sys, omip

sys.path.insert(0, {path})
path = sys.path[:]
normal_import = builtins.__import__
firmware_paths = omip._firmware_paths

def overlapping_import(*args):
    import omip_probe_app
    print("APP IMPORT", omip_probe_app.ON_DISK)
    print("APP FILE", omip_probe_app.__file__)
    print("APP STATE", sys.path == path, builtins.__import__ is normal_import)
    return firmware_paths(*args)

omip._firmware_paths = overlapping_import
print("FIRMWARE", omip._in_firmware("omip_probe_app.screen"))
print("APP CACHED", "omip_probe_app" in sys.modules)
"""
        for use_cwd in (False, True):
            with self.subTest(use_cwd=use_cwd):
                out = self.run_mp(script.format(path=repr("" if use_cwd else str(self.home))))
                filename = "omip_probe_app/__init__.py" if use_cwd else package / "__init__.py"
                self.assertIn("APP IMPORT True", out)
                self.assertIn("APP FILE %s\n" % filename, out)
                self.assertIn("APP STATE True True", out)
                self.assertIn("FIRMWARE None", out)
                self.assertIn("APP CACHED True", out)

    def test_the_firmware_probe_leaves_an_unrelated_import_cached(self):
        package = self.home / "omip_probe_app"
        package.mkdir()
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "status.py").write_text('print("STATUS LOADED")\n', encoding="utf-8")
        romfs = self.romfs('__import__("omip_probe_app.status")\n', filename="omip_probe_firmware.py")
        out = self.run_mp(
            f"""
import sys, omip, omip_probe_app
{romfs}
print("FIRMWARE", omip._in_firmware("omip_probe_firmware"))
print("APP CACHED", "omip_probe_app.status" in sys.modules)
"""
        )
        self.assertIn("STATUS LOADED", out)
        self.assertIn("FIRMWARE frozen", out)
        self.assertIn("APP CACHED True", out)

    def test_a_frozen_child_counts_when_its_parent_fails_to_import(self):
        romfs = self.romfs("import sys\n", filename="omip_probe_frozen/child.py")
        package = self.scratch / "rom" / "omip_probe_frozen"
        (self.home / "omip_probe_disk_dep.py").write_text("", encoding="utf-8")
        script = f"""
import sys, omip
{romfs}
print("FIRMWARE", omip._in_firmware("omip_probe_frozen.child"))
"""
        for source in ("import omip_probe_disk_dep", 'raise OSError("display unavailable")'):
            with self.subTest(source=source):
                (package / "__init__.py").write_text(source + "\n", encoding="utf-8")
                self.assertIn("FIRMWARE frozen", self.run_mp(script))

    def test_a_cwd_copy_doesnt_mask_a_top_level_frozen_module_during_the_probe(self):
        (self.home / "argparse.py").write_text('print("LOADED FROM CWD")\n', encoding="utf-8")
        out = self.run_mp(
            """
import omip, sys
sys.path.insert(0, "")
print("FIRMWARE", omip._in_firmware("argparse"))
print("ARGPARSE CACHED", "argparse" in sys.modules)
"""
        )
        self.assertIn("FIRMWARE frozen", out)
        self.assertNotIn("LOADED FROM CWD", out)
        self.assertIn("ARGPARSE CACHED False", out)

    def test_real_frozen_argparse_probe_restores_the_cache(self):
        self.assert_frozen_probe(self.run_mp, "argparse")

    def test_real_frozen_uasyncio_probe_restores_the_cache(self):
        self.assert_frozen_probe(self.run_mp, "uasyncio")

    def test_the_firmware_probe_doesnt_call_module_getattr(self):
        source = 'def __getattr__(name):\n    print("LAZY IMPORT", name)\n    import omip_probe_lazy_dep\n'
        romfs = self.romfs(source, filename="omip_probe_lazy.py")
        (self.scratch / "rom" / "omip_probe_lazy_dep.py").write_text("", encoding="utf-8")
        out = self.assert_frozen_probe(self.run_mp, "omip_probe_lazy", setup=romfs)
        self.assertNotIn("LAZY IMPORT", out)

    def test_an_upstream_need_the_firmware_froze_is_skipped(self):
        out = self.frozen("async-user")
        self.assertIn("Skipping asyncio: it's frozen into this firmware", out)
        self.assertIn("RESULT True", out)
        self.assertIn("ASYNCIO frozen", out)
        self.assertEqual(self.landed(), ["async_user.py"])
        self.assertNotIn("/package/%s/asyncio/latest.json" % MPY_CHANNEL, self.ours.requests)

    def test_a_frozen_upstream_need_is_skipped_when_upstream_cant_be_reached(self):
        out = self.frozen("async-user", before="omip.UPSTREAM = 'http://127.0.0.1:9'")
        self.assertIn("Skipping asyncio: it's frozen into this firmware, and http://127.0.0.1:9 didn't answer", out)
        self.assertIn("RESULT True", out)
        self.assertEqual(self.landed(), ["async_user.py"])

    def test_an_upstream_need_that_isnt_frozen_still_fails_when_upstream_cant_be_reached(self):
        out = self.frozen("needs-only-upstream", before="omip.UPSTREAM = 'http://127.0.0.1:9'")
        self.assertIn("Couldn't get http://127.0.0.1:9", out)
        self.assertNotIn("RESULT", out)

    def test_force_leaves_a_frozen_upstream_need_skipped(self):
        out = self.frozen("async-user", extra=", force=True", before="omip.UPSTREAM = 'http://127.0.0.1:9'")
        self.assertIn("Skipping asyncio: it's frozen into this firmware, and http://127.0.0.1:9 didn't answer", out)
        self.assertIn("RESULT True", out)
        self.assertEqual(self.landed(), ["async_user.py"])

    def romfs(self, source="COPY = False\n", *, filename="romonly.py"):
        rom = self.scratch / "rom"
        module = rom / filename
        module.parent.mkdir(parents=True)
        module.write_text(source, encoding="utf-8")
        return "omip._ROMFS = (%r,)\nsys.path.append(%r)" % (str(rom), str(rom))

    def test_a_module_in_the_romfs_is_skipped_like_a_frozen_one(self):
        out = self.frozen("rom-user", before=self.romfs())
        self.assertIn("Skipping rom-user: it's frozen into this firmware", out)
        self.assertEqual(self.landed(), [])

    def test_checking_for_a_module_in_the_firmware_doesnt_run_it(self):
        # As a board_config builds its display when imported.
        source = "import sys\nprint('BUILT A DISPLAY')\n"
        out = self.frozen("rom-user", before=self.romfs(source))
        self.assertIn("Skipping rom-user: it's frozen into this firmware", out)
        self.assertNotIn("BUILT A DISPLAY", out)
        self.assertEqual(self.landed(), [])

    def test_a_module_in_the_romfs_is_installed_when_the_target_comes_ahead_of_it(self):
        before = self.romfs() + "\nsys.path.insert(0, %r)" % str(self.target)
        out = self.frozen("rom-user", before=before)
        self.assertNotIn("Skipping", out)
        self.assertEqual(self.landed(), ["romonly.py"])

    def test_a_romfs_folder_that_isnt_on_the_path_holds_nothing(self):
        before = self.romfs().replace("sys.path.append", "pass  # sys.path.append")
        out = self.frozen("rom-user", before=before)
        self.assertNotIn("Skipping", out)
        self.assertEqual(self.landed(), ["romonly.py"])

    def test_a_frozen_package_says_how_to_run_a_newer_copy(self):
        # The board's root, on the path as "" ahead of .frozen, takes a newer copy.
        out = self.frozen("frozen-core", before=MP_AT_ROOT)
        self.assertIn('install it again with target="/"', out)
        out = self.frozen("frozen-core")
        self.assertIn('install it again with target="%s"' % self.home, out)
        # With nothing ahead of .frozen, only a rebuild does.
        out = self.frozen("frozen-core", before="sys.path[:] = ['.frozen']")
        self.assertIn("rebuild the firmware with it", out)

    def test_a_frozen_dep_is_skipped_and_the_rest_of_its_root_still_lands(self):
        out = self.frozen("on-frozen")
        self.assertIn("Skipping frozen-core", out)
        self.assertIn("RESULT True", out)
        self.assertEqual(self.landed(), ["gt911.py", "on_frozen.py"])

    def test_a_frozen_package_another_need_brings_again_is_skipped_there_too(self):
        out = self.frozen("frozen-app")
        self.assertIn("RESULT True", out)
        self.assertIn("ASYNCIO frozen", out)
        self.assertEqual(self.landed(), ["gt911.py", "on_frozen.py"])

    def test_a_package_wholly_frozen_installs_nothing_and_says_so(self):
        out = self.frozen("frozen-core")
        self.assertIn("Nothing to install: the firmware has frozen-core frozen in", out)
        self.assertIn("RESULT True", out)
        self.assertEqual(self.landed(), [])

    def test_a_module_built_in_beside_frozen_ones_counts_as_frozen_in(self):
        # As CircuitPython's own wifi beside a frozen library that has a wifi.py.
        out = self.frozen("frozen-and-built-in")
        self.assertIn("Nothing to install: the firmware has frozen-and-built-in frozen in", out)
        self.assertEqual(self.landed(), [])

    def test_a_package_partly_frozen_installs_only_what_the_firmware_lacks(self):
        out = self.frozen("partly-frozen")
        self.assertIn("Installing only left_out of partly-frozen", out)
        self.assertIn("RESULT True", out)
        self.assertIn("ASYNCIO frozen", out)
        self.assertEqual(self.landed(), ["left_out.py"])

    def test_a_module_the_firmware_left_out_on_purpose_isnt_installed(self):
        out = self.frozen("partly-frozen", before="omip._left_out = lambda: ('left_out',)")
        self.assertIn("Skipping partly-frozen: it's frozen into this firmware", out)
        self.assertEqual(self.landed(), [])

    def test_no_left_out_module_means_nothing_left_out(self):
        out = self.run_mp("import omip\nprint('LEFT', omip._left_out())\n")
        self.assertIn("LEFT ()", out)

    def test_a_package_of_built_in_modules_alone_still_installs(self):
        # A package may extend a built-in module, as micropython-lib's time does.
        out = self.frozen("built-in-only")
        self.assertNotIn("Skipping", out)
        self.assertEqual(self.landed(), ["micropython.py"])

    def test_a_stand_in_for_a_built_in_module_is_skipped(self):
        out = self.frozen("stand-in-built-in")
        self.assertIn("Skipping stand-in-built-in: it stands in for micropython, which this firmware has built-in", out)
        self.assertIn("RESULT True", out)
        self.assertEqual(self.landed(), [])

    def test_a_stand_in_is_skipped_as_a_dep_and_the_rest_lands(self):
        out = self.frozen("needs-stand-in")
        self.assertIn("Skipping stand-in-built-in", out)
        self.assertEqual(self.landed(), ["needs.py"])

    def test_a_stand_in_for_a_frozen_module_is_skipped_where_frozen_wins(self):
        out = self.frozen("stand-in-frozen")
        self.assertIn("which this firmware has frozen", out)
        self.assertEqual(self.landed(), [])
        out = self.frozen("stand-in-frozen", before="sys.path.insert(0, %r)" % str(self.target))
        self.assertNotIn("Skipping", out)
        self.assertEqual(self.landed(), ["asyncio/__init__.py"])

    def test_a_stand_in_for_a_module_the_firmware_lacks_installs(self):
        out = self.frozen("stand-in-absent")
        self.assertNotIn("Skipping", out)
        self.assertEqual(self.landed(), ["absent.py"])

    def test_force_installs_a_stand_in_anyway(self):
        out = self.frozen("stand-in-built-in", extra=", force=True")
        self.assertNotIn("Skipping", out)
        self.assertEqual(self.landed(), ["micropython.py"])

    def test_force_leaves_a_stand_in_another_package_needs_skipped(self):
        out = self.frozen("needs-stand-in", extra=", force=True")
        self.assertIn("Skipping stand-in-built-in", out)
        self.assertEqual(self.landed(), ["needs.py"])

    def native_here(self):
        """(.mpy version, architecture name) of native code this MicroPython loads."""
        out = self.run_mp("import sys\nprint('MPY', sys.implementation._mpy)\n")
        mpy = int(out.split("MPY ")[1].split()[0])
        arch = (mpy >> 10) & 0x2F
        if not arch:
            self.skipTest("this micropython loads no native code")
        return "%d.%d" % (mpy & 0xFF, (mpy >> 8) & 3), ARCHS[arch]

    def gfx(self, builds):
        python = {"gfx/__init__.py": "IMPL = 'python'\n", "gfx/_draw.py": "D = 1\n", "gfx/_font.py": "F = 1\n"}
        write_native(self.ours_dir, "gfx", python, builds)

    def install_gfx(self):
        return self.run_mp("import omip\nprint('RESULT', omip.install('gfx', index=%r, target=%r, prompt=False))\n" % (self.ours_url, str(self.target)))

    def test_a_native_build_for_this_architecture_installs_in_place_of_the_python(self):
        version, arch = self.native_here()
        self.gfx({version: {arch: {"gfx/__init__.mpy": "native", "gfx/_font.mpy": "font"}, "nowhere": {"gfx/__init__.mpy": "other"}}})
        out = self.install_gfx()
        self.assertIn("RESULT True", out, out)
        self.assertIn("Selected gfx native, built for %s (.mpy %s)" % (arch, version), out)
        self.assertEqual(self.landed(), ["gfx/__init__.mpy", "gfx/_font.mpy"])
        self.assertEqual((self.target / "gfx" / "__init__.mpy").read_text(), "native")

    def test_a_native_reinstall_reuses_files_and_reports_them_as_existing(self):
        version, arch = self.native_here()
        self.gfx({version: {arch: {"gfx/__init__.mpy": "native"}}})
        self.assertIn("RESULT True", self.install_gfx())
        before = [request for request in self.ours.requests if "/file/" in request]
        self.assertEqual(len(before), 1)

        out = self.install_gfx()
        self.assertIn("RESULT True", out)
        self.assertEqual([request for request in self.ours.requests if "/file/" in request], before)
        self.assertIn("Exists: %s/gfx/__init__.mpy" % self.target, out)
        self.assertNotIn("Installing gfx native", out)

    def test_with_no_build_that_fits_the_python_installs_and_it_says_so(self):
        version, arch = self.native_here()
        other = "x64" if arch != "x64" else "rv64imc"
        self.gfx({version: {other: {"gfx/__init__.mpy": "native"}}, "5.9": {arch: {"gfx/__init__.mpy": "old"}}})
        out = self.install_gfx()
        self.assertIn("RESULT True", out, out)
        self.assertIn("No native gfx for this MicroPython (%s, .mpy %s, object representation A): installing the Python one" % (arch, version), out)
        self.assertEqual(self.landed(), ["gfx/__init__.py", "gfx/_draw.py", "gfx/_font.py"])

    def test_the_python_goes_when_the_native_build_replaces_it(self):
        version, arch = self.native_here()
        self.gfx({version: {"rv64imc" if arch != "rv64imc" else "x64": {"gfx/__init__.mpy": "native"}}})
        self.assertIn("RESULT True", self.install_gfx())
        self.assertEqual(self.landed(), ["gfx/__init__.py", "gfx/_draw.py", "gfx/_font.py"])
        self.gfx({version: {arch: {"gfx/__init__.mpy": "native", "gfx/_font.mpy": "font"}}})
        out = self.install_gfx()
        self.assertIn("RESULT True", out, out)
        # One package of that name in the folder: the Python files a folder import would find are gone.
        self.assertEqual(self.landed(), ["gfx/__init__.mpy", "gfx/_font.mpy"])

    def test_python_install_keeps_a_native_module_until_forced(self):
        native = b"M\x06\x2b\x1fxtensawin"
        self.target.mkdir()
        gifio = self.target / "gifio.mpy"
        gifio.write_bytes(native)
        install = "import omip\nprint('RESULT', omip.install('gifio', index=%r, target=%r, prompt=False))\n" % (
            self.ours_url, str(self.target)
        )
        for path, data in (("gifio.mpy", "M\x06\x00\x1fbytecode"), ("gifio.py", "PYTHON = True\n")):
            with self.subTest(path=path):
                write_package(self.ours_dir, "gifio", {"other.py": "", path: data})
                out = self.run_mp(install)
                self.assertIn("would replace native", out)
                self.assertIn("force=True", out)
                self.assertEqual(gifio.read_bytes(), native)
                self.assertEqual(sorted(p.name for p in self.target.iterdir()), ["gifio.mpy"])

        write_package(self.ours_dir, "gifio", {"gifio.mpy": "M\x06\x2b\x1fupgrade"})
        self.assertIn("RESULT True", self.run_mp(install))
        self.assertEqual(gifio.read_bytes(), b"M\x06\x2b\x1fupgrade")
        write_package(self.ours_dir, "gifio", {"gifio.mpy": "M\x06\x00\x1fbytecode"})
        write_package(self.ours_dir, "viewer", {"viewer.py": ""}, deps=[["gifio", "latest"]])
        forced_viewer = install.replace("'gifio'", "'viewer'").replace("prompt=False", "prompt=False, force=True")
        self.assertIn("Installing gifio would replace native", self.run_mp(forced_viewer))
        self.assertEqual(gifio.read_bytes(), b"M\x06\x2b\x1fupgrade")
        self.assertIn("RESULT True", self.run_mp(install.replace("prompt=False", "prompt=False, force=True")))
        self.assertEqual(gifio.read_bytes(), b"M\x06\x00\x1fbytecode")

    def test_native_install_warns_about_a_package_folder_that_loads_first(self):
        write_package(self.ours_dir, "gifio", {"gifio.mpy": "M\x06\x2b\x1fnative"})
        folder = self.target / "gifio"
        folder.mkdir(parents=True)
        install = "import omip\nprint('RESULT', omip.install('gifio', index=%r, target=%r, prompt=False))\n" % (
            self.ours_url, str(self.target)
        )
        for initializer in ("__init__.py", "__init__.mpy", "data.txt"):
            with self.subTest(initializer=initializer):
                path = folder / initializer
                path.write_bytes(b"existing")
                out = self.run_mp(install)
                self.assertIn("RESULT True", out)
                self.assertIn("Keeping %s: it will load ahead" % folder, out)
                self.assertEqual(path.read_bytes(), b"existing")
                self.assertEqual((self.target / "gifio.mpy").read_bytes(), b"M\x06\x2b\x1fnative")
                path.unlink()

    def test_package_folder_keeps_a_native_module_until_forced(self):
        native = b"M\x06\x2b\x1fnative"
        self.target.mkdir()
        module = self.target / "gifio.mpy"
        module.write_bytes(native)
        install = "import omip\nprint('RESULT', omip.install('gifio', index=%r, target=%r, prompt=False))\n" % (
            self.ours_url, str(self.target)
        )
        for path in ("gifio/__init__.py", "gifio/__init__.mpy", "gifio/sub/data.txt"):
            with self.subTest(path=path):
                write_package(self.ours_dir, "gifio", {"other.py": "", path: ""})
                out = self.run_mp(install)
                self.assertIn("would shadow native %s" % module, out)
                self.assertIn("force=True", out)
                self.assertEqual(module.read_bytes(), native)
                self.assertEqual(self.landed(), ["gifio.mpy"])
        self.assertIn("RESULT True", self.run_mp(install.replace("prompt=False", "prompt=False, force=True")))
        self.assertEqual(self.landed(), ["gifio.mpy", "gifio/sub/data.txt", "other.py"])

    def test_desktop_only_package_requires_a_host_port_or_force(self):
        write_package(self.ours_dir, "desktop-tool", {"desktop_tool.py": ""},
                      deps=[["desktop-support", "latest"]], desktop_only=True)
        write_package(self.ours_dir, "desktop-support", {"desktop_support.py": ""}, desktop_only=True)
        install = "print('RESULT', omip.install('desktop-tool', index=%r, target=%r, prompt=False))\n" % (
            self.ours_url, str(self.target)
        )
        host = "import omip\n"
        esp32 = host + """
import sys
class BoardSys:
    platform = "esp32"
    def __getattr__(self, name):
        return getattr(sys, name)
omip.sys = BoardSys()
"""
        out = self.run_mp(esp32 + install)
        self.assertIn("desktop-tool is desktop-only", out)
        self.assertIn("esp32", out)
        self.assertEqual(self.landed(), [])
        # Stock unix MicroPython reports the host OS as sys.platform.
        self.assertIn("RESULT True", self.run_mp(host + install))
        self.assertIn("RESULT True", self.run_mp(esp32 + install.replace("prompt=False", "prompt=False, force=True")))
        browser = esp32.replace("esp32", "webassembly") + """
def wasm_open(path, mode="r"):
    if mode == "rb" and path.endswith(".mpy"):
        raise OSError(44)
    return open(path, mode)
omip.open = wasm_open
"""
        self.assertIn("RESULT True", self.run_mp(browser + install))

    def requirement_install(self, package="tool"):
        return "import omip\nprint('RESULT', omip.install(%r, index=%r, target=%r, prompt=False))\n" % (
            package, self.ours_url, str(self.target)
        )

    def test_missing_dependency_requirement_skips_it_unless_forced(self):
        write_package(self.ours_dir, "tool", {"tool.py": ""}, deps=[["support", ">=1.0"]])
        write_package(self.ours_dir, "support", {"support.py": ""}, requires=["sys.platform", "sys.CAN"])
        script = self.requirement_install()
        out = self.run_mp(script)
        self.assertIn("RESULT True", out, out)
        self.assertIn("Skipping support: it needs sys.CAN, which this board lacks", out)
        self.assertEqual(self.landed(), ["tool.py"])
        out = self.run_mp(script.replace("prompt=False", "prompt=False, force=True"))
        self.assertIn("RESULT True", out, out)
        self.assertNotIn("Skipping support", out)
        self.assertEqual(self.landed(), ["support.py", "tool.py"])

    def test_missing_requirement_stops_when_the_package_is_named(self):
        write_package(self.ours_dir, "support", {"support.py": ""}, requires=["sys.CAN"])
        script = self.requirement_install("support")
        out = self.run_mp(script)
        self.assertIn("support needs sys.CAN, which this board lacks. Use force=True to install anyway", out)
        self.assertEqual(self.landed(), [])
        self.assertIn("RESULT True", self.run_mp(script.replace("prompt=False", "prompt=False, force=True")))
        self.assertEqual(self.landed(), ["support.py"])

    def test_a_board_config_installs_without_its_optional_can_driver(self):
        write_package(self.ours_dir, "panel", {"board_config.py": "", "board_peripherals.py": ""},
                      deps=[["canio", "1.0"], ["display-watch", "latest"]])
        write_package(self.ours_dir, "canio", {"canio.py": ""}, requires=["machine.CAN"],
                      deps=[["can-controller", "latest"]])
        write_package(self.ours_dir, "can-controller", {"can_controller.py": ""})
        write_package(self.ours_dir, "display-watch", {"display_watch.py": ""})
        # The fixture exposes exact versions at their own URLs, as the index does.
        for latest in (self.ours_dir / "package").glob("*/canio/latest.json"):
            (latest.parent / "1.0.json").write_bytes(latest.read_bytes())
        out = self.run_mp(self.requirement_install("panel"))
        self.assertIn("RESULT True", out, out)
        self.assertEqual(out.count("Skipping canio: it needs machine.CAN, which this board lacks"), 1)
        self.assertEqual(self.landed(), ["board_config.py", "board_peripherals.py", "display_watch.py"])
        self.assertFalse(any("/can-controller/" in request for request in self.ours.requests))

    def test_a_requirement_cannot_come_from_the_install_target(self):
        write_package(self.ours_dir, "tool", {"tool.py": ""}, requires=["firmware_feature"])
        self.target.mkdir()
        (self.target / "firmware_feature.py").write_text("available = True\n", encoding="utf-8")
        out = self.run_mp(
            "import sys\nsys.path.insert(0, %r)\nimport firmware_feature\n" % str(self.target)
            + self.requirement_install()
        )
        self.assertIn("tool needs firmware_feature, which this board lacks", out)
        self.assertEqual(self.landed(), ["firmware_feature.py"])

    def test_a_failed_firmware_import_leaves_no_partial_module(self):
        write_package(self.ours_dir, "tool", {"tool.py": ""}, requires=["firmware_feature"])
        script = """
import builtins, omip, sys
original = builtins.__import__
def probe(name, *args):
    if name == "firmware_feature":
        sys.modules[name] = sys
        raise ImportError("probe failed")
    return original(name, *args)
builtins.__import__ = probe
call = compile(%r, "<install>", "exec")
try:
    exec(call)
except OSError as exc:
    print(exc)
print("PARTIAL", "firmware_feature" in sys.modules)
""" % self.requirement_install()
        out = self.run_mp(script)
        self.assertIn("tool needs firmware_feature, which this board lacks", out)
        self.assertIn("PARTIAL False", out)
        out = self.run_mp('import sys\nsys.modules["firmware_feature"] = None\n' + self.requirement_install())
        self.assertIn("tool needs firmware_feature, which this board lacks", out)

    def test_exec_heap_warns_only_below_the_largest_block(self):
        write_package(self.ours_dir, "tool", {"tool.py": ""}, exec_heap=40000)
        script = """
import sys, omip
class Heap:
    HEAP_EXEC = 1
    def idf_heap_info(self, cap):
        assert cap == self.HEAP_EXEC
        return [(100000, 80000, 16000, 0), (90000, 60000, 39999, 0)]
sys.modules["esp32"] = Heap()
class BoardSys:
    platform = "esp32"
    def __getattr__(self, name):
        return getattr(sys, name)
omip.sys = BoardSys()
""" + self.requirement_install()
        out = self.run_mp(script)
        self.assertIn("Warning: tool needs 40000 bytes of executable heap; largest free block is 39999 bytes", out)
        self.assertIn("RESULT True", out)
        for script in (script.replace("39999", "40000"), script.replace("omip.sys = BoardSys()", "")):
            out = self.run_mp(script)
            self.assertNotIn("Warning:", out)
            self.assertIn("RESULT True", out)

    def test_a_native_only_package_with_no_build_that_fits_stops(self):
        version, arch = self.native_here()
        write_native(self.ours_dir, "pngcodec", {}, {version: {"rv64imc" if arch != "rv64imc" else "x64": {"pngcodec.mpy": "native"}}})
        out = self.run_mp("import omip\nomip.install('pngcodec', index=%r, target=%r, prompt=False)\n" % (self.ours_url, str(self.target)))
        self.assertIn("OSError: No native pngcodec for this MicroPython (%s, .mpy %s, object representation A), and it has no Python version" % (arch, version), out)
        self.assertEqual(self.landed(), [])

    def test_a_native_only_package_another_needs_is_skipped_when_none_fits(self):
        version, arch = self.native_here()
        other = "rv64imc" if arch != "rv64imc" else "x64"
        write_native(self.ours_dir, "pngcodec", {}, {version: {other: {"pngcodec.mpy": "native"}}})
        write_package(self.ours_dir, "draws", {"draws.py": "D = 1\n"}, deps=[["pngcodec", "latest"]])
        out = self.run_mp("import omip\nprint('RESULT', omip.install('draws', index=%r, target=%r, prompt=False))\n" % (self.ours_url, str(self.target)))
        self.assertIn("RESULT True", out, out)
        self.assertIn("Skipping pngcodec: no native build for this MicroPython (%s, .mpy %s, object representation A), and it has no Python version" % (arch, version), out)
        self.assertEqual(self.landed(), ["draws.py"])

    def test_legacy_native_metadata_uses_python_even_when_architecture_matches(self):
        version, arch = self.native_here()
        write_package(self.ours_dir, "gfx", {"gfx/__init__.py": "python"},
                      channels=(MPY_CHANNEL,), native={version: {arch: [["gfx/__init__.mpy", "bad"]]}})
        out = self.install_gfx()
        self.assertIn("installing the Python one", out)
        self.assertEqual(self.landed(), ["gfx/__init__.py"])

    def test_mpy_false_takes_the_python_of_a_native_package(self):
        version, arch = self.native_here()
        self.gfx({version: {arch: {"gfx/__init__.mpy": "native"}}})
        write_package(self.ours_dir, "gfx", {"gfx/__init__.py": "IMPL = 'python'\n"}, channels=["py"])
        out = self.run_mp("import omip\nprint('RESULT', omip.install('gfx', index=%r, target=%r, prompt=False, mpy=False))\n" % (self.ours_url, str(self.target)))
        self.assertIn("RESULT True", out, out)
        self.assertEqual(self.landed(), ["gfx/__init__.py"])

    def test_force_installs_it_anyway(self):
        out = self.frozen("frozen-core", extra=", force=True")
        self.assertNotIn("Skipping", out)
        self.assertEqual(self.landed(), ["asyncio/__init__.py"])

    def test_force_reaches_only_the_package_named(self):
        # As a board package reinstalled with force=True, whose omnipython is frozen in.
        out = self.frozen("on-frozen", extra=", force=True")
        self.assertIn("Skipping frozen-core: it's frozen into this firmware", out)
        self.assertEqual(self.landed(), ["gt911.py", "on_frozen.py"])

    def test_a_target_ahead_of_frozen_on_the_path_gets_the_copy(self):
        out = self.frozen("async-user", before="sys.path.insert(0, %r)" % str(self.target))
        self.assertNotIn("Skipping", out)
        self.assertIn("ASYNCIO True", out)
        self.assertEqual(self.landed(), ["async_user.py", "asyncio/__init__.py", "asyncio/core.py"])

    def test_what_only_micropython_takes_lands_on_micropython(self):
        out = self.frozen("mp-only-need")
        self.assertIn("RESULT True", out)
        self.assertEqual(self.landed(), ["gt911.py", "mp_only.py"])

    def test_a_missing_upstream_raises_on_micropython_too(self):
        out = self.run_mp(self.script(MP_INSTALL, package="broken-upstream"))
        self.assertIn("no-such-upstream", out)
        self.assertNotIn("RESULT", out)
        self.assertEqual(self.landed(), [])

    # Wi-Fi, with a fake network module.

    def connect_with(self, *, connected=False, joins=("home",), stdin="", files=None, manager=True, env=None):
        if manager:
            copy_wifi_manager(self.home)
        (self.home / "network.py").write_text(
            FAKE_NETWORK.format(connected=connected, joins=list(joins)), encoding="utf-8"
        )
        for name, text in (files or {}).items():
            (self.home / name).write_text(text, encoding="utf-8")
        return self.run_mp(MP_CONNECT, stdin=stdin, env=env)

    def test_already_connected_does_nothing(self):
        out = self.connect_with(connected=True, manager=False)
        self.assertIn("ONLINE True", out)
        self.assertNotIn("JOIN", out)

    def test_offline_without_wifi_manager_says_how_to_get_online(self):
        out = self.connect_with(manager=False)
        self.assertIn("wifi_manager isn't here", out)
        self.assertIn("ONLINE False", out)
        self.assertIn("network.WLAN", out)
        self.assertIn("wifi.radio", out)
        self.assertIn("mcuctl", out)

    def test_a_broken_wifi_manager_reports_its_import_error(self):
        out = self.connect_with(manager=False, files={"wifi_manager.py": "import missing_wifi_dependency\n"})
        self.assertIn("no module named 'missing_wifi_dependency'", out)
        self.assertNotIn("wifi_manager isn't here", out)

    def test_omip_never_starts_setup_mode(self):
        copy_wifi_manager(self.home)
        (self.home / "network.py").write_text(FAKE_NETWORK.format(connected=False, joins=[]), encoding="utf-8")
        out = self.run_mp(
            "import wifi_manager\n"
            "def forbidden(*args, **kwargs): raise AssertionError('entered setup mode')\n"
            "wifi_manager._Setup = wifi_manager.start_hotspot = forbidden\n"
            + MP_CONNECT,
            stdin="\n",
        )
        self.assertIn("ONLINE False", out, out)
        self.assertNotIn("entered setup mode", out)

    # The unix MicroPython answers os.getenv, so settings.toml's lines are the
    # environment here. How a board with no getenv reads the file is in
    # test_wifi_manager.py.
    HOME_ENV = {"CIRCUITPY_WIFI_SSID": "home", "CIRCUITPY_WIFI_PASSWORD": "fake-pass"}

    def test_the_network_in_settings_toml_is_used(self):
        out = self.connect_with(env=self.HOME_ENV)
        self.assertIn("JOIN home", out)
        self.assertIn("ONLINE True", out)

    def _with_old_secrets(self, text, *, env=None, stdin="\n"):
        copy_wifi_manager(self.home)
        (self.home / "network.py").write_text(FAKE_NETWORK.format(connected=False, joins=["home"]), encoding="utf-8")
        (self.home / "secrets.py").write_text(text, encoding="utf-8")
        # A board's drive is "/"; here it is the folder the files are in.
        return self.run_mp(
            "import boarddev\nboarddev._drive = lambda platform=None: %r\n" % str(self.home) + MP_CONNECT,
            stdin=stdin,
            env=env,
        )

    def test_an_old_secrets_file_alone_still_joins_and_warns_once(self):
        out = self._with_old_secrets('WIFI_SSID = "home"\nWIFI_PASSWORD = "fake-pass"\n')
        self.assertIn("JOIN home", out)
        self.assertIn("ONLINE True", out)
        self.assertEqual(out.count("only read as a last resort"), 1, out)

    def test_settings_toml_wins_and_the_old_file_is_not_imported(self):
        out = self._with_old_secrets('raise RuntimeError("imported")\n', env=self.HOME_ENV)
        self.assertIn("JOIN home", out)
        self.assertIn("ONLINE True", out)
        self.assertNotIn("imported", out.replace("not imported", ""))
        self.assertEqual(out.count("only read as a last resort"), 1, out)

    def test_a_broken_old_file_is_logged_and_asking_still_happens(self):
        out = self._with_old_secrets('WIFI_SSID = "home"\nraise RuntimeError("fake-pass")\n', stdin="\n")
        self.assertIn("failed to import: RuntimeError at secrets.py, line 2", out)
        self.assertNotIn("fake-pass", out)
        self.assertIn("Wi-Fi network (Enter to skip)", out)
        self.assertIn("ONLINE False", out)

    def test_with_nothing_saved_it_asks_and_saves_nothing_unless_told(self):
        out = self.connect_with(stdin="home\nfake-pass\nn\n")
        self.assertIn("JOIN home", out)
        self.assertIn("ONLINE True", out)
        self.assertEqual(sorted(p.name for p in self.home.glob("*.py") if p.name.startswith("secrets")), [])
        self.assertFalse((self.home / "settings.toml").exists())

    def test_a_typed_password_is_remembered_and_settings_toml_stays_alone(self):
        original = 'OTHER = "value"\n'
        (self.home / "settings.toml").write_text(original, encoding="utf-8")
        out = self.connect_with(stdin="home\nfake-pass\ny\n")
        self.assertIn("JOIN home", out)
        self.assertEqual((self.home / "settings.toml").read_text(), original)
        self.assertFalse((self.home / "secrets.py").exists())

    def test_after_a_call_that_may_not_ask_nothing_asks(self):
        copy_wifi_manager(self.home)
        (self.home / "network.py").write_text(FAKE_NETWORK.format(connected=False, joins=["home"]), encoding="utf-8")
        out = self.run_mp("import omip\nomip.connect(prompt=False, timeout=1)\nprint('ONLINE', omip.connect(timeout=1))\n", stdin="home\nfake-pass\nn\n")
        self.assertNotIn("JOIN", out)
        self.assertIn("ONLINE False", out)

    def test_enter_skips_wifi(self):
        out = self.connect_with(stdin="\n")
        self.assertNotIn("JOIN", out)
        self.assertIn("ONLINE False", out)

    def test_a_saved_network_out_of_range_falls_through_to_asking(self):
        out = self.connect_with(joins=("cafe",), env={"CIRCUITPY_WIFI_SSID": "home"}, stdin="cafe\nfake-pass\nn\n")
        self.assertIn("JOIN home", out)
        self.assertIn("JOIN cafe", out)
        self.assertIn("ONLINE True", out)


FAKE_WIFI = """
class Radio:
    ipv4_address = {address}
    ap_info = None
    def connect(self, ssid, password, channel=0, timeout=None):
        print("JOIN", ssid)
        assert password in ('fake-pass', 'fake-pass"x')
        Radio.ipv4_address = "10.0.0.2"
radio = Radio()
"""

FAKE_SSL = """
class Context:
    def wrap_socket(self, sock, server_hostname=None):
        print("TLS", server_hostname)
        return sock
def create_default_context():
    return Context()
"""

# Answers from the index trees on disk, in small pieces, as a real socket would.
FAKE_SOCKETPOOL = """
TREES = {trees}
class Socket:
    def __init__(self):
        self.out = b""
        self.pos = 0
        self.host = None
    def settimeout(self, seconds): pass
    def connect(self, address):
        self.host = address[0]
    def send(self, data):
        data = bytes(data)
        line = data.split(b"\\r\\n")[0].decode()
        path = line.split(" ")[1]
        assert line.endswith("HTTP/1.0"), line
        if path == "/moved":
            self.out = b"HTTP/1.0 301 Moved\\r\\nLocation: /package/py/bledev/latest.json\\r\\n\\r\\n"
            return len(data)
        try:
            with open(TREES[self.host] + path, "rb") as f:
                body = f.read()
            length = b"" if b"NOLENGTH" in body else b"Content-Length: %d\\r\\n" % len(body)
            self.out = b"HTTP/1.0 200 OK\\r\\nServer: fake\\r\\n" + length + b"\\r\\n" + body
        except OSError:
            self.out = b"HTTP/1.0 404 Not Found\\r\\nContent-Length: 0\\r\\n\\r\\n"
        return len(data)
    def recv_into(self, buf):
        if b"DROPPED" in self.out and self.pos > len(self.out) // 2:
            raise OSError(116)
        n = min(7, len(buf), len(self.out) - self.pos)
        buf[:n] = self.out[self.pos:self.pos + n]
        self.pos += n
        return n
    def close(self): pass
class SocketPool:
    AF_INET = 2
    SOCK_STREAM = 1
    def __init__(self, radio): pass
    def socket(self, family, kind):
        return Socket()
"""

CP_INSTALL = """
import omip
omip.INDEX = "https://ours.test"
omip.ADAFRUIT = "https://adafruit.test"
omip.UPSTREAM = "https://upstream.test"
print("RESULT", omip.install({package!r}, target={target!r}, prompt=False))
"""


class CircuitPythonRun(Indexes):
    def setUp(self):
        super().setUp()
        self.adafruit_dir = build_adafruit(self.scratch)

    def run_cp(self, script, *, stdin="", address='"10.0.0.1"', env=None):
        interpreter = os.environ.get("OMNIPYTHON_CIRCUITPYTHON") or shutil.which("circuitpython")
        if not interpreter:
            found = [p / "bin" / "circuitpython" for p in _TESTS.parents if (p / "bin" / "circuitpython").is_file()]
            interpreter = str(found[0]) if found else None
        if not interpreter:
            self.skipTest("no circuitpython binary: this check did NOT run on CircuitPython")
        trees = {"ours.test": str(self.ours_dir), "upstream.test": str(self.upstream_dir), "adafruit.test": str(self.adafruit_dir)}
        (self.home / "wifi.py").write_text(FAKE_WIFI.format(address=address), encoding="utf-8")
        (self.home / "ssl.py").write_text(FAKE_SSL, encoding="utf-8")
        (self.home / "socketpool.py").write_text(FAKE_SOCKETPOOL.format(trees=repr(trees)), encoding="utf-8")
        env = dict(os.environ, MICROPYPATH="%s:.frozen" % self.home, **(env or {}))
        result = subprocess.run(
            [interpreter, "-c", script], cwd=str(self.home), env=env, input=stdin, capture_output=True, text=True, timeout=60
        )
        return result.stdout + result.stderr

    def script(self, package="bledev"):
        return CP_INSTALL.format(package=package, target=str(self.target))

    def major(self):
        out = self.run_cp('import sys\nprint("MAJOR %d.x" % sys.implementation.version[0])\n')
        return out.split("MAJOR ")[1].split()[0]

    def test_missing_firmware_requirement_on_circuitpython(self):
        write_package(self.ours_dir, "tool", {"tool.py": ""}, requires=["sys.platform", "_omip_missing"])
        out = self.run_cp(self.script("tool"))
        self.assertIn("tool needs _omip_missing, which this board lacks", out)
        self.assertEqual(self.landed(), [])

    def test_real_frozen_adafruit_ticks_probe_restores_the_cache(self):
        self.assert_frozen_probe(self.run_cp, "adafruit_ticks")

    def test_real_frozen_asyncio_stream_probe_restores_the_cache(self):
        self.assert_frozen_probe(self.run_cp, "asyncio.stream")

    def test_takes_adafruits_libraries_in_place_of_micropythons(self):
        out = self.run_cp(self.script())
        self.assertIn("RESULT True", out, out)
        self.assertIn("TLS ours.test", out)
        self.assertIn("Skipping aioble", out)
        self.assertEqual(self.landed(), ["adafruit_ticks.py", "asyncio/__init__.py", "bledev/__init__.py"])
        self.assertEqual((self.target / "bledev" / "__init__.py").read_text(), "import aioble\n")

    def screen_after(self, showing, call):
        """What board.DISPLAY shows once call has run, having shown `showing` before it."""
        before = (
            "import sys\n"
            "class Fake: pass\n"
            "board = Fake()\n"
            "displayio = Fake()\n"
            "displayio.CIRCUITPYTHON_TERMINAL = 'terminal'\n"
            "board.DISPLAY = Fake()\n"
            "board.DISPLAY.root_group = %r\n"
            "sys.modules['board'] = board\n"
            "sys.modules['displayio'] = displayio\n" % showing
        )
        return self.run_cp(before + call + "\nprint('SHOWS', board.DISPLAY.root_group)\n")

    def test_an_install_takes_the_console_off_the_boards_screen(self):
        out = self.screen_after("terminal", self.script())
        self.assertIn("RESULT True", out, out)
        self.assertIn("SHOWS None", out, out)

    def test_an_update_takes_the_console_off_the_boards_screen(self):
        out = self.screen_after("terminal", "import omip\nomip.update(target=%r)" % str(self.target))
        self.assertIn("SHOWS None", out, out)

    def test_an_install_leaves_a_programs_own_screen_alone(self):
        out = self.screen_after("my group", self.script())
        self.assertIn("RESULT True", out, out)
        self.assertIn("SHOWS my group", out, out)

    def write_channelled(self):
        """A package whose one file says which channel of ours it came from."""
        for channel in ("py", MPY_CHANNEL) + CP_CHANNELS:
            write_package(self.ours_dir, "channelled", {"channelled.py": "CHANNEL = %r\n" % channel}, channels=[channel])

    def test_takes_the_mpy_channel_for_its_major_from_ours(self):
        self.write_channelled()
        out = self.run_cp(self.script("channelled"))
        self.assertIn("RESULT True", out, out)
        major = self.major()
        self.assertIn(major, CP_CHANNELS, "the unix circuitpython is a major the index has no .mpy channel for")
        self.assertEqual((self.target / "channelled.py").read_text(), "CHANNEL = %r\n" % major)

    def test_a_native_package_installs_its_python_on_circuitpython_and_says_so(self):
        write_native(self.ours_dir, "gfx", {"gfx/__init__.py": "IMPL = 'python'\n"}, {"6.3": {"x64": {"gfx/__init__.mpy": "native"}}})
        out = self.run_cp(self.script("gfx"))
        self.assertIn("RESULT True", out, out)
        self.assertIn("No native gfx for CircuitPython: installing the Python one", out)
        self.assertEqual(self.landed(), ["gfx/__init__.py"])

    def test_mpy_false_takes_py(self):
        self.write_channelled()
        out = self.run_cp(self.script("channelled").replace("prompt=False", "prompt=False, mpy=False"))
        self.assertIn("RESULT True", out, out)
        self.assertEqual((self.target / "channelled.py").read_text(), "CHANNEL = 'py'\n")

    def test_a_major_the_index_has_no_mpy_channel_for_takes_py(self):
        self.write_channelled()
        out = self.run_cp(self.script("channelled").replace("import omip\n", "import omip\nomip.CP_MPY_MAJORS = ()\n", 1))
        self.assertIn("RESULT True", out, out)
        self.assertEqual((self.target / "channelled.py").read_text(), "CHANNEL = 'py'\n")

    def test_a_micropython_lib_need_listed_in_deps_stays_off_circuitpython(self):
        out = self.run_cp(self.script("https://ours.test/repo/driven"))
        self.assertIn("RESULT True", out, out)
        self.assertIn("Skipping mp-driver", out)
        self.assertEqual(self.landed(), ["core.py", "driven.py"])

    def test_what_only_micropython_takes_stays_off_circuitpython(self):
        out = self.run_cp(self.script("mp-only-need"))
        self.assertIn("RESULT True", out, out)
        self.assertEqual(self.landed(), ["mp_only.py"])

    def test_the_record_versions_and_uninstall_on_circuitpython(self):
        target = str(self.target)
        # The target ahead of .frozen, so a firmware that froze any of these still installs them here.
        before = "import sys\nsys.path.insert(0, %r)\n" % target
        after = (
            "print('VERSIONS', sorted(omip.versions().items()))\n"
            "omip.uninstall('bledev', target=%r)\n"
            "print('AFTER', sorted(omip.versions().items()))\n" % target
        )
        out = self.run_cp(before + self.script() + after)
        self.assertIn("RESULT True", out, out)
        self.assertIn("VERSIONS [('adafruit_ticks', '1.0'), ('asyncio', '1.0'), ('bledev', '1.0')]", out, out)
        self.assertIn("AFTER [('adafruit_ticks', '1.0'), ('asyncio', '1.0')]", out, out)
        self.assertEqual(self.landed(), ["adafruit_ticks.py", "asyncio/__init__.py"])

    def test_a_bare_name_ours_lacks_comes_from_adafruits_bundle_for_this_major(self):
        out = self.run_cp(
            self.script("adafruit_display_text")
            + "import sys\nsys.path.insert(0, %r)\nimport adafruit_display_text\n"
            "print('IMPORTED', adafruit_display_text.CHANNEL)\n" % str(self.target)
        )
        self.assertIn("RESULT True", out, out)
        self.assertIn("IMPORTED %s" % self.major(), out)
        self.assertEqual(self.landed(), ["adafruit_display_text/__init__.py", "adafruit_ticks.py"])

    def test_ours_comes_first_for_a_name_both_have(self):
        out = self.run_cp(self.script("gt911"))
        self.assertIn("RESULT True", out, out)
        self.assertEqual((self.target / "gt911.py").read_text(), "TOUCH = True\n")

    def test_a_boards_plain_name_brings_its_circuitpython_config(self):
        out = self.run_cp(self.script("twin-board"))
        self.assertIn("RESULT True", out, out)
        self.assertIn("Installing cp-twin-board, the CircuitPython config for twin-board", out)
        self.assertEqual((self.target / "board_config.py").read_text(), "KIND = 'cp'\n")
        self.assertEqual(self.landed(), ["board_config.py", "core.py"])
        self.assertEqual(sorted(records_in(self.target)), ["core", "cp-twin-board"])

    def test_a_boards_peripherals_by_plain_name_bring_circuitpythons(self):
        # A board package that holds only board_peripherals, as the DEV-KIT's
        # base does, is a board's as much as one with a board_config.
        out = self.run_cp(self.script("twin-peripherals"))
        self.assertIn("RESULT True", out, out)
        self.assertIn("Installing cp-twin-peripherals, the CircuitPython config for twin-peripherals", out)
        self.assertEqual(self.landed(), ["board_peripherals.py"])
        self.assertEqual((self.target / "board_peripherals.py").read_text(), "KIND = 'cp'\n")

    def test_a_board_with_only_a_micropython_config_stops_before_a_file_is_written(self):
        out = self.run_cp(self.script("mp-only-board"))
        self.assertIn("mp-only-board is a board config for MicroPython, and there's no CircuitPython one, cp-mp-only-board", out)
        self.assertIn("omip.install('cp-mp-only-board', index='https://ours.test/untested')", out)
        self.assertNotIn("RESULT", out)
        self.assertFalse(self.target.exists() and self.landed())

    def test_a_board_with_only_a_circuitpython_config_installs_by_its_plain_name(self):
        out = self.run_cp(self.script("solo-board"))
        self.assertIn("RESULT True", out, out)
        self.assertEqual(self.landed(), ["board_config.py"])

    def test_a_boards_plain_name_uninstalls_its_circuitpython_config(self):
        out = self.run_cp(self.script("twin-board") + "omip.uninstall('twin-board', target=%r)\n" % str(self.target))
        self.assertIn("Removed cp-twin-board", out, out)
        self.assertEqual(self.landed(), ["core.py"])

    def test_a_version_adafruits_bundle_lacks_says_where_it_looked(self):
        out = self.run_cp(self.script("adafruit_ticks@0.1"))
        self.assertIn("Package not found: adafruit_ticks 0.1 (looked on https://ours.test, https://adafruit.test", out)
        self.assertNotIn("RESULT", out)

    def test_deps_arrive_byte_for_byte_through_the_http_parser(self):
        big = "".join("line %d\n" % i for i in range(2000))
        write_package(self.ours_dir, "big", {"big.py": big})
        out = self.run_cp(self.script("big"))
        self.assertIn("RESULT True", out, out)
        self.assertEqual((self.target / "big.py").read_text(), big)

    def test_a_body_with_no_length_reads_to_the_end(self):
        write_package(self.ours_dir, "nolength", {"n.py": "# NOLENGTH\nX = 1\n"})
        out = self.run_cp(self.script("nolength"))
        self.assertIn("RESULT True", out, out)
        self.assertEqual((self.target / "n.py").read_text(), "# NOLENGTH\nX = 1\n")

    def test_a_redirect_is_followed(self):
        out = self.run_cp(
            'import omip\nprint(omip._read_json("https://ours.test/moved")["version"])\n'
        )
        self.assertIn("1.0", out)

    def test_a_dropped_connection_names_the_url_and_leaves_no_partial_file(self):
        write_package(self.ours_dir, "dropped", {"d.py": "# DROPPED\n" + "X = 1\n" * 200})
        out = self.run_cp(self.script("dropped"))
        self.assertIn("Couldn't get https://ours.test/file/", out)
        self.assertIn("116", out)
        self.assertNotIn("RESULT", out)
        self.assertEqual(self.landed(), [])

    def test_search_through_the_http_parser(self):
        out = self.run_cp(
            'import omip\nomip.INDEX = "https://ours.test"\nomip.UPSTREAM = "https://upstream.test"\n'
            'omip.ADAFRUIT = "https://adafruit.test"\n'
            'omip.search(prompt=False)\nprint("DONE")\n'
        )
        self.assertIn("DONE", out, out)
        names = [line.split()[0] for line in out.splitlines() if " 1.0  " in line]
        self.assertEqual(names, ["bledev", "gt911", "adafruit_ticks", "asyncio", "aioble", "sdcard"])

    def test_not_found_says_so(self):
        out = self.run_cp(self.script("no-such"))
        self.assertIn("Package not found: no-such", out)
        self.assertNotIn("RESULT", out)

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs a real permission check")
    def test_a_read_only_drive_says_what_to_do(self):
        self.target.mkdir()
        self.target.chmod(0o555)
        out = self.run_cp(self.script())
        self.assertIn("usually because", out)
        self.assertIn("boot.py", out)
        self.assertIn("circup", out)
        self.assertNotIn("RESULT", out)

    def test_it_joins_with_wifi_radio_when_offline(self):
        copy_wifi_manager(self.home)
        out = self.run_cp(
            'import omip\nprint("ONLINE", omip.connect())\n',
            address="None",
            env={"CIRCUITPY_WIFI_SSID": "home", "CIRCUITPY_WIFI_PASSWORD": "fake-pass"},
        )
        self.assertIn("JOIN home", out)
        self.assertIn("ONLINE True", out)

    def test_it_joins_from_an_old_secrets_file_as_a_last_resort(self):
        copy_wifi_manager(self.home)
        (self.home / "secrets.py").write_text('WIFI_SSID = "home"\nWIFI_PASSWORD = "fake-pass"\n', encoding="utf-8")
        out = self.run_cp(
            "import boarddev\nboarddev._drive = lambda platform=None: %r\n" % str(self.home)
            + 'import omip\nprint("ONLINE", omip.connect())\n',
            address="None",
        )
        self.assertIn("JOIN home", out)
        self.assertIn("ONLINE True", out)
        self.assertEqual(out.count("only read as a last resort"), 1, out)

    def ask_on_cp(self, serial, stdin):
        copy_wifi_manager(self.home)
        (self.home / "supervisor.py").write_text(
            "class runtime:\n    serial_connected = %r\n" % serial, encoding="utf-8"
        )
        return self.run_cp('import omip\nprint("ONLINE", omip.connect())\n', address="None", stdin=stdin)

    def test_it_asks_on_the_serial_console_and_never_writes_settings_toml(self):
        out = self.ask_on_cp(True, 'home\nfake-pass"x\ny\n')
        self.assertIn("JOIN home", out)
        self.assertFalse((self.home / "settings.toml").exists())

    def test_with_no_serial_console_it_doesnt_ask(self):
        out = self.ask_on_cp(False, "home\nfake-pass\ny\n")
        self.assertNotIn("Wi-Fi network", out)
        self.assertNotIn("JOIN", out)
        self.assertIn("ONLINE False", out)

    def test_settings_toml_is_used(self):
        copy_wifi_manager(self.home)
        # CircuitPython's os.getenv is what reads the file on a board; the unix
        # build reads the environment, which proves omip asks for the right names.
        out = self.run_cp(
            'import omip\nprint("ONLINE", omip.connect())\n',
            address="None",
            env={"CIRCUITPY_WIFI_SSID": "home", "CIRCUITPY_WIFI_PASSWORD": "fake-pass"},
        )
        self.assertIn("JOIN home", out)
        self.assertIn("ONLINE True", out)

    def test_the_mip_alias_is_omip(self):
        (self.home / "mip.py").write_text(
            (LIB.parent / "board_configs" / "cp" / "mip.py").read_text(encoding="utf-8"), encoding="utf-8"
        )
        out = self.run_cp(
            'import mip, omip\nprint("SAME", mip.install is omip.install)\n'
        )
        self.assertIn("SAME True", out)


if __name__ == "__main__":
    unittest.main()
