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
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import unittest

import _mprun
from test_omip import CP_CHANNELS, LIB, MPY_CHANNEL, Indexes, records_in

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


class Updates(_Releases, Indexes):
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


class UpdatesMicroPythonRun(_Releases, Indexes):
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


if __name__ == "__main__":
    unittest.main()
