# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Fetch pinned third-party test sources with backoff on transient errors."""

import sys
import time
import urllib.error
import urllib.request

RETRY_DELAYS = (2, 4, 8)


def fetch_bytes(url, timeout=30):
    """Return the bytes at *url*, retrying 429, 5xx, and transient network errors."""
    attempts = len(RETRY_DELAYS) + 1
    for attempt, delay in enumerate(RETRY_DELAYS, start=1):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response:
                return response.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            if (
                isinstance(error, urllib.error.HTTPError)
                and error.code != 429
                and not 500 <= error.code < 600
            ):
                raise
            print(
                f"Retrying {url} in {delay}s (attempt {attempt + 1}/{attempts}): {error}",
                file=sys.stderr,
                flush=True,
            )
            time.sleep(delay)
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.read()
