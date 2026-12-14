# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Freeze palettes into your firmware."""

with open("VERSION", encoding="utf-8") as version_file:
    version = version_file.read().strip()

metadata(
    description="Color palette toolkit for OmniPython (wheel, cube, material_design)",
    version=version,
    license="MIT",
    author="Brad Barnett",
    pypi_publish="omnipython-palettes",
)

options.defaults(opt=None)
package("palettes", base_path="lib", opt=options.opt)
