# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""omip.outdated lists newer releases, finals unless asked for more, and omip.update applies them whole or not at all.

The index here lists several releases of each package, as micropython-lib's
does, so the choice between finals and pre-releases can be seen. Run with
the other omip tests, or alone:

    python -m unittest discover -s tests -p "test_omip_update.py"
"""

import contextlib
import errno
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

import _mprun
from test_omip import CP_CHANNELS, LIB, MPY_CHANNEL, Indexes, files_in, records_in, write_package

CHANNELS = ("py", MPY_CHANNEL) + CP_CHANNELS


class _Releases:
    """Releases of packages on the test index: each version's JSON, the newest as latest, and index.json."""

    def release(self, name, version, files, deps=(), needs=()):
        hashes = []
        for path, text in files.items():
            data = text.encode()
            short = hashlib.sha256(data).hexdigest()[:8]
            out = self.ours_dir / "file" / short[:2] / short
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
            hashes.append([path, short])
        body = {"v": 1, "version": version, "hashes": hashes}
        if deps or needs:
            # A dep with a floor is listed as the index lists it: [name, ">=X"].
            floors = dict(needs)
            body["deps"] = [[dep, ">=" + floors[dep] if dep in floors else "latest"] for dep in list(deps) + [d for d in floors if d not in deps]]
        self.needs[name] = [list(need) for need in needs]
        for channel in CHANNELS:
            folder = self.ours_dir / "package" / channel / name
            folder.mkdir(parents=True, exist_ok=True)
            (folder / ("%s.json" % version)).write_text(json.dumps(body), encoding="utf-8")
            (folder / "latest.json").write_text(json.dumps(body), encoding="utf-8")
        self.listed.setdefault(name, []).append(version)
        rows = [
            {"name": n, "version": v[-1], "description": "", "versions": {c: list(v) for c in CHANNELS}, "path": n}
            for n, v in sorted(self.listed.items())
        ]
        for row in rows:
            if self.needs.get(row["name"]):
                row["needs"] = self.needs[row["name"]]
        (self.ours_dir / "index.json").write_text(json.dumps({"v": 2, "packages": rows}), encoding="utf-8")


# What a set of two packages holds before and after the update the reset tests
# interrupt: gizmo 1.4 replaces __init__.py, drops parts.py and the old
# subpackage, and adds new.py.
OLD_GIZMO = {"gizmo/__init__.py": "V = '1.0'\n", "gizmo/parts.py": "P = '1.0'\n", "gizmo/old/__init__.py": ""}
OLD_SET = {**OLD_GIZMO, "widget.py": "W = '1.0'\n"}
NEW_SET = {"gizmo/__init__.py": "V = '1.4'\n", "gizmo/new.py": "N = '1.4'\n", "widget.py": "W = '1.1'\n"}


class _ResetSet:
    """Two packages installed at their old releases, newer ones on the index, and a copy to start each try from."""

    def release_the_set(self, install):
        self.release("widget", "1.0", {"widget.py": OLD_SET["widget.py"]})
        install("widget")
        self.release("gizmo", "1.4", {"gizmo/__init__.py": NEW_SET["gizmo/__init__.py"], "gizmo/new.py": NEW_SET["gizmo/new.py"]})
        self.release("widget", "1.1", {"widget.py": NEW_SET["widget.py"]})

    def keep_as_found(self):
        self.found = self.scratch / "found"
        shutil.copytree(self.target, self.found)

    def back_as_found(self):
        shutil.rmtree(self.target)
        shutil.copytree(self.found, self.target)

    def which_set(self):
        """"old" or "new" when every file and record is the one release, else what's there.

        Copies left staged don't count, nor the empty file a reset can leave
        from the check that the folder can be written.
        """
        here = dict((path, (self.target / path).read_text()) for path in files_in(self.target) if not path.endswith(".part") and path != ".omip")
        versions = dict((name, record[0]) for name, record in records_in(self.target).items() if not name.endswith(".part"))
        if here == OLD_SET and versions == {"gizmo": "1.0", "widget": "1.0"}:
            return "old"
        if here == NEW_SET and versions == {"gizmo": "1.4", "widget": "1.1"} and not (self.target / "gizmo/old").exists():
            return "new"
        return (here, versions)

    def check_the_tries(self, outcomes):
        """Each try left the old set or the new one, both happened, and the last ran to the end."""
        self.assertGreater(len(outcomes), 6, outcomes)
        for k, (when, left) in enumerate(outcomes, 1):
            self.assertIn(left, ("old", "new"), "a reset at step %d left %r" % (k, left))
        self.assertIn(("reset", "old"), outcomes)
        self.assertIn(("reset", "new"), outcomes)
        self.assertEqual(outcomes[-1], ("done", "new"))


class Updates(_Releases, _ResetSet, Indexes):
    def setUp(self):
        super().setUp()
        spec = importlib.util.spec_from_file_location("omip_under_test", LIB / "omip.py")
        self.omip = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.omip)
        self.omip.INDEX = self.ours_url
        self.omip.UPSTREAM = self.upstream_url
        self.listed = {}
        self.needs = {}
        self.release("gizmo", "1.0", {"gizmo/__init__.py": "V = '1.0'\n", "gizmo/parts.py": "P = '1.0'\n"})
        self.install("gizmo")
        self.release("gizmo", "1.1", {"gizmo/__init__.py": "V = '1.1'\n", "gizmo/parts.py": "P = '1.1'\n"})
        self.release("gizmo", "1.2rc1", {"gizmo/__init__.py": "V = '1.2rc1'\n", "gizmo/parts.py": "P = '1.2rc1'\n"})
        self.release("gizmo", "1.3.dev2", {"gizmo/__init__.py": "V = '1.3.dev2'\n", "gizmo/parts.py": "P = '1.3.dev2'\n"})
        saved = sys.path[:]
        sys.path.insert(0, str(self.target))
        self.addCleanup(sys.path.__setitem__, slice(None), saved)

    def install(self, package):
        return self.quiet(self.omip.install, package, target=str(self.target), prompt=False)

    def firmware(self, packages):
        """A .frozen folder in the working folder holding a firmware_info, as a firmware build freezes one."""
        frozen = self.home / ".frozen"
        frozen.mkdir()
        (frozen / "firmware_info.py").write_text("PACKAGES = %r\n" % (packages,))
        cwd = os.getcwd()
        os.chdir(self.home)
        self.addCleanup(os.chdir, cwd)
        self.addCleanup(sys.modules.pop, "firmware_info", None)
        sys.path_importer_cache.pop(".frozen", None)
        self.addCleanup(sys.path_importer_cache.pop, ".frozen", None)

    def quiet(self, call, *args, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return call(*args, **kwargs)

    def text(self, path):
        return (self.target / path).read_text()

    def test_stock_satisfies_a_family_dependency_and_its_version_floor(self):
        self.release("omnipython-stock", "1.1", {"boarddev.py": "STOCK = True\n"})
        self.release("boarddev", "1.2", {"boarddev.py": "STOCK = False\n"})
        self.release("stock-client", "1.0", {"client.py": "import boarddev\n"}, needs=[("boarddev", "1.1")])
        self.install("omnipython-stock")
        self.assertTrue(self.install("stock-client"))
        self.assertEqual(self.text("boarddev.py"), "STOCK = True\n")
        self.assertNotIn("boarddev", self.omip.versions())
        self.release("stock-client", "1.1", {"client.py": "import boarddev\n"}, needs=[("boarddev", "1.2")])
        with self.assertRaisesRegex(OSError, "omnipython-stock 1.1 .* stands in for it"):
            self.install("stock-client")

    def test_old_stock_does_not_stand_in_for_the_top_level_web_server(self):
        self.release("omnipython-stock", "1.0", {"omnipython/webserver.py": "OLD = True\n"})
        self.release("omnipython-web", "2.0", {"httpserver.py": "NEW = True\n"})
        self.release("stock-client", "2.0", {"client.py": "import httpserver\n"}, deps=["omnipython-web"])
        self.assertTrue(self.install("omnipython-stock"))
        self.assertTrue(self.install("stock-client"))
        self.assertEqual(self.text("httpserver.py"), "NEW = True\n")
        self.release("omnipython-stock", "2.0", {"httpserver.py": "NEW = True\n"})
        self.assertTrue(self.install("omnipython-stock"))
        self.assertFalse((self.target / "omnipython/webserver.py").exists())

    def test_umbrella_upgrade_moves_the_server_and_cleans_up_the_legacy_module(self):
        self.release("omnipython-web", "1.0", {"omnipython/webserver.py": "OLD = True\n"})
        self.release("omnipython", "1.0", {"omnipython/__init__.py": ""}, deps=["omnipython-web"])
        self.assertTrue(self.install("omnipython"))
        self.assertEqual(self.text("omnipython/webserver.py"), "OLD = True\n")
        self.assertFalse((self.target / "httpserver.py").exists())

        server = "NEW = True\n"
        self.release("omnipython-web", "2.0", {"httpserver.py": server, "omnipython/ssdp.py": ""})
        self.release("omnipython", "2.0", {"omnipython/__init__.py": "", "httpserver.py": server}, deps=["omnipython-web"])
        with mock.patch.dict(sys.modules):
            # Other tests may have imported the checkout's copy of the package.
            sys.modules.pop("omnipython", None)
            changed = self.quiet(self.omip.update, "omnipython", target=str(self.target), prompt=False)
        self.assertIn(("omnipython", "1.0", "2.0", False), changed)
        self.assertFalse((self.target / "omnipython/webserver.py").exists())
        self.assertEqual(self.text("httpserver.py"), server)
        self.quiet(self.omip.uninstall, "omnipython-web", target=str(self.target))
        self.assertEqual(self.text("httpserver.py"), server)

    def test_011_upgrade_removes_boardweb_and_installs_httpserver(self):
        self.release("omnipython", "0.10.0", {
            "omnipython/__init__.py": "",
            "boardweb.py": "OLD = True\n",
        })
        self.assertTrue(self.install("omnipython"))
        self.assertTrue((self.target / "boardweb.py").is_file())
        self.release("omnipython", "0.11.0", {
            "omnipython/__init__.py": "",
            "httpserver.py": "NEW = True\n",
        })
        with mock.patch.dict(sys.modules):
            sys.modules.pop("omnipython", None)
            changed = self.quiet(self.omip.update, "omnipython", target=str(self.target), prompt=False)
        self.assertIn(("omnipython", "0.10.0", "0.11.0", False), changed)
        self.assertFalse((self.target / "boardweb.py").exists())
        self.assertEqual(self.text("httpserver.py"), "NEW = True\n")

    def test_umbrella_installs_httpserver_if_firmware_only_froze_the_initializer(self):
        self.firmware({"omnipython": "1.0"})
        frozen = self.home / ".frozen"
        (frozen / "omnipython").mkdir()
        (frozen / "omnipython/__init__.py").write_text("")
        sys.path.insert(0, ".frozen")
        self.release("omnipython", "2.0", {"omnipython/__init__.py": "", "httpserver.py": "NEW = True\n"})
        self.assertTrue(self.install("omnipython"))
        self.assertEqual(self.text("httpserver.py"), "NEW = True\n")
        self.assertFalse((self.target / "omnipython/__init__.py").exists())

        self.quiet(self.omip.uninstall, "omnipython", target=str(self.target))
        (frozen / "_omip_left_out.py").write_text("MODULES = ('httpserver',)\n")
        self.release("omnipython-web", "2.0", {"httpserver.py": "NEW = True\n", "omnipython/ssdp.py": ""})
        self.release("omnipython", "2.0", {"omnipython/__init__.py": "", "httpserver.py": "NEW = True\n"}, deps=["omnipython-web"])
        self.assertTrue(self.install("omnipython"))
        self.assertFalse((self.target / "httpserver.py").exists())

    def test_umbrella_upgrade_moves_legacy_alias_files_and_transfers_the_server(self):
        aliases = {
            "omnipython-core": ("omnipython/events.py", "omnipython/keys.py"),
            "omnipython-web": ("omnipython/ssdp.py", "httpserver.py"),
            "omnipython-mp4mux": ("omnipython/mp4mux/__init__.py",),
        }
        for name, paths in aliases.items():
            self.release(name, "1.0", dict.fromkeys(paths, "OLD = True\n"))
        self.release("omnipython", "1.0", {"omnipython/__init__.py": ""}, deps=list(aliases))
        self.assertTrue(self.install("omnipython"))
        self.release("omnipython", "2.0", {
            "omnipython/__init__.py": "",
            "backends.py": "",
            "httpserver.py": "NEW = True\n",
            "boardssdp.py": "",
            "inputevents.py": "",
            "keycodes.py": "",
            "avmp4mux.py": "",
            "orientation.py": "",
            "netsockets.py": "",
        })

        def board_next(iterator):
            # CircuitPython boards' next() takes no default.
            return next(iterator)

        with mock.patch.object(self.omip, "next", board_next, create=True):
            self.assertTrue(self.install("omnipython"))
        legacy = "omnipython.mp4mux"
        with mock.patch.dict(sys.modules):
            sys.modules.pop("omnipython", None)
            sys.modules.pop(legacy, None)
            with self.assertRaises(ModuleNotFoundError):
                __import__(legacy)
        for name, paths in aliases.items():
            for path in paths:
                if path != "httpserver.py":
                    self.assertFalse((self.target / path).exists(), path)
            self.quiet(self.omip.uninstall, name, target=str(self.target))
        self.assertEqual(self.text("httpserver.py"), "NEW = True\n")

    def test_update_only_prunes_empty_folders_of_stale_initializers_in_the_target(self):
        self.release("split", "1.0", {
            "gone/__init__.py": "",
            "gone/nested/__init__.mpy": "",
            "manual/__init__.py": "",
            "shared/__init__.mpy": "",
            "shared/payload.py": "shared\n",
            "data/obsolete.txt": "",
            "__init__.py": "",
        })
        self.release("other", "1.0", {"shared/payload.py": "shared\n"})
        self.assertTrue(self.install("split"))
        self.assertTrue(self.install("other"))
        (self.target / "manual/.settings").write_text("mine\n")
        outside = self.scratch / "library"
        outside.mkdir()
        (self.target / "escape").symlink_to(outside, target_is_directory=True)
        (outside / "nested").mkdir()
        (outside / "unrelated").mkdir()
        # Old records can name files that have already disappeared.
        with (self.target / ".omip-installed/split").open("a") as record:
            record.write(str(outside / "unrelated/__init__.py") + "\n")
            record.write(str(self.target / "escape/nested/__init__.py") + "\n")

        self.release("split", "2.0", {"split.py": ""})
        self.quiet(self.omip.update, "split", target=str(self.target), prompt=False)

        self.assertFalse((self.target / "gone").exists())
        self.assertEqual(self.text("manual/.settings"), "mine\n")
        self.assertEqual(self.text("shared/payload.py"), "shared\n")
        self.assertEqual(list((self.target / "data").iterdir()), [])
        self.assertTrue((outside / "nested").is_dir())
        self.assertTrue((outside / "unrelated").is_dir())

    def test_an_exact_pin_skips_a_matching_frozen_package_and_refuses_a_mismatch(self):
        self.firmware({"applibs.ui": "1.0"})
        sys.path.insert(0, ".frozen")
        self.release("applibs.ui", "1.0", {"applibs/ui/__init__.py": "V = 1\n"})
        self.release("applibs.ui", "2.0", {"applibs/ui/__init__.py": "V = 2\n"})
        folder = self.ours_dir / "package" / "py" / "gizmo"
        for version, pin in (("1.1", "1.0"), ("1.3.dev2", "2.0")):
            path = folder / (version + ".json")
            body = json.loads(path.read_text())
            path.write_text(json.dumps(dict(body, deps=[["applibs.ui", pin]])))
        (folder / "latest.json").write_text((folder / "1.3.dev2.json").read_text())
        listing = self.ours_dir / "index.json"
        index = json.loads(listing.read_text())
        next(row for row in index["packages"] if row["name"] == "gizmo")["pins"] = [["applibs.ui", "2.0"]]
        listing.write_text(json.dumps(index))
        self.assertTrue(self.install("gizmo@1.1"))
        self.assertFalse((self.target / "applibs").exists())
        self.assertIn(
            ("gizmo", "1.1", "1.3.dev2", "needs applibs.ui exactly at 2.0, and the firmware's is 1.0"),
            self.quiet(self.omip.outdated, pre=True, prompt=False),
        )
        with self.assertRaisesRegex(OSError, "needs applibs.ui exactly at 2.0. This firmware has applibs.ui 1.0 frozen in"):
            self.quiet(self.omip.update, "gizmo", pre=True, target=str(self.target), prompt=False)
        self.assertEqual(self.omip.versions()["gizmo"], "1.1")

    def test_an_update_names_the_apps_no_release_of_which_goes_with_the_new_library(self):
        def app(name, version):
            self.release(name, version, {name.replace("-", "_") + ".py": "V = '%s'\n" % version})
            folder = self.ours_dir / "package" / "py" / name
            for path in (folder / (version + ".json"), folder / "latest.json"):
                path.write_text(json.dumps(dict(json.loads(path.read_text()), deps=[["applibs.ui", version]])))

        self.release("applibs.ui", "1.0", {"applibs/ui/__init__.py": "V = 1\n"})
        self.release("bystander", "3.0", {"bystander.py": "V = 3\n"})
        self.install("bystander")
        for name in ("app-clock", "app-home", "app-gone"):
            app(name, "1.0")
            self.install(name)
        self.release("applibs.ui", "2.0", {"applibs/ui/__init__.py": "V = 2\n"})
        app("app-clock", "2.0")
        listing = self.ours_dir / "index.json"
        index = json.loads(listing.read_text())
        index["packages"] = [row for row in index["packages"] if row["name"] not in ("app-gone", "bystander")]
        for row in index["packages"]:
            if row["name"].startswith("app-"):
                row["pins"] = [["applibs.ui", row["version"]]]
        listing.write_text(json.dumps(index))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.omip.update("app-clock", target=str(self.target), prompt=False)
        self.assertEqual(self.omip.versions()["applibs.ui"], "2.0")
        stays = [line.split(":")[0] for line in out.getvalue().splitlines() if " stays at " in line]
        self.assertEqual(stays, ["app-gone stays at 1.0", "app-home stays at 1.0"])

    def test_a_frozen_copy_meets_a_pin_found_after_a_loose_dep_unless_files_would_land_beside_it(self):
        self.firmware({"applibs.ui": "1.0"})
        kit = self.home / ".frozen" / "uikit"
        kit.mkdir()
        (kit / "__init__.py").write_text("V = 1\n")
        sys.path.insert(0, ".frozen")
        self.release("applibs.ui", "1.0", {"uikit/__init__.py": "V = 1\n"})
        self.release("applibs.ui", "2.0", {"uikit/__init__.py": "V = 2\n"})
        write_package(self.ours_dir, "loose", {"loose.py": "L = 1\n"}, deps=[["applibs.ui", "latest"]])
        write_package(self.ours_dir, "exact", {"exact.py": "E = 1\n"}, deps=[["applibs.ui", "1.0"]])
        for name, deps in (("loose-first", ("loose", "exact")), ("exact-first", ("exact", "loose"))):
            with self.subTest(name):
                write_package(self.ours_dir, name, {}, deps=[[dep, "latest"] for dep in deps])
                self.assertTrue(self.install(name))
                self.assertFalse((self.target / "uikit").exists())
        # 2.0 adds a module the firmware lacks, which would land beside the frozen 1.0.
        self.release("applibs.ui", "2.0", {"uikit/__init__.py": "V = 2\n", "uikit_extra.py": "V = 2\n"})
        with self.assertRaisesRegex(OSError, "exact needs applibs.ui exactly at 1.0, but .* provides 2.0"):
            self.install("loose-first")
        self.assertFalse((self.target / "uikit_extra.py").exists())

    def test_conflicting_exact_pins_fail_before_any_files_land(self):
        write_package(self.ours_dir, "left", {"left.py": "LEFT = 1\n"}, deps=[["gizmo", "1.0"]])
        write_package(self.ours_dir, "right", {"right.py": "RIGHT = 1\n"}, deps=[["gizmo", "1.1"]])
        write_package(self.ours_dir, "both", {}, deps=[["left", "latest"], ["right", "latest"]])
        with self.assertRaisesRegex(OSError, "right needs gizmo exactly at 1.1, but left needs it at 1.0"):
            self.install("both")
        self.assertFalse((self.target / "left.py").exists())
        self.assertFalse((self.target / "right.py").exists())

    def test_a_pruned_exact_release_does_not_fall_back_to_latest(self):
        self.release("applibs.ui", "2.0", {"applibs/ui/__init__.py": "V = 2\n"})
        write_package(self.ours_dir, "app-old", {"old.py": "V = 1\n"}, deps=[["applibs.ui", "1.0"]])
        with self.assertRaisesRegex(OSError, "Package not found: applibs.ui 1.0"):
            self.install("app-old")
        self.assertFalse((self.target / "old.py").exists())
        self.assertFalse((self.target / "applibs").exists())

    def test_a_retained_final_uses_same_release_pins_to_find_update_peers(self):
        listing = self.ours_dir / "index.json"
        index = json.loads(listing.read_text())
        row = next(row for row in index["packages"] if row["name"] == "gizmo")
        row["pins"] = [["applibs.ui", row["version"]]]
        listing.write_text(json.dumps(index))
        found = self.omip._available(["gizmo"], False, ("app-home",))
        self.assertEqual(found["gizmo"][4], [("applibs.ui", "1.1")])

    def test_update_does_not_land_an_app_when_its_pinned_library_cannot_fit(self):
        self.release("widget", "1.0", {"widget.py": "W = 1\n"})
        self.install("widget")
        self.release("widget", "2.0", {"widget.py": "W = 2\n"})
        self.release("gizmo", "2.0", {"gizmo/__init__.py": "V = '2.0'\n"})
        folder = self.ours_dir / "package" / "py" / "gizmo"
        latest = folder / "latest.json"
        body = dict(json.loads(latest.read_text()), deps=[["widget", "2.0"]])
        latest.write_text(json.dumps(body))
        fetch = self.omip._fetch

        def no_room_for_widget(path, *args):
            if path == "widget.py":
                raise OSError(errno.ENOSPC)
            return fetch(path, *args)

        with mock.patch.object(self.omip, "_fetch", no_room_for_widget):
            with self.assertRaisesRegex(OSError, "required releases. Nothing was installed"):
                self.quiet(self.omip.update, "gizmo", target=str(self.target), prompt=False)
        self.assertEqual(self.omip.versions()["gizmo"], "1.0")
        self.assertEqual(self.omip.versions()["widget"], "1.0")
        self.assertEqual(self.text("widget.py"), "W = 1\n")

    def test_a_new_app_that_does_not_fit_is_skipped_but_an_installed_one_stops_the_set(self):
        def app(name, version):
            write_package(self.ours_dir, name, {"main.py": "V = '%s'\n" % version}, version=version)
            path = self.ours_dir / "package" / "py" / name / "latest.json"
            path.write_text(json.dumps(dict(json.loads(path.read_text()), target="apps/" + name)))

        def bundle(version):
            for name in ("app-small", "app-large"):
                app(name, version)
            write_package(self.ours_dir, "apps", {}, deps=[["app-small", version], ["app-large", version]], version=version)
            for name in ("apps", "app-small", "app-large"):
                folder = self.ours_dir / "package" / "py" / name
                shutil.copy(folder / "latest.json", folder / (version + ".json"))

        fetch = self.omip._fetch

        def no_room(path, short, base, folder, *args):
            if folder.endswith("app-large"):
                raise OSError(errno.ENOSPC)
            return fetch(path, short, base, folder, *args)

        small = self.target.parent / "apps" / "app-small" / "main.py"
        target = self.target.parent / "lib"
        target.mkdir(exist_ok=True)
        bundle("1.0")
        with mock.patch.object(self.omip, "_fetch", no_room):
            self.assertFalse(self.quiet(self.omip.install, "apps", target=str(target), prompt=False))
        self.assertEqual(small.read_text(), "V = '1.0'\n")
        self.assertTrue(self.quiet(self.omip.install, "apps", target=str(target), prompt=False))
        bundle("2.0")
        with mock.patch.object(self.omip, "_fetch", no_room), self.assertRaisesRegex(OSError, "Nothing was installed"):
            self.quiet(self.omip.install, "apps", target=str(target), prompt=False)
        self.assertEqual(small.read_text(), "V = '1.0'\n")

    def test_a_floor_only_a_pre_release_meets_requires_pre_true(self):
        self.release("widget", "1.0", {"widget.py": "W = 1\n"})
        self.release("widget", "2.0rc1", {"widget.py": "W = 2\n"})
        self.release("gizmo", "2.0", {"gizmo/__init__.py": "V = '2.0'\n"}, needs=[("widget", "2.0rc1")])
        with self.assertRaisesRegex(OSError, "gizmo 2.0 needs widget 2.0rc1 or newer.*pre=True"):
            self.quiet(self.omip.update, "gizmo", target=str(self.target), prompt=False)
        self.assertEqual(self.omip.versions()["gizmo"], "1.0")
        self.quiet(self.omip.update, "gizmo", pre=True, target=str(self.target), prompt=False)
        self.assertEqual(self.omip.versions()["gizmo"], "2.0")
        self.assertEqual(self.omip.versions()["widget"], "2.0rc1")

    def test_update_transfers_files_from_omnipython_to_a_family(self):
        shared = "screenkit/__init__.py"
        self.release("omnipython", "1.0", {shared: "V = 1\n", "obsolete.py": "V = 1\n"})
        self.install("omnipython")
        self.release("screenkit", "1.1", {shared: "V = 2\n"})
        self.release("omnipython", "1.1", {}, deps=["screenkit"])
        changed = self.quiet(self.omip.update, "omnipython", target=str(self.target), prompt=False)
        self.assertIn(("omnipython", "1.0", "1.1", False), changed)
        self.assertEqual(self.text(shared), "V = 2\n")
        self.assertFalse((self.target / "obsolete.py").exists())
        self.quiet(self.omip.uninstall, "omnipython", target=str(self.target))
        self.assertEqual(self.text(shared), "V = 2\n")
        self.quiet(self.omip.uninstall, "screenkit", target=str(self.target))
        self.assertFalse((self.target / shared).exists())

    def test_split_update_keeps_the_old_record_if_a_family_cannot_fit(self):
        shared = "displaydev/__init__.py"
        self.release("omnipython", "1.0", {shared: "V = 1\n", "obsolete.py": "V = 1\n"})
        self.install("omnipython")
        self.release("displaydev", "1.1", {shared: "V = 2\n"})
        self.release("omnipython", "1.1", {}, deps=["displaydev"])
        with mock.patch.object(self.omip, "_fetch", side_effect=OSError(errno.ENOSPC, "full")):
            with self.assertRaisesRegex(OSError, "Not everything fitted"):
                self.quiet(self.omip.update, "omnipython", target=str(self.target), prompt=False)
        self.assertEqual(self.omip.versions().get("omnipython"), "1.0")
        self.assertEqual(self.text(shared), "V = 1\n")
        self.assertTrue((self.target / "obsolete.py").exists())
        self.quiet(self.omip.update, "omnipython", target=str(self.target), prompt=False)
        self.assertEqual(self.text(shared), "V = 2\n")
        self.assertFalse((self.target / "obsolete.py").exists())

    def test_empty_package_records_its_version_and_checks_a_floor(self):
        self.release("omnipython", "1.1", {})
        self.release("client", "1.0", {"client.py": "V = 1\n"}, needs=[("omnipython", "1.1")])
        self.assertTrue(self.install("client"))
        self.assertEqual(self.omip.versions().get("omnipython"), "1.1")
        self.assertEqual(records_in(self.target)["omnipython"], ["1.1"])
        self.release("client", "1.1", {"client.py": "V = 2\n"}, needs=[("omnipython", "1.2")])
        with self.assertRaisesRegex(OSError, "needs omnipython 1.2"):
            self.install("client")
        self.assertEqual(self.text("client.py"), "V = 1\n")

    def test_finals_only_unless_pre_releases_are_asked_for(self):
        self.assertEqual(self.quiet(self.omip.outdated, prompt=False), [("gizmo", "1.0", "1.1", False)])
        self.assertEqual(self.quiet(self.omip.outdated, pre=True, prompt=False), [("gizmo", "1.0", "1.3.dev2", False)])

    def test_an_rc_counts_as_a_pre_release(self):
        self.release("rcpkg", "2.0", {"rcpkg.py": "V = 2\n"})
        self.install("rcpkg")
        self.release("rcpkg", "2.1rc1", {"rcpkg.py": "V = 21\n"})
        found = dict((p[0], p[2]) for p in self.quiet(self.omip.outdated, prompt=False))
        self.assertNotIn("rcpkg", found)
        found = dict((p[0], p[2]) for p in self.quiet(self.omip.outdated, pre=True, prompt=False))
        self.assertEqual(found["rcpkg"], "2.1rc1")

    def test_update_takes_the_newest_final_and_says_what_changed(self):
        changed = self.quiet(self.omip.update, "gizmo", target=str(self.target), prompt=False)
        self.assertEqual(changed, [("gizmo", "1.0", "1.1", False)])
        self.assertEqual(self.text("gizmo/__init__.py"), "V = '1.1'\n")
        self.assertEqual(records_in(self.target)["gizmo"][0], "1.1")
        self.assertEqual(self.quiet(self.omip.outdated, prompt=False), [])

    def test_update_with_pre_releases_takes_the_newest_of_all(self):
        changed = self.quiet(self.omip.update, "gizmo", pre=True, target=str(self.target), prompt=False)
        self.assertEqual(changed, [("gizmo", "1.0", "1.3.dev2", False)])
        self.assertEqual(self.text("gizmo/parts.py"), "P = '1.3.dev2'\n")

    def test_a_dropped_link_leaves_every_file_and_record_as_it_was(self):
        self.release("gizmo", "1.4", {"gizmo/__init__.py": "V = '1.4'\n", "gizmo/parts.py": "P = '1.4'\n"})
        # The second file never comes, as when Wi-Fi drops after the first.
        short = hashlib.sha256(b"P = '1.4'\n").hexdigest()[:8]
        os.remove(self.ours_dir / "file" / short[:2] / short)
        with self.assertRaisesRegex(OSError, "HTTP 404"):
            self.quiet(self.omip.update, "gizmo", target=str(self.target), prompt=False)
        self.assertEqual(self.text("gizmo/__init__.py"), "V = '1.0'\n")
        self.assertEqual(self.text("gizmo/parts.py"), "P = '1.0'\n")
        self.assertEqual(records_in(self.target)["gizmo"][0], "1.0")
        self.assertEqual(sorted(p.name for p in (self.target / "gizmo").iterdir()), ["__init__.py", "parts.py"])

    def test_copies_staged_before_a_reset_give_their_room_back(self):
        # A reset while staging skips any cleanup, so the staged copies stay
        # and hold the room the next run needs.
        stale = self.target / "gizmo" / "parts.py.part"
        stale.write_text("P = 'half'\n", encoding="utf-8")
        real_os = self.omip.os

        class Drive:
            def __getattr__(self, name):
                return getattr(real_os, name)

            def statvfs(self, path):
                free = 0 if stale.exists() else 1000
                return (1024, 1024, 2475, free, free, 0, 0, 0, 0, 255)

        self.omip.os = Drive()
        self.addCleanup(setattr, self.omip, "os", real_os)
        self.quiet(self.omip.update, "gizmo", target=str(self.target), prompt=False)
        self.assertEqual(self.text("gizmo/parts.py"), "P = '1.1'\n")
        self.assertEqual(sorted(p.name for p in (self.target / "gizmo").iterdir()), ["__init__.py", "parts.py"])

    def test_a_reset_at_any_step_of_the_swap_leaves_the_old_set_or_the_new(self):
        self.release("gizmo", "1.0", OLD_GIZMO)
        self.install("gizmo")
        self.release_the_set(self.install)
        self.keep_as_found()

        class Reset(BaseException):
            pass

        outcomes = []
        for k in range(1, 100):
            self.back_as_found()
            real_os = self.omip.os
            steps = [0]

            class Board:
                """The drive, which a reset stops at the k-th rename or removal and after."""

                def __getattr__(self, name):
                    return getattr(real_os, name)

                def step(self):
                    steps[0] += 1
                    if steps[0] >= k:
                        raise Reset()

                def rename(self, a, b):
                    self.step()
                    real_os.rename(a, b)

                def remove(self, path):
                    self.step()
                    real_os.remove(path)

                def rmdir(self, path):
                    self.step()
                    real_os.rmdir(path)

            self.omip.os = Board()
            try:
                self.quiet(self.omip.update, "gizmo", "widget", target=str(self.target), prompt=False)
                when = "done"
            except Reset:
                when = "reset"
            finally:
                self.omip.os = real_os
            # Starting again imports omip afresh, and the import finishes the job.
            spec = importlib.util.spec_from_file_location("omip_after_reset", LIB / "omip.py")
            again = importlib.util.module_from_spec(spec)
            self.quiet(spec.loader.exec_module, again)
            left = self.which_set()
            outcomes.append((when, left))
            if left == "old":
                # Copies a reset left staged don't stop the next update.
                again.INDEX = self.ours_url
                again.UPSTREAM = self.upstream_url
                self.quiet(again.update, "gizmo", "widget", target=str(self.target), prompt=False)
                self.assertEqual(self.which_set(), "new")
                self.assertEqual([p for p in files_in(self.target) if p.endswith(".part")], [])
            if when == "done":
                break
        self.check_the_tries(outcomes)
        self.assertFalse((self.target / ".omip-swap").exists())

    def test_update_finishes_a_swap_a_reset_stopped_before_it_reads_a_record(self):
        self.release_the_set(self.install)
        real_replace = self.omip._replace
        calls = [0]

        def stop_at_the_second(part, dest):
            calls[0] += 1
            if calls[0] == 3:
                raise KeyboardInterrupt()
            real_replace(part, dest)

        self.omip._replace = stop_at_the_second
        with self.assertRaises(KeyboardInterrupt):
            self.quiet(self.omip.update, "gizmo", "widget", target=str(self.target), prompt=False)
        self.omip._replace = real_replace
        self.assertTrue((self.target / ".omip-swap").exists())
        self.assertNotIn(self.which_set(), ("old", "new"))
        # Nothing newer is left to fetch once the job is finished.
        self.assertEqual(self.quiet(self.omip.update, "gizmo", "widget", target=str(self.target), prompt=False), [])
        self.assertEqual(self.which_set(), "new")

    def test_no_room_beside_the_old_copies_stops_it_before_a_download(self):
        real_os = self.omip.os

        class FullOs:
            def __getattr__(self, name):
                return getattr(real_os, name)

            def statvfs(self, path):
                return (1024, 1024, 2475, 0, 0, 0, 0, 0, 0, 255)

        self.omip.os = FullOs()
        self.addCleanup(setattr, self.omip, "os", real_os)
        asked = len(self.ours.requests)
        with self.assertRaisesRegex(OSError, "Not enough room in .*: the new copies download beside the 1 KB"):
            self.quiet(self.omip.update, "gizmo", target=str(self.target), prompt=False)
        self.assertFalse([r for r in self.ours.requests[asked:] if r.startswith("/file/")])
        self.assertEqual(self.text("gizmo/__init__.py"), "V = '1.0'\n")

    def test_a_package_it_needs_stays_off_pre_releases(self):
        self.release("widget", "1.0", {"widget.py": "W = '1.0'\n"})
        self.install("widget")
        self.release("widget", "2.0.dev1", {"widget.py": "W = '2.0.dev1'\n"})
        self.release("gizmo", "1.5", {"gizmo/__init__.py": "V = '1.5'\n", "gizmo/parts.py": "P = '1.5'\n"}, deps=["widget"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            changed = self.omip.update("gizmo", target=str(self.target), prompt=False)
        self.assertEqual(changed, [("gizmo", "1.0", "1.5", False)])
        self.assertIn("Keeping widget 1.0: 2.0.dev1 is a pre-release", out.getvalue())
        self.assertEqual(self.text("widget.py"), "W = '1.0'\n")
        changed = self.quiet(self.omip.update, "gizmo", pre=True, target=str(self.target), prompt=False)
        self.assertEqual(changed, [("widget", "1.0", "2.0.dev1", False)])

    def test_a_package_it_needs_comes_at_its_newest_final(self):
        # The index keeps a final beside the dev release its latest.json holds.
        self.release("widget", "1.0", {"widget.py": "W = '1.0'\n"})
        self.install("widget")
        self.release("widget", "1.1", {"widget.py": "W = '1.1'\n"})
        self.release("widget", "2.0.dev1", {"widget.py": "W = '2.0.dev1'\n"})
        self.release("sprocket", "0.9", {"sprocket.py": "S = '0.9'\n"})
        self.release("sprocket", "1.0.dev3", {"sprocket.py": "S = '1.0.dev3'\n"})
        self.release("gizmo", "1.5", {"gizmo/__init__.py": "V = '1.5'\n", "gizmo/parts.py": "P = '1.5'\n"}, deps=["widget", "sprocket"])
        changed = self.quiet(self.omip.update, "gizmo", target=str(self.target), prompt=False)
        self.assertEqual(changed, [("gizmo", "1.0", "1.5", False), ("sprocket", None, "0.9", False), ("widget", "1.0", "1.1", False)])
        self.assertEqual(self.text("widget.py"), "W = '1.1'\n")
        self.assertEqual(self.text("sprocket.py"), "S = '0.9'\n")
        changed = self.quiet(self.omip.update, "gizmo", pre=True, target=str(self.target), prompt=False)
        self.assertEqual(changed, [("sprocket", "0.9", "1.0.dev3", False), ("widget", "1.1", "2.0.dev1", False)])

    def test_several_at_once_in_one_go(self):
        self.release("widget", "1.0", {"widget.py": "W = '1.0'\n"})
        self.install("widget")
        self.release("widget", "1.1", {"widget.py": "W = '1.1'\n"})
        changed = self.quiet(self.omip.update, "widget", "gizmo", target=str(self.target), prompt=False)
        self.assertEqual(changed, [("gizmo", "1.0", "1.1", False), ("widget", "1.0", "1.1", False)])

    def test_an_imported_package_says_so(self):
        import gizmo  # noqa: F401  from the target, which is first on the path

        self.addCleanup(sys.modules.pop, "gizmo", None)
        changed = self.quiet(self.omip.update, "gizmo", target=str(self.target), prompt=False)
        self.assertEqual(changed, [("gizmo", "1.0", "1.1", True)])

    def test_a_frozen_package_is_listed_and_never_installed(self):
        self.firmware({"gizmo": "1.0"})
        sys.path.insert(0, ".frozen")
        self.assertEqual(self.quiet(self.omip.outdated, prompt=False), [("gizmo", "1.0", "1.1", True)])
        with self.assertRaisesRegex(OSError, "gizmo is frozen into this firmware.*comes with a firmware update"):
            self.quiet(self.omip.update, "gizmo", target=str(self.target), prompt=False)
        self.assertEqual(self.text("gizmo/__init__.py"), "V = '1.0'\n")

    def test_a_module_the_firmware_left_out_counts_as_frozen(self):
        self.firmware({})
        (self.home / ".frozen" / "_omip_left_out.py").write_text("MODULES = ('gizmo',)\n")
        self.addCleanup(sys.modules.pop, "_omip_left_out", None)
        sys.path.insert(0, ".frozen")
        self.assertEqual(self.quiet(self.omip.outdated, prompt=False), [("gizmo", "1.0", "1.1", True)])

    def test_a_release_that_needs_a_newer_frozen_copy_is_held_back(self):
        # gizmo 1.4 needs widget 2.0, and the firmware froze in widget 1.0.
        self.release("widget", "2.0", {"widget.py": "W = '2.0'\n"})
        self.release("gizmo", "1.4", {"gizmo/__init__.py": "V = '1.4'\n", "gizmo/parts.py": "P = '1.4'\n"}, needs=[("widget", "2.0")])
        self.firmware({"widget": "1.0"})
        sys.path.insert(0, ".frozen")
        why = "needs widget 2.0 or newer, and the firmware's is 1.0"
        self.assertEqual(self.quiet(self.omip.outdated, prompt=False), [("gizmo", "1.0", "1.4", why), ("widget", "1.0", "2.0", True)])
        with self.assertRaisesRegex(OSError, "gizmo 1.4 needs widget 2.0 or newer. This firmware has widget 1.0 frozen in"):
            self.quiet(self.omip.update, "gizmo", target=str(self.target), prompt=False)
        self.assertEqual(self.text("gizmo/__init__.py"), "V = '1.0'\n")
        self.assertEqual(records_in(self.target)["gizmo"][0], "1.0")

    def test_a_release_whose_needs_the_firmware_meets_is_offered(self):
        self.release("widget", "2.0", {"widget.py": "W = '2.0'\n"})
        self.release("gizmo", "1.4", {"gizmo/__init__.py": "V = '1.4'\n", "gizmo/parts.py": "P = '1.4'\n"}, needs=[("widget", "2.0")])
        self.firmware({"widget": "2.0"})
        sys.path.insert(0, ".frozen")
        self.assertEqual(self.quiet(self.omip.outdated, prompt=False), [("gizmo", "1.0", "1.4", False)])

    def test_update_uses_the_dependency_in_the_boot_folder(self):
        self.firmware({"widget": "1.0"})
        (self.home / ".frozen" / "widget.py").write_text("W = '1.0'\n")
        sys.path[:0] = ["", ".frozen"]
        self.release("widget", "1.1.dev1", {"widget.py": "W = '1.1.dev1'\n"})
        self.quiet(self.omip.install, "widget", target=str(self.home), prompt=False, force=True)
        self.release("widget", "1.1.dev2", {"widget.py": "W = '1.1.dev2'\n"})
        self.release("gizmo", "1.4.dev1", {"gizmo/__init__.py": "V = '1.4.dev1'\n"}, needs=[("widget", "1.1.dev2")])

        rows = self.quiet(self.omip.outdated, pre=True, prompt=False)
        self.assertTrue(rows[0][3], rows)
        with self.assertRaisesRegex(OSError, "widget 1.1.dev1"):
            self.quiet(self.omip.update, "gizmo", pre=True, prompt=False)

        self.quiet(self.omip.install, "widget", target=str(self.home), prompt=False, force=True)
        sys.path[:2] = [".frozen", ""]
        rows = self.quiet(self.omip.outdated, pre=True, prompt=False)
        self.assertIn("firmware's is 1.0", rows[0][3])
        with self.assertRaisesRegex(OSError, "This firmware has widget 1.0 frozen in"):
            self.quiet(self.omip.update, "gizmo", pre=True, prompt=False)

        sys.path[:2] = ["", ".frozen"]
        self.assertEqual(self.quiet(self.omip.outdated, pre=True, prompt=False), [("gizmo", "1.0", "1.4.dev1", False)])
        self.assertEqual(self.quiet(self.omip.update, "gizmo", pre=True, prompt=False), [("gizmo", "1.0", "1.4.dev1", False)])
        self.assertFalse((self.target / "widget.py").exists())

    def test_a_package_omip_didnt_install_isnt_updated(self):
        with self.assertRaisesRegex(OSError, "No record of nothing-here"):
            self.omip.update("nothing-here", target=str(self.target), prompt=False)

    def test_a_package_with_no_final_says_so(self):
        self.release("devonly", "0.1.dev1", {"devonly.py": "D = 1\n"})
        self.install("devonly")
        self.release("devonly", "0.1.dev2", {"devonly.py": "D = 2\n"})
        self.assertEqual(self.quiet(self.omip.outdated, prompt=False), [("gizmo", "1.0", "1.1", False)])
        with self.assertRaisesRegex(OSError, "No final release of devonly"):
            self.quiet(self.omip.update, "devonly", target=str(self.target), prompt=False)


MP_UPDATE = """
import sys
import omip
omip.INDEX = {index!r}
omip.UPSTREAM = {index!r}
sys.path.insert(0, {target!r})
for row in omip.outdated(prompt=False):
    if row[0] == "gizmo":
        print("OUTDATED", row)
for row in omip.outdated(pre=True, prompt=False):
    if row[0] == "gizmo":
        print("PRE", row)
print("CHANGED", omip.update("gizmo", target={target!r}, prompt=False))
"""


MP_RESET = """
import sys
sys.path.insert(0, {target!r})
import omip
omip.INDEX = {index!r}
omip.UPSTREAM = {index!r}
real_os = omip.os
steps = [0]


class Reset(BaseException):
    pass


class Board:
    def __getattr__(self, name):
        return getattr(real_os, name)

    def step(self):
        steps[0] += 1
        if steps[0] >= {k}:
            raise Reset()

    def rename(self, a, b):
        self.step()
        real_os.rename(a, b)

    def remove(self, path):
        self.step()
        real_os.remove(path)

    def rmdir(self, path):
        self.step()
        real_os.rmdir(path)


omip.os = Board()
try:
    omip.update("gizmo", "widget", target={target!r}, prompt=False)
    print("WHEN done")
except Reset:
    print("WHEN reset")
omip.os = real_os
# Starting again imports omip afresh, and the import finishes the job.
del sys.modules["omip"]
import omip
print("IMPORTED")
"""


MP_SHADOW = """
import sys
import omip
omip.INDEX = {index!r}
omip.UPSTREAM = {index!r}
sys.path.append({target!r})
omip.install("gizmo", target={target!r}, version="1.0", prompt=False)
omip.install("widget", target=".", force=True, prompt=False)
import widget
print("RUNS", widget.W)
print("OUTDATED", omip.outdated(pre=True, prompt=False))
print("CHANGED", omip.update("gizmo", pre=True, target={target!r}, prompt=False))
"""


class UpdatesMicroPythonRun(_Releases, _ResetSet, Indexes):
    def run_mp(self, script):
        interpreter = _mprun.need_micropython(self)
        env = dict(os.environ, MICROPYPATH="%s:.frozen" % self.home)
        env.pop("MICROPYINSPECT", None)
        result = subprocess.run([interpreter, "-c", script], cwd=str(self.home), env=env, capture_output=True, text=True, timeout=60)
        return result.stdout + result.stderr

    def test_outdated_and_update_on_micropython(self):
        self.listed = {}
        self.needs = {}
        self.release("gizmo", "1.0", {"gizmo/__init__.py": "V = '1.0'\n"})
        out = self.run_mp(
            "import omip\nprint('RESULT', omip.install('gizmo', index=%r, target=%r, prompt=False))\n"
            % (self.ours_url, str(self.target))
        )
        self.assertIn("RESULT True", out, out)
        self.release("widget", "0.9", {"widget.py": "W = '0.9'\n"})
        self.release("widget", "1.0.dev1", {"widget.py": "W = '1.0.dev1'\n"})
        self.release("gizmo", "1.1", {"gizmo/__init__.py": "V = '1.1'\n"}, deps=["widget"])
        self.release("gizmo", "1.2.dev1", {"gizmo/__init__.py": "V = '1.2.dev1'\n"}, deps=["widget"])
        out = self.run_mp(MP_UPDATE.format(index=self.ours_url, target=str(self.target)))
        self.assertIn("OUTDATED ('gizmo', '1.0', '1.1', False)", out, out)
        self.assertIn("PRE ('gizmo', '1.0', '1.2.dev1', False)", out, out)
        self.assertIn("CHANGED [('gizmo', '1.0', '1.1', False), ('widget', None, '0.9', False)]", out, out)
        self.assertEqual((self.target / "gizmo" / "__init__.py").read_text(), "V = '1.1'\n")
        self.assertEqual((self.target / "widget.py").read_text(), "W = '0.9'\n")

    def test_update_uses_the_dependency_in_the_boot_folder(self):
        self.listed = {}
        self.needs = {}
        self.release("gizmo", "1.0", {"gizmo.py": "V = '1.0'\n"})
        self.release("gizmo", "1.1.dev1", {"gizmo.py": "V = '1.1.dev1'\n"}, needs=[("widget", "1.1.dev2")])
        self.release("widget", "1.1.dev2", {"widget.py": "W = '1.1.dev2'\n"})
        # Unix reserves .frozen for its own frozen modules. Use a ROMFS path
        # backed by a directory so the frozen version and module are both real.
        rom = self.home / "rom"
        rom.mkdir()
        (rom / "firmware_info.py").write_text("PACKAGES = {'widget': '1.0'}\n")
        (rom / "widget.py").write_text("W = '1.0'\n")
        setup = "import sys, omip\nomip._ROMFS = (%r,)\nsys.path.append(%r)\n" % (str(rom), str(rom))
        out = self.run_mp(setup + MP_SHADOW.format(index=self.ours_url, target=str(self.target)))
        self.assertIn("RUNS 1.1.dev2", out, out)
        self.assertIn("OUTDATED [('gizmo', '1.0', '1.1.dev1', False)]", out, out)
        self.assertIn("CHANGED [('gizmo', '1.0', '1.1.dev1', False)]", out, out)
        self.assertFalse((self.target / "widget.py").exists())


    def test_a_reset_at_any_step_of_the_swap_on_micropython(self):
        self.listed = {}
        self.needs = {}

        def install(name):
            out = self.run_mp(
                "import omip\nprint('RESULT', omip.install(%r, index=%r, target=%r, prompt=False))\n"
                % (name, self.ours_url, str(self.target))
            )
            self.assertIn("RESULT True", out, out)

        self.release("gizmo", "1.0", OLD_GIZMO)
        install("gizmo")
        self.release_the_set(install)
        self.keep_as_found()
        outcomes = []
        for k in range(1, 100):
            self.back_as_found()
            out = self.run_mp(MP_RESET.format(index=self.ours_url, target=str(self.target), k=k))
            self.assertIn("IMPORTED", out, out)
            when = "done" if "WHEN done" in out else "reset"
            left = self.which_set()
            outcomes.append((when, left))
            if when == "done":
                break
        self.check_the_tries(outcomes)
        self.assertFalse((self.target / ".omip-swap").exists())


if __name__ == "__main__":
    unittest.main()
