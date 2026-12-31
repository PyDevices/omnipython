# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Build and mount the stock library image on unix MicroPython."""

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tools import libbuild

from _mprun import need_micropython, run

ROOT = Path(__file__).resolve().parent.parent


class StockRomfsOnMicroPython(unittest.TestCase):
    def assert_complete_index_packages(self, out, records):
        """Check every ROMFS record against the manifests used to publish the index."""
        lock = libbuild.read_lock(ROOT)
        local = libbuild.local_names(ROOT, lock)
        library = libbuild.DEFAULT_LIBRARY_NAME
        version = (ROOT / "VERSION").read_text().strip()
        tree = libbuild.Tree(out / "library")
        tree.path.mkdir()
        libbuild.assemble_repo_packages(ROOT, lock, version, tree, library, local)
        libbuild.assemble_drivers(ROOT, libbuild.read_drivers(ROOT), tree, library, local)
        for name in set(records) & lock.pinned.keys():
            pin = lock.pinned[name]
            checkout = libbuild.fetch(pin, ROOT / "build" / "lib-sources")
            libbuild.assemble_pinned(pin, checkout, tree, library, local)

        for name, (record_version, paths) in records.items():
            with self.subTest(package=name):
                self.assertIn(name, tree.packages)
                manifest = libbuild.read_manifest(library, tree.path, name, None)
                self.assertEqual(record_version, manifest._metadata[0]["version"])
                self.assertEqual(set(paths), {str(Path(item.target_path).with_suffix(".mpy")) for item in manifest.files})
                deps = set(libbuild.index_dependencies(tree, name, manifest))
                for dep in deps - records.keys():
                    # The portable image leaves native-only dependencies for omip.
                    self.assertIn(dep, lock.pinned)
                    self.assertTrue(lock.pinned[dep].native, (name, dep))

    def test_image_has_complete_packages_and_omip_uses_them(self):
        mp = need_micropython(self)
        if not (importlib.util.find_spec("mpremote") and (os.getenv("MPY_CROSS") or shutil.which("mpy-cross"))):
            message = "stock-romfs needs mpremote and mpy-cross"
            if os.getenv("OMNIPYTHON_REQUIRE_MICROPYTHON") == "1":
                self.fail(message)
            self.skipTest(message)
        version = (ROOT / "VERSION").read_text().strip()
        versions = {
            name: version
            for name in (
                "omnipython",
                "displaydev", "audiodev", "appdev", "multimer", "boarddev", "omip", "endpointkit",
            )
        }
        versions["palettes"] = (ROOT / "packages" / "palettes" / "VERSION").read_text().strip()
        versions["pygraphics"] = json.loads((ROOT / "lib-lock.json").read_text())["pinned"]["pygraphics"]["ref"][1:]

        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            command = [sys.executable, str(ROOT / "tools/libbuild.py"), "stock-romfs"]
            for dest in (out / "first", out / "second"):
                result = subprocess.run(
                    command + ["--out", str(dest)], capture_output=True, text=True, timeout=120,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            name = f"omnipython-stock-{version}-mpy6.romfs"
            image = out / "first" / name
            self.assertEqual(image.read_bytes(), (out / "second" / name).read_bytes())
            self.assertLessEqual(image.stat().st_size, 512 * 1024)

            from mpremote.romfs import make_romfs

            # Firmware can use ROMFS without the stock image's marker.
            firmware = out / "firmware"
            records = firmware / "lib" / ".omip-installed"
            records.mkdir(parents=True)
            (records / "appdev").write_text("1.0\n")
            firmware_image = out / "firmware.romfs"
            with contextlib.redirect_stdout(io.StringIO()):
                firmware_image.write_bytes(make_romfs(str(firmware), mpy_cross=False))
            target = out / "lib"
            script = f"""
import json
import os
import sys
import vfs

with open({str(image)!r}, "rb") as f:
    vfs.mount(vfs.VfsRom(f.read()), "/rom")
sys.path[:] = ["", ".frozen", "/rom", "/rom/lib", {str(target)!r}]
import omnipython, omip
from audiodev import auto, bytequeue, emulated_audio, endpoints, pump
from displaydev import auto as display_auto, endpoints as display_endpoints
import appdev, palettes, pygraphics
import avmp4mux, backends, boardssdp, httpserver, inputevents, keycodes, netsockets, orientation
for mod in (omnipython, omip, auto, bytequeue, emulated_audio, endpoints, pump,
            display_auto, display_endpoints, avmp4mux, backends, boardssdp, httpserver,
            inputevents, keycodes, netsockets, orientation):
    assert mod.__file__.startswith("/rom/lib/"), mod.__file__
assert dir(omnipython) == ["__class__", "__name__", "__dict__", "__file__", "__path__", "__version__"]
assert omnipython.__version__ == {version!r}
expected = {versions!r}
versions = omip.versions()
for name in expected:
    assert versions.get(name) == expected[name], (name, versions)
assert "omnipython-stock" not in versions
# Left out for room: these install from the index, so the image must not claim them.
for name in ("pdwidgets", "ch422g", "ili9341"):
    assert name not in versions, name
    assert omip._romfs_copy(name, None, {str(target)!r}) is None, name
records = {{}}
for name in versions:
    with open("/rom/lib/.omip-installed/" + name) as f:
        version = f.readline().strip()
        paths = f.read().split()
    for path in paths:
        os.stat("/rom/lib/" + path)
    records[name] = (version, paths)
print("RECORDS", json.dumps(records))

def unexpected(*args, **kwargs):
    raise AssertionError("install contacted the index")
omip._read_json = unexpected
omip.connect = unexpected
for name in ("omnipython", "appdev", "audiodev", "displaydev", "pygraphics"):
    assert omip.install(name)
assert "lib" not in os.listdir({str(out)!r})
sys.path.remove({str(target)!r})
sys.path.insert(1, {str(target)!r})
assert omip._romfs_copy("appdev", None, {str(target)!r}) is None
sys.path.remove({str(target)!r})
sys.path.append({str(target)!r})

# A board installer can require the image's copy without looking up the family.
def board_index(url):
    assert "/romfs-test-board/" in url, url
    return {{"version": "1.0.0", "deps": [["appdev", expected["appdev"]]]}}
omip._read_json = board_index
omip.connect = lambda prompt: True
assert omip.install("romfs-test-board", index="https://example.invalid")
assert os.listdir({str(target)!r} + "/.omip-installed") == ["romfs-test-board"]
def check_update(message):
    try:
        omip.update("appdev", target={str(target)!r})
    except OSError as exc:
        assert message in str(exc), str(exc)
    else:
        raise AssertionError("update accepted a ROMFS package")

check_update("Deploy a newer ROMFS image")
omip._available = lambda names, pre: {{
    "appdev": ("99.0", None, "99.0", (), ()),
    "romfs-test-board": ("2.0", None, "2.0", [("appdev", "99.0")], ()),
}}
assert omip.outdated() == [
    ("appdev", expected["appdev"], "99.0", True),
    ("romfs-test-board", "1.0.0", "2.0",
     "needs appdev 99.0 or newer, and the stock ROMFS image's is " + expected["appdev"]),
]
assert omip._held((), omip._what_runs(), [("appdev", "99.0")]) == (
    "needs appdev exactly at 99.0, and the stock ROMFS image's is " + expected["appdev"]
)

vfs.umount("/rom")
with open({str(firmware_image)!r}, "rb") as f:
    vfs.mount(vfs.VfsRom(f.read()), "/rom")
check_update("comes with a firmware update")
assert omip.outdated() == [
    ("appdev", "1.0", "99.0", True),
    ("romfs-test-board", "1.0.0", "2.0", "needs appdev 99.0 or newer, and the firmware's is 1.0"),
]
print("ROMFS imports, versions, install and update verified")
"""
            result = run([mp, "-c", script], timeout=30, env={"MICROPYPATH": ""})
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("ROMFS imports, versions, install and update verified", result.stdout)
            records = next(line.partition(" ")[2] for line in result.stdout.splitlines() if line.startswith("RECORDS "))
            self.assert_complete_index_packages(out, json.loads(records))
