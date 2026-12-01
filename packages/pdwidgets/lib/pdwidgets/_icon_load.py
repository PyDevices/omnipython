# SPDX-FileCopyrightText: 2024 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Load icon / image assets into ``FrameBuffer`` instances."""

from pygraphics import FrameBuffer

from .icons import load as load_icon

#: The prefix of a shipped icon's name, as in ``pdwidgets.icons.home_filled_36dp``.
_SHIPPED = "pdwidgets.icons."


def _from_bitmap(buf, width, height, fmt):
    """A ``FrameBuffer`` over a writable copy of buf, unless it is one already."""
    if not isinstance(buf, bytearray):
        buf = bytearray(buf)
    return FrameBuffer(buf, width, height, fmt)


def _from_module(mod):
    """Prefer ``FrameBuffer.from_module``; fall back for native cmod builds."""
    from_module = getattr(FrameBuffer, "from_module", None)
    if from_module is not None:
        return from_module(mod)
    return _from_bitmap(mod.BITMAP, mod.WIDTH, mod.HEIGHT, mod.FORMAT)


def load_framebuffer(value):
    """Load a framebuffer from a package module name or filesystem path.

    The icons pdwidgets ships go by ``pdwidgets.icons.<name>_<size>dp`` (e.g.
    ``pdwidgets.icons.home_filled_36dp``) and come from `pdwidgets.icons.load`.
    Any other dotted name is a module of your own with ``WIDTH``, ``HEIGHT``,
    ``FORMAT``, and ``BITMAP`` (prefer a writable ``bytearray``). Filesystem
    ``.pbm`` / ``.bmp`` / ``.pgm`` paths still use ``FrameBuffer.from_file``.
    """
    if not isinstance(value, str):
        raise TypeError("icon value must be a module name or file path string")

    if value.startswith(_SHIPPED):
        width, height, fmt, bitmap = load_icon(value[len(_SHIPPED) :])
        return _from_bitmap(bitmap, width, height, fmt)

    # Dotted import path (no path separators) — preferred for shipped icons.
    if "/" not in value and "\\" not in value and "." in value and not value.endswith(
        (".pbm", ".bmp", ".pgm", ".py")
    ):
        mod = __import__(value, None, None, ("BITMAP", "WIDTH", "HEIGHT", "FORMAT"))
        return _from_module(mod)

    if value.endswith(".py"):
        # Filesystem .py module (authoring / absolute path).
        try:
            import importlib.util
        except ImportError as exc:  # pragma: no cover — CPython authoring helper
            raise ValueError(f"Cannot load .py icon on this interpreter: {value}") from exc
        stem = value.rsplit("/", 1)[-1].rsplit("\\", 1)[-1][:-3]
        spec = importlib.util.spec_from_file_location(stem, value)
        if spec is None or spec.loader is None:
            raise ValueError(f"Cannot load icon module {value!r}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return _from_module(mod)

    return FrameBuffer.from_file(value)
