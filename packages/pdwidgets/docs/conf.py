# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Sphinx configuration for the pdwidgets documentation.

Everything shared by the OmniPython documentation projects (theme, top bar,
Markdown and docstring setup, the reference map) comes from omnipython-docs.
"""

from omnipython_docs import configure

globals().update(configure(
    "pdwidgets", __file__,
    repo="PyDevices/omnipython", edit_path="packages/pdwidgets/docs",
    # palettes sits beside pdwidgets in this repository and is a real
    # dependency; pygraphics and the rest of the stack are mocked below.
    source_dirs=["../lib", "../../palettes/lib"],
    api_packages=["pdwidgets"],
    api_skip=["icons"],
    mock_imports=["pygraphics", "inputevents", "keycodes", "appdev", "board_config", "displaydev", "multimer", "micropython", "framebuf"],
    version_file="../VERSION",
))
