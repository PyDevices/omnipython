# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Run the pairing checks (``bledev_pairing.py``) on CPython and MicroPython,
and once per planted fault, each of which must fail. Pairing over a real
radio is ``bledev_board/pair_*.py``.
"""

from pathlib import Path
import os
import subprocess
import sys
import unittest

from test_bledev import _micropython

_TESTS = Path(__file__).resolve().parent
SCRIPT = _TESTS / "bledev_pairing.py"
PLANTS = ("noenc", "rightkey", "flip", "torn")


def _run(interpreter, *args):
    return subprocess.run([interpreter, str(SCRIPT), *args], capture_output=True, text=True, timeout=600)


class BledevPairing(unittest.TestCase):
    def assertPasses(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(" 0 failed", result.stdout)

    def test_cpython(self):
        self.assertPasses(_run(sys.executable))

    def test_micropython(self):
        interpreter = _micropython()
        if interpreter is None:
            message = "no micropython binary: the pairing checks did NOT run on MicroPython"
            if os.environ.get("OMNIPYTHON_REQUIRE_MICROPYTHON") == "1":
                self.fail(message)
            sys.stderr.write("\n*** " + message + " ***\n")
            self.skipTest(message)
        result = _run(interpreter)
        self.assertPasses(result)
        self.assertIn("(micropython)", result.stdout)

    def test_every_plant_fails(self):
        for plant in PLANTS:
            with self.subTest(plant=plant):
                result = _run(sys.executable, "--plant=" + plant)
                self.assertIn("PLANTED " + plant, result.stdout)
                self.assertNotEqual(result.returncode, 0, "plant {!r} went unnoticed:\n{}".format(plant, result.stdout))


class ForgetEveryStore(unittest.TestCase):
    """``security.forget`` empties every place a board keeps keys: aioble's
    memory, NVS and ``ble_secrets.json``, whichever an app used."""

    PEER = bytes.fromhex("9a3ad0f41c03")
    OTHER = bytes.fromhex("e08f4cacf9fd")

    def setUp(self):
        import tempfile
        import types

        sys.path.insert(0, str(_TESTS.parent / "lib"))
        self.addCleanup(sys.path.remove, str(_TESTS.parent / "lib"))
        from bledev import security

        self.security = security
        self.dir = tempfile.mkdtemp()
        cwd = os.getcwd()
        os.chdir(self.dir)  # the file store's path is relative, as on a board
        self.addCleanup(os.chdir, cwd)

        blobs = self.nvs = {}

        class NVS:
            def __init__(self, namespace):
                self.ns = blobs.setdefault(namespace, {})

            def get_i32(self, key):
                if key not in self.ns:
                    raise OSError(-0x1102)
                return self.ns[key]

            def set_i32(self, key, value):
                self.ns[key] = value

            def get_blob(self, key, buf):
                if key not in self.ns:
                    raise OSError(-0x1102)
                buf[:] = self.ns[key]

            def set_blob(self, key, value):
                self.ns[key] = bytes(value)

            def erase_key(self, key):
                if key not in self.ns:
                    raise OSError(-0x1102)
                del self.ns[key]

            def commit(self):
                pass

        esp32 = types.ModuleType("esp32")
        esp32.NVS = NVS
        aioble = types.ModuleType("aioble")
        aioble.security = types.ModuleType("aioble.security")
        aioble.security._secrets = {}
        aioble.security._modified = False
        saved = {k: sys.modules.get(k) for k in ("esp32", "aioble", "aioble.security")}
        sys.modules.update({"esp32": esp32, "aioble": aioble, "aioble.security": aioble.security})

        def restore():
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
            security._store = None

        self.addCleanup(restore)
        self.sec = aioble.security
        security._store = None

    def keys(self, address):
        return {
            (1, b"\x00" + address): bytes(80),
            (2, b"\x00" + address): bytes(range(80)),
        }

    def fill(self):
        both = dict(self.keys(self.PEER))
        both.update(self.keys(self.OTHER))
        self.security.NVSStore().save(both)
        self.security.FileStore().save(self.keys(self.PEER))  # where aioble alone put a stranger's
        self.sec._secrets = dict(both)

    def test_counts_every_store(self):
        self.fill()
        self.assertEqual(self.security.bonds(), 2)

    def test_bond_addresses_from_every_store(self):
        extra = bytes.fromhex("12456789abcd")
        custom = bytes.fromhex("123456789abc")
        self.security.NVSStore().save(self.keys(self.PEER[::-1]))
        self.security.FileStore().save(self.keys(self.OTHER[::-1]))
        self.security._store = self.security.FileStore("elsewhere.json")
        self.security._store.save(self.keys(custom[::-1]))
        self.sec._secrets = {
            (2, b"\x01" + self.PEER[::-1]): bytes(80),
            (2, extra): bytes(80),
            (1, b"\x00" + b"local!"): bytes(80),
            (2, b"short"): bytes(80),
        }
        self.assertEqual(self.security.bond_addresses(), sorted([self.PEER, self.OTHER, extra, custom]))

        self.security.forget(self.PEER)
        self.assertEqual(self.security.bond_addresses(), sorted([self.OTHER, extra, custom]))

        self.security._store = self.security.NVSStore("other")
        self.security._store.save(self.keys(custom[::-1]))
        self.security.NVSStore().save(self.keys(self.PEER[::-1]))
        self.assertEqual(self.security.bond_addresses(), sorted([self.PEER, self.OTHER, extra, custom]))

    def test_forget_keeps_peer_with_reversed_address(self):
        both = self.keys(self.PEER[::-1])
        both.update(self.keys(self.PEER))
        self.security.NVSStore().save(both)
        self.sec._secrets = dict(both)
        self.security.forget(self.PEER)
        self.assertEqual(self.sec._secrets, self.keys(self.PEER))
        self.assertEqual(self.security.bond_addresses(), [self.PEER[::-1]])

    def test_forget_everything(self):
        self.fill()
        self.security.forget()
        self.assertEqual(self.sec._secrets, {})
        self.assertFalse(os.path.exists("ble_secrets.json"), "aioble's file is gone")
        self.assertEqual(self.security.NVSStore().load(), {})
        self.assertEqual(self.security.bonds(), 0)

    def test_forget_one_peer(self):
        self.fill()
        self.security.forget("9a:3a:d0:f4:1c:03")
        self.assertEqual(self.sec._secrets, self.keys(self.OTHER))
        self.assertEqual(self.security.NVSStore().load(), self.keys(self.OTHER))
        self.assertFalse(os.path.exists("ble_secrets.json"), "a file left empty is removed")
        self.assertEqual(self.security.bonds(), 1)

    def test_forget_with_a_store_chosen(self):
        self.fill()
        self.security._store = self.security.FileStore("elsewhere.json")
        self.security._store.save(self.keys(self.PEER))
        self.security.forget()
        for path in ("elsewhere.json", "ble_secrets.json"):
            self.assertFalse(os.path.exists(path), path)
        self.assertEqual(self.security.NVSStore().load(), {})


if __name__ == "__main__":
    unittest.main()
