# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
from _typeshed import Incomplete

class Storage(dict):
    """Remember small things, such as a high score, between runs.

    It is a plain ``dict``. Call `save` to write it and `load` to read it back; the runner loads
    it when a game starts, keeping any key the script set before that (``storage.setdefault``)
    that the file doesn't have. Until a game gives it a ``path``, `save` and `load` do nothing.

    Example::

        storage.setdefault("best", 0)
        storage["best"] = max(storage["best"], score)
        storage.save()

    Attributes:
        path (str | None): The JSON file. A game gets ``<script name>.json`` beside the script.
    """
    path: Incomplete
    def load(self) -> None:
        """Read the file over the contents. A missing file leaves them as they are."""
    def save(self) -> None:
        """Write the contents to the file."""
    def clear(self) -> None:
        """Empty it and delete the file."""

storage: Incomplete
