# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check the device package graph and import each family in isolation."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import _mprun
from test_libbuild import ROOT, libbuild
from test_omip import serve

FAMILIES = {
    "alarm", "appdev", "audiodev", "bledev", "boarddev", "canio", "displaydev", "frequencyio",
    "hmilink", "medialink", "multimer", "nvs", "omip", "omnipython-core", "omnipython-mp4mux",
    "omnipython-web", "usb_hid", "wifi_manager",
}

# These backends need native modules, an optional package, or a different
# interpreter.
UNIX_IMPORT_ERRORS = {
    "appdev.lvgl": "no module named 'lvgl'",
    "audiodev.bt_audio": "firmware built with the btclassic module",
    "bledev.cpble": "no module named '_bleio'",
    "bledev.mpble": "no module named 'bluetooth'",
    "displaydev.busdisplay": "can't import name Pin",
    "hmilink.ble": 'omip.install("bledev")',
    "multimer._src_asyncio": "asyncio source is CPython only",
    "multimer._src_machine": "can't import name Timer",
    "wifi": "no module named 'network'",
    "canio": "can't import name CAN",
}


class FamilyPackages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.tree = libbuild.Tree(Path(scratch) / "library")
        cls.tree.path.mkdir()
        cls.lock = libbuild.read_lock(ROOT)
        cls.version = "9.8.7.dev6"
        cls.split = libbuild.read_split(ROOT)
        cls.library = libbuild.DEFAULT_LIBRARY_NAME
        local = libbuild.local_names(ROOT, cls.lock)
        libbuild.assemble_repo_packages(ROOT, cls.lock, cls.version, cls.tree, cls.library, local)
        cls.manifests = {
            name: libbuild.read_manifest(cls.library, cls.tree.path, name, None)
            for name in cls.tree.packages
        }

    def closure(self, name, visiting=()):
        self.assertNotIn(name, visiting, " -> ".join((*visiting, name)))
        found = {name}
        for dep in libbuild.index_dependencies(self.tree, name, self.manifests[name]):
            found.update(self.closure(dep, (*visiting, name)))
        return found

    def paths(self, names):
        return {item.target_path for name in names for item in self.manifests[name].files}

    def build_umbrella_index(self, index, *consumers):
        names = self.closure("omnipython") | set(libbuild.UMBRELLA_ALIASES)
        for consumer in consumers:
            names.update(self.closure(consumer))
        repo = libbuild.Tree(
            self.tree.path,
            packages={name: self.tree.packages[name] for name in names},
            needs=self.tree.needs, index_aliases=self.tree.index_aliases,
        )
        libbuild.compile_index(repo, index, [], self.library, None, 8)

    def test_install_umbrella_owns_eight_imports_and_brings_their_dependencies(self):
        self.assertEqual(set(libbuild.family_names(ROOT, self.split)), FAMILIES)
        # The firmware manifest still freezes the full board library.
        self.assertEqual(set(self.manifests["omnipython"].deps), FAMILIES - {"bledev"} | {"endpointkit"})
        self.assertEqual(self.paths({"omnipython"}), {
            "omnipython/__init__.py", "httpserver.py", "backends.py", "inputevents.py", "keycodes.py",
            "avmp4mux.py", "orientation.py", "netsockets.py", "boardssdp.py",
        })
        self.assertEqual(self.closure("omnipython"), {"omnipython", "boarddev", "multimer"})
        for name in FAMILIES | {"omnipython", "endpointkit"}:
            self.assertEqual(self.manifests[name]._metadata[0]["version"], self.version)

    def test_each_family_has_an_acyclic_dependency_closure(self):
        for name in FAMILIES | {"omnipython", "endpointkit"}:
            with self.subTest(package=name):
                self.closure(name)

    def test_wifi_brings_board_settings_timers_and_the_setup_web_server(self):
        closure = self.closure("wifi_manager")
        self.assertEqual(closure, {"wifi_manager", "boarddev", "multimer", "omnipython"})
        self.assertEqual(self.paths({"wifi_manager"}), {"wifi.py", "wifi_manager.py"})
        self.assertTrue({"httpserver.py", "netsockets.py", "boardssdp.py"} <= self.paths(closure))

    def test_ssdp_freeze_is_selective_and_the_index_alias_installs_omnipython(self):
        self.assertEqual(self.paths({"omnipython-web"}), {"httpserver.py", "boardssdp.py"})
        self.assertEqual(self.closure("omnipython-web"), {"omnipython-web", "omnipython", "boarddev", "multimer"})
        for name in ("omnipython", "omnipython-web"):
            server = next(file for file in self.manifests[name].files if file.target_path == "httpserver.py")
            self.assertEqual(server.full_path, self.tree.path / "omnipython" / "httpserver.py")

    def test_wifi_server_floor_follows_the_index_alias(self):
        with tempfile.TemporaryDirectory() as scratch:
            index = Path(scratch)
            self.build_umbrella_index(index, "wifi_manager")
            body = json.loads((index / "package/py/wifi_manager/latest.json").read_text())
            self.assertIn(["omnipython", ">=0.11.0"], body["deps"])

    def test_clean_omnipython_install_serves_http(self):
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch)
            target = folder / "lib"
            bootstrap = folder / "bootstrap"
            bootstrap.mkdir()
            shutil.copyfile(ROOT / "lib" / "omip.py", bootstrap / "omip.py")
            index = folder / "index"
            self.build_umbrella_index(index)
            server, url = serve(index)
            try:
                script = f"""
import sys
import omip

omip.INDEX = {url!r}
sys.path.insert(0, {str(target)!r})
assert omip.install("omnipython")
import omnipython
assert omnipython.__version__ == {self.version!r}
assert "httpserver" not in sys.modules and "multimer" not in sys.modules
import httpserver
import socket
import time

assert httpserver.__file__.startswith({str(target)!r} + "/")
with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
srv = httpserver.start(port, bind="127.0.0.1")
try:
    httpserver.route("/hello", lambda req: req.reply("hello from httpserver"))
    with socket.create_connection(("127.0.0.1", port), timeout=2) as client:
        client.sendall(b"GET /hello/ HTTP/1.0\\r\\n\\r\\n")
        client.setblocking(False)
        data = b""
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            srv.poll()
            try:
                chunk = client.recv(1024)
            except BlockingIOError:
                time.sleep(0.005)
                continue
            if not chunk:
                break
            data += chunk
        assert data.startswith(b"HTTP/1.1 200"), data
        assert data.endswith(b"hello from httpserver"), data
    print("HTTP 200, hello from httpserver")
finally:
    srv.close()
"""
                run = subprocess.run(
                    [sys.executable, "-S", "-c", script],
                    cwd=folder, env=dict(os.environ, PYTHONPATH=str(bootstrap)),
                    capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertIn("HTTP 200, hello from httpserver", run.stdout)
                package = json.loads((index / "package/py/omnipython/latest.json").read_text())
                self.assertEqual(set(dict(package["hashes"])), self.paths({"omnipython"}))
                self.assertEqual(set(dict(package["deps"])), {"boarddev", "multimer"})
                for alias in libbuild.UMBRELLA_ALIASES:
                    body = json.loads((index / "package/py" / alias / "latest.json").read_text())
                    self.assertEqual(body["hashes"], [])
                    self.assertEqual(body["deps"], [["omnipython", "latest"]])
                httpserver = dict(package["hashes"])["httpserver.py"]
                self.assertEqual(server.requests.count(f"/file/{httpserver[:2]}/{httpserver}"), 1)
            finally:
                server.shutdown()
                server.server_close()

    def test_stock_only_stands_in_for_families_with_all_their_files(self):
        stock = json.loads(next(iter(libbuild.render_stock_package(ROOT).values())))
        paths = {path for path, _ in stock["urls"]}
        paths.update(Path(url).name for url, _ in stock["micropython"])
        complete = {name for name in FAMILIES | {"omnipython"} if self.paths({name}) <= paths}
        self.assertEqual(set(libbuild._omip()._STOCK), complete)

    def test_stock_mip_installs_omnipython_and_its_legacy_entry_points(self):
        interpreter = _mprun.need_stock_micropython(self)
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch)
            index = folder / "index"
            self.build_umbrella_index(index)
            server, url = serve(index)
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            for name in ("omnipython", *sorted(libbuild.UMBRELLA_ALIASES)):
                target = folder / name
                script = f"""
import mip
import os
import sys

target = {str(target)!r}
mip.install({name!r}, index={url!r}, target=target, mpy=False)
sys.path.insert(0, target)
import omnipython
import avmp4mux, backends, boardssdp, httpserver, inputevents, keycodes, netsockets, orientation
assert omnipython.__version__ == {self.version!r}
assert dir(omnipython) == ["__class__", "__name__", "__dict__", "__file__", "__path__", "__version__"]
assert os.listdir(target + "/omnipython") == ["__init__.py"]
"""
                with self.subTest(package=name):
                    run = subprocess.run(
                        [interpreter, "-c", script], cwd=folder, env=dict(os.environ, MICROPYPATH=".frozen"),
                        capture_output=True, text=True, timeout=10,
                    )
                    self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_check_rejects_a_lib_module_missing_from_all_manifests(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            shutil.copytree(ROOT / "lib", root / "lib")
            (root / "lib" / "unlisted.py").touch()
            # Copy the manifests so their relative base_path points at this lib/.
            for name in FAMILIES | {"endpointkit"}:
                path = root / "packages" / name / "manifest.py"
                path.parent.mkdir(parents=True)
                shutil.copyfile(ROOT / "packages" / name / "manifest.py", path)
            (root / "mip-split.toml").symlink_to(ROOT / "mip-split.toml")
            tree = libbuild.Tree(root / "library")
            tree.path.mkdir()
            local = libbuild.local_names(ROOT, self.lock)
            with self.assertRaisesRegex(libbuild.BuildError, "missing from family manifests: unlisted.py"):
                libbuild.assemble_repo_packages(root, self.lock, self.version, tree, self.library, local)

    def test_each_family_imports_with_only_its_own_dependency_closure(self):
        interpreter = _mprun.need_micropython(self)
        for name in sorted(FAMILIES | {"endpointkit"}):
            with tempfile.TemporaryDirectory() as target:
                folder = Path(target)
                for dep in self.closure(name):
                    for item in self.manifests[dep].files:
                        path = folder / item.target_path
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(libbuild.tagged_source(item.full_path, item.metadata["version"]))
                for path in sorted(self.paths({name})):
                    module = path.removesuffix(".py").removesuffix("/__init__").replace("/", ".")
                    with self.subTest(package=name, module=module):
                        run = subprocess.run(
                            [interpreter, "-c", f"import {module}; assert {module}.__version__ == {self.version!r}, {module}.__version__"],
                            cwd=folder, env=dict(os.environ, MICROPYPATH=f"{folder}:.frozen"),
                            capture_output=True, text=True, timeout=5,
                        )
                        if run.returncode and module in UNIX_IMPORT_ERRORS:
                            self.assertIn(UNIX_IMPORT_ERRORS[module], run.stdout + run.stderr)
                        else:
                            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
