#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Build the OmniPython package library: a mip index, and a tree firmware builds require() from.

From the repository root:

    python tools/libbuild.py build --out build/lib
    python -m http.server -d build/lib/index 8000
    python tools/libbuild.py compare build/lib/index https://lib.omnipython.org

``build`` assembles the published packages declared in ``packages/``, the
umbrella packages, boards, drivers and the packages pinned in ``lib-lock.json``.
Each gets a directory in ``<out>/library`` with a ``manifest.py`` beside its
sources. A firmware manifest uses it with::

    add_library("omnipython-lib", "<out>/library")
    require("omnipython", library="omnipython-lib")

It then compiles that tree into ``<out>/index``, the layout ``mip`` reads:
``package/<mpy version>/<name>/latest.json``, ``package/py/<name>/...`` and the
files under ``file/<hash[:2]>/<hash>``, with ``.mpy`` and ``.py`` for each.
Given CircuitPython's mpy-cross for a major (``--cp-mpy-cross``), it also
writes ``package/<major>.x/...``, compiled for CircuitPython, whose ``.mpy``
files MicroPython can't read and the other way round.

``build --tree-only`` stops after the tree, which needs no ``mpy-cross``:
that is what a firmware build asks for.

``stock-romfs`` builds a release image for stock MicroPython with ``mpremote``'s
ROMFS writer. It compiles the libraries with the same mpy-cross as the index.

``compare`` checks a built index against another one, file hash by file
hash, for every package in the built one.

Needs only the Python standard library, ``git`` (to fetch the pinned
sources) and ``mpy-cross`` (``pip install mpy-cross``, or a path in
``--mpy-cross``).
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent

LOCKFILE = "lib-lock.json"
MIP_SPLIT_FILE = "mip-split.toml"
DEFAULT_LIBRARY_NAME = "omnipython-lib"
AUTHOR = "Brad Barnett"

#: The two packages of this repository that also exist on PyPI under the
#: same name. Every other package says nothing about PyPI.
PYPI_DISTRIBUTIONS = frozenset({"omnipython", "omnipython-desktop"})

#: Every key a mip-split.toml section may use. An unknown key fails the
#: build, so a misspelt ``host-only`` can't quietly put desktop code on a board.
MIP_SPLIT_KEYS = frozenset({"host-only", "pypi-extras", "pypi-desktop", "top-level", "index-deps"})

#: The umbrella initializer and the top-level modules it owns directly.
UMBRELLA_FILE = "omnipython/__init__.py"
UMBRELLA_MODULES = (
    "avmp4mux.py", "backends.py", "boardssdp.py", "httpserver.py", "inputevents.py",
    "keycodes.py", "netsockets.py", "orientation.py",
)
UMBRELLA_DEPS = ("multimer", "boarddev")
# These names keep selective firmware manifests and remain installable on the
# index. Only omnipython publishes their files.
UMBRELLA_ALIASES = frozenset({"omnipython-core", "omnipython-mp4mux", "omnipython-web"})

#: The desktop package ships utils/ plus this board config, whole.
DESKTOP_BOARD_DIR = "board_configs/desktop"

#: Board configs: every folder under here holding a manifest.py is a board
#: package named by the folder, except under these. CircuitPython's configs
#: have no manifest.py: `assemble_cp_configs` publishes them as `cp-<folder>`.
BOARD_ROOT = "board_configs"
BOARD_SKIP = frozenset({"cp"})
#: What a CircuitPython config's package is named on the index, before its folder's name.
CP_PREFIX = "cp-"
#: The desktop board config ships inside omnipython-desktop; its board package
#: brings that, and its manifest.py is the firmware freeze manifest.
DESKTOP_BOARD_PACKAGE = "desktop"

#: Drivers: one package per table in this file.
DRIVERS_DIR = "drivers"
DRIVERS_FILE = "drivers/drivers.toml"
DRIVER_KEYS = frozenset({"version", "description", "modules", "requires", "index-deps", "native"})

#: Packages OmniPython once carried copies of and now leaves to micropython-lib.
#: A board that imports one must require it, so a firmware build freezes it.
MOVED_UPSTREAM = frozenset({"sdcard", "bmi270"})

#: A board's tested record, beside its manifest.py.
TESTED_FILE = "tested.json"
TESTED_KEYS = frozenset({"hardware", "firmware", "date", "smoke", "checks", "skipped", "tool"})

#: Where the untested index lives, under the main one.
UNTESTED_DIR = "untested"

#: The PyScript filesystem table the index carries (with --base-url): the
#: desktop stack, fetched from the index instead of from GitHub.
PYSCRIPT_TOML = "omnipython-desktop.toml"
PYSCRIPT_PACKAGES = ("desktop", "bledev")

#: micropython-lib's own library folders, searched for a require() this
#: library can't satisfy when --upstream-lib is given.
UPSTREAM_LIBRARY_DIRS = ("micropython", "python-stdlib", "python-ecosys")

INDEX_JSON_VERSION = 2
PACKAGE_JSON_VERSION = 1


class BuildError(Exception):
    """A packaging mistake, reported in the source's own terms."""


# ---------------------------------------------------------------------------
# The lockfile


@dataclass(frozen=True)
class Pinned:
    """A package built from another repository at a released tag."""

    name: str
    repository: str
    ref: str
    description: str
    pypi: str | None
    # A repository whose lib/ holds several packages: each folder of that lib/
    # with an __init__.py is published as a package of its own, under its
    # import name, and this one requires them all. The lockfile says only
    # "bundle"; the folders and their requires are read from the pinned source
    # (bundle_members), so a folder added there is published with no edit here.
    bundle: bool = False
    # What the bundle takes from Adafruit's bundle on CircuitPython: the same
    # key a package of this repository carries in ``repo``.
    circuitpython: tuple[str, ...] = ()
    # A bundle's folder of apps: each subfolder with an app.json and a
    # package.json is published as ``app-<name>``, and all of them as ``apps``
    # (assemble_apps).
    apps: str | None = None
    # A package that is only a native module, with no Python: the folder of
    # the repository whose package.json says what its release carries
    # (``native_release``) and what it stands in for.
    native: str | None = None
    # Publish the other native modules beside this folder from the same tag.
    native_siblings: bool = False
    # Other packages on the index this one's JSON lists under deps, as pygraphics
    # lists pngio, which its native module saves and loads PNG files through.
    deps: tuple[str, ...] = ()

    requirements: dict = field(default_factory=dict)
    member_requirements: dict[str, dict] = field(default_factory=dict)
    app_requirements: dict = field(default_factory=dict)

    @property
    def version(self) -> str:
        # A repository that releases several packages tags each ``<name>-vX.Y.Z``.
        ref = self.ref.removeprefix(f"{self.name}-")
        return ref[1:] if ref.startswith("v") else ref


@dataclass(frozen=True)
class Lock:
    repo: dict[str, dict]
    pinned: dict[str, Pinned]


def _native_folder(name: str, folder, bundle: bool) -> str | None:
    if folder is None:
        return None
    if bundle or not isinstance(folder, str) or folder.startswith("/") or ".." in folder.split("/"):
        raise BuildError(f"{LOCKFILE} pinned.{name}.native is the repository's folder holding the package.json of a native module, not {folder!r}")
    return folder.strip("/")


def _lock_deps(name: str, deps, bundle: bool) -> tuple[str, ...]:
    if not isinstance(deps, list) or not all(isinstance(d, str) and d for d in deps) or (deps and bundle):
        raise BuildError(f"{LOCKFILE} pinned.{name}.deps is a list of package names, for a package that isn't a bundle, not {deps!r}")
    return tuple(deps)


def _requirements(body: dict, where: str) -> dict:
    """Read the optional firmware and executable heap requirements."""
    requires = body.get("requires", [])
    if not isinstance(requires, list) or any(
        not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?", name)
        for name in requires
    ):
        raise BuildError(f"{where}: requires must be a list of module or module.attribute names")
    heap = body.get("exec_heap")
    if "exec_heap" in body and (type(heap) is not int or heap <= 0):
        raise BuildError(f"{where}: exec_heap must be a positive byte count")
    result = {}
    if requires:
        result["requires"] = requires
    if heap:
        result["exec_heap"] = heap
    return result


def _package_requirements(source: Path) -> dict:
    path = source / "package.json"
    return _requirements(json.loads(path.read_text(encoding="utf-8")), str(path)) if path.is_file() else {}


def read_lock(root: Path) -> Lock:
    path = root / LOCKFILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise BuildError(f"{path} is missing") from None
    except json.JSONDecodeError as exc:
        raise BuildError(f"{path} is not valid JSON: {exc}") from None
    unknown = sorted(set(data) - {"repo", "pinned"})
    if unknown:
        raise BuildError(f"{LOCKFILE} has unknown keys: {', '.join(unknown)}")
    repo = data.get("repo", {})
    for name, entry in repo.items():
        if not entry.get("description"):
            raise BuildError(f"{LOCKFILE} repo.{name} has no description")
    pinned = {}
    for name, entry in data.get("pinned", {}).items():
        extra = sorted(set(entry) - {"repository", "ref", "description", "pypi", "bundle", "circuitpython", "apps", "native", "native_siblings", "deps", "requires", "exec_heap",
                                      "member_requirements", "app_requirements"})
        if extra:
            raise BuildError(f"{LOCKFILE} pinned.{name} has unknown keys: {', '.join(extra)}")
        for key in ("repository", "ref", "description"):
            if not entry.get(key):
                raise BuildError(f"{LOCKFILE} pinned.{name} has no {key}")
        bundle = entry.get("bundle", False)
        if not isinstance(bundle, bool):
            raise BuildError(f"{LOCKFILE} pinned.{name}.bundle is true or false, not {bundle!r}")
        if entry.get("circuitpython") and not bundle:
            raise BuildError(f"{LOCKFILE} pinned.{name}.circuitpython is for a bundle")
        apps = entry.get("apps")
        if apps is not None and (not bundle or not isinstance(apps, str) or not apps.strip("/")):
            raise BuildError(f"{LOCKFILE} pinned.{name}.apps is a bundle's folder of apps, not {apps!r}")
        native = _native_folder(name, entry.get("native"), bundle)
        native_siblings = entry.get("native_siblings", False)
        if not isinstance(native_siblings, bool) or (native_siblings and not native):
            raise BuildError(f"{LOCKFILE} pinned.{name}.native_siblings is true or false and needs a native folder")
        where = f"{LOCKFILE} pinned.{name}"
        members = entry.get("member_requirements", {})
        app_requirements = entry.get("app_requirements", {})
        if not isinstance(members, dict) or not all(isinstance(value, dict) for value in members.values()) or (members and not bundle):
            raise BuildError(f"{where}.member_requirements must map bundle members to requirement objects")
        if not isinstance(app_requirements, dict) or (app_requirements and not apps):
            raise BuildError(f"{where}.app_requirements needs a bundle's apps folder and a requirement object")
        pinned[name] = Pinned(
            name,
            entry["repository"],
            entry["ref"],
            entry["description"],
            entry.get("pypi"),
            bundle=bundle,
            circuitpython=tuple(entry.get("circuitpython", ())),
            apps=apps.strip("/") if apps else None,
            native=native,
            native_siblings=native_siblings,
            deps=_lock_deps(name, entry.get("deps", []), bundle),
            requirements=_requirements(entry, where),
            member_requirements={
                member: _requirements(body, f"{where}.member_requirements.{member}") for member, body in members.items()
            },
            app_requirements=_requirements(app_requirements, f"{where}.app_requirements"),
        )
    return Lock(repo, pinned)


# ---------------------------------------------------------------------------
# Assembling the library tree


def _ignore_member_extras(directory: str, names: list[str]) -> set[str]:
    """What a bundle member keeps out of the index."""
    return _ignore_debris(directory, names) | {name for name in names if name in ("docs", "examples", "tests", "manifest.py")}


def _ignore_debris(_directory: str, names: list[str]) -> set[str]:
    ignored = {"__pycache__", "build", "dist"}
    return {
        name
        for name in names
        # Type stubs are for pip users; a board has no use for them.
        if name.startswith(".") or name in ignored or name.endswith((".pyc", ".pyo", ".metadata.json", ".pyi")) or name == "py.typed"
    }


def _publishable(path: Path) -> bool:
    # A manifest.py among a package's sources is a freeze manifest for that
    # folder (a board config carries one), never something to install.
    return (
        not path.name.startswith(".")
        and path.name not in {"__pycache__", "README.md", "build", "dist", "manifest.py"}
        and path.suffix not in {".pyc", ".pyo"}
        and (path.is_dir() or path.suffix == ".py")
    )


def _copy(source: Path, destination: Path) -> None:
    if source.is_dir():
        shutil.copytree(source, destination, ignore=_ignore_debris)
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)


_PAYLOAD_CALL = re.compile(r"^(package|module)\((.*)\)$")


def _payload(path: Path) -> str:
    return f'module("{path.name}")' if path.is_file() else f'package("{path.name}")'


def _files_payload(package: str, names: list[str]) -> str:
    listed = ", ".join(f'"{name}"' for name in names)
    return f'package("{package}", files=({listed},))'


def render_manifest(
    *,
    description: str,
    version: str,
    pypi: str | None,
    requires: tuple[str, ...],
    payloads: tuple[str, ...],
    library: str,
    local: frozenset[str],
    minimums: dict[str, str] | None = None,
) -> str:
    lines = [
        "metadata(",
        f"    description={description!r},",
        f'    version="{version}",',
        f'    author="{AUTHOR}",',
        '    license="MIT",',
    ]
    if pypi:
        lines.append(f'    pypi_publish="{pypi}",')
    lines.append(")")
    # A firmware build chooses the optimisation level of what it freezes:
    # require("palettes", library="omnipython-lib", opt=3). The index passes
    # none, so what mip installs is compiled as it always was.
    lines.append("options.defaults(opt=None)")
    for name in requires:
        floor = f', version=">={minimums[name]}"' if minimums and name in minimums else ""
        if name in local:
            lines.append(f'require("{name}", library="{library}", opt=options.opt{floor})')
        else:
            lines.append(f'require("{name}"{floor})')
    lines.extend(_PAYLOAD_CALL.sub(r"\1(\2, opt=options.opt)", payload) for payload in payloads)
    lines.append("")
    return "\n".join(lines)


def read_split(root: Path) -> dict[str, dict]:
    path = root / MIP_SPLIT_FILE
    if not path.exists():
        return {}
    declared = tomllib.loads(path.read_text(encoding="utf-8"))
    for package, section in declared.items():
        deps = section.get("index-deps", [])
        if not isinstance(deps, list) or not all(isinstance(dep, str) and dep for dep in deps) or len(deps) != len(set(deps)):
            raise BuildError(f"{MIP_SPLIT_FILE} [{package}] index-deps must be a list of distinct package names")
        if deps and not section.get("top-level"):
            raise BuildError(f"{MIP_SPLIT_FILE} [{package}] index-deps requires top-level = true")
        unknown = sorted(set(section) - MIP_SPLIT_KEYS)
        if unknown:
            raise BuildError(f"{MIP_SPLIT_FILE} [{package}] has unknown keys: {', '.join(unknown)}")
        if section.get("top-level"):
            extra = sorted(set(section) - {"top-level", "pypi-desktop", "host-only", "index-deps"})
            if extra:
                raise BuildError(
                    f"{MIP_SPLIT_FILE} [{package}] is top-level, so it takes no other keys "
                    f"(remove {', '.join(extra)}). Its manifest.py says what it requires and ships to a board."
                )
    return declared


def _host_only(root: Path, package: str, section: dict) -> frozenset[str]:
    package_dir = root / "lib" / package
    if not package_dir.is_dir():
        raise BuildError(f"{MIP_SPLIT_FILE} names package {package!r}, which is not in lib/")
    names = frozenset(section.get("host-only", ()))
    present = {path.stem for path in package_dir.glob("*.py")}
    missing = sorted(names - present)
    if missing:
        raise BuildError(f"{MIP_SPLIT_FILE} [{package}] names modules that no longer exist: {', '.join(missing)}")
    if "auto" in names or "__init__" in names:
        raise BuildError(
            f"{MIP_SPLIT_FILE} [{package}] would move __init__ or auto to the host package, "
            f"which would leave a microcontroller unable to import {package}"
        )
    return names


#: What a top-level package's host-only modules publish as: midiports' are
#: midiports-desktop, which requires midiports.
HOST_SUFFIX = "-desktop"


def _top_level_host_only(source: Path, name: str, section: dict, manifest: str) -> list[str]:
    """The files of top-level package *name* that ship to a computer, not a board.

    They are modules of the import package of the same name inside *source*
    that its manifest.py leaves out, so a firmware never freezes them.
    """
    names = sorted(section.get("host-only", ()))
    if not names:
        return []
    package_dir = source / name
    if not package_dir.is_dir():
        raise BuildError(f"{MIP_SPLIT_FILE} [{name}] has host-only modules, but {package_dir.relative_to(source.parent)} is not a folder")
    present = {path.stem for path in package_dir.glob("*.py")}
    missing = sorted(set(names) - present)
    if missing:
        raise BuildError(f"{MIP_SPLIT_FILE} [{name}] names modules that no longer exist: {', '.join(missing)}")
    if "__init__" in names:
        raise BuildError(f"{MIP_SPLIT_FILE} [{name}] would move __init__ to the host package, which would leave a board unable to import {name}")
    shipped = re.search(rf'package\(\s*["\']{re.escape(name)}["\']\s*,\s*files=\(([^)]*)\)', manifest)
    if shipped:
        both = sorted(set(names) & {Path(f).stem for f in re.findall(r'["\']([^"\']+)["\']', shipped.group(1))})
        if both:
            raise BuildError(f"{name}/manifest.py ships {', '.join(both)} to a board, and {MIP_SPLIT_FILE} [{name}] names it host-only")
    return [f"{module}.py" for module in names]


def check_no_host_imports(package_dir: Path, host_only: frozenset[str]) -> None:
    """Refuse a device module that imports a host-only one at module scope."""
    package = package_dir.name
    pattern = re.compile(
        rf"^(?:from\s+(?:{package}|\.)\s+import\s+(\w+)"
        rf"|from\s+{package}\.(\w+)\s+import"
        rf"|import\s+{package}\.(\w+))"
    )
    for path in sorted(package_dir.glob("*.py")):
        if path.stem in host_only:
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line or line[:1].isspace():
                continue
            match = pattern.match(line.strip())
            if match is None:
                continue
            name = next((group for group in match.groups() if group), None)
            if name in host_only:
                raise BuildError(
                    f"{package}/{path.name}:{lineno} imports the host-only module {name!r} at module "
                    f"scope, so it would not import on a microcontroller. Move the import inside the "
                    f"function, or drop {name!r} from {MIP_SPLIT_FILE}."
                )


CHECKOUT_VERSION = "0.0.0"
_VERSION_LINE = re.compile(r"""^(\s*version\s*=\s*)(["'])([^"']*)\2""", re.MULTILINE)
_REQUIRE_LINE = re.compile(r'^(\s*require\(\s*)(["\'])([^"\']+)\2(\s*(?:,[^)\n]*)?\))', re.MULTILINE)


def stamp_version(manifest: str, package: str, version: str) -> str:
    versions = [match.group(3) for match in _VERSION_LINE.finditer(manifest)]
    if versions != [CHECKOUT_VERSION]:
        raise BuildError(f'{package}/manifest.py needs exactly one version="{CHECKOUT_VERSION}" line in metadata()')
    return _VERSION_LINE.sub(lambda match: f'{match.group(1)}{json.dumps(version)}', manifest)


def check_source_version(path: Path) -> None:
    source = path.read_text(encoding="utf-8")
    if "__version__" not in source:
        return
    # MicroPython's tagger also skips a file when this text appears in a comment.
    if "__version__ =" in source or any(
        isinstance(node, ast.Name) and node.id == "__version__" and isinstance(node.ctx, ast.Store)
        for node in ast.walk(ast.parse(source, filename=str(path)))
    ):
        raise BuildError(f"{path}: remove the __version__ assignment so the manifest can stamp the version")


def minimum_of(name: str, version) -> str:
    """The oldest version a ``require(name, version=">=X")`` will take: X.

    A version names the oldest copy of one of our packages that will do, the
    firmware's frozen one included, so a board config that passes displaydev an
    argument an older copy lacks can say so. omip refuses a board whose copy is
    older, before anything lands. A manifest's version constraint is a minimum.
    """
    text = str(version)
    if not text.startswith(">="):
        raise BuildError(f'require({name!r}, version={text!r}): give the oldest version that will do, as version=">=1.2.3"')
    minimum = text[2:].strip()
    try:
        version_key(minimum)
    except ValueError:
        raise BuildError(f"require({name!r}, version={text!r}): {minimum!r} isn't a version") from None
    return minimum


def version_key(text: str):
    """A key that sorts versions as omip does on a board: ``lib/omip.py``'s `_version_key`."""
    return _omip()._version_key(text)


_OMIP = None


def _omip():
    """lib/omip.py, loaded once, so the build and the board compare versions one way."""
    global _OMIP
    if _OMIP is None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("_libbuild_omip", Path(__file__).resolve().parent.parent / "lib" / "omip.py")
        _OMIP = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_OMIP)
    return _OMIP


def point_requires_at_library(manifest: str, local: frozenset[str], library: str) -> str:
    """Name the library on every require() of a package that lives in it.

    A firmware build searches micropython-lib before any library it adds, so a
    bare require("usb-core") would take upstream's package of that name if one
    ever appeared. Naming the library makes the tree mean one thing.
    """

    def repl(match: re.Match) -> str:
        name = match.group(3)
        arguments = match.group(4)
        if name not in local or re.search(r"\blibrary\s*=", arguments):
            return match.group(0)
        return f'{match.group(1)}"{name}", library="{library}"{arguments}'

    return _REQUIRE_LINE.sub(repl, manifest)


@dataclass
class Tree:
    """What went into the library tree, for the index step and the report."""

    path: Path
    packages: dict[str, str] = field(default_factory=dict)  # name -> where it came from
    upstream: dict[str, tuple[str, ...]] = field(default_factory=dict)  # lib-lock.json's repo.<name>.upstream
    circuitpython: dict[str, tuple[str, ...]] = field(default_factory=dict)  # lib-lock.json's repo.<name>.circuitpython
    stands_in_for: dict[str, str] = field(default_factory=dict)  # a pinned repository's package.json "stands_in_for"
    desktop_only: set[str] = field(default_factory=set)
    requirements: dict[str, dict] = field(default_factory=dict)
    # What a package's index JSON says it needs, in place of what its
    # manifest.py requires: {"deps": [...], "upstream": [...], "circuitpython": [...]}.
    # A bundle member's manifest keeps the requires a firmware freezes; the
    # index gives it everything it imports. An app has only this.
    needs: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    # Files a package installs as they are, beside its Python: (path, source).
    data: dict[str, list[tuple[str, Path]]] = field(default_factory=dict)
    # MicroPython-only source files: (installation path, source).
    micropython_files: dict[str, list[tuple[str, Path]]] = field(default_factory=dict)
    # Files a package fetches from elsewhere: [path, url].
    urls: dict[str, list[list[str]]] = field(default_factory=dict)
    # The sha256 of those whose content is known: [path, sha256]. omip
    # leaves such a file alone when the copy it has matches.
    url_hashes: dict[str, list[list[str]]] = field(default_factory=dict)
    # The folder a package installs into in place of the library folder, as
    # omip reads it: "apps" puts an app beside /lib, in /apps.
    targets: dict[str, str] = field(default_factory=dict)
    # A pinned repository's native modules, from its release: name -> NativeRelease.
    native: dict[str, "NativeRelease"] = field(default_factory=dict)
    # Packages whose Python companions are installable only with their native module.
    native_only: set[str] = field(default_factory=set)
    # Index-only dependencies added beside what the firmware manifest requires.
    lock_deps: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # Index names that install another package in place of their freeze payload.
    index_aliases: dict[str, str] = field(default_factory=dict)
    # The oldest version of a dep an app or library works with.
    minimums: dict[str, dict[str, str]] = field(default_factory=dict)
    # Packages that share a release, and so depend on each other at exactly its version.
    release_groups: dict[str, frozenset[str]] = field(default_factory=dict)
    bundle_members: list[frozenset[str]] = field(default_factory=list)


def family_names(root: Path, split: dict[str, dict]) -> list[str]:
    """Find the manifests that publish source modules from lib/."""
    standalone = {name for name, section in split.items() if section.get("top-level")}
    return sorted(path.parent.name for path in (root / "packages").glob("*/manifest.py") if path.parent.name not in standalone)


def assemble_family(root: Path, name: str, destination: Path, available: set[str], version: str, library: str, local: frozenset[str]) -> None:
    """Stage a family using the file list and requirements from its source manifest."""
    manifest = read_manifest(library, root / "packages", name, None)
    if manifest._metadata[0].get("version") != CHECKOUT_VERSION:
        raise BuildError(f'packages/{name}/manifest.py needs version="{CHECKOUT_VERSION}" in metadata()')
    if manifest.left_out:
        raise BuildError(f"packages/{name}/manifest.py names missing dependencies: {', '.join(manifest.left_out)}")
    groups: dict[str, list[str]] = {}
    payloads = []
    for item in manifest.files:
        target = item.target_path
        if target in UMBRELLA_MODULES and item.full_path == (root / "lib" / target).resolve():
            # A selective firmware can freeze this subset. Sharing the include
            # with omnipython lets the freezer take each file once.
            payloads.append(f'include("../omnipython/{target}.manifest", opt=options.opt)')
            continue
        if target not in available or item.full_path != (root / "lib" / target).resolve():
            raise BuildError(f"packages/{name}/manifest.py ships {target}, which is outside lib/, host-only, or already shipped")
        available.remove(target)
        source = destination / target
        check_source_version(item.full_path)
        _copy(item.full_path, source)
        package, _, file = target.partition("/")
        if file:
            groups.setdefault(package, []).append(file)
        else:
            payloads.append(_payload(source))
    if not payloads and not groups:
        raise BuildError(f"packages/{name}/manifest.py ships no files")
    payloads.extend(_files_payload(package, files) for package, files in groups.items())
    (destination / "manifest.py").write_text(
        render_manifest(
            description=manifest._metadata[0]["description"],
            version=version,
            pypi=None,
            requires=tuple(manifest.deps),
            payloads=tuple(payloads),
            library=library,
            local=local,
            minimums=manifest.minimums,
        ),
        encoding="utf-8",
    )


def assemble_repo_packages(root: Path, lock: Lock, version: str, tree: Tree, library: str, local: frozenset[str]) -> None:
    """Assemble the library families, the umbrella, and the desktop and standalone packages."""
    split = read_split(root)
    families = family_names(root, split)
    top_level = [name for name, section in split.items() if section.get("top-level")]
    host_only = {name: _host_only(root, name, section) for name, section in split.items() if not section.get("top-level")}

    for name, section in lock.repo.items():
        if requirements := _requirements(section, f"{LOCKFILE} repo.{name}"):
            tree.requirements[name] = requirements
        if section.get("upstream"):
            tree.upstream[name] = tuple(section["upstream"])
        if section.get("circuitpython"):
            tree.circuitpython[name] = tuple(section["circuitpython"])

    lib = root / "lib"
    names = [path.stem if path.is_file() else path.name for path in lib.iterdir() if _publishable(path)]
    if len(names) != len(set(names)):
        raise BuildError("lib/ contains colliding module and package names")
    available = {
        path.relative_to(lib).as_posix()
        for path in lib.rglob("*.py")
        if all(_publishable(lib / part) for part in path.relative_to(lib).parents if part != Path("."))
        and _publishable(path)
    }
    for name, modules in host_only.items():
        check_no_host_imports(lib / name, modules)
        available.difference_update(f"{name}/{module}.py" for module in modules)
    for name in families:
        destination = _claim(tree, name, f"packages/{name}/")
        assemble_family(root, name, destination, available, version, library, local)
        tree.requirements.setdefault(name, {}).update(_package_requirements(package_source(root, name)))
    available.difference_update((UMBRELLA_FILE, *UMBRELLA_MODULES))
    if available:
        raise BuildError(f"lib/ modules missing from family manifests: {', '.join(sorted(available))}")

    package = _claim(tree, "omnipython", "lib/")
    tree.index_aliases.update((name, "omnipython") for name in UMBRELLA_ALIASES & set(families))
    tree.needs["omnipython"] = dict(deps=list(UMBRELLA_DEPS), upstream=[], circuitpython=[])
    _copy(lib / UMBRELLA_FILE, package / UMBRELLA_FILE)
    for module in UMBRELLA_MODULES:
        source = lib / module
        check_source_version(source)
        _copy(source, package / module)
        (package / f"{module}.manifest").write_text(
            f'options.defaults(opt=None)\nmodule("{module}", opt=options.opt)\n',
            encoding="utf-8",
        )
    (package / "manifest.py").write_text(
        render_manifest(
            description=lock.repo["omnipython"]["description"],
            version=version,
            pypi="omnipython",
            requires=tuple(name for name in families if name != "bledev") + ("endpointkit",),
            payloads=(
                _files_payload("omnipython", ["__init__.py"]),
                *(f'include("{module}.manifest", opt=options.opt)' for module in UMBRELLA_MODULES),
            ),
            library=library,
            local=local,
        ),
        encoding="utf-8",
    )

    desktop_requires = ["omnipython"]
    for name in top_level:
        source = package_source(root, name)
        if not source.is_dir():
            raise BuildError(f"{MIP_SPLIT_FILE} names top-level package {name!r}, which is not a directory at the repository root")
        if not (source / "manifest.py").is_file():
            raise BuildError(f"top-level package {name!r} has no manifest.py")
        if (root / "lib" / name).exists():
            raise BuildError(f"{MIP_SPLIT_FILE} [{name}] is top-level but lib/{name} also exists")
        if name in names:
            raise BuildError(f"top-level package {name!r} collides with a lib/ module")
        manifest_path = source / "manifest.py"
        manifest = manifest_path.read_text(encoding="utf-8")
        declaration = Manifest(library, root / "packages", None)
        declaration.include(manifest_path)
        for required in (*declaration.deps, *declaration.left_out):
            if required not in (*top_level, *families) and (package_source(root, required) / "manifest.py").is_file():
                raise BuildError(
                    f"top-level package {name!r} requires {required!r}, which is a directory here but is "
                    f"not listed in {MIP_SPLIT_FILE}; add [{required}] with top-level = true"
                )
        destination = _claim(tree, name, source.relative_to(root).as_posix() + "/")
        tree.requirements.setdefault(name, {}).update(_package_requirements(source))
        tree.lock_deps[name] = tuple(split[name].get("index-deps", ()))
        version_file = source / "VERSION"
        package_version = version
        if version_file.is_file():
            package_version = version_file.read_text(encoding="utf-8").strip()
            if not package_version or declaration._metadata[0].get("version") != package_version:
                raise BuildError(f"{manifest_path}: metadata must use the version from VERSION")
            try:
                version_key(package_version)
            except ValueError as exc:
                raise BuildError(f"{version_file}: {exc}") from None
            _copy(version_file, destination / version_file.name)
        else:
            manifest = stamp_version(manifest, name, version)
        (destination / "manifest.py").write_text(point_requires_at_library(manifest, local, library), encoding="utf-8")
        source = source.resolve()
        for item in declaration.files:
            if not item.full_path.is_relative_to(source):
                raise BuildError(f"{manifest_path}: {item.full_path} is outside the package directory")
            check_source_version(item.full_path)
            _copy(item.full_path, destination / item.full_path.relative_to(source))
        # The modules its manifest keeps off a board (a computer's MIDI
        # ports) publish as <name>-desktop beside it, which omnipython-desktop
        # requires. Not inside omnipython-desktop: a desktop firmware freezes
        # that package's folders, and half a package frozen would hide the
        # whole one installed in /lib.
        host_files = _top_level_host_only(source, name, split[name], manifest)
        if host_files:
            host_name = name + HOST_SUFFIX
            host_root = _claim(tree, host_name, f"{name}/ host-only modules")
            tree.desktop_only.add(host_name)
            (host_root / name).mkdir()
            for file_name in host_files:
                path = source / name / file_name
                check_source_version(path)
                shutil.copy2(path, host_root / name / file_name)
            (host_root / "manifest.py").write_text(
                render_manifest(
                    description=f"{name} for a computer or a browser page: the modules a board doesn't carry.",
                    version=package_version,
                    pypi=None,
                    requires=(name,),
                    payloads=(_files_payload(name, host_files),),
                    library=library,
                    local=local,
                ),
                encoding="utf-8",
            )
            desktop_requires.append(host_name)

    desktop = _claim(tree, "omnipython-desktop", "lib/ host-only modules, utils/")
    tree.desktop_only.add("omnipython-desktop")
    desktop_payloads: list[str] = []
    for name, modules in host_only.items():
        if not modules:
            continue
        host_files = [f"{module}.py" for module in sorted(modules)]
        (desktop / name).mkdir()
        for file_name in host_files:
            path = lib / name / file_name
            check_source_version(path)
            shutil.copy2(path, desktop / name / file_name)
        desktop_payloads.append(_files_payload(name, host_files))
    # The desktop board config is the "desktop" board package's, not this
    # one's: a board package for another host (pygamedisplay, windisplay) depends
    # on this package, and mip installs deps last, so a board_config here
    # would overwrite the host's own.
    for folder in ("utils",):
        for source in sorted(filter(_publishable, (root / folder).iterdir()), key=lambda p: p.name):
            for path in source.rglob("*.py") if source.is_dir() else (source,):
                check_source_version(path)
            _copy(source, desktop / source.name)
            desktop_payloads.append(_payload(source))
    (desktop / "manifest.py").write_text(
        render_manifest(
            description=lock.repo["omnipython-desktop"]["description"],
            version=version,
            pypi="omnipython-desktop",
            requires=tuple(desktop_requires),
            payloads=tuple(desktop_payloads),
            library=library,
            local=local,
        ),
        encoding="utf-8",
    )
    tree.lock_deps["omnipython-desktop"] = (
        # The board CAN wrapper imports machine.CAN, which desktop ports lack.
        *(name for name in families if name not in ("bledev", "canio") and name not in UMBRELLA_ALIASES),
        "endpointkit",
    )


def member_requires(manifest: Path, name: str) -> tuple[str, ...]:
    """Each require("...") in *manifest*, in order, read without running it.

    Every call counts, including one behind an option: a member's manifest
    keeps its requires behind ``requires=True`` so that a firmware including
    it freezes the member alone.
    """
    if not manifest.is_file():
        return ()
    try:
        module = ast.parse(manifest.read_text(encoding="utf-8"), filename=str(manifest))
    except SyntaxError as exc:
        raise BuildError(f"{manifest} does not parse: {exc}") from None
    calls = sorted(
        (node for node in ast.walk(module)
         if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "require"),
        key=lambda node: (node.lineno, node.col_offset),
    )
    needs: list[str] = []
    for call in calls:
        if not call.args or not isinstance(call.args[0], ast.Constant) or not isinstance(call.args[0].value, str):
            raise BuildError(f"{manifest}:{call.lineno}: require() must name its package as a string literal")
        need = call.args[0].value
        if need == name:
            raise BuildError(f"{manifest}:{call.lineno}: {name} requires itself")
        if need not in needs:
            needs.append(need)
    return tuple(needs)


def bundle_members(pinned: Pinned, source_root: Path) -> dict[str, tuple[str, ...]]:
    """Every folder of *source_root*'s lib/ with an ``__init__.py``, by name, and
    what each one's own ``manifest.py`` requires."""
    lib = source_root / "lib"
    if not lib.is_dir():
        raise BuildError(f"{pinned.repository} at {pinned.ref} has no lib/")
    found: dict[str, Path] = {}
    for folder in sorted(lib.iterdir(), key=lambda folder: folder.name):
        if not folder.is_dir() or folder.name.startswith("."):
            continue
        if (folder / "__init__.py").is_file():
            found[folder.name] = folder
            continue
        # A namespace package (no __init__.py): each subpackage is a member,
        # under its dotted import name, so a board installs only those it uses.
        for sub in sorted(folder.iterdir(), key=lambda sub: sub.name):
            if sub.is_dir() and not sub.name.startswith(".") and (sub / "__init__.py").is_file():
                found[f"{folder.name}.{sub.name}"] = sub
    if not found:
        raise BuildError(f"{pinned.repository} at {pinned.ref}: lib/ holds no package (a folder with an __init__.py)")
    return {name: member_requires(folder / "manifest.py", name) for name, folder in found.items()}


def member_path(name: str) -> Path:
    """Where bundle member *name* sits under lib/, and on a board under /lib:
    ``songmodel``, or ``applibs/ui`` for the namespace member ``applibs.ui``."""
    return Path(*name.split("."))


def render_bundle_manifest(pinned: Pinned, members: dict[str, tuple[str, ...]], library: str) -> str:
    """The bundle's manifest: it requires every member, each a package of its own.

    On the index it installs everything. A firmware build can freeze some of
    it, and each member brings what it requires:
    ``require("applibs", library="omnipython-lib", packages=("applibs.app", "applibs.ui"))``.
    """
    names = ", ".join(f'"{n}"' for n in sorted(members))
    lines = [
        "metadata(",
        f"    description={pinned.description!r},",
        f'    version="{pinned.version}",',
        f'    author="{AUTHOR}",',
        '    license="MIT",',
    ]
    if pinned.pypi:
        lines.append(f'    pypi_publish="{pinned.pypi}",')
    lines += [
        ")",
        "# The index installs every member. packages=(...) freezes only those, and what they need.",
        "options.defaults(opt=None, packages=None)",
        f"_MEMBERS = ({names},)",
        "for _name in options.packages or ():",
        "    if _name not in _MEMBERS:",
        f'        raise ValueError("{pinned.name} has no package %r" % (_name,))',
        "",
    ]
    for name in sorted(members):
        lines += [
            f'if options.packages is None or "{name}" in options.packages:',
            f'    require("{name}", library="{library}", opt=options.opt)',
        ]
    lines.append("")
    return "\n".join(lines)


#: In a bundle's lib/: what each member needs on the index, by name. Written by
#: the pinned repository's own tooling from the members' imports.
BUNDLE_NEEDS_FILE = "applibs.json"
_NEEDS_KEYS = ("deps", "upstream", "circuitpython")
#: Beside those, a member can give the oldest version of a dep it works with:
#: ``"minimums": {"endpointkit": "0.9.1.dev6"}``. Its JSON then lists that dep
#: as ``[name, ">=0.9.1.dev6"]``, as a board config's ``require(name,
#: version=">=X")`` does, so omip won't install it on a firmware whose frozen
#: copy is older.
_MINIMUMS_KEY = "minimums"


def _read_needs(path: Path, entry, where: str) -> dict[str, list[str]]:
    if not isinstance(entry, dict) or set(entry) - set(_NEEDS_KEYS) - {_MINIMUMS_KEY}:
        raise BuildError(f"{path}: {where} takes only {', '.join(_NEEDS_KEYS + (_MINIMUMS_KEY,))}")
    needs = {}
    for key in _NEEDS_KEYS:
        items = entry.get(key, [])
        if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
            raise BuildError(f"{path}: {where}.{key} is a list of package names")
        needs[key] = list(items)
    return needs


def _read_minimums(path: Path, entry, where: str) -> dict[str, str]:
    """A member's ``minimums``: {dep: oldest version}, each dep one of its deps."""
    minimums = entry.get(_MINIMUMS_KEY, {})
    if not isinstance(minimums, dict) or not all(isinstance(v, str) for v in minimums.values()):
        raise BuildError(f"{path}: {where}.{_MINIMUMS_KEY} maps a dep to the oldest version that will do")
    for dep, oldest in minimums.items():
        if dep not in entry.get("deps", ()):
            raise BuildError(f"{path}: {where}.{_MINIMUMS_KEY} names {dep}, which isn't one of its deps")
        minimum_of(dep, ">=" + oldest)
    return dict(minimums)


def bundle_needs(pinned: Pinned, source_root: Path, members: dict[str, tuple[str, ...]]) -> dict[str, dict[str, list[str]]]:
    """What lib/applibs.json says each member needs, or nothing when there's no such file."""
    return _bundle_needs(pinned, source_root, members)[0]


def _bundle_needs(
    pinned: Pinned, source_root: Path, members: dict[str, tuple[str, ...]]
) -> tuple[dict[str, dict[str, list[str]]], dict[str, dict[str, str]]]:
    """`bundle_needs`, and each member's minimums."""
    path = source_root / "lib" / BUNDLE_NEEDS_FILE
    if not path.is_file():
        return {}, {}
    try:
        libraries = json.loads(path.read_text(encoding="utf-8"))["libraries"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise BuildError(f"{pinned.repository} at {pinned.ref}: {path.name} has no libraries table ({exc})") from None
    unknown = sorted(set(libraries) - set(members))
    if unknown:
        raise BuildError(f"{pinned.repository} at {pinned.ref}: {path.name} names {', '.join(unknown)}, which lib/ doesn't hold")
    needs = {name: _read_needs(path, entry, name) for name, entry in libraries.items()}
    minimums = {name: _read_minimums(path, entry, name) for name, entry in libraries.items()}
    return needs, {name: found for name, found in minimums.items() if found}


def _claim(tree: Tree, name: str, origin: str) -> Path:
    if name in tree.packages:
        raise BuildError(f"two packages are named {name!r}: {tree.packages[name]} and {origin}")
    tree.packages[name] = origin
    destination = tree.path / name
    destination.mkdir()
    return destination


def assemble_bundle(pinned: Pinned, source_root: Path, tree: Tree, library: str, local: frozenset[str]) -> None:
    """Each package in the repository's lib/ on its own, and one named for the bundle that requires them all."""
    members = bundle_members(pinned, source_root)
    unknown = pinned.member_requirements.keys() - members.keys()
    if unknown:
        raise BuildError(f"{pinned.name}: requirements name unknown bundle members: {', '.join(sorted(unknown))}")
    tree.requirements.update(pinned.member_requirements)
    tree.bundle_members.append(frozenset(members))
    needs, minimums = _bundle_needs(pinned, source_root, members)
    tree.minimums.update(minimums)
    origin = f"{pinned.repository}@{pinned.ref}"
    destination = _claim(tree, pinned.name, origin)
    if pinned.circuitpython:
        tree.circuitpython[pinned.name] = pinned.circuitpython
    (destination / "manifest.py").write_text(render_bundle_manifest(pinned, members, library), encoding="utf-8")
    here = local | set(members)
    for name, requires in members.items():
        path = member_path(name)
        member = _claim(tree, name, f"{origin} lib/{path.as_posix()}")
        shutil.copytree(source_root / "lib" / path, member / path, ignore=_ignore_member_extras)
        (member / "manifest.py").write_text(
            render_manifest(
                description=_docstring_summary(member / path / "__init__.py") or f"{name}, from {pinned.name}",
                version=pinned.version,
                pypi=None,
                requires=requires,
                payloads=(f'package("{path.as_posix()}")',),
                library=library,
                local=here,
            ),
            encoding="utf-8",
        )
        if name in needs:
            tree.needs[name] = needs[name]
    if pinned.apps:
        before = set(tree.packages)
        assemble_apps(pinned, source_root, tree, library, here)
        group = frozenset({pinned.name, *members} | (set(tree.packages) - before))
        tree.release_groups.update(dict.fromkeys(group, group))


#: What an app package is called on the index, and the package of every app.
def app_package(pinned: Pinned, name: str) -> str:
    """Map an app or game folder to its package in the index."""
    if pinned.apps == "games":
        return "game-" + name.replace("_", "-")
    return "app-" + name


def _is_remote(url: str) -> bool:
    return url.startswith(("http://", "https://", "github:", "gitlab:", "codeberg:"))


_URL_SHA256: dict[str, str] = {}


def url_sha256(url: str) -> str | None:
    """The sha256 of the file at an ``http(s)`` URL, read once per build.

    None for a ``github:``-style URL: omip points those at a branch or the
    version asked for, so no one content goes with them.
    """
    if not url.startswith(("http://", "https://")):
        return None
    if url not in _URL_SHA256:
        digest = hashlib.sha256()
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                while chunk := response.read(65536):
                    digest.update(chunk)
        except OSError as exc:
            raise BuildError(f"can't read {url} to hash it: {exc}") from None
        _URL_SHA256[url] = digest.hexdigest()
    return _URL_SHA256[url]


def check_bundle_need(where: Path, dep: str, version, pinned: Pinned) -> None:
    """Accept what an app asks of its own bundle: nothing, ``latest``, the release's version or a floor at or below it.

    The index still pins the app to the release it came from, so a floor
    only has to be one this release meets.
    """
    if version in (None, "latest", pinned.version):
        return
    text = str(version)
    if text.startswith(">="):
        floor = text[2:].strip()
        try:
            version_key(floor)
        except ValueError:
            raise BuildError(f"{where}: {dep} {text!r}: {floor!r} isn't a version") from None
        if version_key(floor) <= version_key(pinned.version):
            return
        raise BuildError(f"{where}: {dep} needs {floor} or newer, and {pinned.ref} is {pinned.version}")
    raise BuildError(f"{where}: {dep} must be {pinned.version} or a floor of the form >=X at or below it, at {pinned.ref}")


def app_needs(body: dict, name: str, pinned: Pinned, apps: set[str], members: set[str], tree: Tree, where: Path) -> dict[str, list[str]]:
    """An app's package.json needs, said in the index's names.

    ``applibs`` becomes the libraries the app lists under ``applibs`` (all of
    applibs when it lists none), another
    app of the same folder ``app-<name>``, and a package.json elsewhere the
    index package of the same name.
    """
    own = f"github:{pinned.repository}/{pinned.apps}/"
    deps: list[str] = []
    floors: dict[str, str] = {}

    def add(dep: str) -> None:
        if dep not in deps:
            deps.append(dep)

    for dep, version in body.get("deps", ()):
        if dep == pinned.name:
            check_bundle_need(where, dep, version, pinned)
            # An app from a release that doesn't list them needs the bundle whole.
            listed = body.get(pinned.name) or [pinned.name]
            for member in listed:
                if member == pinned.name:
                    add(member)
                    continue
                if member not in members:
                    raise BuildError(f"{where}: lists {member!r} under {pinned.name!r}, which lib/ doesn't hold")
                add(member)
        elif dep.startswith(own) and dep.endswith(".json"):
            # A package of the apps folder itself, such as its __init__.py.
            package = dep[len(own):-len(".json")]
            if tree.targets.get(package) != pinned.apps:
                raise BuildError(f"{where}: needs {dep}, which {pinned.apps}/ doesn't publish")
            add(package)
        elif dep.startswith(own):
            other = dep[len(own):].strip("/")
            if other not in apps:
                raise BuildError(f"{where}: needs the app {other!r}, which {pinned.apps}/ doesn't publish")
            add(app_package(pinned, other))
        elif _is_remote(dep):
            package = dep.rstrip("/").rpartition("/")[2]
            if package not in tree.packages:
                raise BuildError(f"{where}: needs {dep}, and the index has no package {package!r}")
            add(package)
        elif dep in tree.packages or dep in members:
            add(dep)
            if version and version.startswith(">="):
                floors[dep] = minimum_of(dep, version)
        else:
            raise BuildError(f"{where}: needs {dep!r}, which isn't on the index")
    if floors:
        tree.minimums[app_package(pinned, name)] = floors
    return {
        "deps": deps,
        "upstream": [dep for dep, _version in body.get("upstream", ())],
        "circuitpython": [dep for dep, _version in body.get("circuitpython", ())],
    }


def _bundled(app_json: Path) -> bool:
    """False when the app's app.json says ``"bundle": false``."""
    try:
        return json.loads(app_json.read_text(encoding="utf-8")).get("bundle", True) is not False
    except json.JSONDecodeError as exc:
        raise BuildError(f"{app_json} is not valid JSON: {exc}") from None


def assemble_folder_packages(
    pinned: Pinned, folder: Path, tree: Tree, library: str, local: frozenset[str], origin: str, apps: list[str]
) -> None:
    """Each JSON file in the apps folder but its package.json, as a package of its name.

    Such a package installs files of the folder itself, as ``apps-init.json``
    installs the folder's ``__init__.py``, which every app needs, so an app
    installed on its own leaves a folder that imports as a package.

    One that also lists apps of the folder under ``deps`` is a set of apps,
    as ``apps-small.json`` is for a board with less than 16 MB of flash: it
    needs ``app-<name>`` for each, as ``apps`` does for every app.
    """
    own = f"github:{pinned.repository}/{pinned.apps}/"
    for where in sorted(folder.glob("*.json")):
        if where.name in ("package.json", "app.schema.json"):
            continue
        try:
            body = json.loads(where.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise BuildError(f"{where} is not valid JSON: {exc}") from None
        if body.get("target") != pinned.apps:
            raise BuildError(f"{where}: installs into {body.get('target')!r}, not the apps folder {pinned.apps!r}")
        needs: list[str] = []
        for dep, _version in body.get("deps", ()):
            app = dep[len(own):].strip("/") if dep.startswith(own) else None
            if app not in apps:
                raise BuildError(f"{where}: needs {dep}, but a package of the apps folder needs only apps of {pinned.apps}/")
            needs.append(app_package(pinned, app))
        package = where.name[: -len(".json")]
        destination = _claim(tree, package, f"{origin} {pinned.apps}/{where.name}")
        payloads = []
        for path, source in body.get("urls", ()):
            full = folder / source
            if _is_remote(source) or "/" in path or not path.endswith(".py") or not full.is_file():
                raise BuildError(f"{where}: installs {source}, which isn't a Python file of the apps folder")
            shutil.copy2(full, destination / path)
            payloads.append(f'module("{path}")')
        if not payloads:
            raise BuildError(f"{where}: installs no Python")
        (destination / "manifest.py").write_text(
            render_manifest(
                description=body.get("description") or package,
                version=pinned.version,
                pypi=None,
                requires=(),
                payloads=tuple(payloads),
                library=library,
                local=local,
            ),
            encoding="utf-8",
        )
        tree.needs[package] = {"deps": needs, "upstream": [], "circuitpython": []}
        tree.targets[package] = pinned.apps


def assemble_apps(pinned: Pinned, source_root: Path, tree: Tree, library: str, local: frozenset[str]) -> None:
    """Each app of the bundle's folder of apps as ``app-<name>``, and ``apps`` with them all.

    An app's own package.json says what it installs and needs, as it does for
    a ``github:`` install. Its files go in ``apps/<name>``, beside the library
    folder, where Home finds them.
    """
    folder = source_root / pinned.apps
    if not folder.is_dir():
        raise BuildError(f"{pinned.repository} at {pinned.ref} has no {pinned.apps}/")
    apps = sorted(
        entry.name for entry in folder.iterdir()
        if entry.is_dir() and (entry / "app.json").is_file() and (entry / "package.json").is_file()
    )
    if not apps:
        raise BuildError(f"{pinned.repository} at {pinned.ref}: {pinned.apps}/ holds no app (an app.json and a package.json)")
    members = {name for name in local if (tree.path / name / member_path(name) / "__init__.py").is_file()}
    origin = f"{pinned.repository}@{pinned.ref}"
    assemble_folder_packages(pinned, folder, tree, library, local, origin, apps)
    for name in apps:
        where = folder / name / "package.json"
        try:
            body = json.loads(where.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise BuildError(f"{where} is not valid JSON: {exc}") from None
        package = app_package(pinned, name)
        destination = _claim(tree, package, f"{origin} {pinned.apps}/{name}")
        data: list[tuple[str, Path]] = []
        urls: list[list[str]] = []
        url_hashes: list[list[str]] = []
        declared = dict(body.get("url_hashes", ()))
        game = pinned.apps == "games"
        script = None
        if game:
            if body.get("target") != "games":
                raise BuildError(f"{where}: a game must install into games/")
            app = json.loads((folder / name / "app.json").read_text(encoding="utf-8"))
            script = f"{name}/{app['script']}.py"
        for path, source in body.get("urls", ()):
            installed = path if game else f"{name}/{path}"
            if game and installed != "__init__.py" and not installed.startswith(f"{name}/"):
                raise BuildError(f"{where}: {installed!r} must install under {name}/")
            if Path(installed).is_absolute() or ".." in PurePosixPath(installed).parts:
                raise BuildError(f"{where}: unsafe destination {installed!r}")
            if _is_remote(source):
                urls.append([installed, source])
                digest = declared.get(path) or url_sha256(source)
                if digest:
                    url_hashes.append([installed, digest])
                continue
            full = folder / name / source
            if game and not full.resolve().is_relative_to(folder.resolve()):
                raise BuildError(f"{where}: {source!r} is outside the games folder")
            if not full.is_file():
                raise BuildError(f"{where}: installs {source}, which isn't in the app's folder")
            copy = destination / installed
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(full, copy)
            if not path.endswith(".py") or installed == script:
                data.append((installed, copy))
        if not any((destination / name).rglob("*.py")):
            raise BuildError(f"{where}: installs no Python")
        payloads = [f'package("{name}")']
        if game:
            if not (destination / script).is_file():
                raise BuildError(f"{where}: does not ship the entry script {script!r}")
            # Gamekit reads the entry script as text to run it and find hooks.
            python_files = [
                path.relative_to(destination / name).as_posix()
                for path in sorted((destination / name).rglob("*.py"))
                if path != destination / script
            ]
            payloads = [f'package("{name}", files={tuple(python_files)!r})']
            if (destination / "__init__.py").is_file():
                payloads.append('module("__init__.py")')
        (destination / "manifest.py").write_text(
            render_manifest(
                description=body.get("description") or name,
                version=pinned.version,
                pypi=None,
                requires=(),
                payloads=tuple(payloads),
                library=library,
                local=local,
            ),
            encoding="utf-8",
        )
        tree.needs[package] = app_needs(body, name, pinned, set(apps), members, tree, where)
        tree.requirements[package] = pinned.app_requirements
        tree.targets[package] = pinned.apps
        if data:
            tree.data[package] = data
        if urls:
            tree.urls[package] = urls
        if url_hashes:
            tree.url_hashes[package] = url_hashes
    # The folder's own __init__.py, so apps.<name> imports as a package's module.
    every = _claim(tree, pinned.apps, f"{origin} {pinned.apps}/")
    init = folder / "__init__.py"
    payloads: tuple[str, ...] = ()
    if init.is_file():
        shutil.copy2(init, every / "__init__.py")
        payloads = ('module("__init__.py")',)
    (every / "manifest.py").write_text(
        render_manifest(
            description=f"Every app in {pinned.repository}",
            version=pinned.version,
            pypi=None,
            requires=(),
            payloads=payloads,
            library=library,
            local=local,
        ),
        encoding="utf-8",
    )
    # An app whose app.json says "bundle": false is still published as app-<name>,
    # but the bundle doesn't pull it onto every board.
    bundled = [name for name in apps if _bundled(folder / name / "app.json")]
    tree.needs[pinned.apps] = {"deps": [app_package(pinned, name) for name in bundled], "upstream": [], "circuitpython": []}
    tree.targets[pinned.apps] = pinned.apps


def assemble_games(source: Path, tree: Tree, library: str, local: frozenset[str]) -> None:
    """Assemble the game library, the board compatibility package and games."""
    version = (source / "VERSION").read_text(encoding="utf-8").strip()
    version_key(version)
    pin = Pinned("gamelibs", "PyDevices/games", f"v{version}", "Game libraries", "omnipython-gamelibs", apps="games")
    origin = f"{pin.repository}@{pin.ref}"
    split = read_split(source)
    packages = {"gamelibs": source / "lib", "gamelibs-compat": source / "packages" / "gamelibs-compat"}
    for name, folder in packages.items():
        manifest_path = folder / "manifest.py"
        manifest = Manifest(library, source, None)
        manifest.include(manifest_path)
        if manifest._metadata[0].get("version") != version:
            raise BuildError(f"{manifest_path}: metadata must use the version from VERSION")
        destination = _claim(tree, name, f"{origin} {folder.relative_to(source)}")
        tree.lock_deps[name] = tuple(split[name].get("index-deps", ()))
        _copy(manifest_path, destination / "manifest.py")
        for item in manifest.files:
            _copy(item.full_path, destination / item.target_path)
    before = set(tree.packages) - set(packages)
    assemble_apps(pin, source, tree, library, local | packages.keys())
    release = frozenset(set(tree.packages) - before)
    tree.release_groups.update(dict.fromkeys(release, release))


def assemble_pinned(pinned: Pinned, source_root: Path, tree: Tree, library: str, local: frozenset[str]) -> None:
    if pinned.requirements:
        tree.requirements[pinned.name] = pinned.requirements
    if pinned.bundle:
        assemble_bundle(pinned, source_root, tree, library, local)
        return
    if pinned.deps:
        tree.lock_deps[pinned.name] = pinned.deps
    if pinned.native is not None:
        assemble_native_only(pinned, source_root, tree, library, local)
        return
    source = source_root / "lib" / pinned.name
    if not source.is_dir():
        raise BuildError(f"{pinned.repository} at {pinned.ref} has no lib/{pinned.name}")
    if pinned.name in tree.packages:
        raise BuildError(f"two packages are named {pinned.name!r}: {tree.packages[pinned.name]} and {pinned.repository}")
    tree.packages[pinned.name] = f"{pinned.repository}@{pinned.ref}"
    destination = tree.path / pinned.name
    shutil.copytree(source, destination / pinned.name, ignore=_ignore_debris)
    # A repository's own package.json can say its package is the Python stand-in for a module
    # some firmware builds in; omip reads that from the index JSON and skips it there.
    own_json = source_root / "package.json"
    if own_json.is_file():
        stands_in = json.loads(own_json.read_text(encoding="utf-8")).get("stands_in_for")
        if stands_in:
            tree.stands_in_for[pinned.name] = stands_in
    (destination / "manifest.py").write_text(
        render_manifest(
            description=pinned.description,
            version=pinned.version,
            pypi=pinned.pypi,
            requires=(),
            payloads=(f'package("{pinned.name}")',),
            library=library,
            local=local,
        ),
        encoding="utf-8",
    )


#: MicroPython's native architectures, by the number a .mpy header and
#: ``sys.implementation._mpy`` carry (py/persistentcode.h).
NATIVE_ARCHS = ("", "x86", "x64", "armv6", "armv6m", "armv7m", "armv7em", "armv7emsp", "armv7emdp", "xtensa", "xtensawin", "rv32imc", "rv64imc")
# The FPU build has its own download and shares the RV32IMC loader tag.
NATIVE_LOADS_AS = {"rv32imafc": "rv32imc"}
NATIVE_RELEASE_KEYS = frozenset({"micropython", "mpy", "archs", "asset", "module", "with"})


@dataclass(frozen=True)
class NativeRelease:
    """A pinned package's native module, one file per architecture, from the repository's release.

    The repository's package.json says what its release carries under
    ``native_release``: the ``.mpy`` version (``"6.3"``), the architectures,
    the release asset's name (``"pygraphics-{arch}.mpy"``), where the module
    installs (``"pygraphics/__init__.mpy"``), and the files of the Python
    package that go beside it (``with``), by their source path. The index
    serves each architecture's set under ``native_v2`` in the package JSON of
    the channel for that ``.mpy`` version, and omip installs the set that
    fits the board in place of ``hashes``.
    """

    mpy: str
    module: str
    keep: tuple[str, ...]
    files: dict[str, tuple[bytes, str]]  # architecture -> module and object representation


def native_header(data: bytes) -> tuple[str, str]:
    """The (.mpy version, architecture) a native .mpy file's header says, as ("6.3", "xtensawin")."""
    if len(data) < 4 or data[:1] != b"M":
        raise BuildError("not a .mpy file")
    arch = (data[2] >> 2) & 0x2F
    name = NATIVE_ARCHS[arch] if arch < len(NATIVE_ARCHS) else ""
    if not name:
        raise BuildError(f"no native architecture in its header (byte {data[2]:#x})")
    return f"{data[1]}.{data[2] & 3}", name


def _native_manifests(pinned: Pinned, source_root: Path) -> dict[str, tuple[Path, dict]]:
    primary = source_root / (pinned.native or "") / "package.json"
    manifests = {pinned.name: (primary, json.loads(primary.read_text(encoding="utf-8")) if primary.is_file() else {})}
    if pinned.native_siblings:
        for path in sorted(primary.parent.parent.glob("*/package.json")):
            if path == primary:
                continue
            body = json.loads(path.read_text(encoding="utf-8"))
            if "native_release" in body:
                name = path.parent.name
                if name in manifests:
                    raise BuildError(f"{pinned.repository}@{pinned.ref}: {path.relative_to(source_root)} duplicates {name!r}")
                manifests[name] = (path, body)
    return manifests


def assemble_native(pinned: Pinned, source_root: Path, tree: Tree, cache: Path, assets: Path | None = None) -> None:
    """Read a pinned repository's ``native_release``, and get each file it names.

    The files come from the GitHub release at the pinned tag, or from
    ``assets``, a folder holding them under the same names. A file that is
    missing, or whose header says another ``.mpy`` version or architecture,
    fails the build.
    """
    for name, (path, body) in _native_manifests(pinned, source_root).items():
        spec = body.get("native_release")
        where = f"{pinned.repository}@{pinned.ref} {path.relative_to(source_root)}"
        if spec:
            tree.native[name] = _native_release(pinned, name, spec, f"{where} native_release", cache, assets)
        elif pinned.native is not None:
            raise BuildError(f"{where} has no native_release")
        elif assets is not None:
            raise BuildError(f"--native-assets names {pinned.name}, whose package.json has no native_release")


def _native_release(pinned: Pinned, name: str, spec: dict, where: str, cache: Path, assets: Path | None) -> NativeRelease:
    unknown = sorted(set(spec) - NATIVE_RELEASE_KEYS)
    missing = sorted({"mpy", "archs", "asset", "module"} - set(spec))
    if unknown or missing:
        raise BuildError(f"{where}: " + "; ".join(filter(None, (unknown and f"unknown keys {', '.join(unknown)}", missing and f"no {', '.join(missing)}"))))
    if "{arch}" not in spec["asset"]:
        raise BuildError(f"{where}: asset {spec['asset']!r} doesn't name {{arch}}")
    if not re.fullmatch(r"\d+\.\d", spec["mpy"]):
        raise BuildError(f"{where}: mpy is a version and sub-version, as \"6.3\", not {spec['mpy']!r}")
    if not spec["module"].endswith(".mpy"):
        raise BuildError(f"{where}: module {spec['module']!r} is the .mpy path it installs as")
    archs = spec["archs"]
    # Native module releases can also carry a separate FPU build. Older
    # releases have only the architectures in their manifests.
    extras = [arch for arch, loads_as in NATIVE_LOADS_AS.items() if pinned.native_siblings and loads_as in archs and arch not in archs]
    files = {}
    for arch in (*archs, *extras):
        loads_as = NATIVE_LOADS_AS.get(arch, arch)
        if loads_as not in NATIVE_ARCHS[1:]:
            raise BuildError(f"{where}: {arch!r} is not a MicroPython native architecture")
        asset = spec["asset"].replace("{arch}", arch)
        if assets is not None:
            path = assets / asset
            if not path.is_file():
                if arch in extras:
                    continue
                raise BuildError(f"{name}: {asset} is not in {assets}")
        else:
            path = cache / f"{name}-{pinned.ref}-native" / asset
            if not path.is_file():
                url = f"https://github.com/{pinned.repository}/releases/download/{pinned.ref}/{asset}"
                print(f"fetch {name}: {url}", flush=True)
                try:
                    with urllib.request.urlopen(url, timeout=60) as response:
                        data = response.read()
                except OSError as exc:
                    if arch in extras and isinstance(exc, urllib.error.HTTPError) and exc.code == 404:
                        continue
                    raise BuildError(f"{name}: can't get {asset} from the {pinned.ref} release: {exc}") from None
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        data = path.read_bytes()
        try:
            found = native_header(data)
        except BuildError as exc:
            raise BuildError(f"{name}: {asset}: {exc}") from None
        if found != (spec["mpy"], loads_as):
            raise BuildError(f"{name}: {asset} is .mpy {found[0]} for {found[1]}, and package.json says {spec['mpy']} for {loads_as}")
        sidecar = path.with_name(path.name + ".json")
        if assets is None and not sidecar.is_file():
            url = f"https://github.com/{pinned.repository}/releases/download/{pinned.ref}/{asset}.json"
            print(f"fetch {name}: {url}", flush=True)
            try:
                with urllib.request.urlopen(url, timeout=60) as response:
                    metadata_bytes = response.read()
            except OSError as exc:
                if isinstance(exc, urllib.error.HTTPError) and exc.code == 404:
                    print(f"{name}: skipping {asset}: no object representation sidecar in the release", flush=True)
                    continue
                raise BuildError(f"{name}: can't get {asset}.json from the {pinned.ref} release: {exc}") from None
            sidecar.write_bytes(metadata_bytes)
        try:
            metadata = json.loads(sidecar.read_text(encoding="utf-8"))
        except FileNotFoundError:
            print(f"{name}: skipping {asset}: no object representation sidecar in {sidecar.parent}", flush=True)
            continue
        except (OSError, ValueError) as exc:
            raise BuildError(f"{name}: {asset}.json: invalid object representation sidecar: {exc}") from None
        if not isinstance(metadata, dict):
            raise BuildError(f"{name}: {asset}.json: expected a JSON object")
        if metadata.get("asset") != asset:
            raise BuildError(f"{name}: {asset}.json: asset field must name {asset}")
        representation = metadata.get("object_repr")
        if representation not in ("A", "B", "C", "D"):
            raise BuildError(f"{name}: {asset}.json: unknown object representation {representation!r}")
        if metadata.get("sha256") != hashlib.sha256(data).hexdigest():
            raise BuildError(f"{name}: {asset}.json: SHA-256 does not match {asset}")
        files[arch] = (data, representation)
    return NativeRelease(spec["mpy"], spec["module"], tuple(spec.get("with", ())), files)


def assemble_native_only(pinned: Pinned, source_root: Path, tree: Tree, library: str, local: frozenset[str]) -> None:
    """Stage the metadata for packages whose payload comes from native release files."""
    manifests = _native_manifests(pinned, source_root)
    group = frozenset(manifests)
    for name, (path, body) in manifests.items():
        where = f"{pinned.repository}@{pinned.ref} {path.relative_to(source_root)}"
        if not path.is_file():
            raise BuildError(f"{where} is missing")
        if stands_in := body.get("stands_in_for"):
            tree.stands_in_for[name] = stands_in
        if pinned.native_siblings:
            deps = body.get("deps", [])
            if not isinstance(deps, list) or any(
                not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[0], str)
                or pair[0] == name or pair[0] not in group or pair[1] != "latest"
                for pair in deps
            ):
                raise BuildError(f"{where}: deps must name other modules of the same release, with version latest")
            tree.needs[name] = {"deps": [dep for dep, _ in deps], "upstream": [], "circuitpython": []}
            tree.release_groups[name] = group
        destination = _claim(tree, name, f"{pinned.repository}@{pinned.ref}")
        tree.native_only.add(name)
        spec = body.get("native_release")
        if not isinstance(spec, dict):
            raise BuildError(f"{where}: native_release must be an object")
        paths = spec.get("with", [])
        if not isinstance(paths, list) or any(
            not isinstance(item, str) or not item.endswith(".py")
            or any(part in ("", ".", "..") for part in item.split("/"))
            or "\\" in item for item in paths
        ) or len(set(paths)) != len(paths):
            raise BuildError(f"{where}: native_release with must name distinct relative Python paths")
        payloads = []
        if paths:
            manifest = Manifest(library, source_root, None, native_companions=True)
            manifest.include(path.parent / "manifest.py")
            found = {}
            for item in manifest.files:
                if item.target_path in paths:
                    if item.target_path in found:
                        raise BuildError(f"{where}: duplicate companion {item.target_path}")
                    if not item.full_path.resolve().is_relative_to(source_root.resolve()):
                        raise BuildError(f"{where}: companion {item.target_path} is outside the repository")
                    found[item.target_path] = item
            for target in paths:
                if target not in found:
                    raise BuildError(f"{where}: native_release names {target} under with, and the manifest has no such file")
                item = found[target]
                copy = destination / target
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item.full_path, copy)
                payloads.append(f"module({target!r})")
        (destination / "manifest.py").write_text(
            render_manifest(
                description=pinned.description if name == pinned.name else body.get("description") or name,
                version=pinned.version,
                pypi=pinned.pypi if name == pinned.name else None,
                requires=(),
                payloads=tuple(payloads),
                library=library,
                local=local,
            ),
            encoding="utf-8",
        )


def package_source(root: Path, name: str) -> Path:
    """A package's source folder: packages/<name>, or packages/usb/<name> for the usb group."""
    for candidate in (root / "packages" / name, root / "packages" / "usb" / name):
        if candidate.is_dir():
            return candidate
    return root / name


def local_names(root: Path, lock: Lock) -> frozenset[str]:
    """Every package name the library will hold, known before assembling it."""
    split = read_split(root)
    names = {"omnipython", "omnipython-desktop", *lock.pinned}
    names.update(find_boards(root))
    names.update(read_drivers(root))
    if (root / DESKTOP_BOARD_DIR).is_dir():
        names.add(DESKTOP_BOARD_PACKAGE)
    names.update(family_names(root, split))
    names.update(name for name, section in split.items() if section.get("top-level"))
    names.update(name + HOST_SUFFIX for name, section in split.items() if section.get("top-level") and section.get("host-only"))
    return frozenset(names)


# ---------------------------------------------------------------------------
# Board configs and drivers


@dataclass(frozen=True)
class Driver:
    """A driver package: one table of drivers/drivers.toml."""

    name: str
    version: str
    description: str
    modules: tuple[str, ...]  # paths under drivers/
    requires: tuple[str, ...]
    native: bool = False  # the firmware builds a module of this name in
    index_deps: tuple[str, ...] = ()


def read_drivers(root: Path) -> dict[str, Driver]:
    path = root / DRIVERS_FILE
    if not path.is_file():
        return {}
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise BuildError(f"{DRIVERS_FILE} is not valid TOML: {exc}") from None
    unpublished = data.pop("unpublished", [])
    split = read_split(root)
    libraries = {"omnipython", *family_names(root, split)}
    libraries.update(name for name, section in split.items() if section.get("top-level"))
    drivers: dict[str, Driver] = {}
    owner: dict[str, str] = {}
    for name, entry in data.items():
        if not isinstance(entry, dict):
            raise BuildError(f"{DRIVERS_FILE}: {name!r} must be a table")
        unknown = sorted(set(entry) - DRIVER_KEYS)
        if unknown:
            raise BuildError(f"{DRIVERS_FILE} [{name}] has unknown keys: {', '.join(unknown)}")
        for key in ("version", "description", "modules"):
            if not entry.get(key):
                raise BuildError(f"{DRIVERS_FILE} [{name}] has no {key}")
        modules = tuple(entry["modules"])
        for module in modules:
            if not (root / DRIVERS_DIR / module).is_file():
                raise BuildError(f"{DRIVERS_FILE} [{name}] names {DRIVERS_DIR}/{module}, which does not exist")
            if module in owner:
                raise BuildError(f"{DRIVERS_DIR}/{module} is in both [{owner[module]}] and [{name}]")
            owner[module] = name
        stems = [Path(module).stem for module in modules]
        if name not in stems:
            raise BuildError(f"{DRIVERS_FILE} [{name}]: a driver package is named by its module, so one of its modules must be {name}.py")
        index_deps = entry.get("index-deps", [])
        if not isinstance(index_deps, list) or not all(isinstance(dep, str) and dep in libraries for dep in index_deps):
            raise BuildError(f"{DRIVERS_FILE} [{name}] index-deps must list library package names")
        drivers[name] = Driver(
            name, entry["version"], entry["description"], modules, tuple(entry.get("requires", ())),
            bool(entry.get("native")), tuple(index_deps),
        )
    for name, driver in drivers.items():
        for required in driver.requires:
            if required not in drivers:
                raise BuildError(f"{DRIVERS_FILE} [{name}] requires {required!r}, which is not a driver package")
    folders = tuple(entry for entry in unpublished if entry.endswith("/"))
    files = {entry for entry in unpublished if not entry.endswith("/")}
    for entry in unpublished:
        if not (root / DRIVERS_DIR / entry).exists():
            raise BuildError(f"{DRIVERS_FILE} lists {entry!r} as unpublished, but {DRIVERS_DIR}/{entry} does not exist")
    for path in sorted((root / DRIVERS_DIR).rglob("*.py")):
        relative = path.relative_to(root / DRIVERS_DIR).as_posix()
        if relative in owner or relative in files or relative.startswith(folders):
            continue
        raise BuildError(
            f"{DRIVERS_DIR}/{relative} is in no driver package: add a [{path.stem}] table to {DRIVERS_FILE} "
            f"(or list it under unpublished)"
        )
    return drivers


def find_boards(root: Path) -> dict[str, Path]:
    """Every board package: {name: its folder}. The desktop one is not listed here."""
    boards: dict[str, Path] = {}
    base = root / BOARD_ROOT
    if not base.is_dir():
        return boards
    for manifest in sorted(base.rglob("manifest.py")):
        folder = manifest.parent
        relative = folder.relative_to(base)
        if relative.parts and relative.parts[0] in BOARD_SKIP:
            continue
        if folder == root / DESKTOP_BOARD_DIR:
            continue
        name = folder.name
        if name in boards:
            raise BuildError(f"two board configs are named {name!r}: {boards[name].relative_to(root)} and {folder.relative_to(root)}")
        boards[name] = folder
    return boards


def read_tested(folder: Path) -> dict | None:
    path = folder / TESTED_FILE
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BuildError(f"{path} is not valid JSON: {exc}") from None
    runs = record.get("runs")
    if not isinstance(runs, list) or not runs:
        raise BuildError(f"{path} has no runs")
    for run in runs:
        unknown = sorted(set(run) - TESTED_KEYS)
        if unknown:
            raise BuildError(f"{path}: a run has unknown keys: {', '.join(unknown)}")
        for key in ("hardware", "firmware", "date", "smoke"):
            if not run.get(key):
                raise BuildError(f"{path}: a run has no {key}")
        if run["smoke"] != "passed":
            raise BuildError(f"{path}: a run's smoke test says {run['smoke']!r}; only a passed run is recorded")
    return record


def assemble_boards(root: Path, boards: dict[str, Path], version: str, tree: Tree, library: str, local: frozenset[str]) -> None:
    for name, folder in sorted(boards.items()):
        if name in tree.packages:
            raise BuildError(f"two packages are named {name!r}: {tree.packages[name]} and {folder.relative_to(root)}/")
        tree.packages[name] = f"{folder.relative_to(root).as_posix()}/"
        destination = tree.path / name
        destination.mkdir(parents=True)
        manifest = (folder / "manifest.py").read_text(encoding="utf-8")
        (destination / "manifest.py").write_text(point_requires_at_library(manifest, local, library), encoding="utf-8")
        for path in sorted(folder.iterdir()):
            if path.is_file() and _publishable(path):
                shutil.copy2(path, destination / path.name)
    desktop = root / DESKTOP_BOARD_DIR
    if desktop.is_dir():
        if DESKTOP_BOARD_PACKAGE in tree.packages:
            raise BuildError(f"two packages are named {DESKTOP_BOARD_PACKAGE!r}")
        tree.packages[DESKTOP_BOARD_PACKAGE] = f"{DESKTOP_BOARD_DIR}/"
        tree.desktop_only.add(DESKTOP_BOARD_PACKAGE)
        destination = tree.path / DESKTOP_BOARD_PACKAGE
        destination.mkdir(parents=True)
        payloads = []
        for path in sorted(filter(_publishable, desktop.iterdir()), key=lambda p: p.name):
            _copy(path, destination / path.name)
            payloads.append(_payload(path))
        (destination / "manifest.py").write_text(
            render_manifest(
                description="The board config for every desktop, browser and Android host: AutoDisplay picks the window",
                version=version,
                pypi=None,
                requires=("omnipython-desktop",),
                payloads=tuple(payloads),
                library=library,
                local=local,
            ),
            encoding="utf-8",
        )


def assemble_drivers(root: Path, drivers: dict[str, Driver], tree: Tree, library: str, local: frozenset[str]) -> None:
    for name, driver in sorted(drivers.items()):
        if name in tree.packages:
            raise BuildError(f"two packages are named {name!r}: {tree.packages[name]} and {DRIVERS_FILE} [{name}]")
        tree.packages[name] = f"{DRIVERS_DIR}/{driver.modules[0]}"
        if driver.index_deps:
            tree.lock_deps[name] = driver.index_deps
        destination = tree.path / name
        destination.mkdir(parents=True)
        payloads = []
        for module in driver.modules:
            target = Path(module).name
            if (destination / target).exists():
                raise BuildError(f"{DRIVERS_FILE} [{name}] installs two files named {target}")
            source = root / DRIVERS_DIR / module
            check_source_version(source)
            shutil.copy2(source, destination / target)
            payloads.append(f'module("{target}")')
        (destination / "manifest.py").write_text(
            render_manifest(
                description=driver.description,
                version=driver.version,
                pypi=None,
                requires=driver.requires,
                payloads=tuple(payloads),
                library=library,
                local=local,
            ),
            encoding="utf-8",
        )


def tested_packages(boards: dict[str, Path], deps: dict[str, list[str]]) -> dict[str, str]:
    """Which board and driver packages publish to the main index, and why.

    A board is tested when it carries a tested record. Whatever a tested board
    depends on comes with it (its drivers ran in its smoke test), so the main
    index can always install everything a tested package names.
    """
    tested: dict[str, str] = {}
    pending = [(name, f"{name}'s {TESTED_FILE}") for name, folder in sorted(boards.items()) if read_tested(folder)]
    while pending:
        name, why = pending.pop(0)
        if name in tested:
            continue
        tested[name] = why
        pending.extend((dep, f"used by tested {name}") for dep in deps.get(name, ()))
    return tested


# ---------------------------------------------------------------------------
# Fetching the pinned sources


def fetch(pinned: Pinned, cache: Path) -> Path:
    """A shallow clone of the pinned tag, reused while the tag is unchanged."""
    destination = cache / f"{pinned.name}-{pinned.ref}"
    if (destination / ".git").is_dir():
        return destination
    if destination.exists():
        shutil.rmtree(destination)
    cache.mkdir(parents=True, exist_ok=True)
    url = f"https://github.com/{pinned.repository}.git"
    print(f"fetch {pinned.name}: {pinned.repository} {pinned.ref}", flush=True)
    subprocess.run(
        ["git", "-c", "advice.detachedHead=false", "clone", "--quiet", "--depth", "1", "--branch", pinned.ref, url, str(destination)],
        check=True,
    )
    return destination


# ---------------------------------------------------------------------------
# Reading a manifest.py: the subset of MicroPython's tools/manifestfile.py
# that a package for mip uses. Anything else in a manifest is an error here.


@dataclass
class ManifestFile:
    full_path: Path
    target_path: str
    metadata: dict
    opt: int | None


class _Options:
    """The options an included manifest reads, with defaults for unset values."""

    def __init__(self, **kwargs) -> None:
        self.__dict__.update(kwargs)

    def defaults(self, **kwargs) -> None:
        for name, value in kwargs.items():
            self.__dict__.setdefault(name, value)


class Manifest:
    def __init__(self, library: str, library_path: Path, upstream: Path | None, native_companions: bool = False):
        self.native_companions = native_companions
        self.library = library
        self.library_path = library_path
        self.upstream = upstream
        self.files: list[ManifestFile] = []
        self.deps: list[str] = []
        # {dep: the oldest version of it that will do}, from require(name, version=">=X").
        self.minimums: dict[str, str] = {}
        self.left_out: list[str] = []
        self._visited: set[Path] = set()
        self._metadata: list[dict] = [{}]
        self._here: list[Path] = []

    # The manifest API.

    def metadata(self, **kwargs) -> None:
        self._metadata[-1].update(kwargs)

    def require(self, name: str, version=None, pypi=None, library=None, **kwargs) -> None:
        if library is not None and library != self.library:
            raise BuildError(f"require({name!r}, library={library!r}): the only library here is {self.library!r}")
        candidate = self.library_path / name / "manifest.py"
        if candidate.is_file():
            # One of ours: the package JSON names it in "deps" and mip installs
            # it from the same index, so a driver fixed once reaches every board
            # that uses it. Its files are not folded in here.
            if name not in self.deps:
                self.deps.append(name)
            if version is not None:
                self.minimums[name] = minimum_of(name, version)
            return
        if library is not None:
            raise BuildError(f"require({name!r}, library={library!r}): no such package in the library")
        if self.upstream is not None:
            for folder in UPSTREAM_LIBRARY_DIRS:
                for dirpath, dirnames, filenames in os.walk(self.upstream / folder):
                    dirnames.sort()
                    if os.path.basename(dirpath) == name and "manifest.py" in filenames:
                        self.include(Path(dirpath) / "manifest.py", is_require=True)
                        return
            raise BuildError(f"require({name!r}): not in this library nor in {self.upstream}")
        # Not ours, and no upstream checkout to take it from: mip can't fetch
        # a dependency from a second index, so it stays out and is reported.
        if name not in self.left_out:
            self.left_out.append(name)

    def include(self, manifest_path, is_require: bool = False, **kwargs) -> None:
        if not isinstance(manifest_path, (str, Path)):
            for item in manifest_path:
                self.include(item, **kwargs)
            return
        path = self._resolve(manifest_path)
        if path.is_dir():
            path = path / "manifest.py"
        if path in self._visited:
            return
        self._visited.add(path)
        if is_require:
            self._metadata.append({})
        self._here.append(path.parent)
        try:
            code = compile(path.read_text(encoding="utf-8"), str(path), "exec")
            exec(
                code,
                {
                    "__builtins__": __builtins__,
                    "metadata": self.metadata,
                    "require": self.require,
                    "include": self.include,
                    "package": self.package,
                    "module": self.module,
                    **({"c_module": lambda *args, **kwargs: None} if self.native_companions else {}),
                    "options": _Options(**kwargs),
                    "open": self._open,
                },
            )
        except BuildError:
            raise
        except Exception as exc:
            raise BuildError(f"{path}: {type(exc).__name__}: {exc}") from None
        finally:
            self._here.pop()
            if is_require:
                self._metadata.pop()

    def package(self, package_path: str, files=None, base_path: str = ".", opt=None) -> None:
        base = self._resolve(base_path)
        if files is not None:
            for name in files:
                target = os.path.join(package_path, name) if package_path else name
                self._add(base / target, target, opt)
            return
        start = base / package_path if package_path else base
        if not start.is_dir():
            raise BuildError(f"package({package_path!r}): {start} is not a directory")
        for dirpath, dirnames, filenames in os.walk(start, followlinks=True):
            dirnames.sort()
            for name in sorted(filenames):
                if os.path.splitext(name)[1].lower() == ".py":
                    full = Path(dirpath) / name
                    self._add(full, full.relative_to(base).as_posix(), opt)

    def module(self, module_path: str, base_path: str = ".", opt=None) -> None:
        if os.path.splitext(module_path)[1].lower() != ".py":
            raise BuildError(f"module({module_path!r}): a module must be a .py file")
        self._add(self._resolve(base_path) / module_path, module_path, opt)

    # Helpers.

    def _open(self, path, *args, **kwargs):
        # MicroPython runs a manifest with its own directory as the cwd.
        return self._resolve(path).open(*args, **kwargs)

    def _resolve(self, path) -> Path:
        path = Path(path)
        if not path.is_absolute() and self._here:
            path = self._here[-1] / path
        return path.resolve()

    def _add(self, full: Path, target: str, opt) -> None:
        if not full.is_file():
            raise BuildError(f"{full} does not exist")
        if not target.endswith(".py"):
            raise BuildError(f"{target}: only .py files can be installed")
        self.files.append(ManifestFile(full, target.replace(os.sep, "/"), self._metadata[-1], opt))


def read_manifest(library: str, library_path: Path, name: str, upstream: Path | None) -> Manifest:
    manifest = Manifest(library, library_path, upstream)
    manifest.include(library_path / name / "manifest.py")
    return manifest


# ---------------------------------------------------------------------------
# Compiling the index


class MpyCross:
    """One mpy-cross, and the index channel its files go on.

    MicroPython's channel is its bytecode version, ``6``. CircuitPython's
    mpy-cross writes ``.mpy`` files only CircuitPython reads, and Adafruit
    builds its bundle once per CircuitPython major, so its channel is named for
    the major as the bundle names it: ``10.x``. ``circuitpython`` says which
    kind the caller expects, so one passed in the wrong place is refused.
    """

    def __init__(self, path: str | None, circuitpython: bool = False):
        if not circuitpython:
            path = path or os.environ.get("MPY_CROSS") or shutil.which("mpy-cross")
        if not path:
            raise BuildError("mpy-cross not found: pip install mpy-cross, or pass --mpy-cross")
        self.path = path
        out = subprocess.run([path, "--version"], check=True, capture_output=True, text=True).stdout
        match = re.search(r"mpy v(\d+)(?:\.(\d+))?", out)
        if not match:
            raise BuildError(f"can't read the bytecode version from {path} --version: {out.strip()}")
        self.banner = out.strip()
        self.mpy_version = match.group(1)
        major = re.match(r"CircuitPython (\d+)\.", self.banner)
        if circuitpython and not major:
            raise BuildError(f"{path} is not CircuitPython's mpy-cross: {self.banner}")
        if major and not circuitpython:
            raise BuildError(f"{path} is CircuitPython's mpy-cross; pass it with --cp-mpy-cross: {self.banner}")
        self.channel = f"{major.group(1)}.x" if major else self.mpy_version

    def compile(self, source: Path, target_path: str, dest: Path, opt) -> None:
        args = [self.path, "-s", target_path, "-o", str(dest)]
        if opt is not None:
            args.append(f"-O{opt}")
        args.append(str(source))
        result = subprocess.run(args, capture_output=True, text=True)
        if result.returncode != 0:
            raise BuildError(f"mpy-cross failed on {target_path}:\n{result.stdout}{result.stderr}")


#: A decorator that needs mpy-cross -march: the file ships as .py instead.
_NATIVE_EMITTER = re.compile(r"^\s*@micropython\.(?:native|viper|asm_\w+)\b", re.MULTILINE)


def tagged_source(path: Path, version: str | None) -> bytes:
    """The file as mip installs its .py: with __version__ appended, as micropython-lib does."""
    with open(path, encoding="utf-8") as handle:  # universal newlines, as manifestfile reads it
        contents = handle.read()
    if version and "__version__ =" not in contents:
        contents += "\n\n__version__ = {}\n".format(repr(version))
    return contents.encode("utf-8")


def _write_hashed(data: bytes, file_dir: Path, prefix: int, where: str) -> str:
    digest = hashlib.sha256(data).hexdigest()
    short = digest[:prefix]
    path = file_dir / short[:2] / short
    if path.exists():
        if path.read_bytes() != data:
            raise BuildError(f"hash collision at {short} ({where}); raise --hash-prefix")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return short


def _write_json(obj, path: Path, minify: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(obj, handle, indent=None if minify else 2, separators=(",", ":") if minify else None)
        handle.write("\n")


@dataclass
class Compiled:
    """What compile_index learned about each package."""

    left_out: dict[str, list[str]] = field(default_factory=dict)  # requires not in this library
    deps: dict[str, list[str]] = field(default_factory=dict)  # requires that are


def assemble_cp_configs(root: Path, out: Path, version: str, prefix: int, channels: tuple[str, ...] = ()) -> dict[str, bool]:
    """Publish the CircuitPython board configs into the index at out. Returns {name: tested}.

    Each config is named ``cp-<folder>``, since several share a folder name with
    a MicroPython config. Its files go on the index as the ones its generated
    package.json names by URL, as source, on the ``py`` channel and on each
    CircuitPython ``.mpy`` channel in ``channels``, so a board that takes its
    major's ``.mpy`` files finds its config beside them. It counts as tested
    with a tested.json beside it, as a board does.
    """
    base = root / BOARD_ROOT / "cp"
    names: dict[str, bool] = {}
    if not base.is_dir():
        return names
    entries = []
    for installer in sorted(base.rglob("package.json")):
        folder = installer.parent
        name = CP_PREFIX + folder.name
        if name in names:
            raise BuildError(f"two CircuitPython configs are named {folder.name!r}")
        body = json.loads(installer.read_text(encoding="utf-8"))
        hashes = []
        source = f"github:{GITHUB_REPO}/"
        for target, url in body["urls"]:
            if not url.startswith(source):
                raise BuildError(f"{installer.relative_to(root)}: {url} is not in this repository")
            path = root / url[len(source) :]
            hashes.append([target, _write_hashed(path.read_bytes(), out / "file", prefix, f"{name}: {target}")])
        package = {"v": PACKAGE_JSON_VERSION, "hashes": hashes, "version": version}
        if body.get("deps"):
            package["deps"] = body["deps"]
        if body.get("circuitpython"):
            package["circuitpython"] = body["circuitpython"]
        for kind in ("py", *channels):
            for stem in ("latest", version):
                _write_json(package, out / "package" / kind / name / f"{stem}.json", minify=True)
        entries.append(
            {
                "name": name,
                "version": version,
                "author": "",
                "description": body.get("description", ""),
                "license": "MIT",
                "versions": {kind: [version] for kind in ("py", *channels)},
                "path": name,
            }
        )
        names[name] = read_tested(folder) is not None
    index = json.loads((out / "index.json").read_text(encoding="utf-8"))
    taken = {entry["name"] for entry in index["packages"]}
    clash = sorted(taken & set(names))
    if clash:
        raise BuildError(f"a CircuitPython config is named like a package already on the index: {', '.join(clash)}")
    for entry in entries:
        entry.update({"kind": "board", "tested": names[entry["name"]], "interpreter": "circuitpython"})
    index["packages"] = sorted(index["packages"] + entries, key=lambda entry: entry["name"])
    _write_json(index, out / "index.json", minify=False)
    return names


def cp_mpy_crosses(paths: list[str] | None) -> list[MpyCross]:
    """CircuitPython's mpy-cross for each major the index compiles for, from --cp-mpy-cross or $CP_MPY_CROSS.

    None given means no CircuitPython channel: CircuitPython boards take ``py``.
    """
    if not paths:
        paths = [p for p in os.environ.get("CP_MPY_CROSS", "").split(os.pathsep) if p]
    crosses = [MpyCross(path, circuitpython=True) for path in paths]
    channels = [cross.channel for cross in crosses]
    for channel in channels:
        if channels.count(channel) > 1:
            raise BuildError(f"two CircuitPython mpy-cross programs are both for {channel}")
    return sorted(crosses, key=lambda cross: int(cross.channel.split(".")[0]))


def _bundle_cycles(tree: Tree, deps: dict[str, list[str]]) -> Iterator[list[str]]:
    """Yield groups of bundle members that can all reach each other."""
    for members in tree.bundle_members:
        local = {name: set(deps[name]) & members for name in members}
        reachable = {}
        for name in members:
            seen = set()
            pending = list(local[name])
            while pending:
                dep = pending.pop()
                if dep not in seen:
                    seen.add(dep)
                    pending.extend(local[dep])
            reachable[name] = seen
        remaining = set(members)
        for name in sorted(members):
            if name in remaining and name in reachable[name]:
                group = sorted(dep for dep in reachable[name] if name in reachable[dep])
                yield group
                remaining.difference_update(group)


def _merge_bundle_cycles(
    tree: Tree, bodies: dict[str, dict[str, dict]], deps: dict[str, list[str]],
    floors: dict[str, dict[str, str]], pins: dict[str, dict[str, str]],
) -> None:
    """Give mutually dependent members one payload and keep each name installable."""
    for group in _bundle_cycles(tree, deps):
        keeper, *aliases = group
        # Every entry point previously reached all these files and requirements.
        # Keep the aliases pinned to the same release of the shared payload.
        internal = {name: [dep for dep in deps[name] if dep in group] for name in group}
        for needs in (floors, pins):
            required = index_needs(keeper, internal, needs)
            needs[keeper] = {dep: version for dep, version in required.items() if dep not in group}
        deps[keeper] = list(dict.fromkeys(dep for name in group for dep in deps[name] if dep not in group))
        for channel in bodies.values():
            package = channel[keeper]
            for name in group:
                kept = set(channel[name]) - {
                    "v", "hashes", "upstream", "circuitpython", "version", "deps", "requires", "exec_heap",
                }
                if kept:
                    raise BuildError(f"{name} can't share a payload with {keeper}: it also has {sorted(kept)}")
            for key in ("hashes", "upstream", "circuitpython"):
                combined = list(dict.fromkeys(tuple(item) for name in group for item in channel[name].get(key, ())))
                if combined:
                    package[key] = combined
            compatibility = {}
            required = list(dict.fromkeys(feature for name in group for feature in channel[name].get("requires", ())))
            if required:
                compatibility["requires"] = required
            heap = max(channel[name].get("exec_heap", 0) for name in group)
            if heap:
                compatibility["exec_heap"] = heap
            # An alias can be the named install, so omip must check it too.
            package.update(compatibility)
            for alias in aliases:
                channel[alias] = {
                    "v": PACKAGE_JSON_VERSION, "hashes": [], "version": package["version"], **compatibility,
                }
        for alias in aliases:
            deps[alias] = [keeper]
            floors[alias] = {}
            pins[alias] = {keeper: bodies["py"][keeper]["version"]}


def index_dependencies(tree: Tree, name: str, manifest: Manifest) -> list[str]:
    """Resolve dependencies for the index while keeping freeze requirements intact."""
    if name in tree.index_aliases:
        return [tree.index_aliases[name]]
    needs = tree.needs.get(name)
    deps = [*(needs["deps"] if needs else manifest.deps), *tree.lock_deps.get(name, ())]
    # Repo families still use the selective names in their freeze manifests.
    # Keep external packages' dependency declarations as released.
    if needs is None:
        deps = [tree.index_aliases.get(dep, dep) for dep in deps]
    return list(dict.fromkeys(deps))


def compile_index(
    tree: Tree, out: Path, mpy_crosses: list[MpyCross], library: str, upstream: Path | None, prefix: int
) -> Compiled:
    """Compile every package in the tree into one index at ``out``.

    Each package goes on the ``py`` channel as source and on one channel for
    each mpy-cross, compiled by it.
    """
    file_dir = out / "file"
    compiled_info = Compiled()
    left_out = compiled_info.left_out
    entries = []
    # Each package's floors, {dep: oldest version}, and its version, for index.json's needs.
    floors_of: dict[str, dict[str, str]] = {}
    pins_of: dict[str, dict[str, str]] = {}
    versions_of: dict[str, str] = {}
    bodies: dict[str, dict[str, dict]] = {kind: {} for kind in ("py", *(cross.channel for cross in mpy_crosses))}
    with tempfile.TemporaryDirectory(prefix="libbuild-") as scratch:
        scratch_dir = Path(scratch)
        for name in sorted(tree.packages):
            manifest = read_manifest(library, tree.path, name, upstream)
            top = manifest._metadata[0]
            version = top.get("version") or ""
            if not version:
                raise BuildError(f"{name}/manifest.py has no version")
            if manifest.left_out:
                left_out[name] = manifest.left_out
            py_hashes: list[list[str]] = []
            compiled_hashes: dict[str, list[list[str]]] = {cross.channel: [] for cross in mpy_crosses}
            seen: dict[str, Path] = {}
            for item in () if name in tree.index_aliases else manifest.files:
                if item.target_path in seen:
                    if seen[item.target_path].resolve() == item.full_path.resolve():
                        continue
                    raise BuildError(f"{name}: {item.target_path} comes from both {seen[item.target_path]} and {item.full_path}")
                seen[item.target_path] = item.full_path
                data = tagged_source(item.full_path, item.metadata.get("version"))
                where = f"{name}: {item.target_path}"
                py_hash = _write_hashed(data, file_dir, prefix, where)
                py_hashes.append([item.target_path, py_hash])
                if _NATIVE_EMITTER.search(data.decode("utf-8")):
                    if name in tree.native_only:
                        raise BuildError(f"{where}: native companions must compile to bytecode")
                    # Native and viper code compile for one architecture only,
                    # and an index serves every board of a bytecode version, so
                    # the file ships as source and compiles on the board.
                    for hashes in compiled_hashes.values():
                        hashes.append([item.target_path, py_hash])
                    continue
                tagged = scratch_dir / "tagged.py"
                tagged.write_bytes(data)
                compiled = scratch_dir / "tagged.mpy"
                for cross in mpy_crosses:
                    cross.compile(tagged, item.target_path, compiled, item.opt)
                    compiled_hashes[cross.channel].append(
                        [item.target_path[:-2] + "mpy", _write_hashed(compiled.read_bytes(), file_dir, prefix, where)]
                    )
            for target_path, full_path in tree.micropython_files.get(name, ()):
                if target_path in seen:
                    raise BuildError(f"{name}: {target_path} comes from both {seen[target_path]} and {full_path}")
                seen[target_path] = full_path
                data = tagged_source(full_path, version)
                where = f"{name}: {target_path}"
                if _NATIVE_EMITTER.search(data.decode("utf-8")):
                    short = _write_hashed(data, file_dir, prefix, where)
                    for cross in mpy_crosses:
                        if not cross.channel.endswith(".x"):
                            compiled_hashes[cross.channel].append([target_path, short])
                    continue
                tagged = scratch_dir / "tagged.py"
                tagged.write_bytes(data)
                compiled = scratch_dir / "tagged.mpy"
                for cross in mpy_crosses:
                    if not cross.channel.endswith(".x"):
                        cross.compile(tagged, target_path, compiled, 0)
                        compiled_hashes[cross.channel].append(
                            [target_path[:-2] + "mpy", _write_hashed(compiled.read_bytes(), file_dir, prefix, where)]
                        )
            for target_path, full_path in tree.data.get(name, ()):
                # Not Python: the same file in every channel.
                if target_path in seen:
                    raise BuildError(f"{name}: {target_path} comes from both {seen[target_path]} and {full_path}")
                seen[target_path] = full_path
                short = _write_hashed(full_path.read_bytes(), file_dir, prefix, f"{name}: {target_path}")
                for hashes in (*compiled_hashes.values(), py_hashes):
                    hashes.append([target_path, short])
            needs = tree.needs.get(name)
            deps = index_dependencies(tree, name, manifest)
            for dep in deps:
                if dep not in tree.packages:
                    raise BuildError(f"{name} needs {dep!r}, which isn't on the index")
            compiled_info.deps[name] = list(deps)
            floors = {**tree.minimums.get(name, {}), **manifest.minimums}
            floors_of[name] = {}
            for dep, floor in floors.items():
                if needs is None:
                    dep = tree.index_aliases.get(dep, dep)
                if dep in deps:
                    previous = floors_of[name].get(dep)
                    if previous is None or version_key(floor) > version_key(previous):
                        floors_of[name][dep] = floor
            versions_of[name] = version
            siblings = tree.release_groups.get(name, ())
            pins_of[name] = {dep: version for dep in deps if dep in siblings}
            # What the package needs from micropython-lib. mip and mpremote
            # stop at the first dep they can't find on the index they were
            # given, so these aren't deps: only omip reads this key.
            if needs:
                needed = list(needs["upstream"])
            else:
                needed = [*manifest.left_out, *(n for n in tree.upstream.get(name, ()) if n not in manifest.left_out)]
            # What it needs from Adafruit's bundle on CircuitPython, in
            # place of those. Only omip on CircuitPython reads this key.
            adafruit = list(needs["circuitpython"]) if needs and needs["circuitpython"] else list(tree.circuitpython.get(name, ()))
            native = _native_hashes(name, tree.native.get(name), compiled_hashes, mpy_crosses, file_dir, prefix)
            if name in tree.native_only:
                py_hashes = []
                compiled_hashes = {channel: [] for channel in compiled_hashes}
                if native:
                    builds = next(iter(native.values()))
                    for channel in (*compiled_hashes, "py"):
                        native.setdefault(channel, builds)
            elif native and not py_hashes:
                # Nothing but the native module: .py, which mpy=False asks for, has it too.
                native["py"] = next(iter(native.values()))
            for kind, hashes in (*compiled_hashes.items(), ("py", py_hashes)):
                body = {"v": PACKAGE_JSON_VERSION, "hashes": hashes, "version": version}
                if kind == "py" and name == "omnipython-stock":
                    body["micropython"] = [[f"github:{GITHUB_REPO}/{source}", f"v{version}"] for source in STOCK_MICROPYTHON]
                if kind in native:
                    # Only omip reads this key: mip and mpremote take hashes.
                    body["native"] = {}
                    body["native_v2"] = native[kind]
                if tree.urls.get(name):
                    body["urls"] = tree.urls[name]
                if tree.url_hashes.get(name):
                    # Only omip reads this key: mip fetches each URL every time.
                    body["url_hashes"] = tree.url_hashes[name]
                if needed:
                    body["upstream"] = [[dep, "latest"] for dep in needed]
                if adafruit:
                    body["circuitpython"] = [[dep, "latest"] for dep in adafruit]
                # A package that isn't a library names its own folder, which
                # omip puts beside the library folder: an app goes in /apps.
                if tree.targets.get(name):
                    body["target"] = tree.targets[name]
                if tree.stands_in_for.get(name):
                    body["stands_in_for"] = tree.stands_in_for[name]
                if name in tree.desktop_only:
                    body["desktop_only"] = True
                body.update(tree.requirements.get(name, {}))
                bodies[kind][name] = body
            entries.append(
                {
                    "name": name,
                    "version": version,
                    "author": "",
                    "description": top.get("description") or "",
                    "license": top.get("license") or "MIT",
                    "versions": {kind: [version] for kind in ("py", *compiled_hashes)},
                    "path": name,
                }
            )
    _check_floors(tree, floors_of, versions_of)
    _merge_bundle_cycles(tree, bodies, compiled_info.deps, floors_of, pins_of)
    try:
        TopologicalSorter(compiled_info.deps).prepare()
    except CycleError as exc:
        raise BuildError(f"index dependency cycle: {' -> '.join(exc.args[1])}") from None
    floor_stems: dict[str, set[str]] = {}
    for name, deps in compiled_info.deps.items():
        pairs = []
        for dep in deps:
            floor = floors_of[name].get(dep)
            wanted = pins_of[name].get(dep) or (f">={floor}" if floor else "latest")
            if wanted.startswith(">="):
                floor_stems.setdefault(dep, set()).add(wanted)
            pairs.append([dep, wanted])
        for channel in bodies.values():
            if pairs:
                channel[name]["deps"] = pairs
    for kind, packages in bodies.items():
        for name, body in packages.items():
            # omip enforces the floor. Stock mip asks for it as a file name.
            for stem in ("latest", body["version"], *sorted(floor_stems.get(name, ()))):
                _write_json(body, out / "package" / kind / name / f"{stem}.json", minify=True)
    for entry in entries:
        needs = index_needs(entry["name"], compiled_info.deps, floors_of)
        if needs:
            # Only omip reads this key: outdated() holds back a release whose
            # needs the firmware's frozen copies don't meet, with no JSON to fetch.
            entry["needs"] = [[dep, needs[dep]] for dep in sorted(needs)]
        if entry["name"] in tree.release_groups:
            pins = index_needs(entry["name"], compiled_info.deps, pins_of)
            if pins:
                entry["pins"] = [[dep, pins[dep]] for dep in sorted(pins)]
    updated = int(os.environ.get("SOURCE_DATE_EPOCH") or time.time())
    _write_json({"v": INDEX_JSON_VERSION, "updated": updated, "packages": entries}, out / "index.json", minify=False)
    check_no_overwrites(out, sorted(tree.packages))
    return compiled_info


def _check_floors(tree: Tree, floors_of: dict[str, dict[str, str]], versions_of: dict[str, str]) -> None:
    """Stop the build when applibs.json asks for a version of a dep newer than the one it publishes.

    Every board would refuse that package, since the index has no copy of the
    dep that meets it. A board config's need is held to the same rule by
    ``check``.
    """
    for name, floors in sorted(tree.minimums.items()):
        for dep, floor in sorted(floors.items()):
            published = versions_of.get(dep)
            if published and version_key(floor) > version_key(published):
                raise BuildError(
                    f"{name} needs {dep} {floor}, and this index publishes {dep} {published}, where no board "
                    f"could install {name}: build it once a release of {dep} {floor} or newer is out"
                )


def index_needs(name: str, deps: dict[str, list[str]], floors_of: dict[str, dict[str, str]]) -> dict[str, str]:
    """{dep: oldest version} for every floor package name brings with it, its own and its deps' alike.

    Where two packages ask for the same dep, the newer floor stands, since an
    install has to meet both.
    """
    found: dict[str, str] = {}
    seen: set[str] = set()
    pending = [name]
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        for dep, floor in floors_of.get(current, {}).items():
            if dep not in found or version_key(floor) > version_key(found[dep]):
                found[dep] = floor
        pending.extend(deps.get(current, ()))
    return found


def _native_hashes(
    name: str, release: NativeRelease | None, compiled_hashes: dict[str, list[list[str]]], mpy_crosses: list[MpyCross], file_dir: Path, prefix: int
) -> dict[str, dict[str, dict[str, dict[str, list[list[str]]]]]]:
    """{channel: {.mpy version: {architecture: {object representation: hashes}}}} for a package with a native release.

    Each architecture's set is its module, then the files of the Python
    package named under ``with``, compiled for that channel. The MicroPython
    channel of the same ``.mpy`` version gets them, since a native module
    loads only where the version and sub-version match, and each
    CircuitPython channel gets a copy that only says they exist.
    """
    if release is None:
        return {}
    major = release.mpy.split(".")[0]
    out: dict[str, dict[str, dict[str, dict[str, list[list[str]]]]]] = {}
    for cross in mpy_crosses:
        if cross.channel != cross.mpy_version or cross.mpy_version != major:
            continue
        compiled = dict(compiled_hashes[cross.channel])
        beside = []
        for path in release.keep:
            target = path[:-2] + "mpy" if path.endswith(".py") else path
            if target == release.module:
                raise BuildError(f"{name}: native companion {path} conflicts with {release.module}")
            if target not in compiled:
                raise BuildError(f"{name}: native_release names {path} under with, and the package has no such file")
            beside.append([target, compiled[target]])
        out[cross.channel] = {
            release.mpy: {
                arch: {representation: [[release.module, _write_hashed(data, file_dir, prefix, f"{name}: {arch}")], *beside]}
                for arch, (data, representation) in release.files.items()
            }
        }
    if not out:
        raise BuildError(f"{name}: its native release is for .mpy {release.mpy}, and no mpy-cross here writes version {major}")
    # CircuitPython loads none of them, and its channels carry them anyway, so
    # omip there can say the package is native elsewhere and it gets the Python one.
    for cross in mpy_crosses:
        if cross.channel not in out and cross.channel != cross.mpy_version:
            out[cross.channel] = next(iter(out.values()))
    return out


def check_no_overwrites(index: Path, names: list[str]) -> None:
    """Refuse a package that installs a file one of its deps installs differently.

    mip installs a package's own files first and its deps after, so the dep's
    copy would win: a host board config would be replaced by the desktop one.
    """
    for kind_dir in sorted((index / "package").iterdir()):
        for name in names:
            path = kind_dir / name / "latest.json"
            if not path.is_file():
                continue
            seen: dict[tuple[str, str], tuple[str, str]] = {}
            stack = [name]
            visited: set[str] = set()
            while stack:
                current = stack.pop(0)
                if current in visited:
                    continue
                visited.add(current)
                body = json.loads((kind_dir / current / "latest.json").read_text(encoding="utf-8"))
                # A package with a target of its own installs into that folder, not the library's.
                folder = body.get("target", "")
                for target, short in body["hashes"]:
                    key = (folder, target)
                    if key in seen and seen[key][1] != short:
                        raise BuildError(
                            f"{name}: {target} comes from both {seen[key][0]} and {current}, with different "
                            f"contents; mip would leave {current}'s"
                        )
                    seen.setdefault(key, (current, short))
                stack.extend(dep for dep, _version in body.get("deps", ()))


def _package_files(index: Path, name: str) -> set[str]:
    hashes = set()
    for kind_dir in (index / "package").iterdir():
        path = kind_dir / name / "latest.json"
        if path.is_file():
            body = json.loads(path.read_text(encoding="utf-8"))
            hashes.update(short for _target, short in body["hashes"])
            for builds in body.get("native_v2", {}).values():
                for representations in builds.values():
                    for files in representations.values():
                        hashes.update(short for _target, short in files)
            for builds in body.get("native", {}).values():
                for files in builds.values():
                    hashes.update(short for _target, short in files)
    return hashes


def write_subset(source: Path, out: Path, names: set[str], marks: dict[str, dict]) -> None:
    """Copy the named packages, and only the files they use, from one index into another."""
    data = json.loads((source / "index.json").read_text(encoding="utf-8"))
    for kind_dir in sorted((source / "package").iterdir()):
        for name in sorted(names):
            if (kind_dir / name).is_dir():
                shutil.copytree(kind_dir / name, out / "package" / kind_dir.name / name)
    for name in sorted(names):
        for short in _package_files(source, name):
            target = out / "file" / short[:2] / short
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source / "file" / short[:2] / short, target)
    entries = [dict(entry, **marks.get(entry["name"], {})) for entry in data["packages"] if entry["name"] in names]
    _write_json({"v": data["v"], "updated": data["updated"], "packages": entries}, out / "index.json", minify=False)


def mark_entries(index: Path, marks: dict[str, dict]) -> None:
    path = index / "index.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["packages"] = [dict(entry, **marks.get(entry["name"], {})) for entry in data["packages"]]
    _write_json(data, path, minify=False)


def _flatten(index: Path, kind: str, name: str, seen: set[str] | None = None) -> list[list[str]]:
    """A package's files with its deps' files, the way mip installs them."""
    seen = set() if seen is None else seen
    if name in seen:
        return []
    seen.add(name)
    path = index / "package" / kind / name / "latest.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    files = [list(item) for item in body["hashes"]]
    for dep, _version in body.get("deps", ()):
        files.extend(_flatten(index, kind, dep, seen))
    return files


def write_pyscript_toml(index: Path, base_url: str, packages: tuple[str, ...], out: Path) -> int:
    """A PyScript [files] table that fetches the desktop stack's .py files from the index."""
    lines = [
        "# The OmniPython desktop stack for PyScript, served by the package index.",
        "# Written by tools/libbuild.py with the index it points at. Do not edit by hand.",
        "",
        "[files]",
    ]
    seen: set[str] = set()
    targets: dict[str, str] = {}
    for name in packages:
        for target, short in _flatten(index, "py", name, seen):
            if target in targets and targets[target] != short:
                raise BuildError(f"{target} comes from two packages with different contents")
            targets[target] = short
    for target, short in sorted(targets.items()):
        lines.append(f'"{base_url}/file/{short[:2]}/{short}" = "/lib/{target}"')
    lines.append("")
    out.write_text("\n".join(lines), encoding="utf-8")
    return len(targets)


def source_link(origin: str) -> tuple[str, str] | None:
    """(label, URL) of where a package's source is on GitHub, from where the build says it came from.

    Origins read ``lib/``, ``packages/palettes/``, ``drivers/x.py``, ``PyDevices/repo@ref``
    or ``PyDevices/repo@ref lib/name``: a pinned package carries the repository
    and tag it was built from, and anything else is this repository's main branch.
    """
    first, _, rest = origin.partition(" ")
    if "@" in first:
        repo, ref = first.split("@", 1)
        path = rest.split(" ", 1)[0] if "/" in rest.split(" ", 1)[0] else ""
    elif first:
        repo, ref, path = GITHUB_REPO, "main", first
    else:
        return None
    path = path.strip("/")
    label = f"{repo}/{path}" if path else repo
    url = f"https://github.com/{repo}/tree/{ref}" + (f"/{path}" if path else "")
    return label, url


def write_landing_page(out: Path, base_url: str, entries: list[dict], sources: dict[str, str] | None = None) -> None:
    sources = sources or {}

    def source_cell(name: str) -> str:
        link = source_link(sources[name]) if name in sources else None
        if link is None:
            return ""
        label, url = link
        return f'<a href="{html.escape(url)}">{html.escape(label)}</a>'

    rows = "\n".join(
        f"<tr><td><code>{html.escape(p['name'])}</code></td><td>{html.escape(p['version'])}</td>"
        f"<td>{html.escape(p['description'])}</td><td>{source_cell(p['name'])}</td></tr>"
        for p in entries
    )
    untested = base_url.endswith("/" + UNTESTED_DIR)
    omip_call = f'omip.install("bledev", index="{base_url}")' if untested else 'omip.install("bledev")'
    omip_example = html.escape(omip_call, quote=False)
    example = html.escape(f'mip.install("omnipython", index="{base_url}")', quote=False)
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>OmniPython package index</title></head>
<body>
<h1>OmniPython package index</h1>
<p>Install <code>omnipython</code> with <code>mip</code>. It carries
<code>omip</code>, which installs everything else by name, with what each
package needs from micropython-lib, or from Adafruit's bundle on CircuitPython:</p>
<pre>import mip
{example}

import omip
{omip_example}</pre>
<p>The Source column links each package to its code on GitHub.</p>
<table><thead><tr><th>Package</th><th>Version</th><th>Description</th><th>Source</th></tr></thead>
<tbody>
{rows}
</tbody></table>
</body></html>
"""
    (out / "index.html").write_text(page, encoding="utf-8")


# ---------------------------------------------------------------------------
# The GitHub installers: each board's package.json, written from its manifest.py
#
# Until the index is served, a board installs with
# mip.install("github:PyDevices/omnipython/<folder>"), which reads the
# package.json beside its manifest.py. They're generated, so the two can't
# disagree; `installers --check` fails when one is stale.

GITHUB_REPO = "PyDevices/omnipython"
#: Where an upstream package a board requires lives in micropython-lib.
UPSTREAM_GITHUB = {
    "sdcard": "micropython/micropython-lib/micropython/drivers/storage/sdcard/sdcard.py",
    "bmi270": "micropython/micropython-lib/micropython/drivers/imu/bmi270/bmi270.py",
}
#: Packages an installer names in "deps" (from mip's index), not by file.
INSTALLER_DEPS = frozenset({"omnipython", "omnipython-desktop", "pygraphics"})
#: Driver modules that stand in on MicroPython for a CircuitPython core module,
#: so a CircuitPython config's installer leaves them out.
CIRCUITPYTHON_CORE_SHIMS = frozenset({"digitalio"})
#: Libraries from Adafruit's bundle that a CircuitPython config may import
#: without the adafruit_ prefix.
ADAFRUIT_UNPREFIXED = frozenset({"neopixel"})


def _board_requires(manifest_path: Path, minimums: dict[str, str] | None = None) -> tuple[list[str], list[str]]:
    """A board manifest's requires and modules, read without a library tree.

    Each ``require(name, version=">=X")`` puts X in minimums, when given.
    """
    requires: list[str] = []
    modules: list[str] = []

    def require(name, version=None, **kwargs):
        requires.append(name)
        if version is not None and minimums is not None:
            minimums[name] = minimum_of(name, version)

    namespace = {
        "metadata": lambda **kwargs: None,
        "require": require,
        "module": lambda path, **kwargs: modules.append(path),
        "package": lambda *args, **kwargs: (_ for _ in ()).throw(BuildError(f"{manifest_path}: a board manifest lists module()s")),
        "include": lambda *args, **kwargs: (_ for _ in ()).throw(BuildError(f"{manifest_path}: include() isn't for board manifests")),
    }
    exec(compile(manifest_path.read_text(encoding="utf-8"), str(manifest_path), "exec"), namespace)
    return requires, modules


def render_installers(root: Path) -> dict[Path, str]:
    """{package.json path: contents} for every board package."""
    boards = find_boards(root)
    drivers = read_drivers(root)
    indexed_deps = INSTALLER_DEPS | set(family_names(root, read_split(root)))
    out: dict[Path, str] = {}
    for name, folder in sorted(boards.items()):
        urls: list[list[str]] = []
        deps: list[list[str]] = []
        seen_files: set[str] = set()

        def add_url(target: str, url: str) -> None:
            if target not in seen_files:
                seen_files.add(target)
                urls.append([target, url])

        def add_board(board: str, top: bool) -> None:
            path = boards[board]
            minimums: dict[str, str] = {}
            requires, modules = _board_requires(path / "manifest.py", minimums)
            folder_url = path.relative_to(root).as_posix()
            for module in modules:
                add_url(module, f"github:{GITHUB_REPO}/{folder_url}/{module}")
            for required in requires:
                if required in indexed_deps:
                    wanted = ">=" + minimums[required] if required in minimums else "latest"
                    if top and [required, wanted] not in deps:
                        deps.append([required, wanted])
                elif required in boards:
                    add_board(required, False)
                elif required in drivers:
                    add_driver(required)
                elif required in UPSTREAM_GITHUB:
                    add_url(Path(UPSTREAM_GITHUB[required]).name, f"github:{UPSTREAM_GITHUB[required]}")
                else:
                    raise BuildError(f"{folder_url}/manifest.py: require({required!r}) has no GitHub installer equivalent")

        def add_driver(driver: str) -> None:
            for module in drivers[driver].modules:
                add_url(Path(module).name, f"github:{GITHUB_REPO}/{DRIVERS_DIR}/{module}")
            for required in drivers[driver].requires:
                add_driver(required)

        add_board(name, True)
        metadata: dict = {}
        exec(
            compile((folder / "manifest.py").read_text(encoding="utf-8"), "manifest", "exec"),
            {"metadata": lambda **kw: metadata.update(kw), "require": lambda *a, **k: None, "module": lambda *a, **k: None},
        )
        body = {
            "urls": urls,
            "deps": deps,
            "version": metadata.get("version", ""),
            "description": metadata.get("description", ""),
            "generated": "from manifest.py by tools/libbuild.py installers; edit manifest.py, not this",
        }
        out[folder / "package.json"] = json.dumps(body, indent=2, ensure_ascii=False) + "\n"
    desktop = root / DESKTOP_BOARD_DIR
    if desktop.is_dir():
        files = sorted(p.name for p in desktop.iterdir() if _publishable(p) and p.is_file())
        body = {
            "urls": [[f, f"github:{GITHUB_REPO}/{DESKTOP_BOARD_DIR}/{f}"] for f in files],
            "deps": [["omnipython-desktop", "latest"]],
            "desktop_only": True,
            "description": "The board config for every desktop, browser and Android host",
            "generated": "by tools/libbuild.py installers",
        }
        out[desktop / "package.json"] = json.dumps(body, indent=2, ensure_ascii=False) + "\n"
    out.update(render_cp_installers(root, drivers))
    out.update(render_stock_package(root))
    return out


# omnipython-stock: the libraries that run on stock MicroPython and CircuitPython
#
# Stock mip reads package.json directly from GitHub and cannot run a manifest.
# The files and deps come from main, so a board on firmware from
# micropython.org or circuitpython.org gets the current
# libraries in one install. It names only modules that have run on stock
# firmware; one joins by its entry here, and `installers --check` fails if the
# package.json no longer matches these entries and the files they name.

STOCK_DIR = "packages/omnipython-stock"
#: (source in this repository, where it lands on the board). A folder brings
#: every module in it that mip-split.toml ships to a board.
STOCK_FILES = (
    ("lib/displaydev/__init__.py", "displaydev/__init__.py"),
    ("lib/displaydev/busdisplay.py", "displaydev/busdisplay.py"),
    ("lib/displaydev/fbdisplay.py", "displaydev/fbdisplay.py"),
    ("lib/displaydev/pixeldisplay.py", "displaydev/pixeldisplay.py"),
    ("lib/displaydev/httpdisplay.py", "displaydev/httpdisplay.py"),
    ("lib/displaydev/_remotepage.py", "displaydev/_remotepage.py"),
    ("lib/displaydev/_domkeys.py", "displaydev/_domkeys.py"),
    ("lib/displaydev/_remotefast.py", "displaydev/_remotefast.py"),
    ("lib/multimer", "multimer"),
    # audiodev's PCM classes and machine.I2S adapter, which board configs import
    # at the top, and sample_out, so audio_out can say it needs audiocore. Not
    # the pump or the host and Bluetooth backends: they need OmniPython
    # firmware, and a 4 MB ESP32's 2 MB filesystem has no room to spare.
    ("lib/audiodev/__init__.py", "audiodev/__init__.py"),
    ("lib/audiodev/i2s_audio.py", "audiodev/i2s_audio.py"),
    ("lib/audiodev/pwm_tone.py", "audiodev/pwm_tone.py"),
    ("lib/audiodev/accel.py", "audiodev/accel.py"),
    ("lib/audiodev/sample_out.py", "audiodev/sample_out.py"),
    ("lib/appdev", "appdev"),
    *((f"lib/{module}", module) for module in (UMBRELLA_FILE, *UMBRELLA_MODULES)),
    ("lib/boarddev.py", "boarddev.py"),
    ("lib/wifi_manager.py", "wifi_manager.py"),
    ("packages/pdwidgets/lib/pdwidgets", "pdwidgets"),
    ("packages/palettes/lib/palettes", "palettes"),
    ("drivers/bus/machinei2c.py", "machinei2c.py"),
    ("drivers/io_expander/ch422g.py", "ch422g.py"),
    ("drivers/display/ili9341.py", "ili9341.py"),
)
#: Files from other repositories' main branches: (repository, source, where it lands).
STOCK_OTHER_FILES = (
    ("PyDevices/apps", "lib/chatclient/__init__.py", "chatclient/__init__.py"),
    ("PyDevices/apps", "lib/chatclient/web.py", "chatclient/web.py"),
)
#: Whole packages, by their name on the OmniPython index rather than from a
#: repository's main: the index carries pygraphics' native module for each
#: architecture, and omip installs the one that fits the board, or the Python
#: package where none does.
STOCK_DEPS = ("pygraphics",)
#: What only MicroPython takes: the SPI, I2C and 8080 parallel display buses
#: on `machine` (i80bus drives the pins through gpio_pin's register writes),
#: which CircuitPython does with its own `fourwire`, `i2cdisplaybus` and
#: `paralleldisplaybus` (a CircuitPython config that needs i2cbus installs it
#: itself), and CircuitPython's `canio` and `wifi` APIs (wifi_manager uses wifi for power
#: saving).
STOCK_MICROPYTHON = (
    "drivers/bus/spibus.py",
    "drivers/bus/i2cbus.py",
    "drivers/bus/i80bus.py",
    "drivers/bus/gpio_pin.py",
    "lib/canio.py",
    "lib/wifi.py",
    "lib/alarm.py",
)


def _stock_folder(root: Path, source: str, split: dict[str, dict]) -> list[tuple[str, str]]:
    """(source, landing name) for each module of a folder that ships to a board."""
    folder = root / source
    host_only = set(split.get(folder.name, {}).get("host-only", ()))
    found = []
    for path in sorted(folder.rglob("*.py")):
        relative = path.relative_to(folder)
        if relative.parts[0] in ("examples", "tests") or path.stem in host_only or relative.parts[0] in host_only:
            continue
        if not _publishable(path):
            continue
        found.append((path.relative_to(root).as_posix(), relative.as_posix()))
    if not found:
        raise BuildError(f"{STOCK_DIR}: {source} has no modules to ship")
    return found


def _stock_files(root: Path, split: dict[str, dict]) -> list[tuple[str, str]]:
    """The repository's stock modules and their installation paths."""
    files = []
    for source, lands in STOCK_FILES:
        path = root / source
        if path.is_dir():
            files.extend((file, f"{lands}/{name}") for file, name in _stock_folder(root, source, split))
        elif path.is_file():
            files.append((source, lands))
        else:
            raise BuildError(f"{STOCK_DIR}: {source} is gone; take it out of STOCK_FILES in tools/libbuild.py")
    return files


def render_stock_package(root: Path) -> dict[Path, str]:
    """{package.json path: contents} for omnipython-stock."""
    urls = [[lands, f"github:{GITHUB_REPO}/{source}"] for source, lands in _stock_files(root, read_split(root))]
    for repository, source, lands in STOCK_OTHER_FILES:
        urls.append([lands, f"github:{repository}/{source}"])
    for source in STOCK_MICROPYTHON:
        if not (root / source).is_file():
            raise BuildError(f"{STOCK_DIR}: {source} is gone; take it out of STOCK_MICROPYTHON in tools/libbuild.py")
    body = {
        "urls": urls,
        "deps": [[name, "latest"] for name in STOCK_DEPS],
        "micropython": [[f"github:{GITHUB_REPO}/{source}", "main"] for source in STOCK_MICROPYTHON],
        "description": "The OmniPython libraries that run on stock MicroPython and CircuitPython firmware, from main",
        "generated": "by tools/libbuild.py installers; edit STOCK_FILES there, not this",
    }
    return {root / STOCK_DIR / "package.json": json.dumps(body, indent=2, ensure_ascii=False) + "\n"}


def assemble_stock(root: Path, tree: Tree, version: str, library: str, local: frozenset[str]) -> None:
    """Stage the curated stock payload and its MicroPython-only source files."""
    name = "omnipython-stock"
    files = _stock_files(root, read_split(root))
    files += [(str(tree.path / "chatclient" / target), target) for _, _, target in STOCK_OTHER_FILES]
    destination = _claim(tree, name, STOCK_DIR)
    tree.micropython_files[name] = [(Path(source).name, root / source) for source in STOCK_MICROPYTHON]
    for _, source in tree.micropython_files[name]:
        if not source.is_file():
            raise BuildError(f"{STOCK_DIR}: {source} is gone; take it out of STOCK_MICROPYTHON in tools/libbuild.py")
    groups: dict[str, list[str]] = {}
    payloads = []
    for source, target in files:
        _copy(root / source, destination / target)
        parent, _, leaf = target.partition("/")
        if leaf:
            groups.setdefault(parent, []).append(leaf)
        else:
            payloads.append(_payload(destination / target))
    payloads.extend(_files_payload(parent, names) for parent, names in groups.items())
    (destination / "manifest.py").write_text(render_manifest(
        description="Stock firmware libraries", version=version, pypi=None,
        requires=STOCK_DEPS, payloads=tuple(payloads), library=library, local=local,
    ), encoding="utf-8")


# The GitHub installer also serves boards with small writable filesystems.
# ROMFS carries whole index packages so an install can safely skip them.
_STOCK_ROMFS_PACKAGES = (
    "appdev", "audiodev", "displaydev", "omip", "palettes",
    "wifi_manager", *STOCK_DEPS,
    "i2cbus", "machinei2c", "spibus",
)
_STOCK_ROMFS_LIMIT = 512 * 1024


def _stock_romfs_packages(root: Path, tree: Tree, cache: Path, overrides: dict[str, Path]):
    """Yield each selected index package and its portable dependencies."""
    pins = read_lock(root).pinned
    drivers = read_drivers(root)
    pending = list(_STOCK_ROMFS_PACKAGES)
    seen = set()
    for name in pending:
        if name in seen:
            continue
        seen.add(name)
        if name in pins:
            pin = pins[name]
            if pin.native:
                # Native-only packages such as pngio can be installed separately
                # on a matching architecture. They have no portable payload.
                continue
            checkout = overrides.get(name) or fetch(pin, cache)
            source = checkout / "lib" / name
            manifest = Manifest(DEFAULT_LIBRARY_NAME, checkout, None)
            manifest.package(name, base_path=str(source.parent))
            pending.extend(pin.deps)
            yield name, pin.version, manifest.files
        elif name in drivers:
            driver = drivers[name]
            manifest = Manifest(DEFAULT_LIBRARY_NAME, root, None)
            for path in driver.modules:
                manifest.module(Path(path).name, base_path=str(root / DRIVERS_DIR / Path(path).parent))
            pending.extend(driver.requires)
            yield name, driver.version, manifest.files
        else:
            manifest = read_manifest(DEFAULT_LIBRARY_NAME, tree.path, name, None)
            pending.extend(index_dependencies(tree, name, manifest))
            yield name, manifest._metadata[0]["version"], manifest.files


def cmd_stock_romfs(args) -> int:
    """Build the stock MicroPython image with portable bytecode and omip records."""
    try:
        from mpremote.romfs import make_romfs
    except ImportError as exc:
        raise BuildError("stock-romfs needs mpremote with ROMFS support: pip install mpremote==1.29.0") from exc

    root = ROOT
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    cross = MpyCross(args.mpy_cross)
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    output = out / f"omnipython-stock-{version}-mpy{cross.mpy_version}.romfs"
    overrides = _parse_sources(args.source)
    unknown = sorted(set(overrides) - set(STOCK_DEPS))
    if unknown:
        raise BuildError(f"--source names packages stock-romfs doesn't use: {', '.join(unknown)}")
    omip = _omip()
    with tempfile.TemporaryDirectory(dir=out) as folder:
        stage = Path(folder) / "image"
        tree = Tree(Path(folder) / "library")
        tree.path.mkdir()
        lock = read_lock(root)
        assemble_repo_packages(root, lock, version, tree, DEFAULT_LIBRARY_NAME, local_names(root, lock))
        lib = stage / "lib"
        records = lib / omip.RECORDS
        records.mkdir(parents=True)
        (lib / omip._STOCK_ROMFS_MARKER).touch()

        def compile_module(source: Path, target: str, opt) -> str:
            bytecode = Path(target).with_suffix(".mpy")
            dest = lib / bytecode
            if dest.exists():
                raise BuildError(f"two stock modules land at {target}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            # The firmware builds compile these libraries at the same level.
            cross.compile(source, target, dest, 3 if opt is None else opt)
            with dest.open("rb") as compiled:
                header = compiled.read(4)
            if header[:3] != bytes((ord("M"), int(cross.mpy_version), 0)):
                raise BuildError(f"{target} did not compile to portable MicroPython bytecode")
            return bytecode.as_posix()

        tagged_init = Path(folder) / "__init__.py"
        tagged_init.write_bytes(tagged_source(root / "lib" / UMBRELLA_FILE, version))
        modules = 0
        packages = 0
        for name, install_version, files in _stock_romfs_packages(root, tree, Path(args.cache), overrides):
            paths = [
                compile_module(tagged_init if item.target_path == UMBRELLA_FILE else item.full_path,
                               item.target_path, item.opt)
                for item in files
            ]
            lines = [install_version, *sorted(paths)]
            (records / name).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
            modules += len(paths)
            packages += 1
        with redirect_stdout(io.StringIO()):
            image = make_romfs(str(stage), mpy_cross=False)
        if len(image) > _STOCK_ROMFS_LIMIT:
            raise BuildError(f"stock ROMFS needs {len(image):,} bytes, more than the {_STOCK_ROMFS_LIMIT:,}-byte partition")
        draft = stage / output.name
        draft.write_bytes(image)
        draft.replace(output)
    print(f"{output}: {len(image):,} bytes, {modules} modules, {packages} package records")
    return 0


def _docstring_summary(path: Path) -> str:
    import ast

    doc = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8"), str(path))) or ""
    return doc.strip().split("\n", 1)[0].strip()


#: Calls that import a module named by a string, as `_driver("axp2101")` does in
#: a config that has to put /lib ahead of .frozen for the import.
_IMPORTING_CALLS = frozenset({"__import__", "import_module", "_driver"})


def _cp_imports(path: Path) -> set[str]:
    """What a CircuitPython config file imports, by statement or by a call naming the module."""
    import ast

    names = _imports(path)
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), str(path))):
        if isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
            func = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
            if func in _IMPORTING_CALLS and isinstance(node.args[0].value, str):
                names.add(node.args[0].value.split(".")[0])
    return names


def family_module_owners(root: Path) -> dict[str, str]:
    """Map each device import from lib/ to the index package that provides it."""
    owners = {Path(module).stem: "omnipython" for module in UMBRELLA_MODULES}
    owners["omnipython"] = "omnipython"
    for name in family_names(root, read_split(root)):
        if name not in UMBRELLA_ALIASES:
            manifest = read_manifest(DEFAULT_LIBRARY_NAME, root / "packages", name, None)
            for item in manifest.files:
                module = item.target_path.partition("/")[0].removesuffix(".py")
                owners[module] = name
    return owners


def render_cp_installers(root: Path, drivers: dict[str, Driver]) -> dict[Path, str]:
    """{package.json path: contents} for every CircuitPython config folder.

    A CircuitPython config has no manifest.py, so its installer is read from
    what its files import: the drivers in drivers/ by file, Adafruit's
    libraries under "circuitpython" (only omip on CircuitPython reads it), and
    the package that owns each import from lib/. A driver with a
    CircuitPython copy (drivers/<kind>/circuitpython/<name>.py) installs that
    copy in place of the MicroPython one.
    """
    base = root / BOARD_ROOT / "cp"
    if not base.is_dir():
        return {}
    by_module = {Path(module).stem: name for name, driver in drivers.items() for module in driver.modules}
    drivers_root = root / DRIVERS_DIR
    cp_copies = {
        p.stem: p.relative_to(drivers_root).as_posix()
        for p in sorted(drivers_root.glob("*/circuitpython/*.py"))
        if not p.stem.startswith("adafruit_")
    }
    library = family_module_owners(root)
    out: dict[Path, str] = {}

    folders = sorted({p.parent for p in base.rglob("board_*.py")})
    # The modules each config folder has of its own, as board_peripherals.
    in_folders = {
        folder: {p.stem: p for p in folder.iterdir() if p.is_file() and p.suffix == ".py" and _publishable(p)}
        for folder in folders
    }
    for folder in folders:
        files = sorted(in_folders[folder].values())
        own = {p.stem for p in files}
        folder_url = folder.relative_to(root).as_posix()
        urls = [[p.name, f"github:{GITHUB_REPO}/{folder_url}/{p.name}"] for p in files]
        seen_files = {p.name for p in files}
        # A display config named <board>_<display> builds on its board's own
        # folder, <board>, and takes what it imports from there.
        bases = [other for other in folders if folder.name.startswith(other.name + "_")]
        deps: list[list[str]] = []
        adafruit: list[list[str]] = []

        def add_family(name: str) -> None:
            dep = [library[name], "latest"]
            if dep not in deps:
                deps.append(dep)

        def add_driver_families(path: Path) -> None:
            for name in sorted(_cp_imports(path) & library.keys()):
                add_family(name)

        def add_driver(driver: str) -> None:
            if driver in CIRCUITPYTHON_CORE_SHIMS:
                return
            for module in drivers[driver].modules:
                name = Path(module).name
                if name not in seen_files:
                    seen_files.add(name)
                    urls.append([name, f"github:{GITHUB_REPO}/{DRIVERS_DIR}/{module}"])
                    add_driver_families(drivers_root / module)
            for required in drivers[driver].requires:
                add_driver(required)

        pending = sorted(set().union(*(_cp_imports(p) for p in files)) - own)
        looked_at: set[str] = set()
        while pending:
            name = pending.pop(0)
            if name in own or name in looked_at:
                continue
            looked_at.add(name)
            from_base = [other for other in bases if name in in_folders[other]]
            if from_base:
                path = in_folders[from_base[0]][name]
                own.add(name)
                seen_files.add(path.name)
                urls.append([path.name, f"github:{GITHUB_REPO}/{path.relative_to(root).as_posix()}"])
                pending.extend(sorted(_cp_imports(path) - own))
            elif name in cp_copies:
                file = f"{name}.py"
                if file not in seen_files:
                    seen_files.add(file)
                    urls.append([file, f"github:{GITHUB_REPO}/{DRIVERS_DIR}/{cp_copies[name]}"])
                    add_driver_families(drivers_root / cp_copies[name])
            elif name in by_module:
                add_driver(by_module[name])
            elif name.startswith("adafruit_") or name in ADAFRUIT_UNPREFIXED:
                adafruit.append([name, "latest"])
            elif name in library:
                add_family(name)
            elif any(name in modules for other, modules in in_folders.items() if other != folder):
                raise BuildError(
                    f"{folder_url} imports {name}, which only another board's folder has; "
                    f"a config named <board>_<display> takes it from its board's folder, <board>"
                )
        main = folder / "board_config.py"
        body = {
            "urls": urls,
            "deps": deps,
            "circuitpython": adafruit,
            "description": _docstring_summary(main if main.is_file() else files[0]),
            "generated": "from the folder's imports by tools/libbuild.py installers",
        }
        out[folder / "package.json"] = json.dumps(body, indent=2, ensure_ascii=False) + "\n"
    return out


# ---------------------------------------------------------------------------
# The shape check: what CI runs on a board or driver contribution

UPSTREAM_INDEX = "https://micropython.org/pi/v2"


def upstream_names(where: str) -> frozenset[str]:
    """The package names micropython-lib publishes: from its index, or a checkout of it."""
    if re.match(r"^https?://", where):
        url = f"{where.rstrip('/')}/index.json"
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                return frozenset(p["name"] for p in json.loads(response.read())["packages"])
        except (OSError, ValueError, KeyError) as exc:
            raise BuildError(f"can't read micropython-lib's package names from {url}: {exc}") from None
    base = Path(where)
    names = set()
    for folder in UPSTREAM_LIBRARY_DIRS:
        for manifest in (base / folder).rglob("manifest.py"):
            names.add(manifest.parent.name)
    if not names:
        raise BuildError(f"{where} is not a micropython-lib checkout (no packages under {', '.join(UPSTREAM_LIBRARY_DIRS)})")
    return frozenset(names)


def _imports(path: Path) -> set[str]:
    import ast

    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
    except SyntaxError as exc:
        raise BuildError(f"{path}: {exc.msg} (line {exc.lineno})") from None
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
        elif isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
    return names


def check_shape(root: Path, upstream: frozenset[str] | None, library: str = DEFAULT_LIBRARY_NAME) -> list[str]:
    """Every board and driver package, checked the way CI checks a contribution.

    Returns the problems found, in the source's own terms; an empty list is a pass.
    ``upstream`` is micropython-lib's package names, or None to skip the checks
    that need them.
    """
    problems: list[str] = []
    lock = read_lock(root)
    drivers = read_drivers(root)
    boards = find_boards(root)
    for name, folder in sorted(boards.items()):
        try:
            read_tested(folder)
        except BuildError as exc:
            problems.append(str(exc))
    with tempfile.TemporaryDirectory(prefix="libcheck-") as scratch:
        tree = Tree(Path(scratch) / "library")
        tree.path.mkdir(parents=True)
        local = local_names(root, lock)
        version = (root / "VERSION").read_text(encoding="utf-8").strip()
        assemble_repo_packages(root, lock, version, tree, library, local)
        for pinned in lock.pinned.values():
            # Their contents don't matter here, only that the name resolves.
            stub = tree.path / pinned.name
            stub.mkdir()
            (stub / "manifest.py").write_text(f'metadata(version="{pinned.version}")\n', encoding="utf-8")
            tree.packages[pinned.name] = pinned.repository
        assemble_boards(root, boards, version, tree, library, local)
        assemble_drivers(root, drivers, tree, library, local)

        manifests: dict[str, Manifest] = {}
        for name in sorted(set(boards) | set(drivers)):
            try:
                manifests[name] = read_manifest(library, tree.path, name, None)
            except BuildError as exc:
                problems.append(str(exc))

        # A driver OmniPython firmware builds in (the display buses) needn't be
        # required: its package is the pure-Python one, for other firmware.
        driver_modules = {Path(m).stem: name for name, d in drivers.items() for m in d.modules if not d.native}

        def modules_of(name: str, seen: set[str]) -> set[str]:
            if name in seen or name not in manifests:
                return set()
            seen.add(name)
            found = {Path(item.target_path).stem for item in manifests[name].files}
            for dep in manifests[name].deps:
                found |= modules_of(dep, seen)
            found |= set(manifests[name].left_out)
            for dep in manifests[name].left_out:
                found.add(dep)
            return found

        for name, entry in sorted(lock.repo.items()):
            for missing in entry.get("upstream", ()):
                if upstream is not None and missing not in upstream:
                    problems.append(f"{LOCKFILE} repo.{name}: upstream {missing!r} is no package in micropython-lib")

        for name, manifest in sorted(manifests.items()):
            source = tree.packages[name]
            where = source if source.endswith("/") else f"{source} ([{name}] in {DRIVERS_FILE}): "
            if upstream is not None and name in upstream:
                problems.append(
                    f"{where}: the package name {name!r} is micropython-lib's too; pick another so neither shadows the other"
                )
            for missing in manifest.left_out:
                if upstream is not None and missing not in upstream:
                    problems.append(f"{where}: require({missing!r}) names no package, here or in micropython-lib")
            available = modules_of(name, set())
            for item in manifest.files:
                for imported in sorted(_imports(item.full_path)):
                    if imported in available:
                        continue
                    if imported in driver_modules:
                        problems.append(
                            f"{where}{item.target_path}: imports {imported!r} but the package doesn't require "
                            f"{driver_modules[imported]!r}"
                        )
                    elif imported in MOVED_UPSTREAM:
                        problems.append(
                            f"{where}{item.target_path}: imports micropython-lib's {imported!r} but the package doesn't require it"
                        )
            for dep, minimum in sorted(manifest.minimums.items()):
                published = read_manifest(library, tree.path, dep, None)._metadata[0].get("version")
                if published and version_key(minimum) > version_key(published):
                    problems.append(
                        f"{where}: needs {dep} {minimum}, and the index publishes it over {dep} {published}, where no "
                        f"board could install it; merge it once a release of {dep} {minimum} or newer is out"
                    )
            for path in sorted(boards.get(name, Path("/nonexistent")).glob("*.py")):
                if path.name != "manifest.py" and path.name not in {Path(i.target_path).name for i in manifest.files}:
                    problems.append(f"{where}{path.name}: in the folder but not in its manifest.py, so it would never install")
    return problems


# ---------------------------------------------------------------------------
# Commands


def _parse_sources(values: list[str], option: str = "--source") -> dict[str, Path]:
    sources = {}
    for value in values:
        name, sep, path = value.partition("=")
        if not sep:
            raise BuildError(f"{option} takes NAME=PATH, not {value!r}")
        sources[name] = Path(path).resolve()
    return sources


def cmd_build(args) -> int:
    root = Path(args.root).resolve()
    lock = read_lock(Path(args.lock).resolve() if args.lock else root)
    version = args.version or (root / "VERSION").read_text(encoding="utf-8").strip()
    out = Path(args.out).resolve()
    library = args.library_name
    upstream = Path(args.upstream_lib).resolve() if args.upstream_lib else None
    overrides = _parse_sources(args.source)
    unknown = sorted(set(overrides) - set(lock.pinned))
    if unknown:
        raise BuildError(f"--source names packages {LOCKFILE} doesn't pin: {', '.join(unknown)}")
    native_assets = _parse_sources(args.native_assets, "--native-assets")
    unknown = sorted(set(native_assets) - set(lock.pinned))
    if unknown:
        raise BuildError(f"--native-assets names packages {LOCKFILE} doesn't pin: {', '.join(unknown)}")
    mpy_crosses = [] if args.tree_only else [MpyCross(args.mpy_cross), *cp_mpy_crosses(args.cp_mpy_cross)]

    if out.exists():
        shutil.rmtree(out)
    tree = Tree(out / "library")
    tree.path.mkdir(parents=True)
    local = local_names(root, lock)
    assemble_repo_packages(root, lock, version, tree, library, local)
    cache = Path(args.cache).resolve()
    for pinned in lock.pinned.values():
        source = overrides.get(pinned.name) or fetch(pinned, cache)
        assemble_pinned(pinned, source, tree, library, local)
        if not args.tree_only:
            assemble_native(pinned, source, tree, cache, native_assets.get(pinned.name))
    if args.games_source:
        assemble_games(Path(args.games_source).resolve(), tree, library, local)
    assemble_stock(root, tree, version, library, local)
    boards = find_boards(root)
    drivers = read_drivers(root)
    assemble_boards(root, boards, version, tree, library, local)
    assemble_drivers(root, drivers, tree, library, local)
    if args.tree_only:
        print(f"library tree: {tree.path} ({len(tree.packages)} packages)")
        return 0

    # Everything goes in the untested index, so whatever an untested package
    # depends on installs from there too. The main index holds the rest of the
    # library plus the board and driver packages a tested record covers.
    index = out / "index"
    untested = index / UNTESTED_DIR
    compiled = compile_index(tree, untested, mpy_crosses, library, upstream, args.hash_prefix)
    with_desktop = dict(boards)
    if DESKTOP_BOARD_PACKAGE in tree.packages:
        with_desktop[DESKTOP_BOARD_PACKAGE] = root / DESKTOP_BOARD_DIR
    tested = tested_packages(with_desktop, compiled.deps)
    hardware = set(boards) | set(drivers) | ({DESKTOP_BOARD_PACKAGE} if DESKTOP_BOARD_PACKAGE in tree.packages else set())
    marks = {
        name: {"kind": "driver" if name in drivers else "board", "tested": name in tested}
        for name in hardware
    }
    mark_entries(untested, marks)
    cp_channels = tuple(cross.channel for cross in mpy_crosses[1:])
    cp_configs = assemble_cp_configs(root, untested, version, args.hash_prefix, cp_channels)
    main_names = (set(tree.packages) - hardware) | set(tested) | {name for name, ok in cp_configs.items() if ok}
    write_subset(untested, index, main_names, marks)
    entries = json.loads((untested / "index.json").read_text(encoding="utf-8"))["packages"]
    if args.base_url:
        base_url = args.base_url.rstrip("/")
        sources = dict(tree.packages)
        for cp_name in cp_configs:
            found = sorted((root / BOARD_ROOT / "cp").rglob(cp_name[len(CP_PREFIX) :]))
            if found:
                sources[cp_name] = found[0].relative_to(root).as_posix() + "/"
        write_landing_page(index, base_url, [e for e in entries if e["name"] in main_names], sources)
        write_landing_page(untested, f"{base_url}/{UNTESTED_DIR}", entries, sources)
        # From the main index once the desktop board package is tested there.
        source, source_url = (index, base_url) if set(PYSCRIPT_PACKAGES) <= main_names else (untested, f"{base_url}/{UNTESTED_DIR}")
        count = write_pyscript_toml(source, source_url, PYSCRIPT_PACKAGES, index / PYSCRIPT_TOML)
        print(f"pyscript:     {index / PYSCRIPT_TOML} ({count} files)")

    for cross in mpy_crosses:
        print(f"{cross.channel + ':':<13} {cross.banner}")
    print(f"library tree: {tree.path}")
    print(f"index:        {index} ({len(main_names)} packages)")
    print(f"untested:     {untested} ({len(entries)} packages)")
    for entry in entries:
        name = entry["name"]
        files = len(json.loads((untested / "package" / "py" / name / "latest.json").read_text())["hashes"])
        where = "" if name in main_names else "  [untested]"
        print(f"  {name:<40} {entry['version']:<10} {files:>4} files  ({tree.packages.get(name, 'board_configs/cp/')}){where}")
    for name, names in sorted(compiled.left_out.items()):
        print(f"  note: {name} requires {', '.join(names)}, which is not in this library; omip brings it from micropython-lib")
    return 0


def _load_package_json(base: str, kind: str, name: str):
    if re.match(r"^https?://", base):
        url = f"{base.rstrip('/')}/package/{kind}/{name}/latest.json"
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            raise
    path = Path(base) / "package" / kind / name / "latest.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def cmd_compare(args) -> int:
    index = Path(args.index)
    built = json.loads((index / "index.json").read_text(encoding="utf-8"))
    kinds = sorted(p.name for p in (index / "package").iterdir())
    names = args.package or [p["name"] for p in built["packages"]]
    differences = 0
    for name in names:
        for kind in kinds:
            ours = _load_package_json(str(index), kind, name)
            theirs = _load_package_json(args.reference, kind, name)
            label = f"{name} [{kind}]"
            if ours is None and theirs is None:
                # Not published for this kind (a CircuitPython config is py only).
                continue
            if ours is None or theirs is None:
                print(f"{label}: {'missing here' if ours is None else 'missing in the reference'}")
                differences += 1
                continue
            # mip installs a package's deps with it, so compare what lands.
            if not re.match(r"^https?://", args.reference) and Path(args.reference).is_dir():
                theirs = dict(theirs, hashes=_flatten(Path(args.reference), kind, name))
            ours = dict(ours, hashes=_flatten(index, kind, name))
            a = dict(map(tuple, ours["hashes"]))
            b = dict(map(tuple, theirs["hashes"]))
            only_ours = sorted(set(a) - set(b))
            only_theirs = sorted(set(b) - set(a))
            changed = sorted(p for p in set(a) & set(b) if a[p] != b[p])
            same_version = ours["version"] == theirs["version"]
            if not (only_ours or only_theirs or changed) and same_version:
                print(f"{label}: {len(a)} files, identical")
                continue
            differences += 1
            print(f"{label}: DIFFERS")
            if not same_version:
                print(f"    version {ours['version']} here, {theirs['version']} in the reference")
            for path in only_ours:
                print(f"    only here:          {path}")
            for path in only_theirs:
                print(f"    only in reference:  {path}")
            for path in changed:
                print(f"    different content:  {path} ({a[path]} here, {b[path]} in the reference)")
    print(f"{len(names)} packages compared, {differences} with differences")
    return 1 if differences else 0


def cmd_installers(args) -> int:
    root = Path(args.root).resolve()
    rendered = render_installers(root)
    stale = [path for path, text in rendered.items() if not path.is_file() or path.read_text(encoding="utf-8") != text]
    known = set(rendered)
    orphans = [p for p in sorted((root / BOARD_ROOT).rglob("package.json")) if p not in known]
    if args.check:
        for path in stale:
            print(f"stale: {path.relative_to(root)} (run: python tools/libbuild.py installers)")
        for path in orphans:
            print(f"orphan: {path.relative_to(root)} has no manifest.py beside it")
        return 1 if stale or orphans else 0
    for path in stale:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(rendered[path], encoding="utf-8")
    for path in orphans:
        path.unlink()
    print(f"{len(rendered)} installers, {len(stale)} written, {len(orphans)} removed")
    return 0


def cmd_check(args) -> int:
    root = Path(args.root).resolve()
    upstream = None if args.upstream == "none" else upstream_names(args.upstream)
    problems = check_shape(root, upstream)
    boards, drivers = find_boards(root), read_drivers(root)
    for problem in problems:
        print(f"problem: {problem}")
    tested = sum(1 for folder in boards.values() if read_tested(folder))
    print(f"{len(boards)} board packages ({tested} tested), {len(drivers)} driver packages: {len(problems)} problems")
    return 1 if problems else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    build = commands.add_parser("build", help="assemble the library tree and compile the index")
    build.add_argument("--out", default="build/lib", help="output folder; replaced on each build (default build/lib)")
    build.add_argument("--root", default=str(ROOT), help="the repository to build from (default: this one)")
    build.add_argument("--lock", help=f"folder holding {LOCKFILE} (default: --root)")
    build.add_argument("--version", help="version of this repository's packages (default: its VERSION file); a folder package keeps its own")
    build.add_argument("--cache", default=str(ROOT / "build" / "lib-sources"), help="where pinned sources are cloned")
    build.add_argument("--games-source", help="a pinned checkout of the games repository for index publishing")
    build.add_argument("--source", action="append", default=[], metavar="NAME=PATH", help="use a local checkout for a pinned package")
    build.add_argument(
        "--native-assets",
        action="append",
        default=[],
        metavar="NAME=DIR",
        help="a folder holding a pinned package's native release files, in place of downloading them from its release",
    )
    build.add_argument("--mpy-cross", help="the mpy-cross to use (default: $MPY_CROSS, then PATH)")
    build.add_argument(
        "--cp-mpy-cross",
        action="append",
        help="CircuitPython's mpy-cross for one major, which gets a channel named for it (10.x); give one for each major. "
        "Default: the paths in $CP_MPY_CROSS, separated by the path separator. None: no CircuitPython channel",
    )
    build.add_argument("--upstream-lib", help="a micropython-lib checkout, to include the upstream packages a require() names")
    build.add_argument("--library-name", default=DEFAULT_LIBRARY_NAME, help=f"the name firmware builds add_library() it under (default {DEFAULT_LIBRARY_NAME})")
    build.add_argument("--base-url", help="the address the index will be served from; writes an index.html that shows it")
    build.add_argument("--hash-prefix", type=int, default=8, help="file hash prefix length (default 8)")
    build.add_argument("--tree-only", action="store_true", help="write the library tree and stop: no index, so no mpy-cross (what a firmware build needs)")
    build.set_defaults(func=cmd_build)

    stock_romfs = commands.add_parser("stock-romfs", help="build the library image for stock MicroPython ROMFS")
    stock_romfs.add_argument("--out", default="build/dist", help="output folder (default build/dist)")
    stock_romfs.add_argument("--mpy-cross", help="the mpy-cross to use (default: $MPY_CROSS, then PATH)")
    stock_romfs.add_argument("--cache", default=str(ROOT / "build" / "lib-sources"), help="where pinned sources are cloned")
    stock_romfs.add_argument("--source", action="append", default=[], metavar="NAME=PATH", help="use a local checkout for a pinned package")
    stock_romfs.set_defaults(func=cmd_stock_romfs)

    check = commands.add_parser("check", help="check every board and driver package's shape, as CI does")
    check.add_argument("--root", default=str(ROOT), help="the repository to check (default: this one)")
    check.add_argument(
        "--upstream",
        default=UPSTREAM_INDEX,
        help=f"micropython-lib's index URL or a checkout of it, for its package names (default {UPSTREAM_INDEX}); 'none' skips those checks",
    )
    check.set_defaults(func=cmd_check)

    installers = commands.add_parser("installers", help="write each board's package.json (its GitHub installer) from its manifest.py")
    installers.add_argument("--root", default=str(ROOT), help="the repository (default: this one)")
    installers.add_argument("--check", action="store_true", help="only report stale ones, and fail if there are any")
    installers.set_defaults(func=cmd_installers)

    compare = commands.add_parser("compare", help="compare a built index with another, file hash by file hash")
    compare.add_argument("index", help="a built index folder")
    compare.add_argument("reference", help="another index: a URL or a folder")
    compare.add_argument("--package", action="append", help="compare only this package (repeatable)")
    compare.set_defaults(func=cmd_compare)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except BuildError as exc:
        print(f"libbuild: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
