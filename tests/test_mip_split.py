# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""mip-split.toml names only modules and packages that exist.

The MIP index sync refuses a release whose mip-split.toml names a module
that isn't on disk, and it only runs after the tag exists (v0.6.0 failed
that way, #103). This catches it in the pull request instead.

It also keeps the list of top-level packages (midiports and the usb-*
directories) complete: a directory with a manifest.py that the file doesn't
name would never reach the index, and nothing would say so until a board
tried to install it by name (#226).
"""

import json
import pathlib
import re
import tomllib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def package_dir(name):
    """A package's folder: packages/<name>, or packages/usb/<name> for the usb group."""
    for candidate in (ROOT / "packages" / name, ROOT / "packages" / "usb" / name):
        if candidate.is_dir():
            return candidate
    return ROOT / name


def load_split():
    return tomllib.loads((ROOT / "mip-split.toml").read_text(encoding="utf-8"))


def lib_sections(split):
    return {package: section for package, section in split.items() if not section.get("top-level")}


def top_level_sections(split):
    return {package: section for package, section in split.items() if section.get("top-level")}


class TestMipSplit(unittest.TestCase):
    def test_host_only_names_exist(self):
        split = load_split()
        for package, section in lib_sections(split).items():
            package_dir = ROOT / "lib" / package
            with self.subTest(package=package):
                self.assertTrue(package_dir.is_dir(), f"lib/{package} does not exist")
                missing = sorted(
                    name for name in section.get("host-only", ()) if not (package_dir / f"{name}.py").is_file()
                )
                self.assertEqual(missing, [], f"[{package}] host-only names modules that don't exist")


class TestTopLevelPackages(unittest.TestCase):
    def test_every_section_is_a_directory_with_a_manifest_and_no_other_keys(self):
        for package, section in top_level_sections(load_split()).items():
            with self.subTest(package=package):
                self.assertEqual(
                    set(section) - {"pypi-desktop", "host-only", "index-deps"},
                    {"top-level"},
                    "only top-level, pypi-desktop, host-only, and index-deps belong here; manifest.py says the rest",
                )
                self.assertTrue((package_dir(package) / "manifest.py").is_file(), f"{package}/manifest.py")
                self.assertFalse((ROOT / "lib" / package).exists(), f"lib/{package} would be ambiguous")

    def test_gamekit_goes_in_the_desktop_wheel_and_its_stand_ins_do_not(self):
        sections = top_level_sections(load_split())
        self.assertTrue(sections["gamekit"].get("pypi-desktop"))
        self.assertFalse(sections["gamekit-compat"].get("pypi-desktop"))

    def test_a_package_for_the_desktop_wheel_lists_its_files(self):
        for package, section in top_level_sections(load_split()).items():
            if section.get("pypi-desktop"):
                with self.subTest(package=package):
                    self.assertTrue((package_dir(package) / "package.json").is_file(), f"{package}/package.json")

    def test_every_module_reaches_the_index(self):
        # package.json (a github: install) lists every module of the package.
        # The index publishes the ones its manifest.py freezes, as the package,
        # and the host-only ones as <name>-desktop; a module in neither would
        # be missing from every install from the index.
        own = "github:PyDevices/omnipython/"
        for package, section in top_level_sections(load_split()).items():
            folder = package_dir(package)
            listing = folder / "package.json"
            if not listing.is_file():
                continue
            manifest = (folder / "manifest.py").read_text(encoding="utf-8")
            if "files=" not in manifest:
                continue  # package("name") ships the whole folder
            shipped = set()
            for name, files in re.findall(r'package\(\s*"([^"]+)"\s*,\s*files=\(([^)]*)\)', manifest):
                shipped.update(f"{name}/{f}" for f in re.findall(r'"([^"]+)"', files))
            shipped.update(re.findall(r'^\s*module\(\s*"([^"]+)"', manifest, re.MULTILINE))
            shipped.update(f"{package}/{module}.py" for module in section.get("host-only", ()))
            # The index installs a required lib/ module as its own package.
            shipped.update(
                f"{name}.py" for name in re.findall(r'^\s*require\(\s*"([^"]+)"', manifest, re.MULTILINE)
                if (ROOT / "lib" / f"{name}.py").is_file()
            )
            # The desktop wheel borrows this file. The index already ships it as pygame in gamekit-compat.
            borrowed = ("gamekit/_pygame_standin.py", own + "packages/gamekit-compat/pygame/__init__.py")
            listed = {
                path for path, url in json.loads(listing.read_text(encoding="utf-8"))["urls"]
                if url.startswith(own) and not (package == "gamekit" and (path, url) == borrowed)
            }
            with self.subTest(package=package):
                self.assertEqual(sorted(listed - shipped), [], "in package.json but in neither manifest.py nor host-only")

    def test_every_package_directory_is_listed(self):
        listed = set(top_level_sections(load_split()))
        manifests = [*ROOT.glob("packages/*/manifest.py"), *ROOT.glob("packages/usb/*/manifest.py")]
        on_disk = {
            path.parent.name for path in manifests
            if (path.parent / "package.json").is_file() or (path.parent / "VERSION").is_file()
        }
        self.assertEqual(
            sorted(on_disk - listed),
            [],
            "these standalone package manifests are missing from mip-split.toml, "
            "so mip.install(<name>, index=...) can't find them",
        )
        self.assertEqual(sorted(listed - on_disk), [])

    def test_every_require_of_a_sibling_names_a_listed_package(self):
        listed = set(top_level_sections(load_split()))
        # A package backed by lib/ has a manifest and no standalone installer.
        listed.update(
            path.parent.name for path in ROOT.glob("packages/*/manifest.py")
            if not (path.parent / "package.json").is_file()
        )
        for package in sorted(top_level_sections(load_split())):
            manifest = (package_dir(package) / "manifest.py").read_text(encoding="utf-8")
            for required in re.findall(r'^\s*require\(\s*["\']([^"\']+)["\']', manifest, re.MULTILINE):
                if (package_dir(required) / "manifest.py").is_file():
                    with self.subTest(package=package, requires=required):
                        self.assertIn(required, listed)

    def test_each_release_stamped_manifest_has_the_checkout_version(self):
        manifests = [*ROOT.glob("packages/*/manifest.py"), *ROOT.glob("packages/usb/*/manifest.py")]
        for path in sorted(manifests):
            if (path.parent / "VERSION").is_file():
                continue
            with self.subTest(package=path.parent.name):
                versions = re.findall(r'^\s*version\s*=\s*"([^"]*)"', path.read_text(encoding="utf-8"), re.MULTILINE)
                self.assertEqual(versions, ["0.0.0"])


if __name__ == "__main__":
    unittest.main()
