# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
from _typeshed import Incomplete

def read_bytes(path):
    """Return a whole file's bytes."""
def exists(path):
    """Say whether a file exists."""

class Folder:
    """A folder of named files that loads each one the first time it is asked for.

    ``folder.name`` and ``folder["name"]`` both work, which a game needs because it builds
    names from strings while it runs. A name can include sub-folders, as in ``"enemies/bat"``.
    A name that isn't found raises ``AttributeError`` (``KeyError`` for the ``[]`` form), so
    ``getattr(folder, name, None)`` and ``hasattr`` behave.

    Subclasses set ``kind``, ``folder`` and ``extensions`` and write ``_load(name, path)``.
    """
    kind: str
    folder: str
    extensions: Incomplete
    def __init__(self, base: str = '.') -> None: ...
    def set_base(self, base) -> None:
        """Look in ``base/<folder>`` from now on, and forget what was loaded."""
    def path_for(self, name):
        """Return the path of the file called ``name``, or None."""
    def get(self, name):
        """Return the loaded item called ``name``, loading it on first use."""
    def __getattr__(self, name): ...
    def __getitem__(self, name): ...
    def __contains__(self, name) -> bool: ...
    def forget(self, name=None) -> None:
        """Drop one loaded item, or all of them, to give back memory."""
