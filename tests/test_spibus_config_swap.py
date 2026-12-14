# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""No board config asks a shared SPI bus to swap bytes.

``SPIBus`` swaps bytes only on its DMA bus. Given a real ``miso`` and no
``dma`` it opens the blocking bus instead, which other SPI devices can share,
and ``swap_bytes=True`` then raises ValueError. The XIAO ESP32C5's Round
Display config asked for both, so ``import board_config`` failed. The configs
only import on a board, so this reads their source.
"""

import ast
import unittest
from pathlib import Path

_CONFIGS = Path(__file__).resolve().parent.parent / "board_configs"
_XIAO_C5 = _CONFIGS / "busdisplay/spi/seeed_gc9a01_on_xiao_esp32c5/board_config.py"


def _literal(node, names):
    """The value a config gives, following a top-level name to its constant."""
    if isinstance(node, ast.Name) and node.id in names:
        node = names[node.id]
    try:
        return ast.literal_eval(node)
    except ValueError:
        return node


def _calls(source, function):
    """The keywords of each call to ``function``, with ``**name`` filled in."""
    tree = ast.parse(source)
    names = {
        target.id: stmt.value
        for stmt in tree.body
        if isinstance(stmt, ast.Assign)
        for target in stmt.targets
        if isinstance(target, ast.Name)
    }

    def keywords(call):
        found = {}
        for kw in call.keywords:
            if kw.arg is not None:
                found[kw.arg] = _literal(kw.value, names)
            elif isinstance(kw.value, ast.Name) and isinstance(
                names.get(kw.value.id), ast.Call
            ):
                found.update(keywords(names[kw.value.id]))
            else:
                raise AssertionError("can't read " + ast.unparse(kw.value))
        return found

    return [
        keywords(node)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == function
    ]


def _swaps_on_the_shared_bus(bus):
    shared = bus.get("miso") not in (None, -1) and not bus.get("dma")
    return shared and bool(bus.get("swap_bytes"))


class SPIBusConfigSwapTest(unittest.TestCase):
    def test_no_config_swaps_on_the_shared_bus(self):
        checked = 0
        for path in sorted(_CONFIGS.rglob("board_config.py")):
            if "cp" in path.relative_to(_CONFIGS).parts:
                continue
            for bus in _calls(path.read_text(encoding="utf-8"), "SPIBus"):
                checked += 1
                with self.subTest(config=str(path.parent.relative_to(_CONFIGS))):
                    self.assertFalse(
                        _swaps_on_the_shared_bus(bus),
                        "swap_bytes needs the DMA bus, and this miso turns it off: "
                        "drop swap_bytes and let the display driver swap",
                    )
        self.assertGreater(checked, 30)

    def test_xiao_c5_round_display_driver_swaps(self):
        (display,) = _calls(_XIAO_C5.read_text(encoding="utf-8"), "GC9A01")
        self.assertIs(display.get("reverse_bytes_in_word"), True)


if __name__ == "__main__":
    unittest.main()
