# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""The release version for an OmniPython installation."""

import sys

if sys.implementation.name == "cpython":
    def __dir__():
        """List the same package attributes as the board interpreters."""
        names = ["__class__", "__name__", "__dict__", "__file__", "__path__"]
        if "__version__" in globals():
            names.append("__version__")
        return names

del sys
