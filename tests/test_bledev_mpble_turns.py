# SPDX-FileCopyrightText: 2026 Brad Barnett / PyDevices
#
# SPDX-License-Identifier: MIT
"""bledev.mpble's scans and connections take turns, off the board.

aioble runs one scan at a time: a scan or a connection that starts while
another scan runs stops it and waits on that scan's flag, the flag the task
reading the scan waits on too. A flag wakes one waiter, so the other waits
forever. On a board, a list of nearby MIDI controllers being looked for when
one of them was chosen left the controller unconnected for good. The
stand-in scan here fails a test the way the board hangs: two scans at once,
or a connection during a scan.
"""

import asyncio
import importlib
import sys
import types
import unittest

import _env  # noqa: F401


class _Central(types.ModuleType):
    _active_scanner = None


def _load():
    log = []
    central = _Central("aioble.central")

    class Scan:
        """aioble.scan's shape: marks itself running, then starts the radio."""

        refuse = False

        def __init__(self, duration_ms, **options):
            self.duration_ms = duration_ms
            self._done = False

        async def __aenter__(self):
            if central._active_scanner is not None and not central._active_scanner._done:
                raise AssertionError("a scan started while another ran")
            central._active_scanner = self
            if Scan.refuse:
                raise OSError(114)  # EALREADY
            log.append("scan")
            return self

        async def __aexit__(self, *exc):
            if central._active_scanner is self:
                central._active_scanner = None
            log.append("scan end")

        def __aiter__(self):
            return self

        async def __anext__(self):
            if self._done:
                raise StopAsyncIteration
            await asyncio.sleep(self.duration_ms / 1000)
            self._done = True
            raise StopAsyncIteration

    async def connect(**options):
        if central._active_scanner is not None and not central._active_scanner._done:
            raise AssertionError("a connection started during a scan")
        log.append("connect")
        await asyncio.sleep(0.01)
        return types.SimpleNamespace(_conn_handle=1)

    aioble = types.ModuleType("aioble")
    aioble.scan = Scan
    aioble.central = central
    core = types.ModuleType("aioble.core")
    core.register_irq_handler = lambda irq, shutdown: None
    core.ble = None
    device = types.ModuleType("aioble.device")
    device.DeviceConnection = type("DeviceConnection", (), {"_connected": {}})
    aioble.core = core
    aioble.device = device
    mods = {
        "bluetooth": types.ModuleType("bluetooth"),
        "aioble": aioble,
        "aioble.core": core,
        "aioble.device": device,
        "aioble.central": central,
    }
    saved = {name: sys.modules.get(name) for name in list(mods) + ["bledev.mpble"]}
    sys.modules.update(mods)
    sys.modules.pop("bledev.mpble", None)
    mpble = importlib.import_module("bledev.mpble")
    return mpble, Scan, connect, central, log, saved


class TestTurns(unittest.TestCase):
    def setUp(self):
        self.mpble, self.Scan, self.connect, self.central, self.log, self._saved = _load()

    def tearDown(self):
        for name, mod in self._saved.items():
            if mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = mod

    def _scan(self, ms):
        return self.mpble._MPScanner(None, ms, True, 30000, 30000)

    async def _read(self, ms):
        async with self._scan(ms) as scanner:
            async for _ in scanner:
                pass

    def _connect(self):
        adevice = types.SimpleNamespace(_connection=None, connect=self.connect)
        device = types.SimpleNamespace(native=adevice)
        ble = types.SimpleNamespace(_wrap=lambda aconn, role, device: aconn)
        return self.mpble.MPBLE._connect(ble, device, 100)

    def test_a_scan_waits_for_the_one_running(self):
        async def main():
            await asyncio.gather(self._read(30), self._read(10))

        asyncio.run(main())
        self.assertEqual(self.log, ["scan", "scan end", "scan", "scan end"])

    def test_a_connection_waits_for_a_scan(self):
        async def main():
            look = asyncio.ensure_future(self._read(30))
            await asyncio.sleep(0)
            await self._connect()
            await look

        asyncio.run(main())
        self.assertEqual(self.log, ["scan", "scan end", "connect"])

    def test_a_refused_scan_leaves_the_radio_free(self):
        self.Scan.refuse = True
        with self.assertRaises(self.mpble.BLEError):
            asyncio.run(self._read(10))
        self.assertIsNone(self.central._active_scanner)
        self.Scan.refuse = False
        asyncio.run(self._read(10))  # the turn came back
        self.assertEqual(self.log, ["scan", "scan end"])


if __name__ == "__main__":
    unittest.main()
