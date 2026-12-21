# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze pdwidgets into your firmware."""

with open("VERSION", encoding="utf-8") as version_file:
    version = version_file.read().strip()

metadata(
    description="Cross-platform widget toolkit for OmniPython",
    version=version,
    license="MIT",
    author="Brad Barnett",
    pypi_publish="omnipython-pdwidgets",
)

options.defaults(opt=None)
require("omnipython-core")
require("pygraphics")
require("palettes")
package("pdwidgets", base_path="lib", opt=options.opt)
