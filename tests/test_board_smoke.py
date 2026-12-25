# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""tools/smoke/board_smoke.py on unix MicroPython, against a fake board package.

A smoke test must never take a board away: a role such as ``sleep`` is looked
up and checked for being callable, and never called, even when its package
lists it as a factory (the T-Watch S3's ``sleep`` is a light-sleep factory).
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

from _mprun import TESTS, need_micropython, run

ROOT = TESTS.parent
sys.path.insert(0, str(ROOT / "tools"))

import mark_tested  # noqa: E402

PERIPHERALS = '''
PERIPHERALS = frozenset({"sleep", "reset", "pcm_out", "battery"})
FACTORY_ROLES = frozenset({"sleep", "reset", "pcm_out"})
CALLED = []


def sleep(ms=None):
    CALLED.append("sleep")
    print("TOOK THE BOARD AWAY: sleep")


def reset():
    CALLED.append("reset")
    print("TOOK THE BOARD AWAY: reset")


def pcm_out():
    CALLED.append("pcm_out")
    return object()


battery = object()
'''

# A card in RAM, FAT-formatted. WRITES_LAND = False is a slot whose card
# mounts and reads but loses every write, as one with a bad D1-D3 line does.
SD_PERIPHERALS = '''
import os

PERIPHERALS = frozenset({"sdcard"})
FACTORY_ROLES = frozenset()
WRITES_LAND = %s


class _Card:
    def __init__(self):
        self.data = bytearray(512 * 128)
        self.landing = True

    def readblocks(self, n, buf):
        buf[:] = self.data[n * 512 : n * 512 + len(buf)]

    def writeblocks(self, n, buf):
        if self.landing:
            self.data[n * 512 : n * 512 + len(buf)] = buf

    def ioctl(self, op, arg):
        if op == 4:
            return 128
        if op == 5:
            return 512
        return 0


def sdcard():
    card = _Card()
    os.VfsFat.mkfs(card)
    card.landing = WRITES_LAND
    return card
'''

SD_BOARD_CONFIG = '''
import board_peripherals as _p

PERIPHERALS = _p.PERIPHERALS
display_drv = None
sdcard = _p.sdcard()
'''

BOARD_CONFIG = '''
import board_peripherals as _p

PERIPHERALS = _p.PERIPHERALS
display_drv = None
sleep = _p.sleep
reset = _p.reset
pcm_out = _p.pcm_out
battery = _p.battery
'''


class TestBoardSmoke(unittest.TestCase):
    def _smoke(self, skip=(), board_config=True, peripherals=PERIPHERALS, config=BOARD_CONFIG):
        interpreter = need_micropython(self)
        with tempfile.TemporaryDirectory(prefix="smoke-test-") as tmp:
            pkg = Path(tmp) / "pkg"
            pkg.mkdir()
            (pkg / "board_peripherals.py").write_text(peripherals, encoding="utf-8")
            if board_config:
                (pkg / "board_config.py").write_text(config, encoding="utf-8")
            script = Path(tmp) / "smoke.py"
            text = mark_tested.smoke_script(list(skip), str(pkg))
            if not board_config:
                # Only the package on the path, so no other board_config is found.
                text = "import sys\nsys.path[:] = []\n" + text
            script.write_text(text, encoding="utf-8")
            result = run([interpreter, script], timeout=60)
        out = result.stdout + result.stderr
        self.assertNotIn("TOOK THE BOARD AWAY", out)
        lines = [line for line in out.splitlines() if line.startswith("SMOKE ")]
        self.assertTrue(lines, out)
        return json.loads(lines[0][len("SMOKE ") :])

    def test_sleep_and_reset_are_never_called(self):
        result = self._smoke()
        self.assertTrue(result["board_ok"], result)
        details = {c["check"]: c["detail"] for c in result["checks"]}
        self.assertEqual(details["sleep answers"], "present, not called")
        self.assertEqual(details["reset answers"], "present, not called")

    def test_other_factories_are_still_called(self):
        result = self._smoke()
        details = {c["check"]: c["detail"] for c in result["checks"]}
        self.assertEqual(details["pcm_out answers"], "object")
        self.assertEqual(details["battery answers"], "object")

    def test_an_audio_out_with_no_speaker_chosen_is_skipped_not_failed(self):
        # A routed audio_out on a board with no speaker of its own raises
        # audiodev's NOWHERE until one is chosen: nothing to play on, no fault.
        peripherals = PERIPHERALS.replace(
            'return object()\n',
            'raise OSError("this board has no speaker of its own: choose one under Audio out")\n',
        )
        result = self._smoke(board_config=False, peripherals=peripherals)
        self.assertTrue(result["board_ok"], result)
        self.assertNotIn("pcm_out answers", [c["check"] for c in result["checks"]])
        self.assertEqual(result["skipped"], ["pcm_out"])

    def test_another_oserror_from_a_factory_still_fails(self):
        peripherals = PERIPHERALS.replace('return object()\n', 'raise OSError("no codec")\n')
        result = self._smoke(board_config=False, peripherals=peripherals)
        self.assertFalse(result["board_ok"], result)

    def test_the_smoke_test_knows_audiodev_s_no_speaker_message(self):
        sys.path.insert(0, str(ROOT / "lib"))
        from audiodev.endpoints import NOWHERE

        self.assertIn(repr(NOWHERE)[1:-1], (ROOT / "tools" / "smoke" / "board_smoke.py").read_text(encoding="utf-8"))

    def test_skip_adds_to_the_default_skips(self):
        captured = {}

        def fake_smoke_script(skip, path):
            captured["skip"] = skip
            raise SystemExit(0)

        original = mark_tested.smoke_script
        mark_tested.smoke_script = fake_smoke_script
        try:
            with self.assertRaises(SystemExit):
                mark_tested.main(["qtpy_esp32_pico", "--local", "micropython", "--hardware", "x", "--skip", "audio_out"])
        finally:
            mark_tested.smoke_script = original
        self.assertEqual(captured["skip"], [*mark_tested.DEFAULT_SKIP, "audio_out"])

    def test_a_skipped_role_is_left_out(self):
        result = self._smoke(skip=["sleep"])
        checks = [c["check"] for c in result["checks"]]
        self.assertNotIn("sleep answers", checks)
        self.assertEqual(result["skipped"], ["sleep"])

    def test_roles_that_re_enumerate_the_usb_console_are_skipped_by_default(self):
        # Calling usb_midi() makes the board re-enumerate as a MIDI device, so
        # a smoke test run over the USB serial port loses its own console.
        for role in ("usb_device", "usb_midi"):
            self.assertIn(role, mark_tested.DEFAULT_SKIP)

    def test_a_board_with_no_display_runs_from_board_peripherals(self):
        result = self._smoke(board_config=False)
        self.assertTrue(result["board_ok"], result)
        details = {c["check"]: c["detail"] for c in result["checks"]}
        self.assertEqual(details["board_peripherals imports"], "imported, no board_config")
        self.assertEqual(details["sleep answers"], "present, not called")
        self.assertEqual(details["pcm_out answers"], "object")
        self.assertEqual(details["battery answers"], "object")


    def test_a_card_that_takes_writes_passes(self):
        result = self._smoke(peripherals=SD_PERIPHERALS % "True", config=SD_BOARD_CONFIG)
        details = {c["check"]: c for c in result["checks"]}
        self.assertTrue(details["sdcard writes"]["ok"], result)
        self.assertIn("wrote and read back", details["sdcard writes"]["detail"])

    def test_a_card_that_mounts_but_loses_writes_fails(self):
        result = self._smoke(peripherals=SD_PERIPHERALS % "False", config=SD_BOARD_CONFIG)
        details = {c["check"]: c for c in result["checks"]}
        self.assertTrue(details["sdcard answers"]["ok"], result)
        self.assertFalse(details["sdcard writes"]["ok"], result)
        self.assertFalse(result["board_ok"])

    def test_a_skipped_sdcard_is_not_written(self):
        result = self._smoke(skip=["sdcard"], peripherals=SD_PERIPHERALS % "True", config=SD_BOARD_CONFIG)
        checks = [c["check"] for c in result["checks"]]
        self.assertNotIn("sdcard writes", checks)


class TestCircuitPython(unittest.TestCase):
    """CircuitPython has no ``time.ticks_ms``; CPython has none either."""

    def test_the_smoke_test_runs_without_ticks_ms(self):
        with tempfile.TemporaryDirectory(prefix="smoke-test-") as tmp:
            pkg = Path(tmp) / "pkg"
            pkg.mkdir()
            (pkg / "board_peripherals.py").write_text(PERIPHERALS, encoding="utf-8")
            (pkg / "board_config.py").write_text(BOARD_CONFIG, encoding="utf-8")
            script = Path(tmp) / "smoke.py"
            script.write_text(mark_tested.smoke_script([], str(pkg)), encoding="utf-8")
            result = run([sys.executable, "-I", script], timeout=60)
        out = result.stdout + result.stderr
        lines = [line for line in out.splitlines() if line.startswith("SMOKE ")]
        self.assertTrue(lines, out)
        smoke = json.loads(lines[0][len("SMOKE ") :])
        self.assertTrue(smoke["board_ok"], smoke)
        self.assertTrue(all(isinstance(c["ms"], int) for c in smoke["checks"]), smoke)


class TestBoardFolder(unittest.TestCase):
    def test_a_circuitpython_config_is_found_by_its_index_name(self):
        folder = mark_tested.board_folder("cp-qualia_tl040hds20")
        self.assertEqual(folder, ROOT / "board_configs" / "cp" / "fbdisplay" / "qualia_tl040hds20")

    def test_an_unknown_circuitpython_config_is_refused(self):
        with self.assertRaises(SystemExit):
            mark_tested.board_folder("cp-no_such_board")


if __name__ == "__main__":
    unittest.main()
