# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""The endpoint providers: one module per way a board reaches other devices.

Import the one you want and register it, for example
``from endpointkit.providers import wifi`` then ``wifi.register()``.
Importing the package itself loads nothing else.
"""
