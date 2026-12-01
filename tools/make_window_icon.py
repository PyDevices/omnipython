# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Write displaydev's window icon module from a square RGBA PNG.

``SDLDisplay`` gives its window this icon on Linux and macOS, where SDL has no
executable icon to fall back on. The module keeps the image as a palette of at
most 256 RGBA colours and one index per pixel, which is about a third of the
size of the raw pixels for a small antialiased mark.

Example::

    python tools/make_window_icon.py interpreter-48.png

The PNG is a required argument; the output defaults to
``lib/displaydev/_windowicon.py``.
"""

import argparse
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "lib" / "displaydev" / "_windowicon.py"

TEMPLATE = '''\
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""The OmniPython interpreter's mark at {size} px, the icon an SDL window shows.

Written by ``tools/make_window_icon.py``; don't edit it by hand.
"""

SIZE = {size}

# Four bytes per colour: red, green, blue, alpha.
PALETTE = (
{palette}
)

# One palette index per pixel, row by row from the top left.
PIXELS = (
{pixels}
)


def rgba():
    """Return the icon as red, green, blue and alpha bytes, row by row.

    Returns:
        bytearray: ``SIZE * SIZE * 4`` bytes.
    """
    out = bytearray(SIZE * SIZE * 4)
    palette = PALETTE
    i = 0
    for index in PIXELS:
        j = index * 4
        out[i : i + 4] = palette[j : j + 4]
        i += 4
    return out
'''


def _wrap(data, width=48):
    return "\n".join("    %r" % data[i : i + width] for i in range(0, len(data), width))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("png", type=Path, help="a square RGBA PNG")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    image = Image.open(args.png).convert("RGBA")
    if image.width != image.height:
        raise SystemExit("%s is %dx%d; the icon must be square" % (args.png, image.width, image.height))
    raw = image.tobytes()
    colours = {}
    indices = []
    for i in range(0, len(raw), 4):
        indices.append(colours.setdefault(raw[i : i + 4], len(colours)))
    if len(colours) > 256:
        raise SystemExit("%s has %d colours; the module holds at most 256" % (args.png, len(colours)))
    palette = b"".join(colours)
    args.out.write_text(
        TEMPLATE.format(size=image.width, palette=_wrap(palette), pixels=_wrap(bytes(indices)))
    )
    print("%s: %d px, %d colours, %d bytes of data" % (args.out, image.width, len(colours), len(palette) + len(indices)))


if __name__ == "__main__":
    main()
