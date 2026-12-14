# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Build and mount the stock library image on unix MicroPython."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from _mprun import need_micropython, run

ROOT = Path(__file__).resolve().parent.parent


class StockRomfsOnMicroPython(unittest.TestCase):
    def test_image_imports_and_install_skips(self):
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
                "omnipython-stock", "omnipython", "omnipython-core", "omnipython-web",
                "displaydev", "audiodev", "appdev", "multimer", "boarddev", "omip",
            )
        }
        for name in ("palettes", "pdwidgets"):
            versions[name] = (ROOT / "packages" / name / "VERSION").read_text().strip()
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
            target = out / "lib"
            script = f"""
import os
import sys
import vfs

with open({str(image)!r}, "rb") as f:
    vfs.mount(vfs.VfsRom(f.read()), "/rom")
sys.path[:] = [".frozen", "/rom", "/rom/lib", {str(target)!r}]
import omnipython, displaydev, audiodev, appdev, multimer, boarddev, omip
import palettes, pdwidgets, pygraphics
from omnipython import events, webserver
for mod in (omnipython, displaydev, audiodev, appdev, multimer, boarddev,
            omip, palettes, pdwidgets, pygraphics, events, webserver):
    assert mod.__file__.startswith("/rom/lib/"), mod.__file__
expected = {versions!r}
versions = omip.versions()
for name in expected:
    assert versions.get(name) == expected[name], (name, versions)
def unexpected(*args, **kwargs):
    raise AssertionError("install contacted the index")
omip._read_json = unexpected
omip.connect = unexpected
for name in ("omnipython", "appdev", "displaydev", "pdwidgets", "pygraphics"):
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
print("ROMFS imports, versions and install verified")
"""
            result = run([mp, "-c", script], timeout=30, env={"MICROPYPATH": ""})
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("ROMFS imports, versions and install verified", result.stdout)
