# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""tools/libbuild.py builds this repository's packages into a library tree and a mip index.

These run the builder on the repository itself, with a stand-in for
mpy-cross that copies its input (so the .mpy hashes here mean nothing, and
the .py ones are real), and without the pinned packages from other
repositories, which a pull request shouldn't have to fetch.
"""

import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from graphlib import TopologicalSorter
from io import StringIO
from unittest import mock
from pathlib import Path

import _mprun
from test_omip import MPY_CHANNEL, serve

ROOT = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location("libbuild", ROOT / "tools" / "libbuild.py")
libbuild = importlib.util.module_from_spec(_spec)
sys.modules["libbuild"] = libbuild
_spec.loader.exec_module(libbuild)

# Keep the stand-in cheap: the repository build starts it once per file and channel.
FAKE_MPY_CROSS = """#!/bin/sh
if [ "$1" = "--version" ]; then
    printf '%s\\n' 'MicroPython stand-in; mpy-cross emitting mpy v6.3'
    exit
fi
shift 3
output=$1
for source in "$@"; do :; done
cp "$source" "$output"
"""

# Each CircuitPython file starts with its major so a test can tell whose it is.
FAKE_CP_MPY_CROSS = """#!/bin/sh
if [ "$1" = "--version" ]; then
    printf '%s\\n' 'CircuitPython {major}.0.0 on 2026-12-02; mpy-cross emitting mpy v6.3'
    exit
fi
shift 3
output=$1
for source in "$@"; do :; done
(
    printf '%s\\n' '# CircuitPython {major}'
    cat "$source"
) > "$output"
"""


def fake_cp_mpy_cross(folder, major):
    path = folder / f"cp-mpy-cross-{major}"
    path.write_text(FAKE_CP_MPY_CROSS.format(major=major), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


CP_CHANNELS = ("10.x", "11.x")


def _split():
    return tomllib.loads((ROOT / "mip-split.toml").read_text(encoding="utf-8"))


INDEPENDENT_PACKAGES = ("palettes", "pdwidgets")


def _folder_version(name):
    return (ROOT / "packages" / name / "VERSION").read_text(encoding="utf-8").strip()


class BuiltRepository(unittest.TestCase):
    """One build of this repository, shared by the tests that read it."""

    @classmethod
    def setUpClass(cls):
        cls.scratch = Path(tempfile.mkdtemp(prefix="libbuild-test-"))
        mpy_cross = cls.scratch / "mpy-cross"
        mpy_cross.write_text(FAKE_MPY_CROSS, encoding="utf-8")
        mpy_cross.chmod(mpy_cross.stat().st_mode | stat.S_IEXEC)
        lock = json.loads((ROOT / "lib-lock.json").read_text(encoding="utf-8"))
        pins = lock["pinned"]
        stock_pins = ("pygraphics", "pngio")
        lock["pinned"] = {
            name: {
                "repository": f"test/{name}", "ref": "v1.0.0", "description": pins[name]["description"],
                **{key: pins[name][key] for key in ("deps", "requires", "exec_heap") if key in pins[name]},
            }
            for name in stock_pins
        }
        lock["pinned"]["applibs"] = {
            "repository": "test/apps", "ref": "v1.0.0", "description": "Apps libraries", "bundle": True,
            "requires": ["sys.platform"], "exec_heap": 4096,
        }
        for name in stock_pins:
            package = cls.scratch / name / "lib" / name
            package.mkdir(parents=True)
            (package / "__init__.py").write_text("", encoding="utf-8")
        chat = cls.scratch / "apps" / "lib" / "chatclient"
        chat.mkdir(parents=True)
        (chat / "__init__.py").write_text('"""Chat client."""\n', encoding="utf-8")
        (chat / "web.py").write_text("# Web client.\n", encoding="utf-8")
        lock_dir = cls.scratch / "lock"
        lock_dir.mkdir()
        (lock_dir / "lib-lock.json").write_text(json.dumps(lock), encoding="utf-8")
        cls.sources = ["--source", f"applibs={cls.scratch / 'apps'}"]
        for name in stock_pins:
            cls.sources.extend(("--source", f"{name}={cls.scratch / name}"))
        cls.out = cls.scratch / "out"
        cls.version = "9.8.7.dev6"
        # Given out of order: the channels come out by major all the same.
        cp_crosses = [arg for major in (11, 10) for arg in ("--cp-mpy-cross", str(fake_cp_mpy_cross(cls.scratch, major)))]
        with redirect_stdout(StringIO()) as cls.report:
            status = libbuild.main(
                ["build", "--out", str(cls.out), "--version", cls.version, "--lock", str(lock_dir),
                 *cls.sources, "--mpy-cross", str(mpy_cross), *cp_crosses, "--games-source", str(cls.games_source()),
                 "--base-url", "http://example.invalid/lib"]
            )
        assert status == 0, cls.report.getvalue()
        cls.index = json.loads((cls.out / "index" / "index.json").read_text(encoding="utf-8"))
        cls.untested = cls.out / "index" / "untested"
        cls.everything = json.loads((cls.untested / "index.json").read_text(encoding="utf-8"))
        cls.boards = libbuild.find_boards(ROOT)
        cls.drivers = libbuild.read_drivers(ROOT)

    @classmethod
    def games_source(cls):
        source = cls.scratch / "games-source"
        game = source / "games" / "test_game"
        game.mkdir(parents=True)
        (source / "VERSION").write_text("0.11.0\n")
        (source / "mip-split.toml").write_text(
            '[gamelibs]\ntop-level = true\n[gamelibs-compat]\ntop-level = true\nindex-deps = ["gamelibs"]\n'
        )
        for folder, module in (("lib", "gamekit.py"), ("packages/gamelibs-compat", "pgzrun.py")):
            package = source / folder
            package.mkdir(parents=True)
            (package / "manifest.py").write_text(
                f'metadata(version="0.11.0", description="Game libraries")\nmodule("{module}")\n'
            )
            (package / module).write_text('__version__ = "1.2.1"\n')
        (game / "app.json").write_text('{"name":"test_game","script":"entry"}')
        for name in ("entry.py", "helper.py"):
            (game / name).write_text("pass\n")
        (game / "package.json").write_text(json.dumps({
            "target": "games",
            "deps": [["gamelibs", "0.11.0"]],
            "urls": [[f"test_game/{name}", name] for name in ("entry.py", "helper.py")],
        }))
        return source

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.scratch, ignore_errors=True)

    def version_of(self, name):
        if name in {"gamelibs", "gamelibs-compat", "games", "game-test-game"}:
            return "0.11.0"
        if name in self.drivers:
            return self.drivers[name].version
        if name in self.boards:
            return libbuild.read_manifest("omnipython-lib", self.out / "library", name, None)._metadata[0]["version"]
        return "1.0.0" if name in ("pygraphics", "pngio", "applibs", "chatclient") else _folder_version(name) if name in INDEPENDENT_PACKAGES else self.version

    def cp_configs(self):
        return {p["name"] for p in self.everything["packages"] if p.get("interpreter") == "circuitpython"}

    def package(self, name, kind="py"):
        return json.loads((self.untested / "package" / kind / name / "latest.json").read_text(encoding="utf-8"))

    def deps(self, name):
        return [dep for dep, _version in self.package(name).get("deps", ())]

    def paths(self, name, kind="py"):
        return [path for path, _ in self.package(name, kind)["hashes"]]

    def test_the_stock_install_tree_has_no_firmware_requirements(self):
        for channel in ("py", "6", *CP_CHANNELS):
            with self.subTest(channel=channel):
                pending = ["omnipython-stock"]
                seen = set()
                for name in pending:
                    if name in seen:
                        continue
                    seen.add(name)
                    body = self.package(name, channel)
                    self.assertNotIn("requires", body, name)
                    pending.extend(dep for dep, _ in body.get("deps", ()))

    def test_stock_channels_include_only_their_interpreter_files(self):
        name = "omnipython-stock"
        source = set(self.paths(name))
        self.assertEqual(self.package(name)["deps"], [["pygraphics", "latest"]])
        self.assertEqual(self.package(name)["micropython"], [[f"github:PyDevices/omnipython/{path}", f"v{self.version}"] for path in libbuild.STOCK_MICROPYTHON])
        self.assertIn(name, {entry["name"] for entry in self.everything["packages"]})
        self.assertNotIn("omnipython-stock-micropython", {entry["name"] for entry in self.everything["packages"]})
        for channel in ("py", "6", *CP_CHANNELS):
            self.assertFalse((self.untested / "package" / channel / "omnipython-stock-micropython").exists())
        self.assertIn("chatclient/web.py", source)
        for path in libbuild.STOCK_MICROPYTHON:
            stem = Path(path).stem
            self.assertNotIn(stem + ".py", source)
            self.assertTrue({stem + ".mpy", stem + ".py"} & set(self.paths(name, "6")))
            for channel in CP_CHANNELS:
                self.assertFalse({stem + ".mpy", stem + ".py"} & set(self.paths(name, channel)))
                self.assertNotIn("micropython", self.package(name, channel))

    def test_omip_installs_stock_from_micropython_bytecode_channel(self):
        interpreter = _mprun.micropython()
        if not interpreter:
            self.skipTest("MicroPython is not available")
        server, url = serve(self.out / "index")
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        target = self.scratch / "stock-mpy"
        target.mkdir()
        runtime = """
import os, sys, omip
omip.INDEX = {url!r}
target = {target!r}
sys.path.insert(0, target)
assert omip.install("omnipython-stock", target=target, mpy=True, prompt=False)
assert omip.versions()["omnipython-stock"] == {version!r}
assert "spibus.mpy" in os.listdir(target)
assert "wifi.mpy" in os.listdir(target)
""".format(url=url, target=str(target), version=self.version)
        env = dict(os.environ, MICROPYPATH=str(ROOT / "lib") + ":.frozen")
        result = subprocess.run([interpreter, "-c", runtime], env=env, text=True, capture_output=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        target = self.scratch / "stock-mip"
        target.mkdir()
        script = """
import mip, os
mip.install("omnipython-stock", index={url!r}, target={target!r})
assert "spibus.mpy" in os.listdir({target!r})
assert "wifi.mpy" in os.listdir({target!r})
""".format(url=url, target=str(target))
        result = subprocess.run([interpreter, "-c", script], text=True, capture_output=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_stock_source_to_bytecode_replaces_modules_and_records(self):
        interpreter = _mprun.need_stock_micropython(self)
        compiler = os.environ.get("MPY_CROSS") or shutil.which("mpy-cross")
        if not compiler:
            candidate = ROOT.parent / "micropython" / "mpy-cross" / "build" / "mpy-cross"
            compiler = str(candidate) if candidate.is_file() else None
        if not interpreter:
            self.skipTest("MicroPython is not available")
        index = self.scratch / "transition-index"
        shutil.copytree(self.out / "index", index)
        source_dir = index / "source"
        source_dir.mkdir()
        names = [Path(path).stem for path in libbuild.STOCK_MICROPYTHON]
        compiled = json.loads((index / "package/6/omnipython-stock/latest.json").read_text())
        for name in names:
            source = source_dir / (name + ".py")
            source.write_text('ORIGIN = "source"\n')
            bytecode_source = source_dir / (name + "_compiled.py")
            bytecode_source.write_text('ORIGIN = "bytecode"\n')
            output = source_dir / (name + ".mpy")
            if compiler:
                subprocess.run([compiler, "-o", str(output), str(bytecode_source)], check=True, timeout=15)
                data = output.read_bytes()
            else:
                data = bytecode_source.read_bytes()
            short = hashlib.sha256(data).hexdigest()[:8]
            dest = index / "file" / short[:2] / short
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            for item in compiled["hashes"]:
                if item[0] in (name + ".mpy", name + ".py"):
                    item[0] = name + ".mpy"
                    item[1] = short
                    break
            else:
                self.fail("missing compiled module " + name)
        (index / "package/6/omnipython-stock/latest.json").write_text(json.dumps(compiled))
        server, url = serve(index)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        py_path = index / "package/py/omnipython-stock/latest.json"
        body = json.loads(py_path.read_text())
        body["micropython"] = [[url + "/source/" + name + ".py", "latest"] for name in names]
        py_path.write_text(json.dumps(body))
        target = self.scratch / "stock-transition"
        target.mkdir()
        script = """
import os, sys, omip
omip.INDEX = {url!r}
target = {target!r}
sys.path.insert(0, target)
names = {names!r}
assert omip.install("omnipython-stock", target=target, mpy=False, prompt=False)
assert all(name in omip.versions() for name in names), omip.versions()
assert omip.install("omnipython-stock", target=target, mpy=True, prompt=False)
for name in names:
    assert name + ".py" not in os.listdir(target), name + ".py remains"
    assert name + ".mpy" in os.listdir(target), name + ".mpy missing"
    assert name not in omip.versions(), name + " record remains"
    if {has_compiler}:
        assert __import__(name).ORIGIN == "bytecode", name
assert omip.install("omnipython-stock", target=target, mpy=False, prompt=False)
for name in names:
    assert name + ".py" in os.listdir(target), name + ".py missing"
    assert name + ".mpy" not in os.listdir(target), name + ".mpy remains"
""".format(url=url, target=str(target), names=names, has_compiler=bool(compiler))
        env = dict(os.environ, MICROPYPATH=str(ROOT / "lib") + ":.frozen")
        result = subprocess.run([interpreter, "-c", script], env=env, text=True, capture_output=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_every_package_this_repository_publishes_is_in_the_index(self):
        split = _split()
        expected = {"omnipython", "omnipython-desktop", "pygraphics", "pngio", "applibs", "chatclient", "omnipython-stock"}
        expected.update({"gamelibs", "gamelibs-compat", "games", "game-test-game"})
        expected.update(libbuild.family_names(ROOT, split))
        expected.update(name for name, section in split.items() if section.get("top-level"))
        expected.update(name + "-desktop" for name, section in split.items() if section.get("top-level") and section.get("host-only"))
        tested = {p["name"] for p in self.everything["packages"] if p.get("tested")}
        self.assertEqual({p["name"] for p in self.index["packages"]}, expected | tested)
        hardware = set(self.boards) | set(self.drivers) | {"desktop"} | self.cp_configs()
        self.assertEqual({p["name"] for p in self.everything["packages"]}, expected | hardware)
        for entry in self.everything["packages"]:
            if entry["name"] in self.cp_configs():
                continue
            with self.subTest(package=entry["name"]):
                self.assertEqual(entry["version"], self.version_of(entry["name"]))
                self.assertTrue(entry["description"])

    def test_games_keep_the_entry_script_and_standin_version(self):
        manifest = self.package("game-test-game")
        self.assertEqual(manifest["deps"], [["gamelibs", "0.11.0"]])
        self.assertIn("test_game/entry.py", dict(manifest["hashes"]))
        files = libbuild.read_manifest("lib", self.out / "library", "game-test-game", None).files
        self.assertEqual([item.target_path for item in files], ["test_game/helper.py"])
        standin = self.package("gamelibs-compat")
        digest = dict(standin["hashes"])["pgzrun.py"]
        self.assertEqual((self.untested / "file" / digest[:2] / digest).read_text(), '__version__ = "1.2.1"\n')
        for channel in ("py", "6", *CP_CHANNELS):
            with self.subTest(channel=channel):
                self.assertEqual(
                    [self.package(name, channel)["exec_heap"] for name in ("gamelibs", "gamelibs-compat")],
                    [46200, 46200],
                )

    def test_generated_deps_are_acyclic(self):
        names = [entry["name"] for entry in self.everything["packages"]]
        # Stock mip follows every edge again, so even a single back edge
        # makes installing anything that reaches it recurse indefinitely.
        TopologicalSorter({name: self.deps(name) for name in names}).prepare()

    def test_every_circuitpython_config_is_on_the_untested_index_as_cp_and_its_folder(self):
        folders = sorted(p.parent.name for p in (ROOT / "board_configs" / "cp").rglob("package.json"))
        self.assertEqual(sorted(self.cp_configs()), [libbuild.CP_PREFIX + name for name in folders])
        for name in folders:
            with self.subTest(config=name):
                body = self.package(libbuild.CP_PREFIX + name)
                self.assertTrue(any(p.startswith("board_") for p in self.paths(libbuild.CP_PREFIX + name)))
                self.assertEqual(body["version"], self.version)
                source = json.loads(next((ROOT / "board_configs" / "cp").rglob(f"{name}/package.json")).read_text(encoding="utf-8"))
                self.assertEqual([t for t, _ in source["urls"]], self.paths(libbuild.CP_PREFIX + name))
                self.assertEqual(body.get("circuitpython", []), source["circuitpython"])
                for _path, short in body["hashes"]:
                    self.assertTrue((self.untested / "file" / short[:2] / short).is_file())

    def test_a_circuitpython_config_reaches_the_main_index_only_when_tested(self):
        main = {p["name"] for p in self.index["packages"]}
        for entry in self.everything["packages"]:
            if entry["name"] in self.cp_configs():
                with self.subTest(config=entry["name"]):
                    self.assertEqual(entry["name"] in main, entry["tested"])

    def test_package_files_are_where_mip_reads_them(self):
        for entry in self.everything["packages"]:
            name = entry["name"]
            if name in self.cp_configs():
                continue
            with self.subTest(package=name):
                version = self.version_of(name)
                for kind in ("py", "6", *CP_CHANNELS):
                    for stem in ("latest", version):
                        body = json.loads((self.untested / "package" / kind / name / f"{stem}.json").read_text())
                        self.assertLessEqual(set(body), {
                            "v", "hashes", "version", "deps", "upstream", "circuitpython",
                            "micropython", "stands_in_for", "desktop_only", "native", "native_v2", "requires", "exec_heap",
                            "target",
                        })
                        self.assertEqual(body["version"], version)
                py = self.paths(name)
                self.assertTrue(py or self.deps(name))
                compiled_paths = self.paths(name, "6")
                if name == "omnipython-stock":
                    compiled_paths = compiled_paths[:len(py)]
                for source, compiled in zip(py, compiled_paths, strict=True):
                    self.assertIn(compiled, (source[:-2] + "mpy", source))
                for path, short in self.package(name)["hashes"]:
                    stored = self.untested / "file" / short[:2] / short
                    self.assertTrue(stored.is_file(), path)
        for entry in self.index["packages"]:
            for path, short in json.loads((self.out / "index" / "package" / "py" / entry["name"] / "latest.json").read_text())["hashes"]:
                self.assertTrue((self.out / "index" / "file" / short[:2] / short).is_file(), path)

    def test_each_circuitpython_major_gets_a_channel_its_own_mpy_cross_compiled(self):
        for entry in self.everything["packages"]:
            # A CircuitPython config isn't on MicroPython's channel.
            kinds = ["py", *CP_CHANNELS] if entry["name"] in self.cp_configs() else ["py", "6", *CP_CHANNELS]
            self.assertEqual(sorted(entry["versions"]), sorted(kinds), entry["name"])
        for channel in CP_CHANNELS:
            with self.subTest(channel=channel):
                # The same files as MicroPython's channel: native code ships as source on both.
                compiled = dict(self.package("appdev", channel)["hashes"])
                self.assertEqual(sorted(compiled), sorted(self.paths("appdev", "6")))
                short = compiled["appdev/__init__.mpy"]
                stored = (self.untested / "file" / short[:2] / short).read_bytes()
                self.assertTrue(stored.startswith(b"# CircuitPython %s\n" % channel.split(".")[0].encode()), stored[:40])
        self.assertIn("10.x:", self.report.getvalue())

    def test_a_circuitpython_config_is_source_on_every_circuitpython_channel(self):
        for name in self.cp_configs():
            for channel in CP_CHANNELS:
                with self.subTest(config=name, channel=channel):
                    self.assertEqual(self.package(name, channel), self.package(name))
                    if name in {p["name"] for p in self.index["packages"]}:
                        self.assertTrue((self.out / "index" / "package" / channel / name / "latest.json").is_file())

    def test_an_mpy_cross_given_in_the_wrong_place_is_refused(self):
        cp = fake_cp_mpy_cross(self.scratch, 10)
        with self.assertRaisesRegex(libbuild.BuildError, "pass it with --cp-mpy-cross"):
            libbuild.MpyCross(str(cp))
        with self.assertRaisesRegex(libbuild.BuildError, "not CircuitPython's mpy-cross"):
            libbuild.MpyCross(str(self.scratch / "mpy-cross"), circuitpython=True)

    def test_two_mpy_cross_programs_for_one_major_are_refused(self):
        cp = str(fake_cp_mpy_cross(self.scratch, 10))
        with self.assertRaisesRegex(libbuild.BuildError, "both for 10.x"):
            libbuild.cp_mpy_crosses([cp, cp])

    def test_circuitpython_mpy_cross_can_come_from_the_environment(self):
        paths = [str(fake_cp_mpy_cross(self.scratch, major)) for major in (11, 10)]
        with mock.patch.dict(os.environ, {"CP_MPY_CROSS": os.pathsep.join(paths)}):
            self.assertEqual([c.channel for c in libbuild.cp_mpy_crosses(None)], ["10.x", "11.x"])
        with mock.patch.dict(os.environ, {"CP_MPY_CROSS": ""}):
            self.assertEqual(libbuild.cp_mpy_crosses(None), [])

    def test_a_file_with_native_code_ships_as_source_in_the_mpy_kind_too(self):
        for kind in ("6", *CP_CHANNELS):
            compiled = self.paths("t-watch-s3", kind)
            self.assertIn("board_peripherals.py", compiled)
            self.assertIn("board_config.mpy", compiled)

    def test_a_board_package_depends_on_its_drivers_and_brings_no_copies(self):
        self.assertEqual(self.deps("esp32-s3-touch-lcd-4_3"), [
            "omnipython", "boarddev", "canio", "displaydev", "ch422g", "gt911", "rs485", "canbus",
        ])
        self.assertEqual(sorted(self.paths("esp32-s3-touch-lcd-4_3")), ["board_config.py", "board_peripherals.py"])
        self.assertEqual(self.paths("gt911"), ["gt911.py"])
        self.assertIn("esp32-s3-touch-lcd-4_3 requires sdcard", self.report.getvalue())
        self.assertEqual(sorted(self.paths("bma423")), ["bma423.py", "bma423_config.py"])
        for own in ("esp32-p4-wifi6-dev-kit_kedei-5in-dsi", "esp32-p4-wifi6-dev-kit_pi-7in-dsi",
                    "esp32-p4-wifi6-dev-kit_lt8912b-hdmi"):
            self.assertNotIn("esp32-p4-wifi6-dev-kit", self.deps(own))
            self.assertIn("board_peripherals.py", self.paths(own))

    def test_the_driver_copies_are_gone_or_renamed(self):
        names = {p["name"] for p in self.everything["packages"]}
        for gone in ("sdcard", "bmi270", "ssd1306"):
            self.assertNotIn(gone, names)
        self.assertIn("ssd1306_bus", self.deps("ssd1306_oled_featherwing"))
        self.assertIn("sdcard_nrf", self.deps("seeed_gc9a01_on_xiao_nrf52840"))
        self.assertIn("m5stack-cores3 requires bmi270", self.report.getvalue())

    def test_pcd8544_is_only_in_the_circuitpython_driver_folder(self):
        self.assertNotIn("pcd8544", self.drivers.keys())
        self.assertTrue((ROOT / "drivers/display/circuitpython/pcd8544.py").is_file())

    def test_standalone_drivers_declare_the_libraries_they_import(self):
        owners = libbuild.family_module_owners(ROOT)
        for package, section in _split().items():
            if section.get("top-level"):
                for path in self.paths(package):
                    module = path.partition("/")[0].removesuffix(".py")
                    owners[module] = package

        for name, driver in self.drivers.items():
            required = set()
            for path in driver.modules:
                imports = libbuild._imports(ROOT / "drivers" / path)
                required.update(owners[module] for module in imports & owners.keys())
            if required:
                with self.subTest(driver=name):
                    self.assertLessEqual(required, set(driver.index_deps))
                    for channel in ("py", "6", *CP_CHANNELS):
                        deps = {dep for dep, _ in self.package(name, channel).get("deps", ())}
                        self.assertLessEqual(required, deps, channel)

    def test_host_board_configs_keep_their_own_board_config(self):
        self.assertNotIn("board_config.py", self.paths("omnipython-desktop"))
        self.assertEqual(self.deps("pygamedisplay"), ["omnipython-desktop"])
        self.assertIn("board_config.py", self.paths("desktop"))

    def test_the_pyscript_table_points_at_the_index(self):
        table = tomllib.loads((self.out / "index" / "omnipython-desktop.toml").read_text(encoding="utf-8"))["files"]
        self.assertIn("/lib/board_config.py", table.values())
        self.assertIn("/lib/displaydev/sdldisplay.py", table.values())
        for url in table:
            self.assertTrue(url.startswith("http://example.invalid/lib/"), url)
            self.assertNotIn("github", url)

    def test_installed_source_carries_its_version(self):
        families = libbuild.family_names(ROOT, _split())
        top_level = [name for name, section in _split().items() if section.get("top-level")]
        names = {*families, *top_level, *self.drivers, "midiports-desktop", "omnipython-desktop"}
        for name in sorted(names):
            for path, short in self.package(name)["hashes"]:
                if not path.endswith(".py"):
                    continue
                with self.subTest(package=name, module=path):
                    text = (self.untested / "file" / short[:2] / short).read_text(encoding="utf-8")
                    self.assertTrue(text.endswith(f"\n\n__version__ = {self.version_of(name)!r}\n"))

    def test_host_only_modules_ship_in_the_desktop_package_not_the_device_one(self):
        device_names = (*libbuild.family_names(ROOT, _split()), "omnipython")
        device = {path for name in device_names for path in self.paths(name)}
        desktop = set(self.paths("omnipython-desktop"))
        for package, section in _split().items():
            if section.get("top-level"):
                continue
            for module in section.get("host-only", ()):
                path = f"{package}/{module}.py"
                with self.subTest(path=path):
                    self.assertNotIn(path, device)
                    self.assertIn(path, desktop)
        self.assertIn("displaydev/auto.py", device)

    def test_desktop_brings_omnipython_with_it(self):
        families = set(libbuild.family_names(ROOT, _split())) - libbuild.UMBRELLA_ALIASES - {"bledev", "canio"}
        self.assertEqual(set(self.deps("omnipython-desktop")), families | {"omnipython", "midiports-desktop", "endpointkit"})

    def test_the_index_marks_desktop_only_packages_on_every_channel(self):
        for channel in ("py", "6", "10.x", "11.x"):
            with self.subTest(channel=channel):
                for name in ("omnipython-desktop", "midiports-desktop", "desktop"):
                    self.assertIs(self.package(name, channel).get("desktop_only"), True, name)
                self.assertNotIn("desktop_only", self.package("omnipython", channel))

    def test_firmware_and_heap_metadata_from_the_pin_reaches_every_channel(self):
        for channel in ("py", "6", *CP_CHANNELS):
            with self.subTest(channel=channel):
                body = self.package("applibs", channel)
                self.assertEqual(body["requires"], ["sys.platform"])
                self.assertEqual(body["exec_heap"], 4096)

    def test_firmware_requirements_reach_the_portable_and_compiled_index(self):
        hosts = (
            "usbdev-host-audio", "usbdev-host-cdc", "usbdev-host-dfu", "usbdev-host-endpoints",
            "usbdev-host-hid", "usbdev-host-msc", "usbdev-host-mtp", "usbdev-host-net", "usbdev-host-video",
        )
        expected = {
            "canio": ["machine.CAN"],
            "camera_sensors": ["cameraio"],
            "imx219": ["cameraio"],
            # The class drivers import usb.core, which CircuitPython has natively.
            "usb-core": ["_usbhost"],
        }
        names = {entry["name"] for entry in self.everything["packages"]}
        self.assertEqual({name for name in names if name.startswith("usbdev-host-")}, set(hosts))
        devices = [name for name in names if name.startswith("usbdev-device-")]
        for channel in ("py", "6", *CP_CHANNELS):
            for name, requires in expected.items():
                with self.subTest(channel=channel, name=name):
                    self.assertEqual(self.package(name, channel)["requires"], requires)
            for name in ("appdev", "omnipython-stock", "usb_hid", *hosts, *devices):
                with self.subTest(channel=channel, name=name):
                    self.assertNotIn("requires", self.package(name, channel))
                    self.assertNotIn("exec_heap", self.package(name, channel))
        self.assertIn("appdev/lvgl.py", self.paths("appdev"))

    def test_standalone_index_deps_do_not_freeze_pygraphics(self):
        for name in ("vtterm", "pdwidgets"):
            with self.subTest(package=name):
                self.assertTrue({"pygraphics", "palettes", "omnipython"} <= set(self.deps(name)))
                manifest = libbuild.read_manifest("omnipython-lib", self.out / "library", name, None)
                self.assertNotIn("pygraphics", manifest.deps + manifest.left_out)

    def test_a_top_level_package_ships_its_host_only_modules_beside_it(self):
        # A computer's MIDI ports reach desktop MicroPython from the index; a
        # board installing midiports doesn't carry them.
        board = set(self.paths("midiports"))
        host = set(self.paths("midiports-desktop"))
        for module in _split()["midiports"]["host-only"]:
            path = f"midiports/{module}.py"
            with self.subTest(path=path):
                self.assertNotIn(path, board)
                self.assertIn(path, host)
        self.assertIn("midiports/__init__.py", board)
        self.assertEqual(self.deps("midiports-desktop"), ["midiports"])
        self.assertNotIn("midiports", {p.split("/")[0] for p in self.paths("omnipython-desktop")})

    def test_a_required_sibling_is_named_by_library_in_the_tree(self):
        manifest = (self.out / "library" / "usbdev-host-msc" / "manifest.py").read_text(encoding="utf-8")
        self.assertIn('require("usb-core", library="omnipython-lib")', manifest)
        self.assertIn(f'version="{self.version}"', manifest)
        self.assertIn("usb-core", self.deps("usbdev-host-msc"))
        desktop = (self.out / "library" / "omnipython-desktop" / "manifest.py").read_text(encoding="utf-8")
        self.assertIn('require("omnipython", library="omnipython-lib", opt=options.opt)', desktop)

    def test_a_firmware_build_can_choose_the_optimisation_of_what_it_freezes(self):
        # The index compiles with no opt, as it always did; a build that
        # require()s the package passes opt= and every file it freezes takes it.
        manifest = (self.out / "library" / "omnipython-core" / "manifest.py").read_text(encoding="utf-8")
        self.assertIn("options.defaults(opt=None)", manifest)
        calls = [line for line in manifest.splitlines() if line.startswith(("package(", "module(", "include("))]
        self.assertTrue(calls)
        self.assertTrue(all(line.endswith("opt=options.opt)") for line in calls), calls)

    def test_a_folder_package_has_its_own_version_and_only_its_sources(self):
        for name in INDEPENDENT_PACKAGES:
            with self.subTest(package=name):
                version = _folder_version(name)
                manifest = libbuild.read_manifest("omnipython-lib", self.out / "library", name, None)
                self.assertEqual(manifest._metadata[0]["version"], version)
                own = [path for path in self.paths(name) if path.startswith(f"{name}/")]
                self.assertTrue(own)
                for path, short in self.package(name)["hashes"]:
                    if path.startswith(f"{name}/"):
                        text = (self.out / "index" / "file" / short[:2] / short).read_text(encoding="utf-8")
                        self.assertTrue(text.endswith(f"\n\n__version__ = {version!r}\n"), path)
                self.assertEqual(sorted(p.name for p in (self.out / "library" / name).iterdir()), ["VERSION", "lib", "manifest.py"])


    def test_an_upstream_requirement_is_left_out_and_said(self):
        self.assertIn("usbdev-device-msc requires usb-device", self.report.getvalue())
        manifest = (self.out / "library" / "usbdev-device-msc" / "manifest.py").read_text(encoding="utf-8")
        self.assertIn('require("usb-device")\n', manifest)
        for kind in ("py", "6"):
            body = self.package("usbdev-device-msc", kind)
            self.assertEqual(body["upstream"], [["usb-device", "latest"]])
            self.assertNotIn("usb-device", [dep for dep, _version in body.get("deps", ())])

    def test_usb_hid_brings_micropython_libs_hid_backend(self):
        self.assertEqual(self.package("usb_hid")["upstream"], [["usb-device-hid", "latest"]])

    def test_a_github_package_json_names_micropython_libs_needs_twice(self):
        # Stock mip reads deps; omip on CircuitPython skips what's under upstream.
        ours = {package["name"] for package in self.everything["packages"]}
        for path in sorted((ROOT / "packages").rglob("package.json")):
            body = json.loads(path.read_text(encoding="utf-8"))
            upstream = [name for name, _version in body.get("upstream", ())]
            needed = [name for name, _version in body.get("deps", ()) if ":" not in name and name not in ours]
            with self.subTest(package=path.parent.name):
                self.assertEqual(upstream, needed)

    def test_bledev_names_aioble_for_omip_and_nothing_else_sees_it(self):
        # aioble is micropython-lib's. In deps, mip would stop at it; in the
        # manifest, a CircuitPython firmware freezing bledev would look for it.
        self.assertNotIn("aioble/core.py", self.paths("bledev"))
        # Board identity and HID key events are shared with other families.
        self.assertEqual(self.deps("bledev"), ["boarddev", "omnipython"])
        manifest = (self.out / "library" / "bledev" / "manifest.py").read_text(encoding="utf-8")
        self.assertNotIn('require("aioble")', manifest)
        for kind in ("py", "6"):
            self.assertEqual(self.package("bledev", kind)["upstream"], [["aioble", "latest"]])

    def test_bledev_names_adafruits_asyncio_for_omip_on_circuitpython(self):
        for kind in ("py", "6"):
            self.assertEqual(self.package("bledev", kind)["circuitpython"], [["asyncio", "latest"]])

    def test_httpserver_packages_name_adafruits_hashlib_on_circuitpython(self):
        for package in ("omnipython", "omnipython-stock"):
            with self.subTest(package=package):
                self.assertEqual(self.package(package)["circuitpython"], [["adafruit_hashlib", "latest"]])

    def test_the_upstream_key_reaches_the_main_index(self):
        body = json.loads((self.out / "index" / "package" / "py" / "bledev" / "latest.json").read_text(encoding="utf-8"))
        self.assertEqual(body["upstream"], [["aioble", "latest"]])

    def test_a_package_that_needs_nothing_upstream_has_no_key(self):
        self.assertNotIn("upstream", self.package("omnipython"))

    def test_a_tree_only_build_writes_the_tree_and_no_index_and_needs_no_mpy_cross(self):
        lock_dir = self.scratch / "lock"
        out = self.scratch / "tree-only"
        with redirect_stdout(StringIO()), mock.patch.dict(os.environ, {"PATH": "", "MPY_CROSS": ""}):
            status = libbuild.main(["build", "--tree-only", "--out", str(out), "--version", self.version,
                                    "--lock", str(lock_dir), *self.sources])
        self.assertEqual(status, 0)
        self.assertFalse((out / "index").exists())
        self.assertEqual(
            (out / "library" / "omnipython" / "manifest.py").read_text(encoding="utf-8"),
            (self.out / "library" / "omnipython" / "manifest.py").read_text(encoding="utf-8"),
        )

    def test_the_landing_page_shows_the_address_it_was_given(self):
        page = (self.out / "index" / "index.html").read_text(encoding="utf-8")
        self.assertIn('index="http://example.invalid/lib"', page)
        page = (self.untested / "index.html").read_text(encoding="utf-8")
        self.assertIn('index="http://example.invalid/lib/untested"', page)

    def test_the_landing_page_teaches_omip_and_links_each_package_to_its_source(self):
        page = (self.out / "index" / "index.html").read_text(encoding="utf-8")
        self.assertIn('mip.install("omnipython", index="http://example.invalid/lib")', page)
        self.assertNotIn("github:PyDevices/omnipython/lib/omip.py", page)
        self.assertIn('omip.install("bledev")', page)
        self.assertIn('<a href="https://github.com/PyDevices/omnipython/tree/main/lib">', page)
        page = (self.untested / "index.html").read_text(encoding="utf-8")
        self.assertIn('omip.install("bledev", index="http://example.invalid/lib/untested")', page)

    def test_source_link_reads_where_a_package_came_from(self):
        self.assertEqual(
            libbuild.source_link("PyDevices/pygraphics@v0.3.0"),
            ("PyDevices/pygraphics", "https://github.com/PyDevices/pygraphics/tree/v0.3.0"),
        )
        self.assertEqual(
            libbuild.source_link("PyDevices/audioinstruments@v0.5.5 lib/organ"),
            ("PyDevices/audioinstruments/lib/organ", "https://github.com/PyDevices/audioinstruments/tree/v0.5.5/lib/organ"),
        )
        self.assertEqual(
            libbuild.source_link("packages/palettes/"),
            ("PyDevices/omnipython/packages/palettes", "https://github.com/PyDevices/omnipython/tree/main/packages/palettes"),
        )
        self.assertEqual(libbuild.source_link("lib/ host-only modules, utils/")[0], "PyDevices/omnipython/lib")

    def test_an_index_compares_identical_to_itself_and_not_to_a_changed_copy(self):
        index = self.out / "index"
        with redirect_stdout(StringIO()):
            self.assertEqual(libbuild.main(["compare", str(index), str(index)]), 0)
        changed = self.scratch / "changed"
        shutil.copytree(index, changed)
        target = changed / "package" / "py" / "omnipython" / "latest.json"
        body = json.loads(target.read_text())
        body["hashes"][0][1] = "00000000"
        target.write_text(json.dumps(body))
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(libbuild.main(["compare", str(index), str(changed), "--package", "omnipython"]), 1)
        self.assertIn("different content", out.getvalue())


class TypeStubs(unittest.TestCase):
    def test_stubs_stay_out_of_what_a_board_installs(self):
        names = ["__init__.py", "__init__.pyi", "py.typed", "pump.py", "pump.pyi", "__pycache__"]
        self.assertEqual(libbuild._ignore_debris("lib/audiodev", names), {"__init__.pyi", "py.typed", "pump.pyi", "__pycache__"})


class CircuitPythonInstallers(unittest.TestCase):
    def test_a_driver_with_a_circuitpython_copy_installs_the_copy(self):
        rendered = libbuild.render_installers(ROOT)
        folder = ROOT / "board_configs" / "cp" / "fbdisplay" / "esp32-p4-wifi6-touch-lcd-4b"
        urls = dict(json.loads(rendered[folder / "package.json"])["urls"])
        self.assertEqual(urls["gt911.py"], "github:PyDevices/omnipython/drivers/touch/circuitpython/gt911.py")

    def test_a_config_brings_what_its_base_board_folder_provides(self):
        # The DEV-KIT's display configs import board_peripherals from the
        # board's own folder, cp/nodisplay/esp32-p4-wifi6-dev-kit, and that
        # file's codec driver with it.
        rendered = libbuild.render_installers(ROOT)
        for display in ("pi-7in-dsi", "kedei-5in-dsi"):
            folder = ROOT / "board_configs" / "cp" / "fbdisplay" / f"esp32-p4-wifi6-dev-kit_{display}"
            urls = dict(json.loads(rendered[folder / "package.json"])["urls"])
            self.assertEqual(
                urls["board_peripherals.py"],
                "github:PyDevices/omnipython/board_configs/cp/nodisplay/esp32-p4-wifi6-dev-kit/board_peripherals.py",
            )
            self.assertEqual(urls["es8311.py"], "github:PyDevices/omnipython/drivers/codec/es8311.py")

    def test_a_board_module_from_another_boards_folder_stops_the_build(self):
        # Another board's board_peripherals would install without complaint and
        # drive the wrong pins, so a config with no base folder to take it from stops.
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            base = root / "board_configs" / "cp"
            (base / "fbdisplay" / "lonely").mkdir(parents=True)
            (base / "fbdisplay" / "lonely" / "board_config.py").write_text('"""A config."""\nimport board_peripherals\n', encoding="utf-8")
            (base / "nodisplay" / "other").mkdir(parents=True)
            (base / "nodisplay" / "other" / "board_peripherals.py").write_text('"""Another board."""\n', encoding="utf-8")
            with self.assertRaisesRegex(libbuild.BuildError, "board_peripherals"):
                libbuild.render_cp_installers(root, {})

    def test_adafruit_copies_still_come_from_the_bundle(self):
        rendered = libbuild.render_installers(ROOT)
        folder = ROOT / "board_configs" / "cp" / "busdisplay" / "spi" / "m5stack-cores3"
        body = json.loads(rendered[folder / "package.json"])
        self.assertIn(["adafruit_focaltouch", "latest"], body["circuitpython"])
        self.assertNotIn("adafruit_focaltouch.py", dict(body["urls"]))


class StockPackage(unittest.TestCase):
    def test_stock_index_stages_the_curated_files(self):
        with tempfile.TemporaryDirectory() as scratch:
            tree = libbuild.Tree(Path(scratch) / "library")
            tree.path.mkdir()
            chat = tree.path / "chatclient" / "chatclient"
            chat.mkdir(parents=True)
            for _, _, target in libbuild.STOCK_OTHER_FILES:
                (chat / Path(target).name).write_text("# pinned\n", encoding="utf-8")
            libbuild.assemble_stock(ROOT, tree, "1.0", "omnipython-lib", frozenset())
            for _, target in libbuild._stock_files(ROOT, libbuild.read_split(ROOT)):
                self.assertTrue((tree.path / "omnipython-stock" / target).is_file(), target)
            for _, _, target in libbuild.STOCK_OTHER_FILES:
                self.assertEqual((tree.path / "omnipython-stock" / target).read_text(), "# pinned\n")
            for source in libbuild.STOCK_MICROPYTHON:
                self.assertIn((Path(source).name, ROOT / source), tree.micropython_files["omnipython-stock"])
            self.assertEqual(set(tree.packages), {"omnipython-stock"})

    def body(self):
        rendered = libbuild.render_installers(ROOT)
        return json.loads(rendered[ROOT / libbuild.STOCK_DIR / "package.json"])

    def test_every_file_comes_from_github(self):
        body = self.body()
        for _, url in body["urls"]:
            self.assertTrue(url.startswith("github:PyDevices/"), url)
        for dep, version in body["micropython"]:
            self.assertTrue(dep.startswith("github:PyDevices/"), dep)
            self.assertEqual(version, "main")

    def test_pygraphics_comes_from_the_index_with_its_native_builds(self):
        self.assertEqual(self.body()["deps"], [["pygraphics", "latest"]])

    def test_a_folder_brings_its_board_modules_and_no_host_only_ones(self):
        urls = dict(self.body()["urls"])
        self.assertIn("multimer/_src_machine.py", urls)
        self.assertNotIn("multimer/_src_signal.py", urls)
        self.assertFalse([name for name in urls if name.endswith(".pyi")])

    def test_the_machine_bus_is_for_micropython_only(self):
        body = self.body()
        self.assertNotIn("spibus.py", dict(body["urls"]))
        self.assertIn(["github:PyDevices/omnipython/drivers/bus/spibus.py", "main"], body["micropython"])

    def test_the_i2c_bus_is_for_micropython_only(self):
        # The SH1106, SH1107 and SSD1306 board configs import it; a
        # CircuitPython config that needs it installs its own.
        body = self.body()
        self.assertNotIn("i2cbus.py", dict(body["urls"]))
        self.assertIn(["github:PyDevices/omnipython/drivers/bus/i2cbus.py", "main"], body["micropython"])

    def test_the_parallel_bus_is_for_micropython_only(self):
        # The T-Display-S3, T-HMI, WT32-SC01 Plus, BPI-Centi-S3 and RP2040
        # ILI9341 configs import i80bus, which needs gpio_pin; CircuitPython
        # has its own paralleldisplaybus.
        body = self.body()
        for name in ("i80bus.py", "gpio_pin.py"):
            self.assertNotIn(name, dict(body["urls"]))
            self.assertIn(["github:PyDevices/omnipython/drivers/bus/%s" % name, "main"], body["micropython"])

    def test_pixeldisplay_comes_for_the_led_grid_configs(self):
        urls = dict(self.body()["urls"])
        self.assertEqual(urls["displaydev/pixeldisplay.py"], "github:PyDevices/omnipython/lib/displaydev/pixeldisplay.py")

    def test_a_named_file_that_is_gone_fails_the_render(self):
        with mock.patch.object(libbuild, "STOCK_FILES", (("lib/no_such_module.py", "no_such_module.py"),)):
            with self.assertRaisesRegex(libbuild.BuildError, "lib/no_such_module.py is gone"):
                libbuild.render_stock_package(ROOT)


class Manifests(unittest.TestCase):
    def setUp(self):
        self.library = Path(tempfile.mkdtemp(prefix="libbuild-manifest-"))
        self.addCleanup(shutil.rmtree, self.library, True)

    def write(self, name, manifest, files=()):
        folder = self.library / name
        folder.mkdir(parents=True)
        (folder / "manifest.py").write_text(manifest, encoding="utf-8")
        for path in files:
            target = folder / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("x = 1\n", encoding="utf-8")

    def test_a_required_package_keeps_its_own_version_on_its_files(self):
        self.write("base", 'metadata(version="1.0")\npackage("base")\n', ["base/__init__.py"])
        self.write("top", 'metadata(version="2.0")\nrequire("base", library="lib")\nmodule("top.py")\n', ["top.py"])
        manifest = libbuild.read_manifest("lib", self.library, "top", None)
        versions = {item.target_path: item.metadata.get("version") for item in manifest.files}
        self.assertEqual(versions, {"top.py": "2.0"})
        self.assertEqual(manifest.deps, ["base"])

    def test_a_require_from_another_library_is_refused(self):
        self.write("top", 'metadata(version="1")\nrequire("x", library="elsewhere")\n')
        with self.assertRaises(libbuild.BuildError):
            libbuild.read_manifest("lib", self.library, "top", None)

    def test_a_missing_file_is_refused(self):
        self.write("top", 'metadata(version="1")\nmodule("gone.py")\n')
        with self.assertRaises(libbuild.BuildError):
            libbuild.read_manifest("lib", self.library, "top", None)

    def test_an_unsupported_manifest_call_is_refused(self):
        self.write("top", 'metadata(version="1")\nfreeze("x")\n')
        with self.assertRaises(libbuild.BuildError):
            libbuild.read_manifest("lib", self.library, "top", None)


class TestedAndUntested(unittest.TestCase):
    def test_a_tested_board_brings_its_deps_into_the_main_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp, "board")
            board.mkdir()
            Path(tmp, "other").mkdir()
            run = {"hardware": "x", "firmware": "y", "date": "2026-10-20", "smoke": "passed"}
            (board / "tested.json").write_text(json.dumps({"runs": [run]}), encoding="utf-8")
            tested = libbuild.tested_packages(
                {"board": board, "other": Path(tmp, "other")}, {"board": ["omnipython", "gt911"], "gt911": [], "other": ["st7789"]}
            )
        self.assertEqual(set(tested), {"board", "omnipython", "gt911"})

    def test_a_record_of_a_failed_run_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = {"hardware": "x", "firmware": "y", "date": "2026-10-20", "smoke": "failed"}
            Path(tmp, "tested.json").write_text(json.dumps({"runs": [run]}), encoding="utf-8")
            with self.assertRaises(libbuild.BuildError):
                libbuild.read_tested(Path(tmp))

    def test_a_dep_that_would_overwrite_a_packages_file_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, body in {
                "host": {"hashes": [["board_config.py", "aaaa"]], "deps": [["desktop", "latest"]]},
                "desktop": {"hashes": [["board_config.py", "bbbb"]]},
            }.items():
                path = Path(tmp, "package", "py", name, "latest.json")
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps(body), encoding="utf-8")
            with self.assertRaises(libbuild.BuildError):
                libbuild.check_no_overwrites(Path(tmp), ["host", "desktop"])


class DriverIndexDependencies(unittest.TestCase):
    def test_a_driver_declares_an_index_dependency_without_freezing_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tree = libbuild.Tree(root / "packages")
            displaydev = tree.path / "displaydev"
            displaydev.mkdir(parents=True)
            (displaydev / "manifest.py").write_text(
                'metadata(version="1.0.0")\nmodule("displaydev.py")\n', encoding="utf-8",
            )
            (displaydev / "displaydev.py").write_text("", encoding="utf-8")
            tree.packages["displaydev"] = "packages/displaydev/"
            drivers = root / "drivers"
            drivers.mkdir()
            (drivers / "panel.py").write_text("import displaydev\n", encoding="utf-8")
            (drivers / "drivers.toml").write_text(
                '[panel]\nversion = "1.0.0"\ndescription = "Panel driver"\n'
                'modules = ["panel.py"]\nindex-deps = ["displaydev"]\n', encoding="utf-8",
            )

            local = frozenset({"displaydev", "panel"})
            libbuild.assemble_drivers(root, libbuild.read_drivers(root), tree, libbuild.DEFAULT_LIBRARY_NAME, local)

            manifest = libbuild.read_manifest(libbuild.DEFAULT_LIBRARY_NAME, tree.path, "panel", None)
            self.assertEqual(manifest.deps + manifest.left_out, [])
            index = root / "index"
            libbuild.compile_index(tree, index, [], libbuild.DEFAULT_LIBRARY_NAME, None, 8)
            package = json.loads((index / "package/py/panel/latest.json").read_text(encoding="utf-8"))
            self.assertEqual(package["deps"], [["displaydev", "latest"]])


class ShapeCheck(unittest.TestCase):
    UPSTREAM = frozenset({"sdcard", "bmi270", "ssd1306", "aioble", "usb-device", "usb-device-hid", "time", "requests"})

    def copy_with_boards(self, tmp):
        """A stand-in repository: everything linked, board_configs and drivers copied."""
        root = Path(tmp)
        for entry in ROOT.iterdir():
            if entry.name in {"board_configs", "drivers", ".git", "build"}:
                continue
            (root / entry.name).symlink_to(entry)
        shutil.copytree(ROOT / "board_configs", root / "board_configs")
        shutil.copytree(ROOT / "drivers", root / "drivers")
        return root

    def test_every_board_and_driver_package_passes(self):
        self.assertEqual(libbuild.check_shape(ROOT, self.UPSTREAM), [])

    def test_a_driver_name_that_does_not_exist_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy_with_boards(tmp)
            manifest = root / "board_configs/fbdisplay/esp32-s3-touch-lcd-4_3/manifest.py"
            manifest.write_text(manifest.read_text().replace('require("gt911")', 'require("gt9111")'))
            problems = libbuild.check_shape(root, self.UPSTREAM)
        self.assertTrue(any("require('gt9111') names no package" in p for p in problems), problems)
        self.assertTrue(any("imports 'gt911'" in p for p in problems), problems)

    def test_a_name_upstream_uses_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy_with_boards(tmp)
            toml = root / "drivers/drivers.toml"
            toml.write_text(toml.read_text().replace("[ssd1306_bus]", "[ssd1306]").replace('"display/ssd1306_bus.py"', '"display/ssd1306.py"'))
            (root / "drivers/display/ssd1306_bus.py").rename(root / "drivers/display/ssd1306.py")
            problems = libbuild.check_shape(root, self.UPSTREAM)
        self.assertTrue(any("'ssd1306' is micropython-lib's too" in p for p in problems), problems)

    def needing(self, root, version):
        manifest = root / "board_configs/fbdisplay/t-rgb_480/manifest.py"
        # Whatever version the config asks for today, the test's takes its place.
        text = re.sub(r'require\("omnipython"[^)]*\)', 'require("omnipython", version=%r)' % version, manifest.read_text(), count=1)
        manifest.write_text(text)

    def test_a_board_needing_an_omnipython_no_release_has_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy_with_boards(tmp)
            self.needing(root, ">=99.0")
            problems = libbuild.check_shape(root, self.UPSTREAM)
        published = (ROOT / "VERSION").read_text().strip()
        self.assertTrue(any("needs omnipython 99.0, and the index publishes it over omnipython %s" % published in p for p in problems), problems)

    def test_a_board_needing_the_released_omnipython_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy_with_boards(tmp)
            self.needing(root, ">=" + (ROOT / "VERSION").read_text().strip())
            self.assertEqual(libbuild.check_shape(root, self.UPSTREAM), [])

    def test_an_exact_version_on_one_of_ours_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy_with_boards(tmp)
            self.needing(root, "0.8.3")
            problems = libbuild.check_shape(root, self.UPSTREAM)
        self.assertTrue(any('give the oldest version that will do, as version=">=1.2.3"' in p for p in problems), problems)

    def test_the_installer_and_the_index_carry_the_minimum(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy_with_boards(tmp)
            self.needing(root, ">=0.8.3.dev4")
            rendered = libbuild.render_installers(root)
            body = json.loads(rendered[root / "board_configs/fbdisplay/t-rgb_480/package.json"])
            self.assertIn(["omnipython", ">=0.8.3.dev4"], body["deps"])

            tree = libbuild.Tree(Path(tmp) / "library")
            tree.path.mkdir()
            for name, text in (("omnipython", 'metadata(version="0.8.3.dev4")\n'),
                               ("board", 'metadata(version="1.0")\nrequire("omnipython", version=">=0.8.3.dev4")\nmodule("board_config.py")\n')):
                (tree.path / name).mkdir()
                (tree.path / name / "manifest.py").write_text(text)
                tree.packages[name] = name + "/"
            (tree.path / "board" / "board_config.py").write_text("B = 1\n")

            class FakeMpyCross:
                mpy_version = channel = "6"

                def compile(self, source, target_path, dest, opt):
                    dest.write_bytes(b"M" + source.read_bytes())

            out = Path(tmp) / "index"
            libbuild.compile_index(tree, out, [FakeMpyCross()], "lib", None, 8)
            for kind in ("6", "py"):
                body = json.loads((out / "package" / kind / "board" / "latest.json").read_text())
                self.assertEqual(body["deps"], [["omnipython", ">=0.8.3.dev4"]])

    def test_a_driver_file_in_no_package_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.copy_with_boards(tmp)
            (root / "drivers/touch/new_touch.py").write_text("x = 1\n")
            with self.assertRaises(libbuild.BuildError):
                libbuild.check_shape(root, self.UPSTREAM)


class Bundle(unittest.TestCase):
    """A pinned repository whose lib/ holds several packages, published as one."""

    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp(prefix="libbuild-bundle-"))
        self.addCleanup(shutil.rmtree, self.scratch, ignore_errors=True)
        self.member("one", 'options.defaults(requires=False)\nif options.requires:\n    require("icons")\n    require("requests")\n')
        self.member("two", 'require("one")\n')
        self.member("three")
        (self.scratch / "src" / "lib" / "one" / "examples").mkdir()
        (self.scratch / "src" / "lib" / "one" / "examples" / "demo.py").write_text("", encoding="utf-8")
        (self.scratch / "src" / "lib" / "data").mkdir()
        (self.scratch / "src" / "lib" / "data" / "table.txt").write_text("", encoding="utf-8")
        self.tree = libbuild.Tree(self.scratch / "library")
        self.tree.path.mkdir()
        self.pinned = libbuild.Pinned("all", "Org/repo", "v1.2.3", "All of them", None, bundle=True, circuitpython=("adafruit_requests",))
        self.local = frozenset({"all", "icons"})

    def member(self, name, manifest=None):
        folder = self.scratch / "src" / "lib" / name
        folder.mkdir(parents=True)
        (folder / "__init__.py").write_text(f"NAME = {name!r}\n", encoding="utf-8")
        if manifest is not None:
            (folder / "manifest.py").write_text(manifest, encoding="utf-8")

    def manifest(self):
        return (self.tree.path / "all" / "manifest.py").read_text(encoding="utf-8")

    def freeze(self, packages=None):
        """What MicroPython's manifestfile would freeze from the bundle: (requires, packages)."""
        required, frozen = [], []

        class Options:
            def __init__(self):
                self.given = {"packages": packages}
                self.defaults_ = {}

            def defaults(self, **kwargs):
                self.defaults_ = kwargs

            def __getattr__(self, name):
                return self.given.get(name, self.defaults_.get(name))

        exec(self.manifest(), {
            "metadata": lambda **kw: None,
            "options": Options(),
            "require": lambda name, **kw: required.append(name),
            "package": lambda name, **kw: frozen.append(name),
        })
        return required, frozen

    def test_each_folder_is_a_package_and_the_bundle_requires_them(self):
        libbuild.assemble_pinned(self.pinned, self.scratch / "src", self.tree, "lib", self.local)
        self.assertEqual(sorted(self.tree.packages), ["all", "one", "three", "two"])
        for name in ("one", "two", "three"):
            self.assertTrue((self.tree.path / name / name / "__init__.py").is_file())
            self.assertFalse((self.tree.path / name / name / "manifest.py").exists())
        self.assertFalse((self.tree.path / "one" / "one" / "examples").exists())
        self.assertFalse((self.tree.path / "data").exists())
        self.assertIn('version="1.2.3"', self.manifest())
        self.assertEqual(self.freeze(), (["one", "three", "two"], []))
        self.assertEqual(self.tree.circuitpython, {"all": ("adafruit_requests",)})

    def test_a_new_folder_is_published_with_no_other_change(self):
        self.member("four")
        libbuild.assemble_pinned(self.pinned, self.scratch / "src", self.tree, "lib", self.local)
        self.assertIn("four", self.freeze()[0])
        self.assertTrue((self.tree.path / "four" / "four" / "__init__.py").is_file())

    def test_a_member_keeps_its_requires_for_a_firmware(self):
        libbuild.assemble_pinned(self.pinned, self.scratch / "src", self.tree, "lib", self.local)
        one = (self.tree.path / "one" / "manifest.py").read_text(encoding="utf-8")
        self.assertIn('require("icons", library="lib", opt=options.opt)', one)
        self.assertIn('require("requests")\n', one)
        two = (self.tree.path / "two" / "manifest.py").read_text(encoding="utf-8")
        self.assertIn('require("one", library="lib", opt=options.opt)', two)
        self.assertIn('package("two", opt=options.opt)', two)

    def test_a_firmware_can_freeze_some_members(self):
        libbuild.assemble_pinned(self.pinned, self.scratch / "src", self.tree, "lib", self.local)
        self.assertEqual(self.freeze(("two",)), (["two"], []))
        self.assertEqual(self.freeze(("three", "one")), (["one", "three"], []))
        with self.assertRaisesRegex(ValueError, "has no package 'nine'"):
            self.freeze(("nine",))

    def test_the_index_reads_each_members_needs_from_applibs_json(self):
        (self.scratch / "src" / "lib" / "applibs.json").write_text(json.dumps({"libraries": {
            "one": {"deps": ["icons"], "upstream": ["requests"], "circuitpython": ["adafruit_requests"]},
            "two": {"deps": ["one"], "upstream": [], "circuitpython": []},
        }}), encoding="utf-8")
        libbuild.assemble_pinned(self.pinned, self.scratch / "src", self.tree, "lib", self.local)
        self.assertEqual(self.tree.needs["one"], {"deps": ["icons"], "upstream": ["requests"], "circuitpython": ["adafruit_requests"]})
        self.assertEqual(self.tree.needs["two"]["deps"], ["one"])
        self.assertNotIn("three", self.tree.needs)

    def test_applibs_json_naming_a_missing_folder_fails(self):
        (self.scratch / "src" / "lib" / "applibs.json").write_text('{"libraries": {"nine": {}}}', encoding="utf-8")
        with self.assertRaisesRegex(libbuild.BuildError, "nine"):
            libbuild.assemble_pinned(self.pinned, self.scratch / "src", self.tree, "lib", self.local)

    def app(self, name, body, files=("__init__.py",)):
        folder = self.scratch / "src" / "apps" / name
        folder.mkdir(parents=True)
        (folder / "app.json").write_text(json.dumps({"name": name}), encoding="utf-8")
        for path in files:
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_text(f"APP = {name!r}\n", encoding="utf-8")
        body = dict(body, urls=[[path, path] for path in (*files, "app.json")] + body.get("urls", []))
        (folder / "package.json").write_text(json.dumps(body), encoding="utf-8")

    def with_apps(self):
        # The build hashes what an http(s) URL serves; here, without the network.
        self.enterContext(mock.patch.object(libbuild, "url_sha256", lambda url: "5f" * 32 if url.startswith("https:") else None))
        (self.scratch / "src" / "apps").mkdir()
        (self.scratch / "src" / "apps" / "__init__.py").write_text("", encoding="utf-8")
        self.app("perch", {"description": "Perch, an app for Home"})
        self.app(
            "clock",
            {
                "description": "Clock, an app for Home",
                "urls": [["bank.sf2", "https://example.com/bank.sf2"]],
                "deps": [["all", "latest"], ["icons", "latest"], ["github:Org/repo/apps/perch", "main"]],
                "all": ["one", "two"],
                "upstream": [["requests", "latest"]],
                "circuitpython": [["adafruit_requests", "latest"]],
            },
            files=("__init__.py", "face.py", "fonts/big.bin"),
        )
        (self.tree.path / "icons").mkdir()
        (self.tree.path / "icons" / "manifest.py").write_text('metadata(version="1.0.0")\n', encoding="utf-8")
        self.tree.packages["icons"] = "icons/"
        return libbuild.Pinned("all", "Org/repo", "v1.2.3", "All of them", None, bundle=True, apps="apps")

    def test_apps_leaves_out_an_app_that_says_bundle_false(self):
        pinned = self.with_apps()
        self.app("eyecam", {"description": "Eye Camera"})
        (self.scratch / "src" / "apps" / "eyecam" / "app.json").write_text('{"name": "eyecam", "bundle": false}', encoding="utf-8")
        libbuild.assemble_pinned(pinned, self.scratch / "src", self.tree, "lib", self.local)
        self.assertIn("app-eyecam", self.tree.packages)
        self.assertEqual(self.tree.needs["apps"]["deps"], ["app-clock", "app-perch"])

    def test_each_app_is_a_package_and_apps_has_them_all(self):
        libbuild.assemble_pinned(self.with_apps(), self.scratch / "src", self.tree, "lib", self.local)
        self.assertTrue({"app-clock", "app-perch", "apps"} <= set(self.tree.packages))
        self.assertTrue((self.tree.path / "app-clock" / "clock" / "face.py").is_file())
        self.assertEqual(self.tree.targets["app-clock"], "apps")
        self.assertEqual(self.tree.needs["app-clock"], {
            "deps": ["one", "two", "icons", "app-perch"],
            "upstream": ["requests"],
            "circuitpython": ["adafruit_requests"],
        })
        self.assertEqual([path for path, _ in self.tree.data["app-clock"]], ["clock/fonts/big.bin", "clock/app.json"])
        self.assertEqual(self.tree.urls["app-clock"], [["clock/bank.sf2", "https://example.com/bank.sf2"]])
        self.assertEqual(self.tree.url_hashes["app-clock"], [["clock/bank.sf2", "5f" * 32]])
        self.assertEqual(self.tree.needs["apps"]["deps"], ["app-clock", "app-perch"])
        self.assertEqual(self.tree.targets["apps"], "apps")
        self.assertTrue((self.tree.path / "apps" / "__init__.py").is_file())

    def test_an_apps_own_url_hash_is_kept_and_a_branch_url_gets_none(self):
        pinned = self.with_apps()
        package = self.scratch / "src" / "apps" / "perch" / "package.json"
        body = json.loads(package.read_text())
        body["urls"] += [["kit.sf2", "https://example.com/kit.sf2"], ["notes.txt", "github:Org/repo/notes.txt"]]
        body["url_hashes"] = [["kit.sf2", "0123abcd"]]
        package.write_text(json.dumps(body), encoding="utf-8")
        libbuild.assemble_pinned(pinned, self.scratch / "src", self.tree, "lib", self.local)
        self.assertEqual(self.tree.url_hashes["app-perch"], [["perch/kit.sf2", "0123abcd"]])

    def test_url_sha256_hashes_what_the_url_serves(self):
        served = mock.MagicMock()
        served.__enter__.return_value.read.side_effect = [b"abc", b""]
        with mock.patch.object(libbuild.urllib.request, "urlopen", return_value=served) as urlopen:
            url = "https://example.com/once.sf2"
            want = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
            self.assertEqual(libbuild.url_sha256(url), want)
            self.assertEqual(libbuild.url_sha256(url), want)
        self.assertEqual(urlopen.call_count, 1)
        self.assertIsNone(libbuild.url_sha256("github:Org/repo/kit.sf2"))

    def test_an_unreadable_url_fails_the_build(self):
        with mock.patch.object(libbuild.urllib.request, "urlopen", side_effect=OSError("404")):
            with self.assertRaisesRegex(libbuild.BuildError, "can't read https://example.com/gone.sf2"):
                libbuild.url_sha256("https://example.com/gone.sf2")

    def test_an_app_that_doesnt_list_its_libraries_needs_the_whole_bundle(self):
        pinned = self.with_apps()
        package = self.scratch / "src" / "apps" / "perch" / "package.json"
        package.write_text(json.dumps(dict(json.loads(package.read_text()), deps=[["all", "latest"]])), encoding="utf-8")
        libbuild.assemble_pinned(pinned, self.scratch / "src", self.tree, "lib", self.local)
        self.assertEqual(self.tree.needs["app-perch"]["deps"], ["all"])

    def test_an_app_needing_a_package_the_index_lacks_fails(self):
        pinned = self.with_apps()
        package = self.scratch / "src" / "apps" / "perch" / "package.json"
        package.write_text(json.dumps(dict(json.loads(package.read_text()), deps=[["nowhere", "latest"]])), encoding="utf-8")
        with self.assertRaisesRegex(libbuild.BuildError, "isn't on the index"):
            libbuild.assemble_pinned(pinned, self.scratch / "src", self.tree, "lib", self.local)

    def test_the_index_json_of_an_app(self):
        libbuild.assemble_pinned(self.with_apps(), self.scratch / "src", self.tree, "lib", self.local)

        class FakeMpyCross:
            mpy_version = channel = "6"

            def compile(self, source, target_path, dest, opt):
                dest.write_bytes(b"M" + source.read_bytes())

        out = self.scratch / "index"
        libbuild.compile_index(self.tree, out, [FakeMpyCross()], "lib", None, 8)
        for kind in ("6", "py"):
            body = json.loads((out / "package" / kind / "app-clock" / "latest.json").read_text())
            self.assertEqual(body["target"], "apps")
            self.assertEqual(body["deps"], [["one", "1.2.3"], ["two", "1.2.3"], ["icons", "latest"], ["app-perch", "1.2.3"]])
            self.assertEqual(body["upstream"], [["requests", "latest"]])
            self.assertEqual(body["urls"], [["clock/bank.sf2", "https://example.com/bank.sf2"]])
            self.assertEqual(body["url_hashes"], [["clock/bank.sf2", "5f" * 32]])
            paths = sorted(path for path, _ in body["hashes"])
            ext = "mpy" if kind == "6" else "py"
            self.assertEqual(paths, sorted(["clock/app.json", "clock/fonts/big.bin", f"clock/__init__.{ext}", f"clock/face.{ext}"]))
        every = json.loads((out / "package" / "6" / "apps" / "latest.json").read_text())
        self.assertEqual(every["hashes"][0][0], "__init__.mpy")
        self.assertEqual(every["target"], "apps")
        self.assertEqual(every["deps"], [["app-clock", "1.2.3"], ["app-perch", "1.2.3"]])
        bundle = json.loads((out / "package" / "6" / "all" / "latest.json").read_text())
        self.assertEqual(bundle["hashes"], [])
        self.assertEqual(bundle["deps"], [["one", "1.2.3"], ["three", "1.2.3"], ["two", "1.2.3"]])

    def test_apps_and_their_libraries_declare_their_firmware_requirements(self):
        pin = libbuild.read_lock(ROOT).pinned["applibs"]
        fixture = replace(self.with_apps(), app_requirements=pin.app_requirements,
                          member_requirements=pin.member_requirements)
        for name in ("applibs/app", "applibs/media", "soundmodule"):
            self.member(name)
        libbuild.assemble_pinned(fixture, self.scratch / "src", self.tree, "lib", self.local)
        out = self.scratch / "index"
        libbuild.compile_index(self.tree, out, [], "lib", None, 8)
        for name in ("applibs.app", "applibs.media", "app-clock", "app-perch"):
            package = json.loads((out / "package" / "py" / name / "latest.json").read_text())
            self.assertEqual(package["requires"], ["lvgl"], name)
        soundmodule = json.loads((out / "package/py/soundmodule/latest.json").read_text())
        self.assertEqual(soundmodule["requires"], ["ulab.numpy"])
        self.assertEqual(soundmodule["exec_heap"], 41204)

    def namespace(self):
        """lib/kit with no __init__.py, holding the subpackages kit.ui and kit.app."""
        for sub in ("ui", "app"):
            folder = self.scratch / "src" / "lib" / "kit" / sub
            folder.mkdir(parents=True)
            (folder / "__init__.py").write_text(f'"""The {sub} part of kit."""\n', encoding="utf-8")
            (folder / "widgets.py").write_text("", encoding="utf-8")

    def test_each_subpackage_of_a_namespace_is_a_package_at_its_own_path(self):
        self.namespace()
        libbuild.assemble_pinned(self.pinned, self.scratch / "src", self.tree, "lib", self.local)
        self.assertEqual(sorted(self.tree.packages), ["all", "kit.app", "kit.ui", "one", "three", "two"])
        self.assertTrue((self.tree.path / "kit.ui" / "kit" / "ui" / "widgets.py").is_file())
        # Two packages sharing kit/__init__.py would each own it, and removing one would break the other.
        self.assertFalse((self.tree.path / "kit.ui" / "kit" / "__init__.py").exists())
        ui = (self.tree.path / "kit.ui" / "manifest.py").read_text(encoding="utf-8")
        self.assertIn('package("kit/ui", opt=options.opt)', ui)
        self.assertIn("The ui part of kit.", ui)
        self.assertEqual(self.freeze(), (["kit.app", "kit.ui", "one", "three", "two"], []))

    def test_applibs_json_and_an_app_name_a_subpackage_by_its_dotted_name(self):
        self.namespace()
        (self.scratch / "src" / "lib" / "applibs.json").write_text(json.dumps({"libraries": {
            "kit.ui": {"deps": ["one"], "upstream": [], "circuitpython": []},
        }}), encoding="utf-8")
        pinned = self.with_apps()
        package = self.scratch / "src" / "apps" / "perch" / "package.json"
        package.write_text(json.dumps(dict(json.loads(package.read_text()), deps=[["all", "latest"]], all=["kit.ui"])), encoding="utf-8")
        libbuild.assemble_pinned(pinned, self.scratch / "src", self.tree, "lib", self.local)
        self.assertEqual(self.tree.needs["kit.ui"]["deps"], ["one"])
        self.assertEqual(self.tree.needs["app-perch"]["deps"], ["kit.ui"])

    def test_the_index_installs_a_subpackage_under_its_namespace(self):
        self.namespace()
        libbuild.assemble_pinned(self.with_apps(), self.scratch / "src", self.tree, "lib", self.local)

        class FakeMpyCross:
            mpy_version = channel = "6"

            def compile(self, source, target_path, dest, opt):
                dest.write_bytes(b"M" + source.read_bytes())

        out = self.scratch / "index"
        libbuild.compile_index(self.tree, out, [FakeMpyCross()], "lib", None, 8)
        body = json.loads((out / "package" / "6" / "kit.ui" / "latest.json").read_text())
        self.assertEqual(sorted(path for path, _ in body["hashes"]), ["kit/ui/__init__.mpy", "kit/ui/widgets.mpy"])

    def with_apps_init(self):
        """with_apps, where every app also needs the apps folder's apps-init.json."""
        pinned = self.with_apps()
        folder = self.scratch / "src" / "apps"
        (folder / "apps-init.json").write_text(json.dumps({
            "description": "The apps folder's __init__.py, which every app needs",
            "target": "apps",
            "urls": [["__init__.py", "__init__.py"]],
        }), encoding="utf-8")
        for name in ("clock", "perch"):
            package = folder / name / "package.json"
            body = json.loads(package.read_text())
            body["deps"] = body.get("deps", []) + [["github:Org/repo/apps/apps-init.json", "main"]]
            package.write_text(json.dumps(body), encoding="utf-8")
        return pinned

    def test_every_app_brings_the_apps_folders_init(self):
        # An app installed on its own needs apps/__init__.py, which a board
        # can't always write for itself (CircuitPython with its drive mounted).
        libbuild.assemble_pinned(self.with_apps_init(), self.scratch / "src", self.tree, "lib", self.local)

        class FakeMpyCross:
            mpy_version = channel = "6"

            def compile(self, source, target_path, dest, opt):
                dest.write_bytes(b"M" + source.read_bytes())

        out = self.scratch / "index"
        libbuild.compile_index(self.tree, out, [FakeMpyCross()], "lib", None, 8)
        for kind in ("6", "py"):
            ext = "mpy" if kind == "6" else "py"
            for app in ("app-clock", "app-perch"):
                body = json.loads((out / "package" / kind / app / "latest.json").read_text())
                self.assertIn(["apps-init", "1.2.3"], body["deps"], app)
            init = json.loads((out / "package" / kind / "apps-init" / "latest.json").read_text())
            self.assertEqual(init["target"], "apps")
            self.assertEqual([path for path, _ in init["hashes"]], [f"__init__.{ext}"])
            self.assertEqual(init.get("deps", []), [])
        every = json.loads((out / "package" / "6" / "apps" / "latest.json").read_text())
        self.assertNotIn("apps-init", dict(every.get("deps", [])))

    def test_an_app_needing_a_folder_package_that_isnt_there_fails(self):
        pinned = self.with_apps_init()
        (self.scratch / "src" / "apps" / "apps-init.json").unlink()
        with self.assertRaisesRegex(libbuild.BuildError, "doesn't publish"):
            libbuild.assemble_pinned(pinned, self.scratch / "src", self.tree, "lib", self.local)

    def with_apps_small(self, apps=("perch",)):
        """with_apps, and an apps-small.json that lists *apps*."""
        pinned = self.with_apps()
        (self.scratch / "src" / "apps" / "apps-small.json").write_text(json.dumps({
            "description": "The apps for a board with less than 16 MB of flash",
            "target": "apps",
            "urls": [["__init__.py", "__init__.py"]],
            "deps": [["github:Org/repo/apps/" + name, "main"] for name in apps],
        }), encoding="utf-8")
        return pinned

    def test_apps_small_needs_the_apps_it_lists(self):
        libbuild.assemble_pinned(self.with_apps_small(), self.scratch / "src", self.tree, "lib", self.local)
        self.assertEqual(self.tree.needs["apps-small"]["deps"], ["app-perch"])
        self.assertEqual(self.tree.needs["apps"]["deps"], ["app-clock", "app-perch"])

        class FakeMpyCross:
            mpy_version = channel = "6"

            def compile(self, source, target_path, dest, opt):
                dest.write_bytes(b"M" + source.read_bytes())

        out = self.scratch / "index"
        libbuild.compile_index(self.tree, out, [FakeMpyCross()], "lib", None, 8)
        for kind in ("6", "py"):
            ext = "mpy" if kind == "6" else "py"
            small = json.loads((out / "package" / kind / "apps-small" / "latest.json").read_text())
            self.assertEqual(small["target"], "apps")
            self.assertEqual(small["deps"], [["app-perch", "1.2.3"]])
            self.assertEqual([path for path, _ in small["hashes"]], [f"__init__.{ext}"])

    def test_apps_small_listing_an_app_that_isnt_there_fails(self):
        pinned = self.with_apps_small(("perch", "gone"))
        with self.assertRaisesRegex(libbuild.BuildError, "apps-small.json: needs github:Org/repo/apps/gone"):
            libbuild.assemble_pinned(pinned, self.scratch / "src", self.tree, "lib", self.local)

    def floors(self, minimums):
        """applibs.json with two needing icons, at the oldest versions *minimums* gives for each."""
        (self.scratch / "src" / "lib" / "applibs.json").write_text(json.dumps({"libraries": {
            "one": {"deps": ["icons"], "upstream": [], "circuitpython": [], "minimums": minimums},
            "two": {"deps": ["one"], "upstream": [], "circuitpython": []},
        }}), encoding="utf-8")

    def test_a_members_minimum_goes_in_its_json_and_in_the_index_needs(self):
        pinned = self.with_apps()
        self.floors({"icons": "0.9.1.dev6"})
        libbuild.assemble_pinned(pinned, self.scratch / "src", self.tree, "lib", self.local)
        (self.tree.path / "icons" / "manifest.py").write_text('metadata(version="0.9.1")\n', encoding="utf-8")

        class FakeMpyCross:
            mpy_version = channel = "6"

            def compile(self, source, target_path, dest, opt):
                dest.write_bytes(b"M" + source.read_bytes())

        out = self.scratch / "index"
        libbuild.compile_index(self.tree, out, [FakeMpyCross()], "lib", None, 8)
        for kind in ("6", "py"):
            body = json.loads((out / "package" / kind / "one" / "latest.json").read_text())
            self.assertEqual(body["deps"], [["icons", ">=0.9.1.dev6"]])
            folder = out / "package" / kind / "icons"
            self.assertEqual((folder / ">=0.9.1.dev6.json").read_bytes(), (folder / "latest.json").read_bytes())
            sibling = json.loads((out / "package" / kind / "two" / "latest.json").read_text())
            # In deps, the one key every omip already on a board follows.
            self.assertEqual(sibling["deps"], [["one", "1.2.3"]])
        listed = {entry["name"]: entry.get("needs") for entry in json.loads((out / "index.json").read_text())["packages"]}
        # What needs one, directly or through an app, carries its floor too.
        for name in ("one", "two", "all", "app-clock", "apps"):
            self.assertEqual(listed[name], [["icons", "0.9.1.dev6"]], name)
        self.assertIsNone(listed["three"])
        self.assertIsNone(listed["icons"])

    def test_an_app_cannot_pin_a_different_release_or_give_an_invalid_floor(self):
        pinned = self.with_apps()
        path = self.scratch / "src" / "apps" / "perch" / "package.json"
        body = json.loads(path.read_text())
        for dep, version, wanted in (("all", "9.0.0", "all must be 1.2.3"), ("icons", ">=oops", "isn't a version")):
            with self.subTest(dep=dep):
                path.write_text(json.dumps(dict(body, deps=[[dep, version]])), encoding="utf-8")
                tree = libbuild.Tree(self.scratch / ("new-" + dep))
                tree.path.mkdir()
                shutil.copytree(self.tree.path / "icons", tree.path / "icons")
                tree.packages["icons"] = "icons/"
                with self.assertRaisesRegex(libbuild.BuildError, wanted):
                    libbuild.assemble_pinned(pinned, self.scratch / "src", tree, "lib", self.local)

    def test_an_app_may_ask_its_bundle_for_a_floor_at_or_below_the_release(self):
        pinned = self.with_apps()
        path = self.scratch / "src" / "apps" / "clock" / "package.json"
        body = json.loads(path.read_text())
        cases = (
            (">=1.2.2", None),
            (">=1.2.3", None),
            (">=1.2.3rc1", None),
            ("1.2.3", None),
            (">=1.2.4", "needs 1.2.4 or newer, and v1.2.3 is 1.2.3"),
            ("1.2.2", "all must be 1.2.3"),
            (">=oops", "isn't a version"),
        )
        for version, wanted in cases:
            with self.subTest(version=version):
                deps = [["all", version]] + [dep for dep in body["deps"] if dep[0] != "all"]
                path.write_text(json.dumps(dict(body, deps=deps)), encoding="utf-8")
                tree = libbuild.Tree(self.scratch / ("floor-" + version.replace(">=", "ge")))
                tree.path.mkdir()
                shutil.copytree(self.tree.path / "icons", tree.path / "icons")
                tree.packages["icons"] = "icons/"
                if wanted:
                    with self.assertRaisesRegex(libbuild.BuildError, wanted):
                        libbuild.assemble_pinned(pinned, self.scratch / "src", tree, "lib", self.local)
                else:
                    libbuild.assemble_pinned(pinned, self.scratch / "src", tree, "lib", self.local)
                    self.assertEqual(tree.needs["app-clock"]["deps"][:2], ["one", "two"])

    def test_bundle_cycle_shares_firmware_and_heap_requirements_at_each_name(self):
        source = self.scratch / "src"
        (source / "lib" / "one" / "manifest.py").unlink()
        (source / "lib" / "applibs.json").write_text(json.dumps({"libraries": {
            "one": {"deps": ["two"]},
            "two": {"deps": ["one"]},
        }}), encoding="utf-8")
        pinned = replace(self.pinned, member_requirements={
            "one": {"requires": ["zlib", "sys.platform"], "exec_heap": 1024},
            "two": {"requires": ["sys.platform", "machine.CAN"], "exec_heap": 4096},
        })
        libbuild.assemble_pinned(pinned, source, self.tree, "lib", self.local)
        out = self.scratch / "index"
        libbuild.compile_index(self.tree, out, [], "lib", None, 8)
        keeper, alias = [
            json.loads((out / "package" / "py" / name / "latest.json").read_text())
            for name in ("one", "two")
        ]
        for body in (keeper, alias):
            self.assertEqual(body["requires"], ["zlib", "sys.platform", "machine.CAN"])
            self.assertEqual(body["exec_heap"], 4096)
        self.assertEqual([path for path, _ in keeper["hashes"]], ["one/__init__.py", "two/__init__.py"])
        self.assertEqual(alias["hashes"], [])
        self.assertEqual(alias["deps"], [["one", "1.2.3"]])

    def test_installing_and_updating_an_app_keeps_its_release_together(self):
        source = self.scratch / "src"
        apps = source / "apps"
        (apps / "app.schema.json").parent.mkdir()
        (apps / "app.schema.json").write_text("{}")
        for name in ("clock", "home"):
            self.app(name, {"applibs": ["applibs.ui"]})
        (apps / "apps-init.json").write_text(json.dumps({"target": "apps", "urls": [["__init__.py", "__init__.py"]]}))
        self.member("applibs/ui")
        self.member("applibs/app")
        (source / "lib" / "applibs.json").write_text(json.dumps({"libraries": {
            "applibs.app": {"deps": ["applibs.ui"]},
            "applibs.ui": {"deps": ["applibs.app", "icons"], "minimums": {"icons": "1.0.0"}},
        }}))
        out = self.scratch / "index"
        versions = ["1.0.0", "2.0.0"]
        for version in versions:
            for name in ("clock", "home"):
                app = apps / name / "package.json"
                body = json.loads(app.read_text())
                app.write_text(json.dumps(dict(body, deps=[
                    ["applibs", version], ["github:Org/repo/apps/apps-init.json", "main"], ["icons", ">=" + version],
                ])))
            (apps / "__init__.py").write_text(f"RELEASE = {version!r}\n")
            tree = libbuild.Tree(self.scratch / version)
            tree.path.mkdir()
            icons = libbuild._claim(tree, "icons", "icons/")
            (icons / "manifest.py").write_text(f'metadata(version="{version}")\nmodule("icons.py")\n')
            (icons / "icons.py").write_text(f"RELEASE = {version!r}\n")
            pinned = libbuild.Pinned("applibs", "Org/repo", "v" + version, "App libraries", None, bundle=True, apps="apps")
            libbuild.assemble_pinned(pinned, source, tree, "lib", self.local)
            libbuild.compile_index(tree, out, [], "lib", None, 8)
        index = out / "index.json"
        listing = json.loads(index.read_text())
        graph = {}
        for entry in listing["packages"]:
            entry["versions"] = {"py": versions, MPY_CHANNEL: versions}
            name = entry["name"]
            body = json.loads((out / "package" / "py" / name / "latest.json").read_text())
            graph[name] = [dep for dep, _ in body.get("deps", ())]
        TopologicalSorter(graph).prepare()
        for name in ("applibs.app", "applibs.ui", "app-clock"):
            files = libbuild._flatten(out, "py", name)
            self.assertTrue({"applibs/ui/__init__.py", "applibs/app/__init__.py", "icons.py"} <= {path for path, _ in files})
        index.write_text(json.dumps(listing))
        # Serve Python source on the MicroPython channel, as a package can.
        shutil.copytree(out / "package" / "py", out / "package" / MPY_CHANNEL)
        server, url = serve(out)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        runtime = """
import sys
import omip
omip.INDEX = omip.UPSTREAM = {url!r}
root = {root!r}
lib = root + "/lib"
sys.path.insert(0, lib)
assert omip.install("app-clock@1.0.0", target=lib, prompt=False)
assert omip.install("app-home@1.0.0", target=lib, prompt=False)
for name in ("app-clock", "app-home", "applibs.ui", "applibs.app", "apps-init"):
    assert omip.versions()[name] == "1.0.0", omip.versions()
with open(root + "/apps/__init__.py") as stream:
    assert "RELEASE = '1.0.0'" in stream.read()
assert omip.install("icons@1.0.0", target=lib, prompt=False)
assert ("app-clock", "1.0.0", "2.0.0", False) in omip.outdated(prompt=False)
changed = omip.update("app-clock", target=lib, prompt=False)
for name in ("app-clock", "app-home", "applibs.ui", "applibs.app", "apps-init", "icons"):
    assert (name, "1.0.0", "2.0.0", False) in changed, changed
with open(root + "/apps/__init__.py") as stream:
    assert "RELEASE = '2.0.0'" in stream.read()
print("LOCKSTEP OK")
"""
        interpreters = [("CPython", sys.executable)]
        if _mprun.micropython():
            interpreters.append(("MicroPython", _mprun.micropython()))
        for name, interpreter in interpreters:
            with self.subTest(runtime=name):
                home = self.scratch / name
                home.mkdir()
                env = dict(os.environ, PYTHONPATH=str(ROOT / "lib"), MICROPYPATH=str(ROOT / "lib") + ":.frozen")
                result = subprocess.run(
                    [interpreter, "-c", runtime.format(url=url, root=str(home))], cwd=home, env=env,
                    text=True, capture_output=True, timeout=45,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("LOCKSTEP OK", result.stdout)

    def test_a_minimum_no_release_meets_stops_the_build(self):
        pinned = self.with_apps()
        self.floors({"icons": "2.0"})
        libbuild.assemble_pinned(pinned, self.scratch / "src", self.tree, "lib", self.local)

        class FakeMpyCross:
            mpy_version = channel = "6"

            def compile(self, source, target_path, dest, opt):
                dest.write_bytes(b"M" + source.read_bytes())

        with self.assertRaisesRegex(libbuild.BuildError, "one needs icons 2.0, and this index publishes icons 1.0.0"):
            libbuild.compile_index(self.tree, self.scratch / "index", [FakeMpyCross()], "lib", None, 8)

    def test_a_minimum_for_a_package_it_doesnt_need_fails(self):
        self.floors({"requests": "1.0"})
        with self.assertRaisesRegex(libbuild.BuildError, "names requests, which isn't one of its deps"):
            libbuild.assemble_pinned(self.pinned, self.scratch / "src", self.tree, "lib", self.local)

    def test_a_require_that_names_no_string_fails(self):
        (self.scratch / "src" / "lib" / "three" / "manifest.py").write_text('name = "x"\nrequire(name)\n', encoding="utf-8")
        with self.assertRaisesRegex(libbuild.BuildError, "string literal"):
            libbuild.assemble_pinned(self.pinned, self.scratch / "src", self.tree, "lib", self.local)

    def test_a_member_that_requires_itself_fails(self):
        (self.scratch / "src" / "lib" / "three" / "manifest.py").write_text('require("three")\n', encoding="utf-8")
        with self.assertRaisesRegex(libbuild.BuildError, "requires itself"):
            libbuild.assemble_pinned(self.pinned, self.scratch / "src", self.tree, "lib", self.local)

    def test_an_empty_lib_fails(self):
        for name in ("one", "two", "three"):
            shutil.rmtree(self.scratch / "src" / "lib" / name)
        with self.assertRaisesRegex(libbuild.BuildError, "holds no package"):
            libbuild.assemble_pinned(self.pinned, self.scratch / "src", self.tree, "lib", self.local)

    def test_the_lock_publishes_applibs_and_the_apps(self):
        # applibs.time asks the network through applibs.app.net: requests on MicroPython, from its own manifest.
        pinned = libbuild.read_lock(ROOT).pinned["applibs"]
        self.assertTrue(pinned.bundle)
        self.assertEqual(pinned.apps, "apps")
        self.assertEqual(pinned.circuitpython, ("adafruit_requests",))

    def test_a_repository_that_stands_in_for_a_module_says_so(self):
        source = self.scratch / "stand"
        (source / "lib" / "gfx").mkdir(parents=True)
        (source / "lib" / "gfx" / "__init__.py").write_text("X = 1\n", encoding="utf-8")
        (source / "package.json").write_text('{"stands_in_for": "gfx"}', encoding="utf-8")
        pinned = libbuild.Pinned("gfx", "Org/gfx", "v1.0.0", "Gfx", None)
        libbuild.assemble_pinned(pinned, source, self.tree, "lib", self.local)
        self.assertEqual(self.tree.stands_in_for, {"gfx": "gfx"})
        # One without the key, or without a package.json, says nothing.
        (source / "package.json").write_text("{}", encoding="utf-8")
        other = libbuild.Pinned("gfx2", "Org/gfx", "v1.0.0", "Gfx", None)
        shutil.copytree(source / "lib" / "gfx", source / "lib" / "gfx2")
        libbuild.assemble_pinned(other, source, self.tree, "lib", self.local)
        self.assertNotIn("gfx2", self.tree.stands_in_for)

class NativeRelease(unittest.TestCase):
    """A pinned repository whose release carries its module built native, one file per architecture."""

    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp(prefix="libbuild-native-"))
        self.addCleanup(shutil.rmtree, self.scratch, ignore_errors=True)
        self.source = self.scratch / "src"
        (self.source / "lib" / "gfx").mkdir(parents=True)
        for name in ("__init__", "_draw", "_font_a"):
            (self.source / "lib" / "gfx" / f"{name}.py").write_text(f"NAME = {name!r}\n", encoding="utf-8")
        self.spec = {
            "mpy": "6.3",
            "archs": ["xtensawin", "armv6m"],
            "asset": "gfx-{arch}.mpy",
            "module": "gfx/__init__.mpy",
            "with": ["gfx/_font_a.py"],
        }
        self.write_spec()
        self.assets = self.scratch / "assets"
        self.assets.mkdir()
        for arch, number in (("xtensawin", 10), ("armv6m", 4)):
            (self.assets / f"gfx-{arch}.mpy").write_bytes(b"M\x06" + bytes([number << 2 | 3, 31]) + arch.encode())
        for asset in self.assets.glob("*.mpy"):
            self.write_metadata(asset)
        self.tree = libbuild.Tree(self.scratch / "library")
        self.tree.path.mkdir()
        self.pinned = libbuild.Pinned("gfx", "Org/gfx", "v1.0.0", "Gfx", None)

    def write_metadata(self, asset, representation="A"):
        metadata = {"asset": asset.name, "sha256": hashlib.sha256(asset.read_bytes()).hexdigest(), "object_repr": representation}
        asset.with_name(asset.name + ".json").write_text(json.dumps(metadata), encoding="utf-8")

    def write_spec(self):
        (self.source / "package.json").write_text(json.dumps({"stands_in_for": "gfx", "native_release": self.spec}), encoding="utf-8")

    def build(self):
        return self.build_pinned()

    def build_pinned(self):
        libbuild.assemble_pinned(self.pinned, self.source, self.tree, "lib", frozenset({"gfx"}))
        libbuild.assemble_native(self.pinned, self.source, self.tree, self.scratch / "cache", self.assets)

        class FakeMpyCross:
            def __init__(self, channel, version):
                self.channel, self.mpy_version = channel, version

            def compile(self, source, target_path, dest, opt):
                dest.write_bytes(b"M" + source.read_bytes())

        out = self.scratch / "index"
        libbuild.compile_index(self.tree, out, [FakeMpyCross("6", "6"), FakeMpyCross("10.x", "6"), FakeMpyCross("8", "8")], "lib", None, 8)
        return out

    def body(self, out, kind):
        return json.loads((out / "package" / kind / "gfx" / "latest.json").read_text())

    def test_metadata_controls_native_eligibility_and_preserves_fallback(self):
        asset = self.assets / "gfx-xtensawin.mpy"
        sidecar = asset.with_name(asset.name + ".json")
        sidecar.write_text(json.dumps({"asset": asset.name, "sha256": hashlib.sha256(asset.read_bytes()).hexdigest(), "object_repr": "C"}))
        (self.assets / "gfx-armv6m.mpy.json").unlink()
        out = self.build()
        body = self.body(out, "6")
        self.assertFalse(body.get("native"))
        self.assertEqual(set(body["native_v2"]["6.3"]), {"xtensawin"})
        self.assertIn("C", body["native_v2"]["6.3"]["xtensawin"])
        self.assertTrue(body["hashes"])

    def test_invalid_sidecars_fail_the_native_build(self):
        asset = self.assets / "gfx-xtensawin.mpy"
        sidecar = asset.with_name(asset.name + ".json")
        valid = {"asset": asset.name, "sha256": hashlib.sha256(asset.read_bytes()).hexdigest(), "object_repr": "A"}
        cases = [
            ("{", "invalid object representation sidecar"),
            ("[]", "expected a JSON object"),
            (json.dumps({**valid, "asset": "other.mpy"}), "asset field must name"),
            (json.dumps({**valid, "sha256": "0" * 64}), "SHA-256 does not match"),
            (json.dumps({**valid, "object_repr": "E"}), "unknown object representation"),
            (json.dumps({**valid, "object_repr": None}), "unknown object representation"),
        ]
        for content, message in cases:
            with self.subTest(content=content):
                sidecar.write_text(content)
                with self.assertRaisesRegex(libbuild.BuildError, r"gfx-xtensawin\.mpy\.json: " + message):
                    libbuild._native_release(self.pinned, "gfx", self.spec, "fixture", self.scratch / "cache", self.assets)

    def test_missing_release_sidecar_is_optional_but_network_failure_is_not(self):
        def urlopen(url, timeout):
            if url.endswith(".json"):
                raise libbuild.urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            return io.BytesIO((self.assets / url.rsplit("/", 1)[1]).read_bytes())

        with mock.patch.object(libbuild.urllib.request, "urlopen", side_effect=urlopen):
            release = libbuild._native_release(self.pinned, "gfx", self.spec, "fixture", self.scratch / "cache", None)
        self.assertEqual(release.files, {})
        with mock.patch.object(libbuild.urllib.request, "urlopen", side_effect=libbuild.urllib.error.URLError("offline")):
            with self.assertRaisesRegex(libbuild.BuildError, "can't get .*json.*offline"):
                libbuild._native_release(self.pinned, "gfx", self.spec, "fixture", self.scratch / "cache", None)

    def test_each_architecture_gets_its_module_and_the_files_named_beside_it(self):
        out = self.build()
        body = self.body(out, "6")
        self.assertEqual(sorted(body["native_v2"]), ["6.3"])
        compiled = dict(body["hashes"])
        for arch in ("xtensawin", "armv6m"):
            files = dict(body["native_v2"]["6.3"][arch]["A"])
            self.assertEqual(sorted(files), ["gfx/__init__.mpy", "gfx/_font_a.mpy"])
            self.assertEqual(files["gfx/_font_a.mpy"], compiled["gfx/_font_a.mpy"])
            short = files["gfx/__init__.mpy"]
            self.assertEqual((out / "file" / short[:2] / short).read_bytes(), (self.assets / f"gfx-{arch}.mpy").read_bytes())
        # mip still reads hashes: the Python package, as before.
        self.assertEqual(sorted(compiled), ["gfx/__init__.mpy", "gfx/_draw.mpy", "gfx/_font_a.mpy"])
        # CircuitPython's channel says they exist; .py, which mpy=False asks for, doesn't.
        self.assertEqual(self.body(out, "10.x")["native_v2"], body["native_v2"])
        self.assertNotIn("native", self.body(out, "py"))

    def test_the_main_index_copies_the_native_files_too(self):
        out = self.build()
        files = libbuild._package_files(out, "gfx")
        for arch in ("xtensawin", "armv6m"):
            self.assertIn(dict(self.body(out, "6")["native_v2"]["6.3"][arch]["A"])["gfx/__init__.mpy"], files)

    def test_a_file_built_for_another_architecture_fails(self):
        (self.assets / "gfx-armv6m.mpy").write_bytes(b"M\x06" + bytes([10 << 2 | 3, 31]))
        with self.assertRaisesRegex(libbuild.BuildError, "gfx-armv6m.mpy is .mpy 6.3 for xtensawin, and package.json says 6.3 for armv6m"):
            self.build()

    def test_a_file_for_another_sub_version_fails(self):
        (self.assets / "gfx-armv6m.mpy").write_bytes(b"M\x06" + bytes([4 << 2 | 2, 31]))
        with self.assertRaisesRegex(libbuild.BuildError, "is .mpy 6.2 for armv6m"):
            self.build()

    def test_a_missing_file_fails(self):
        (self.assets / "gfx-armv6m.mpy").unlink()
        with self.assertRaisesRegex(libbuild.BuildError, "gfx-armv6m.mpy is not in"):
            self.build()

    def test_a_file_named_beside_it_that_the_package_lacks_fails(self):
        self.spec["with"] = ["gfx/_font_b.py"]
        self.write_spec()
        with self.assertRaisesRegex(libbuild.BuildError, "names gfx/_font_b.py under with"):
            self.build()

    def test_a_release_with_no_mpy_cross_of_its_version_fails(self):
        self.spec["mpy"] = "7.0"
        self.write_spec()
        for arch, number in (("xtensawin", 10), ("armv6m", 4)):
            asset = self.assets / f"gfx-{arch}.mpy"
            asset.write_bytes(b"M\x07" + bytes([number << 2, 31]))
            self.write_metadata(asset)
        with self.assertRaisesRegex(libbuild.BuildError, "no mpy-cross here writes version 7"):
            self.build()

    def test_without_assets_it_downloads_from_the_release_at_the_tag(self):
        libbuild.assemble_pinned(self.pinned, self.source, self.tree, "lib", frozenset({"gfx"}))
        urls = []

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def urlopen(url, timeout):
            urls.append(url)
            return Response((self.assets / url.rsplit("/", 1)[1]).read_bytes())

        with mock.patch.object(libbuild.urllib.request, "urlopen", side_effect=urlopen):
            libbuild.assemble_native(self.pinned, self.source, self.tree, self.scratch / "cache", None)
            libbuild.assemble_native(self.pinned, self.source, self.tree, self.scratch / "cache", None)
        self.assertEqual(
            urls,
            [
                "https://github.com/Org/gfx/releases/download/v1.0.0/gfx-xtensawin.mpy",
                "https://github.com/Org/gfx/releases/download/v1.0.0/gfx-xtensawin.mpy.json",
                "https://github.com/Org/gfx/releases/download/v1.0.0/gfx-armv6m.mpy",
                "https://github.com/Org/gfx/releases/download/v1.0.0/gfx-armv6m.mpy.json",
            ],
        )

    def test_a_package_that_is_only_a_native_module(self):
        folder = self.source / "modules" / "pngcodec"
        folder.mkdir(parents=True)
        spec = dict(self.spec, asset="pngcodec-{arch}.mpy", module="pngcodec.mpy", archs=["xtensawin"])
        del spec["with"]
        (folder / "package.json").write_text(json.dumps({"stands_in_for": "pngcodec", "native_release": spec}), encoding="utf-8")
        (self.assets / "pngcodec-xtensawin.mpy").write_bytes(b"M\x06" + bytes([10 << 2 | 3, 31]))
        self.write_metadata(self.assets / "pngcodec-xtensawin.mpy")
        self.pinned = libbuild.Pinned("pngcodec", "Org/builds", "v2.0.0", "PNG", None, native="modules/pngcodec")
        out = self.build_pinned()
        self.assertEqual(self.tree.stands_in_for, {"pngcodec": "pngcodec"})
        for kind in ("6", "10.x", "py"):
            body = json.loads((out / "package" / kind / "pngcodec" / "latest.json").read_text())
            self.assertEqual(body["hashes"], [])
            self.assertEqual([path for path, _ in body["native_v2"]["6.3"]["xtensawin"]["A"]], ["pngcodec.mpy"])

    def native_with_companion(self, paths=None):
        folder = self.source / "modules" / "pngcodec"
        (folder / "py").mkdir(parents=True)
        (folder / "py" / "wrapper.py").write_text("import _pngcodec\n")
        (folder / "py" / "unused.py").write_text("VALUE = 1\n")
        (folder / "manifest.py").write_text('c_module(".")\nmodule("wrapper.py", base_path="py")\nmodule("unused.py", base_path="py")\n')
        spec = dict(self.spec, asset="pngcodec-{arch}.mpy", module="_pngcodec.mpy", archs=["xtensawin"], **{"with": paths if paths is not None else ["wrapper.py"]})
        (folder / "package.json").write_text(json.dumps({"native_release": spec}))
        asset = self.assets / "pngcodec-xtensawin.mpy"
        asset.write_bytes(b"M\x06" + bytes([10 << 2 | 3, 31]))
        self.write_metadata(asset)
        self.pinned = libbuild.Pinned("pngcodec", "Org/builds", "v2.0.0", "PNG", None, native="modules/pngcodec")

    def test_native_only_companion_is_only_in_compatible_native_sets(self):
        self.native_with_companion()
        out = self.build_pinned()
        spec = importlib.util.spec_from_file_location("omip_native_selection", ROOT / "lib" / "omip.py")
        omip = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(omip)
        for kind in ("6", "10.x", "8", "py"):
            with self.subTest(channel=kind):
                body = json.loads((out / "package" / kind / "pngcodec" / "latest.json").read_text())
                self.assertEqual(body["hashes"], [])
                builds = body["native_v2"]
                files = builds["6.3"]["xtensawin"]["A"]
                self.assertEqual([path for path, _ in files], ["_pngcodec.mpy", "wrapper.mpy"])
                with mock.patch.object(omip, "_native_here", return_value=("6.3", 10)), mock.patch.object(omip, "_object_repr", return_value="A"):
                    self.assertEqual(omip._pick_native("pngcodec", builds, body["hashes"], (), False), (files, ()))
                for version, arch, representation in (("8.0", 10, "A"), ("6.3", 2, "A"), ("6.3", 10, "C"), ("6.3", 10, None)):
                    with self.subTest(version=version, arch=arch, representation=representation):
                        with mock.patch.object(omip, "_native_here", return_value=(version, arch)), mock.patch.object(omip, "_object_repr", return_value=representation):
                            with self.assertRaisesRegex(OSError, "no Python version"):
                                omip._pick_native("pngcodec", builds, body["hashes"], (), False)

    def test_native_companion_paths_must_be_unique_safe_and_present(self):
        for paths in (["missing.py"], ["wrapper.py", "wrapper.py"], ["../wrapper.py"], ["/wrapper.py"]):
            with self.subTest(paths=paths):
                folder = self.source / "modules" / "pngcodec"
                if folder.exists():
                    shutil.rmtree(folder)
                self.native_with_companion(paths)
                with self.assertRaises(libbuild.BuildError):
                    libbuild.assemble_pinned(self.pinned, self.source, self.tree, "lib", frozenset())
                self.tree = libbuild.Tree(self.scratch / "library")
                shutil.rmtree(self.tree.path, ignore_errors=True)
                self.tree.path.mkdir()

    def test_native_companion_cannot_resolve_outside_repository(self):
        self.native_with_companion()
        wrapper = self.source / "modules" / "pngcodec" / "py" / "wrapper.py"
        wrapper.unlink()
        outside = self.scratch / "outside.py"
        outside.write_text("VALUE = 1\n")
        wrapper.symlink_to(outside)
        with self.assertRaisesRegex(libbuild.BuildError, "outside the repository"):
            self.build_pinned()

    def test_native_only_without_metadata_has_no_eligible_artifacts(self):
        folder = self.source / "modules" / "pngcodec"
        folder.mkdir(parents=True)
        spec = dict(self.spec, asset="pngcodec-{arch}.mpy", module="pngcodec.mpy", archs=["xtensawin"])
        del spec["with"]
        (folder / "package.json").write_text(json.dumps({"stands_in_for": "pngcodec", "native_release": spec}))
        (self.assets / "pngcodec-xtensawin.mpy").write_bytes(b"M\x06" + bytes([10 << 2 | 3, 31]))
        self.pinned = libbuild.Pinned("pngcodec", "Org/builds", "v2.0.0", "PNG", None, native="modules/pngcodec")
        out = self.build_pinned()
        for kind in ("6", "10.x", "py"):
            body = json.loads((out / "package" / kind / "pngcodec" / "latest.json").read_text())
            self.assertEqual(body["hashes"], [])
            self.assertEqual(body["native"], {})
            self.assertEqual(body["native_v2"], {"6.3": {}})

    def test_a_tag_named_for_its_package_gives_the_plain_version(self):
        self.assertEqual(libbuild.Pinned("pngcodec", "Org/builds", "pngcodec-v2.1.0", "PNG", None, native="modules/pngcodec").version, "2.1.0")
        self.assertEqual(libbuild.Pinned("gfx", "Org/gfx", "v0.2.2", "x", None).version, "0.2.2")

    def native_audio_manifest(self, name, deps=()):
        folder = self.source / "natmod" / name
        folder.mkdir(parents=True)
        spec = {"mpy": "6.3", "archs": ["x64", "xtensawin", "rv32imc"], "asset": f"{name}-{{arch}}.mpy", "module": f"{name}.mpy"}
        body = {"description": name, "stands_in_for": name, "native_release": spec, "deps": [[dep, "latest"] for dep in deps]}
        (folder / "package.json").write_text(json.dumps(body), encoding="utf-8")
        for arch, number in (("x64", 2), ("xtensawin", 10), ("rv32imc", 11)):
            (self.assets / f"{name}-{arch}.mpy").write_bytes(b"M\x06" + bytes([number << 2 | 3, 31]) + arch.encode())
            self.write_metadata(self.assets / f"{name}-{arch}.mpy")

    def test_native_siblings_share_a_pin_and_keep_distinct_risc_v_builds(self):
        modules = {"audiocore": (), "audiovorbis": ("audiocore",), "synthio": ("audiocore",), "audiovoices": ("audiocore", "synthio")}
        for name, deps in modules.items():
            self.native_audio_manifest(name, deps)
            (self.assets / f"{name}-rv32imafc.mpy").write_bytes(b"M\x06\x2f\x1fFPU")
            self.write_metadata(self.assets / f"{name}-rv32imafc.mpy")
        other = self.source / "natmod" / "other"
        other.mkdir()
        (other / "package.json").write_text('{"description": "Source only"}', encoding="utf-8")
        self.pinned = libbuild.Pinned("audiovorbis", "Org/audio", "v2.0.0", "Vorbis", None, native="natmod/audiovorbis", native_siblings=True)

        out = self.build_pinned()
        published = out / "package" / "6"
        self.assertCountEqual((folder.name for folder in published.iterdir()), modules)
        for name, deps in modules.items():
            with self.subTest(name=name):
                body = json.loads((published / name / "latest.json").read_text())
                self.assertEqual(body, json.loads((published / name / "2.0.0.json").read_text()))
                self.assertEqual(body["stands_in_for"], name)
                self.assertEqual(body.get("deps", []), [[dep, "2.0.0"] for dep in deps])
                builds = body["native_v2"]["6.3"]
                self.assertCountEqual(builds, ("x64", "xtensawin", "rv32imc", "rv32imafc"))
                for arch, representations in builds.items():
                    [(target, short)] = representations["A"]
                    self.assertEqual(target, f"{name}.mpy")
                    self.assertEqual((out / "file" / short[:2] / short).read_bytes(), (self.assets / f"{name}-{arch}.mpy").read_bytes())

    def test_native_siblings_accept_the_older_audiovorbis_release(self):
        self.native_audio_manifest("audiovorbis")
        self.pinned = libbuild.Pinned("audiovorbis", "Org/audio", "v1.0.0", "Vorbis", None, native="natmod/audiovorbis", native_siblings=True)

        def urlopen(url, timeout):
            asset = self.assets / url.rsplit("/", 1)[1]
            if not asset.is_file():
                raise libbuild.urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            return io.BytesIO(asset.read_bytes())

        with mock.patch.object(libbuild.urllib.request, "urlopen", side_effect=urlopen):
            libbuild.assemble_native(self.pinned, self.source, self.tree, self.scratch / "cache")
        self.assertEqual(set(self.tree.native), {"audiovorbis"})
        self.assertCountEqual(self.tree.native["audiovorbis"].files, ("x64", "xtensawin", "rv32imc"))

    def test_the_lock_takes_a_native_folder_for_a_plain_package_only(self):
        lock = self.scratch / "lock"
        lock.mkdir()
        entry = {"repository": "Org/builds", "ref": "v2.0.0", "description": "PNG", "native": "modules/pngcodec"}
        (lock / libbuild.LOCKFILE).write_text(json.dumps({"pinned": {"pngcodec": entry}}), encoding="utf-8")
        self.assertEqual(libbuild.read_lock(lock).pinned["pngcodec"].native, "modules/pngcodec")
        self.assertFalse(libbuild.read_lock(lock).pinned["pngcodec"].native_siblings)
        for bad in ({"native": "../elsewhere"}, {"bundle": True}, {"native_siblings": "true"}, {"native": None, "native_siblings": True}):
            (lock / libbuild.LOCKFILE).write_text(json.dumps({"pinned": {"pngcodec": dict(entry, **bad)}}), encoding="utf-8")
            with self.assertRaisesRegex(libbuild.BuildError, "pinned.pngcodec"):
                libbuild.read_lock(lock)

    def test_the_lock_can_name_deps_for_the_index_json(self):
        self.pinned = libbuild.Pinned("gfx", "Org/gfx", "v1.0.0", "Gfx", None, deps=("pngcodec",))
        with self.assertRaisesRegex(libbuild.BuildError, "gfx needs 'pngcodec', which isn't on the index"):
            self.build()
        self.tree.packages["pngcodec"] = "elsewhere"
        (self.tree.path / "pngcodec").mkdir()
        (self.tree.path / "pngcodec" / "manifest.py").write_text('metadata(version="1.0")\n', encoding="utf-8")
        shutil.rmtree(self.tree.path / "gfx")
        del self.tree.packages["gfx"]
        out = self.build()
        self.assertEqual(self.body(out, "6")["deps"], [["pngcodec", "latest"]])

    def test_a_repository_without_a_native_release_has_none(self):
        (self.source / "package.json").write_text("{}", encoding="utf-8")
        libbuild.assemble_native(self.pinned, self.source, self.tree, self.scratch / "cache", None)
        self.assertEqual(self.tree.native, {})


class Lockfile(unittest.TestCase):
    def test_pins_and_game_packages_declare_the_measured_requirements(self):
        lock = libbuild.read_lock(ROOT)
        self.assertEqual(lock.pinned["picotts"].requirements, {"exec_heap": 144880})
        self.assertEqual(lock.pinned["audioinstruments"].requirements, {"requires": ["ulab.numpy"]})
        for name in ("gamelibs", "gamelibs-compat"):
            self.assertEqual(lock.repo[name]["exec_heap"], 46200)

    def test_every_pinned_package_names_a_repository_and_a_tag(self):
        lock = libbuild.read_lock(ROOT)
        self.assertTrue(lock.pinned)
        for pinned in lock.pinned.values():
            with self.subTest(package=pinned.name):
                self.assertRegex(pinned.repository, r"^[\w.-]+/[\w.-]+$")
                self.assertRegex(pinned.ref, rf"^({pinned.name}-)?v\d+\.\d+\.\d+")

    def test_no_pinned_package_shadows_one_built_here(self):
        lock = libbuild.read_lock(ROOT)
        split = _split()
        here = {"omnipython", "omnipython-desktop", *libbuild.family_names(ROOT, split)}
        here.update(name for name, section in split.items() if section.get("top-level"))
        self.assertEqual(set(lock.pinned) & here, set())


class SourceVersions(unittest.TestCase):
    def test_check_rejects_a_source_version(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            for entry in ROOT.iterdir():
                if entry.name in {"lib", "packages"}:
                    shutil.copytree(entry, root / entry.name)
                else:
                    (root / entry.name).symlink_to(entry, target_is_directory=entry.is_dir())
            source = root / "lib" / "multimer" / "__init__.py"
            original = source.read_text(encoding="utf-8")
            for assignment in ('__version__ = "1.2.3"', '__version__="1.2.3"'):
                with self.subTest(assignment=assignment):
                    source.write_text(f"{original}\n{assignment}\n", encoding="utf-8")
                    with self.assertRaisesRegex(libbuild.BuildError, r"multimer/__init__\.py: remove the __version__"):
                        libbuild.check_shape(root, None)

    def test_a_checkout_version_is_valid_and_below_a_release_floor(self):
        self.assertEqual(libbuild.minimum_of("multimer", ">=0.0.0"), "0.0.0")
        self.assertLess(libbuild.version_key("0.0.0"), libbuild.version_key("0.9.1rc7"))
        with self.assertRaisesRegex(libbuild.BuildError, 'version="0.0.0"'):
            libbuild.stamp_version('metadata(\n    version="1.2.3",\n)', "multimer", "9.8.7")


class StandaloneDependencies(unittest.TestCase):
    def test_packages_declare_their_index_dependencies(self):
        split = libbuild.read_split(ROOT)
        for name, expected in {
            "vtterm": {"omnipython", "pygraphics", "palettes"},
            "pdwidgets": {"omnipython", "appdev", "pygraphics", "palettes"},
        }.items():
            with self.subTest(package=name):
                manifest = libbuild.read_manifest("omnipython-lib", ROOT / "packages", name, None)
                self.assertNotIn("pygraphics", manifest.deps + manifest.left_out)
                self.assertTrue(expected <= set(manifest.deps + manifest.left_out + split[name]["index-deps"]))
        lock = libbuild.read_lock(ROOT)
        self.assertIn("audiocore", lock.pinned["audioeffects"].deps)


if __name__ == "__main__":
    unittest.main()
