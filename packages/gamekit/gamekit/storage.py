# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""`storage`: a dictionary that lives in a JSON file between runs."""

import json
import os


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

    path = None

    def load(self):
        """Read the file over the contents. A missing file leaves them as they are."""
        if self.path is None:
            return
        try:
            with open(self.path) as f:
                data = json.load(f)
        except OSError:
            return
        self.update(data)

    def save(self):
        """Write the contents to the file."""
        if self.path is None:
            return
        with open(self.path, "w") as f:
            # MicroPython can't build a dict straight from a dict subclass.
            json.dump(dict(self.items()), f)

    def clear(self):
        """Empty it and delete the file."""
        dict.clear(self)
        if self.path is not None:
            try:
                os.remove(self.path)
            except OSError:
                pass


storage = Storage()
