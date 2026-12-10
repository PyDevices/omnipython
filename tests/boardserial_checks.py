# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""A board's serial ports as endpointkit endpoints, runnable on MicroPython and CPython.

    python tests/boardserial_checks.py        # from the repo root, or
    micropython tests/boardserial_checks.py

The board config, its UARTs and btclassic are stand-ins, and Bluetooth LE is
bledev's in-process fake radio: `endpointkit.providers.boardserial` runs on top of them as it
would on a board. BOARDSERIAL_PLANT names a fault to plant; each one fails
these checks. test_boardserial.py runs this under both interpreters, and
every plant.
"""

import os
import sys

_root = os.getcwd()
for _p in ("lib", "utils", "packages/endpointkit"):
    sys.path.insert(0, _root + "/" + _p)

import asyncio  # noqa: E402

import endpointkit  # noqa: E402

from endpointkit.providers import boardserial  # noqa: E402
from bledev import nus  # noqa: E402
from bledev.fake import Air, FakeBLE  # noqa: E402

FAILS = []


def check(cond, what):
    if cond:
        print("ok   ", what)
    else:
        FAILS.append(what)
        print("FAIL ", what)


PLANT = os.getenv("BOARDSERIAL_PLANT")
if PLANT == "guess_uarts":
    boardserial.uart_roles = lambda peripherals: ["uart"]
elif PLANT == "radio_at_register":
    _bt_init = boardserial.BtSerial.__init__

    def _eager(self, *a, **k):
        _bt_init(self, *a, **k)
        self.apply(None, True)
    boardserial.BtSerial.__init__ = _eager
elif PLANT == "nus_read_waits_for_write":
    boardserial.NusPort.read = lambda self, nbytes=None: None


# -- stand-ins ------------------------------------------------------------------------


class Uart:
    """machine.UART: bytes the far end sent wait in ``rx``."""

    made = []

    def __init__(self, baudrate=115200):
        Uart.made.append(self)
        self.baudrate = baudrate
        self.rx = b""
        self.tx = b""
        self.closed = False

    def init(self, baudrate=None):
        if baudrate is not None:
            self.baudrate = baudrate

    def any(self):
        return len(self.rx)

    def read(self, n=-1):
        if not self.rx:
            return None
        n = len(self.rx) if n < 0 else n
        out, self.rx = self.rx[:n], self.rx[n:]
        return out

    def write(self, buf):
        self.tx += bytes(buf)
        return len(buf)

    def deinit(self):
        self.closed = True


class RS485:
    """rs485.RS485: a UART in ``uart``, which it reads and writes."""

    def __init__(self):
        self.uart = Uart()

    def read(self, n=-1):
        return self.uart.read(n)

    def write(self, buf):
        return self.uart.write(buf)

    def any(self):
        return self.uart.any()


class Peripherals:
    """A board_peripherals module with an RS485 port and a GPS socket's UART."""

    PERIPHERALS = frozenset({"wlan", "rs485", "gps_uart", "audio_out"})

    def __init__(self):
        self.calls = []

    def rs485(self):
        self.calls.append("rs485")
        return RS485()

    def gps_uart(self):
        self.calls.append("gps_uart")
        return Uart(9600)


class Radio:
    made = 0

    def __init__(self):
        Radio.made += 1
        self.on = False

    def active(self, on=None):
        if on is not None:
            self.on = bool(on)
        return self.on


class Serial:
    """btclassic.Serial: serving once made; a device connects later."""

    def __init__(self, bt, name="Serial Port", rxbuf=4096, timeout=0):
        self.name = name
        self.connected = False
        self.peer = None
        self.channel = 1
        self.rx = b""
        self.tx = b""
        self.closed = False

    def any(self):
        return len(self.rx)

    def read(self, n=-1):
        if not self.rx:
            return None
        n = len(self.rx) if n < 0 else n
        out, self.rx = self.rx[:n], self.rx[n:]
        return out

    def write(self, buf):
        if not self.connected:
            raise OSError("no device is connected")
        self.tx += bytes(buf)
        return len(buf)

    def deinit(self):
        self.closed = True
        self.connected = False


class Btclassic:
    Bluetooth = Radio
    Serial = Serial


# -- the checks -----------------------------------------------------------------------


def t_uarts():
    reg = endpointkit.Registry()
    bp = Peripherals()
    boardserial._providers[:] = []
    made = boardserial.register(reg, peripherals=bp, classic=False, ble=False)
    check([p.name for p in made] == ["uart"] and "serial" in endpointkit.KINDS, "a board config's UARTs register the serial kind")
    eps = reg.endpoints("serial")
    check([(e.id, e.label) for e in eps] == [("uart:gps_uart", "UART (gps)"), ("uart:rs485", "RS485")],
          "each UART role is listed, and nothing else: %r" % [(e.id, e.label) for e in eps])
    check(not bp.calls and not Uart.made, "listing and choosing touch no pins")
    reg.select("serial", "uart:rs485")
    check(reg.find("uart:rs485").state == endpointkit.CONNECTED and not bp.calls, "chosen, it's connected, still untouched")
    port = boardserial.open(reg.find("uart:rs485"), baudrate=9600)
    uart = Uart.made[-1]
    check(bp.calls == ["rs485"] and uart.baudrate == 9600, "opening sets it up through its role, at the speed asked")
    check(port.read() is None, "nothing arrived: read is None, without waiting")
    uart.rx = b"pong\n"
    check(port.any() == 5 and port.read(2) == b"po" and port.read() == b"ng\n", "it reads what arrived")
    check(port.write(b"ping\n") == 5 and uart.tx == b"ping\n", "and writes")
    port.close()
    check(uart.closed and port.write(b"x") is None, "closing frees the UART")
    gps = boardserial.open(reg.find("uart:gps_uart"))
    check(Uart.made[-1].baudrate == 9600, "with no speed asked, the role's own")
    gps.close()
    boardserial.unregister(reg)

    plain = Peripherals()
    plain.PERIPHERALS = frozenset({"wlan", "sdcard"})
    try:
        boardserial.register(endpointkit.Registry(), peripherals=plain, classic=False, ble=False)
        raised = None
    except OSError as exc:
        raised = str(exc)
    boardserial._providers[:] = []
    check(boardserial.available(bp) and not boardserial.available(plain),
          "available() says so first, for a caller that lists quietly")
    check(raised and "no UART" in raised, "a board config with no UART and no Bluetooth lists none, and says so (%r)" % raised)


def t_spp():
    reg = endpointkit.Registry()
    Radio.made = 0
    bt = boardserial.BtSerial(Btclassic)
    reg.register(bt)
    check(Radio.made == 0 and bt.serial is None, "registering the Bluetooth port touches no radio")
    ep = reg.find("bt-serial:port")
    check(ep is not None and ep.state == endpointkit.AVAILABLE and ep.label == "Bluetooth serial port", "it's listed: %r" % (ep,))
    try:
        bt.open(ep)
        raised = None
    except OSError as exc:
        raised = str(exc)
    check(raised and "isn't chosen" in raised, "opening it before it's chosen says why (%r)" % raised)
    reg.select("serial", "bt-serial:port")
    ser = bt.serial
    check(isinstance(ser, Serial) and ser.name == "Serial Port", "choosing it serves the port")
    port = bt.open(reg.find("bt-serial:port"))
    check(not port.is_open() and port.write(b"x") is None, "with no device, writes go nowhere and say so")
    ser.connected = True
    ser.peer = b"\x10\x20\x30\x40\x50\x60"
    reg.poll()
    ep = reg.find("bt-serial:port")
    check(ep.state == endpointkit.CONNECTED and ep.label == "Bluetooth serial: 10:20:30:40:50:60",
          "a device connecting connects it, named by address: %r" % (ep,))
    ser.rx = b"hi"
    check(port.read() == b"hi" and port.read() is None, "bytes from the device read once")
    check(port.write(b"back") == 4 and ser.tx == b"back", "bytes to the device go")
    reg.select("serial", None)
    check(ser.closed and bt.serial is None, "letting it go stops serving")


async def t_nus():
    reg = endpointkit.Registry()
    air = Air()
    board = FakeBLE(air=air)
    laptop = FakeBLE(air=air, peripheral=False)
    ble = boardserial.BleSerial(board, name="rack")
    reg.register(ble)
    ep = reg.find("ble-serial:nus")
    check(ep is not None and ep.state == endpointkit.AVAILABLE, "the Nordic UART is listed: %r" % (ep,))
    reg.select("serial", "ble-serial:nus")
    client = await nus.connect(laptop, name="rack", timeout_ms=2000)
    for _ in range(20):
        await asyncio.sleep(0)
        reg.poll()
        if reg.find("ble-serial:nus").state == endpointkit.CONNECTED:
            break
    ep = reg.find("ble-serial:nus")
    check(ep.state == endpointkit.CONNECTED, "a central connecting connects it: %r" % (ep,))
    port = boardserial.BleSerial.open(ble, ep)
    check(port.read() is None, "nothing sent yet: read is None, without waiting")
    await client.write(b"hello board\n")
    got = None
    for _ in range(20):
        await asyncio.sleep(0)
        got = port.read()
        if got:
            break
    check(got == b"hello board\n", "bytes from the central read: %r" % (got,))
    check(port.write(b"hello ") == 6 and port.write(b"central\n") == 8, "writes queue")
    heard = b""
    while len(heard) < 14:
        heard += await asyncio.wait_for(client.read(), 2)
    check(heard == b"hello central\n", "and reach the central in order: %r" % (heard,))
    await client.close()
    for _ in range(20):
        await asyncio.sleep(0)
        reg.poll()
        if reg.find("ble-serial:nus").state == endpointkit.AVAILABLE:
            break
    check(reg.find("ble-serial:nus").state == endpointkit.AVAILABLE and port.write(b"x") is None,
          "the central leaving disconnects it, and writes say so")
    again = await nus.connect(laptop, name="rack", timeout_ms=2000)
    for _ in range(20):
        await asyncio.sleep(0)
        reg.poll()
    check(reg.find("ble-serial:nus").state == endpointkit.CONNECTED, "it advertises again for the next central")
    await again.close()
    reg.select("serial", None)
    await asyncio.sleep(0)
    check(ble._task is None and ble.link is None, "letting it go stops serving")


t_uarts()
t_spp()
asyncio.run(t_nus())

if FAILS:
    print("%d failed" % len(FAILS))
    sys.exit(1)
print("all checks passed on %s" % sys.implementation.name)
