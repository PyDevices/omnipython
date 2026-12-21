# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

# Board code formats with %, as the other board libraries do.
# ruff: noqa: UP031

"""Turn a Pygame Zero colour (a name, a hex string or a tuple) into numbers."""

_NAMED = (
    "aliceblue:f0f8ff,antiquewhite:faebd7,aqua:00ffff,aquamarine:7fffd4,azure:f0ffff,beige:f5"
    "f5dc,bisque:ffe4c4,black:000000,blanchedalmond:ffebcd,blue:0000ff,blueviolet:8a2be2,brow"
    "n:a52a2a,burlywood:deb887,cadetblue:5f9ea0,chartreuse:7fff00,chocolate:d2691e,coral:ff7f"
    "50,cornflowerblue:6495ed,cornsilk:fff8dc,crimson:dc143c,cyan:00ffff,darkblue:00008b,dark"
    "cyan:008b8b,darkgoldenrod:b8860b,darkgray:a9a9a9,darkgreen:006400,darkgrey:a9a9a9,darkkh"
    "aki:bdb76b,darkmagenta:8b008b,darkolivegreen:556b2f,darkorange:ff8c00,darkorchid:9932cc,"
    "darkred:8b0000,darksalmon:e9967a,darkseagreen:8fbc8f,darkslateblue:483d8b,darkslategray:"
    "2f4f4f,darkslategrey:2f4f4f,darkturquoise:00ced1,darkviolet:9400d3,deeppink:ff1493,deeps"
    "kyblue:00bfff,dimgray:696969,dimgrey:696969,dodgerblue:1e90ff,firebrick:b22222,floralwhi"
    "te:fffaf0,forestgreen:228b22,fuchsia:ff00ff,gainsboro:dcdcdc,ghostwhite:f8f8ff,gold:ffd7"
    "00,goldenrod:daa520,gray:808080,green:008000,greenyellow:adff2f,grey:808080,honeydew:f0f"
    "ff0,hotpink:ff69b4,indianred:cd5c5c,indigo:4b0082,ivory:fffff0,khaki:f0e68c,lavender:e6e"
    "6fa,lavenderblush:fff0f5,lawngreen:7cfc00,lemonchiffon:fffacd,lightblue:add8e6,lightcora"
    "l:f08080,lightcyan:e0ffff,lightgoldenrodyellow:fafad2,lightgray:d3d3d3,lightgreen:90ee90"
    ",lightgrey:d3d3d3,lightpink:ffb6c1,lightsalmon:ffa07a,lightseagreen:20b2aa,lightskyblue:"
    "87cefa,lightslategray:778899,lightslategrey:778899,lightsteelblue:b0c4de,lightyellow:fff"
    "fe0,lime:00ff00,limegreen:32cd32,linen:faf0e6,magenta:ff00ff,maroon:800000,mediumaquamar"
    "ine:66cdaa,mediumblue:0000cd,mediumorchid:ba55d3,mediumpurple:9370db,mediumseagreen:3cb3"
    "71,mediumslateblue:7b68ee,mediumspringgreen:00fa9a,mediumturquoise:48d1cc,mediumvioletre"
    "d:c71585,midnightblue:191970,mintcream:f5fffa,mistyrose:ffe4e1,moccasin:ffe4b5,navajowhi"
    "te:ffdead,navy:000080,oldlace:fdf5e6,olive:808000,olivedrab:6b8e23,orange:ffa500,oranger"
    "ed:ff4500,orchid:da70d6,palegoldenrod:eee8aa,palegreen:98fb98,paleturquoise:afeeee,palev"
    "ioletred:db7093,papayawhip:ffefd5,peachpuff:ffdab9,peru:cd853f,pink:ffc0cb,plum:dda0dd,p"
    "owderblue:b0e0e6,purple:800080,red:ff0000,rosybrown:bc8f8f,royalblue:4169e1,saddlebrown:"
    "8b4513,salmon:fa8072,sandybrown:f4a460,seagreen:2e8b57,seashell:fff5ee,sienna:a0522d,sil"
    "ver:c0c0c0,skyblue:87ceeb,slateblue:6a5acd,slategray:708090,slategrey:708090,snow:fffafa"
    ",springgreen:00ff7f,steelblue:4682b4,tan:d2b48c,teal:008080,thistle:d8bfd8,tomato:ff6347"
    ",turquoise:40e0d0,violet:ee82ee,wheat:f5deb3,white:ffffff,whitesmoke:f5f5f5,yellow:ffff0"
    "0,yellowgreen:9acd32"
)
_table = None


def _names():
    global _table
    if _table is None:
        _table = {}
        for pair in "".join(_NAMED).split(","):
            name, value = pair.split(":")
            _table[name] = int(value, 16)
        _table["grey"] = _table["gray"]
        _table["darkgrey"] = _table["darkgray"]
        _table["lightgrey"] = _table["lightgray"]
        for n in range(101):
            level = (n * 255 + 50) // 100
            _table["gray%d" % n] = _table["grey%d" % n] = (level << 16) | (level << 8) | level
    return _table


def rgba(color):
    """Return (r, g, b, a) for a colour name, #rrggbb string, 0xrrggbb int or tuple.

    Args:
        color (str | int | tuple | list): The colour.

    Returns:
        (tuple): Four ints from 0 to 255.

    Raises:
        ValueError: If a name or string isn't a colour.
    """
    if isinstance(color, str):
        text = color.strip().lower()
        if text.startswith("#"):
            text = text[1:]
            if len(text) in (3, 4):
                text = "".join(c + c for c in text)
            if len(text) not in (6, 8):
                raise ValueError("bad colour %r" % color)
            value = int(text[:6], 16)
            alpha = int(text[6:8], 16) if len(text) == 8 else 255
            return (value >> 16, (value >> 8) & 255, value & 255, alpha)
        table = _names()
        text = text.replace(" ", "")
        if text not in table:
            raise ValueError("unknown colour %r" % color)
        value = table[text]
        return (value >> 16, (value >> 8) & 255, value & 255, 255)
    if isinstance(color, int):
        return ((color >> 16) & 255, (color >> 8) & 255, color & 255, 255)
    if len(color) == 3:
        return (int(color[0]), int(color[1]), int(color[2]), 255)
    if len(color) == 4:
        return (int(color[0]), int(color[1]), int(color[2]), int(color[3]))
    raise ValueError("bad colour %r" % (color,))


def rgb(color):
    """Return (r, g, b) for any colour `rgba` accepts."""
    return rgba(color)[:3]


def to565(r, g, b):
    """Pack three 0-255 channels into an RGB565 int."""
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
