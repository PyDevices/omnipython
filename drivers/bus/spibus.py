# SPDX-License-Identifier: MIT
"""
spibus
"""

import sys

try:
    from time import sleep_us
except ImportError:  # CircuitPython's and CPython's time have no sleep_us
    from time import sleep

    def sleep_us(us):
        sleep(us / 1_000_000)


from machine import SPI, Pin

try:
    from machine import SoftSPI
except ImportError:  # pragma: no cover
    SoftSPI = None  # type: ignore[assignment, misc]

from micropython import const

DC_CMD = const(0)
DC_DATA = const(1)
CS_ACTIVE = const(0)
CS_INACTIVE = const(1)
# swap_bytes copies colours through a buffer this size, a piece at a time, so
# a full-frame blit doesn't need a second frame of RAM.
_SWAP_CHUNK = const(4096)


def _swap_copy_python(dst, src, n):
    """Copy ``n`` bytes of ``src`` to ``dst`` with each 16-bit word's bytes swapped."""
    for i in range(0, n, 2):
        dst[i] = src[i + 1]
        dst[i + 1] = src[i]


# The same copy as viper code, when the firmware has the native emitter. It is
# compiled from a string because a viper decorator in this file would be a
# SyntaxError on firmware built without the emitter, and the file couldn't be
# shipped as bytecode.
_SWAP_COPY_VIPER = (
    "@micropython.viper\n"
    "def swap_copy(dst: ptr8, src: ptr8, n: int):\n"
    "    i = 0\n"
    "    while i < n:\n"
    "        dst[i] = src[i + 1]\n"
    "        dst[i + 1] = src[i]\n"
    "        i += 2\n"
)
try:
    _scope = {}
    exec(_SWAP_COPY_VIPER, _scope)
    _swap_copy = _scope["swap_copy"]
except (SyntaxError, NameError):  # no native emitter, no exec, or CPython
    _swap_copy = _swap_copy_python


def _pin_unset(pin) -> bool:
    """True when a pin kwarg was omitted (None / -1 sentinel)."""
    return pin is None or pin == -1


class SPIBus:
    """
    Represents an SPI bus.

    Keyword args match displayif ``SPIBus`` / CircuitPython ``FourWire``
    display-control names, plus MicroPython SPI extras.

    Args:
        id (int): The ID of the SPI bus (ignored when ``soft=True``).
        baudrate (int): The baudrate of the SPI bus.
        polarity (int): The polarity of the SPI bus.
        phase (int): The phase of the SPI bus.
        bits (int): The number of bits per transfer (hardware SPI).
        lsb_first (bool): Whether to send the least significant bit first.
        soft (bool): Use ``machine.SoftSPI`` (bitbang). Requires sck/mosi.
        sck: SCK pin (int, name str, or Pin); omit/-1 for default SPI pins.
        mosi: MOSI pin (int, name str, or Pin); omit/-1 for default SPI pins.
        miso: MISO pin (int, name str, or Pin); omit/-1 for default/none.
        command: D/C pin (int, name str, or Pin); omit/-1 for 9-bit DC-in-stream.
        chip_select: CS pin (int, name str, or Pin); omit/-1 for no CS.
        reset: Reset pin (int, name str, or Pin); omit/-1 for none.
        swap_bytes (bool): ``send_color()`` sends each 16-bit word of the
            data with its two bytes swapped, for a panel that wants its RGB565
            colours the other way round. The caller's buffer isn't changed, and
            ``send()`` never swaps. Needs a ``command`` pin.
        dma: Accepted so a board config written for a DMA bus runs here too;
            this bus has no DMA, and each send returns when the data is out.
    """

    def __init__(
        self,
        *,
        id: int = 2,
        baudrate: int = 24_000_000,
        polarity: int = 0,
        phase: int = 0,
        bits: int = 8,
        lsb_first: bool = False,
        soft: bool = False,
        sck: int = -1,
        mosi: int = -1,
        miso: int = -1,
        command: int = -1,
        chip_select: int = -1,
        reset: int = -1,
        swap_bytes=False,
        dma=None,
    ) -> None:
        print("SPIBus loading...")

        self._baudrate: int = baudrate
        self._polarity: int = polarity
        self._phase: int = phase
        self._bits: int = bits
        self._soft: bool = soft
        spi_cls = SoftSPI if soft else SPI
        if soft and SoftSPI is None:
            raise RuntimeError("machine.SoftSPI not available")
        self._firstbit: int = spi_cls.LSB if lsb_first else spi_cls.MSB

        if soft:
            if _pin_unset(sck) or _pin_unset(mosi):
                raise ValueError("soft SPI requires sck and mosi")
            self._sck = Pin(sck, Pin.OUT)
            self._mosi = Pin(mosi, Pin.OUT)
            self._miso = None if _pin_unset(miso) else Pin(miso, Pin.IN)
            soft_kw = {
                "baudrate": self._baudrate,
                "polarity": self._polarity,
                "phase": self._phase,
                "sck": self._sck,
                "mosi": self._mosi,
            }
            if self._miso is not None:
                soft_kw["miso"] = self._miso
            # firstbit is optional on some ports
            try:
                self._spi = SoftSPI(firstbit=self._firstbit, **soft_kw)
            except TypeError:
                self._spi = SoftSPI(**soft_kw)
        elif _pin_unset(mosi) and _pin_unset(miso) and _pin_unset(sck):
            self._sck = None
            self._mosi = None
            self._miso = None
            self._spi: SPI = SPI(
                id,
                baudrate=self._baudrate,
                polarity=self._polarity,
                phase=self._phase,
                bits=self._bits,
                firstbit=self._firstbit,
            )
        else:
            self._sck = Pin(sck, Pin.OUT)
            self._mosi = Pin(mosi, Pin.OUT)
            self._miso = None if _pin_unset(miso) else Pin(miso, Pin.IN)
            self._spi: SPI = SPI(
                id,
                baudrate=self._baudrate,
                polarity=self._polarity,
                phase=self._phase,
                bits=self._bits,
                firstbit=self._firstbit,
                sck=self._sck,
                mosi=self._mosi,
                miso=self._miso,
            )

        # command / chip_select after SPI init (same order as displayif SPIBus)
        self._has_dc = not _pin_unset(command)
        self._dc = Pin(command, Pin.OUT, value=DC_DATA) if self._has_dc else None
        self._has_cs = not _pin_unset(chip_select)
        self._cs = (
            Pin(chip_select, Pin.OUT, value=CS_INACTIVE) if self._has_cs else None
        )
        if swap_bytes and not self._has_dc:
            raise ValueError("swap_bytes needs a command pin")
        self._swap_buf = bytearray(_SWAP_CHUNK) if swap_bytes else None
        self._reset = None if _pin_unset(reset) else Pin(reset, Pin.OUT, value=1)
        if self._reset is not None:
            # Match CircuitPython FourWire: pulse reset on construct.
            self._reset.value(0)
            sleep_us(1000)
            self._reset.value(1)
            sleep_us(1000)

        self._buf1: bytearray = bytearray(1)
        # send() re-issues SPI.init() before every transfer so that another
        # user of the same host (the T-Embed's SD card on SPI(2), say) cannot
        # leave the peripheral with its settings: on the esp32 port SPI(2) is
        # one object per host, and the port compares and returns at once when
        # nothing changed. Only the settings another user could alter are
        # passed; the pins persist in the port's object across init() calls
        # (checked against 1.29's machine_hw_spi.c) and passing them cost 57 us
        # of the 83 us the no-op call used to take. Built once, not per call.
        self._init_kw = {
            "baudrate": self._baudrate,
            "polarity": self._polarity,
            "phase": self._phase,
            "bits": self._bits,
        }
        # Bound methods resolved once: an attribute walk per transfer was a
        # measurable part of a 300 us command send.
        self._spi_init = self._spi.init
        self._spi_write = self._spi.write
        print("SPIBus loaded (Python)")

    def reset(self) -> None:
        """Hardware reset pulse when ``reset`` pin was provided."""
        if self._reset is None:
            raise RuntimeError("No reset pin defined")
        self._reset.value(0)
        sleep_us(1000)
        self._reset.value(1)
        sleep_us(1000)

    def _write_9bit(self, dc: int, data) -> None:
        """CircuitPython FourWire 9-bit DC-in-stream when no command (D/C) pin."""
        length = len(data)
        if length == 0:
            return
        buffer = 0
        bits = 0
        for i in range(length):
            bits = (bits + 1) % 8
            if bits == 0:
                buffer = ((buffer << 1) | dc) & 0xFF
                self._buf1[0] = buffer
                self._spi.write(self._buf1)
                self._buf1[0] = data[i]
                self._spi.write(self._buf1)
            else:
                buffer = (
                    (buffer << (9 - bits)) | (dc << (8 - bits)) | (data[i] >> bits)
                ) & 0xFF
                self._buf1[0] = buffer
                self._spi.write(self._buf1)
            buffer = data[i]
        if bits > 0:
            buffer = (buffer << (8 - bits)) & 0xFF
            self._buf1[0] = buffer
            self._spi.write(self._buf1)
            if self._has_cs:
                self._cs(CS_INACTIVE)
                sleep_us(1)
                self._cs(CS_ACTIVE)

    def _cs_set(self, level: int) -> None:
        if self._has_cs:
            self._cs(level)

    def send(
        self,
        command=None,
        data=None,
    ) -> None:
        """
        Sends a command and/or data over the SPI bus.

        Args:
            command (int): The command to send.
            data (memoryview): The data to send.

        Returns:
            None

        Plain Python on purpose. With ``@micropython.native`` on this method,
        MicroPython 1.29 on the ESP32-S3 (LilyGO T-Embed, 2026-09-23) delivered
        nothing to the panel from a cold start -- no command, no data, no
        error -- while the identical code compiled as bytecode drove it. Found
        by bisecting cold starts one change at a time; the cause inside the
        native emitter was not chased. Do not put the decorator back without
        a cold-start test on a board.
        """
        if not self._soft:
            # SoftSPI: reinit every transfer corrupts window/pixel streams.
            self._spi_init(**self._init_kw)

        cs = self._cs
        if cs is not None:
            cs(CS_ACTIVE)

        dc = self._dc
        if dc is None:
            if command is not None:
                self._buf1[0] = command & 0xFF
                self._write_9bit(DC_CMD, self._buf1)
            if data:
                self._write_9bit(DC_DATA, data)
        else:
            write = self._spi_write
            if command is not None:
                self._buf1[0] = command
                dc(DC_CMD)
                write(self._buf1)
            if data:
                dc(DC_DATA)
                write(data)

        if cs is not None:
            cs(CS_INACTIVE)

    def send_color(self, command, data) -> None:
        """
        Sends a command followed by pixel data. What ``displaydev.BusDisplay``
        calls for every strip of a fill or blit when the bus offers it: the
        same transfer as ``send`` without its optional-argument checks, and
        only for a bus with a D/C pin (a 9-bit bus falls back to ``send``).
        A bus built with ``swap_bytes=True`` swaps each 16-bit word as it
        copies the data out. With ``command`` None the pixels go alone, in a
        chip-select frame of their own.
        """
        dc = self._dc
        if dc is None:
            return self.send(command, data)
        swap_buf = self._swap_buf
        if swap_buf is not None and len(data) & 1:
            raise ValueError("swap_bytes needs whole 16-bit words")
        if not self._soft:
            self._spi_init(**self._init_kw)
        cs = self._cs
        if cs is not None:
            cs(CS_ACTIVE)
        write = self._spi_write
        if command is not None:
            self._buf1[0] = command
            dc(DC_CMD)
            write(self._buf1)
        dc(DC_DATA)
        if swap_buf is None:
            write(data)
        else:
            self._write_swapped(data, swap_buf)
        if cs is not None:
            cs(CS_INACTIVE)

    def _write_swapped(self, data, swap_buf):
        """Write ``data`` with each 16-bit word swapped, a chunk at a time."""
        length = len(data)
        src = memoryview(data)
        out = memoryview(swap_buf)
        write = self._spi_write
        start = 0
        while start < length:
            n = length - start
            if n > _SWAP_CHUNK:
                n = _SWAP_CHUNK
            _swap_copy(out, src[start : start + n], n)
            write(out[:n])
            start += n

    def deinit(self) -> None:
        """
        Deinitializes the SPI bus.

        Returns:
            None
        """

        self._spi.deinit()

    def __del__(self) -> None:
        self.deinit()
