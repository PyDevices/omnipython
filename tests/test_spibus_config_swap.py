# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Only DMA display buses are configured to swap bytes.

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


def _calls(source, function, *, shared_dma=True):
    """The keywords of each call to ``function``, with ``**name`` filled in."""
    tree = ast.parse(source)
    names = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    names[target.id] = stmt.value
                elif isinstance(target, ast.Tuple) and isinstance(stmt.value, ast.Tuple):
                    for name, value in zip(target.elts, stmt.value.elts):
                        if isinstance(name, ast.Name):
                            names[name.id] = value

    def keywords(call):
        found = {}
        for kw in call.keywords:
            if kw.arg is not None:
                found[kw.arg] = _literal(kw.value, names)
            elif isinstance(kw.value, ast.Name) and isinstance(
                names.get(kw.value.id), (ast.Call, ast.IfExp)
            ):
                mapping = names[kw.value.id]
                if isinstance(mapping, ast.IfExp):
                    assert ast.unparse(mapping.test) == "_shared_dma"
                    assert ast.literal_eval(mapping.orelse) == {}
                    mapping = mapping.body if shared_dma else mapping.orelse
                if isinstance(mapping, ast.Dict):
                    assert ast.literal_eval(mapping) == {}
                    continue
                found.update(keywords(mapping))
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


def _swaps_on_blocking_bus(bus):
    blocking = bus.get("dma") is False or (bus.get("miso") not in (None, -1) and not bus.get("dma"))
    return blocking and bool(bus.get("swap_bytes"))


class SPIBusConfigSwapTest(unittest.TestCase):
    def test_no_config_swaps_on_blocking_bus(self):
        checked = 0
        for path in sorted(_CONFIGS.rglob("board_config.py")):
            if "cp" in path.relative_to(_CONFIGS).parts:
                continue
            for bus in _calls(path.read_text(encoding="utf-8"), "SPIBus"):
                checked += 1
                with self.subTest(config=str(path.parent.relative_to(_CONFIGS))):
                    self.assertFalse(
                        _swaps_on_blocking_bus(bus),
                        "swap_bytes needs the DMA bus, and this miso turns it off: "
                        "drop swap_bytes and let the display driver swap",
                    )
        self.assertGreater(checked, 30)

    def test_explicit_panel_swaps(self):
        expected = {
            "esp32-p4-wifi6_pico-lcd-1.8_pico-audio": "ST7735R",
            "esp32-p4-wifi6_pico-restouch-lcd-3.5": "ILI9488ResTouch",
            "esp32-p4x-eye": "ST7789",
            "funhouse": "ST7789",
            "ili9341_esp32_audio_kit": "ILI9341",
            "ili9341_eyespi_qtpy_esp32": "ILI9341",
            "ili9341_eyespi_qtpy_esp32s3": "ILI9341",
            "pitft_hx8357_featherwing_on_feathers3": "ILI9341",
            "seeed_gc9a01_on_qtpy_esp32s3": "GC9A01",
            "ssd1331_096_oled": "SSD1331",
            "ssd1351_128_oled": "SSD1351",
            "t-embed": "ST7789",
            "t-watch-s3": "ST7789",
        }
        checked = set()
        for path in sorted((_CONFIGS / "busdisplay/spi").glob("*/board_config.py")):
            source = path.read_text(encoding="utf-8")
            for bus in _calls(source, "SPIBus"):
                if bus.get("swap_bytes") is not True:
                    continue
                panel = path.parent.name
                checked.add(panel)
                with self.subTest(panel=panel):
                    self.assertFalse(_swaps_on_blocking_bus(bus))
                    (display,) = _calls(source, expected[panel])
                    reverse = display.get("reverse_bytes_in_word", False)
                    if panel == "pitft_hx8357_featherwing_on_feathers3":
                        self.assertEqual(ast.unparse(reverse), "not _shared_dma")
                        (legacy,) = _calls(source, "SPIBus", shared_dma=False)
                        self.assertNotIn("dma", legacy)
                        self.assertNotIn("swap_bytes", legacy)
                        self.assertEqual(legacy["miso"], bus["miso"])
                    else:
                        self.assertIs(reverse, False)
        self.assertEqual(checked, set(expected))

    def test_xiao_c5_round_display_driver_swaps(self):
        (display,) = _calls(_XIAO_C5.read_text(encoding="utf-8"), "GC9A01")
        self.assertIs(display.get("reverse_bytes_in_word"), True)


if __name__ == "__main__":
    unittest.main()
