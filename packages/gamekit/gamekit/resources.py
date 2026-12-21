# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031

"""Find a game's files by name: ``images/``, ``sounds/``, ``music/`` and ``fonts/``."""

import os


def read_bytes(path):
    """Return a whole file's bytes."""
    with open(path, "rb") as f:
        return f.read()


def exists(path):
    """Say whether a file exists."""
    try:
        os.stat(path)
        return True
    except OSError:
        return False


class Folder:
    """A folder of named files that loads each one the first time it is asked for.

    ``folder.name`` and ``folder["name"]`` both work, which a game needs because it builds
    names from strings while it runs. A name can include sub-folders, as in ``"enemies/bat"``.
    A name that isn't found raises ``AttributeError`` (``KeyError`` for the ``[]`` form), so
    ``getattr(folder, name, None)`` and ``hasattr`` behave.

    Subclasses set ``kind``, ``folder`` and ``extensions`` and write ``_load(name, path)``.
    """

    kind = "file"
    folder = ""
    extensions = ()

    def __init__(self, base="."):
        self._base = base
        self._items = {}

    def set_base(self, base):
        """Look in ``base/<folder>`` from now on, and forget what was loaded."""
        self._base = base
        self._items = {}

    def path_for(self, name):
        """Return the path of the file called ``name``, or None."""
        root = self._base + "/" + self.folder
        for ext in self.extensions:
            path = root + "/" + name + ext
            if exists(path):
                return path
        return None

    def get(self, name):
        """Return the loaded item called ``name``, loading it on first use."""
        items = self._items
        if name in items:
            return items[name]
        path = self.path_for(name)
        if path is None:
            raise KeyError("No %s found named %r in %s/%s" % (self.kind, name, self._base, self.folder))
        item = self._load(name, path)
        items[name] = item
        return item

    def _load(self, name, path):
        raise NotImplementedError

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        try:
            return self.get(name)
        except KeyError as exc:
            raise AttributeError(exc.args[0]) from None

    def __getitem__(self, name):
        return self.get(name)

    def __contains__(self, name):
        return name in self._items or self.path_for(name) is not None

    def forget(self, name=None):
        """Drop one loaded item, or all of them, to give back memory."""
        if name is None:
            self._items.clear()
        else:
            self._items.pop(name, None)
