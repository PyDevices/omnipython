icons from https://github.com/google/material-design-icons/tree/master/png

Runtime set for ``pdwidgets.icon_theme``: one ``.py`` module per size
(``_18dp`` ... ``_48dp``), each a table of ``(WIDTH, HEIGHT, FORMAT, BITMAP)``
by icon name, read by ``pdwidgets.icons.load``. No binary ``.pbm``/``.bmp``
are shipped.

Regenerate (from repo root)::

    # binaries into icons/ (optional when re-pulling Material sources)
    .venv/bin/python scripts/assets_generate_pdwidgets_icons.py
    .venv/bin/python scripts/assets_make_color_icons.py
    # pack them into the size modules and remove the binaries
    .venv/bin/python scripts/assets_icons_to_py.py --delete-binaries
    # or repack the size modules after a format change:
    .venv/bin/python scripts/assets_icons_to_py.py --from-existing-py
