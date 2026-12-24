# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

from endpointkit import Provider, Registry

def register(registry: Registry | None = None) -> list[Provider]: ...
