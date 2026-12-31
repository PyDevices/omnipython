# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""MCU I2S adapter: wrap ``machine.I2S`` as `audiodev.PCMOutput` / `PCMInput`."""

try:
    import asyncio
except ImportError:  # pragma: no cover
    try:
        import uasyncio as asyncio
    except ImportError:
        asyncio = None

import sys

from audiodev import PCMInput, PCMOutput, _pace_sleep_ms


def _arm_i2s_asyncio(i2s):
    """Switch ``machine.I2S`` to delay=0 writes (partial, no GIL stall).

    The C driver has no Python setter for that mode. A POLL ioctl is the
    documented trigger, and ``select.poll().register`` plus a 0-timeout
    ``poll()`` is how a script issues one. Register with POLLOUT only: the
    default POLLIN|POLLOUT mask EPERMs on a TX stream and would leave the
    device blocking.
    """
    try:
        import select

        poll = select.poll()
        poll.register(i2s, getattr(select, "POLLOUT", 4))
        poll.poll(0)
        return poll
    except (ImportError, OSError, TypeError, ValueError, AttributeError):
        return None


def _resolve(value):
    return value() if callable(value) else value


def _open_i2s(factory):
    """The board's ``machine.I2S``, or an error that says why this firmware can't make it.

    MicroPython's own ``machine.I2S`` takes no ``mck``, the master clock a
    codec such as the ES8388 runs from, so a board that passes one stops
    there with a bare "extra keyword arguments given".
    """
    try:
        return _resolve(factory)
    except TypeError as exc:
        if "keyword" not in str(exc):
            raise
        raise TypeError(
            "machine.I2S on this firmware refused this board's settings (%s). Its codec needs "
            "a master clock (mck), which OmniPython firmware's I2S drives" % exc
        ) from None


def _close_i2s(i2s):
    if hasattr(i2s, "deinit"):
        i2s.deinit()
    elif hasattr(i2s, "close"):
        i2s.close()


try:
    from time import ticks_diff, ticks_ms
except ImportError:  # pragma: no cover - CPython test hosts
    from multimer import ticks_diff, ticks_ms


class I2SPCMOutput(PCMOutput):
    """Playback through ``machine.I2S`` (or any object with ``write``).

    ``machine.I2S`` cannot report how much of its ring is filled, and the
    inherited ``queued_size() == 0`` told the pump's backpressure that the
    queue was always empty - so every service call rendered its full
    catch-up allowance and paid for it inside blocking ``write()`` calls at
    realtime speed (measured 88-160ms per service on the ESP32-P4, which
    starved LVGL and made every interaction stutter). DMA consumption is
    exactly realtime, so a software byte-clock - bytes written minus
    rate x elapsed - reports the queue well enough for backpressure. It is
    an estimate; `queued_size` says how far it can be off.

    On open, a POLL ioctl flips the driver to asyncio mode so ``write()``
    returns a partial/zero count instead of holding the GIL until DMA has
    room. ``PaceOutput`` keeps the remainder.
    """

    _retries = 1000  # a full DMA ring returns 0; about 2 s with no byte is a stall

    def __init__(self, i2s, format, *, wire=None, audio_power=None, **kwargs):
        super().__init__(format, **kwargs)
        self._i2s_factory = i2s
        self._i2s = None
        self._async_stream = None
        self._poll = None
        self._clock_start_ms = None
        self._written_bytes = 0
        #: Estimated bytes of silence the DAC played because a write came after
        #: the byte clock ran dry (see `queued_size`); resets on open. `drain()`
        #: ends a stream, so the quiet after it isn't counted. Can miss short stalls.
        self.lost_bytes = 0
        # Published, not used here. A consumer that means to drive the
        # peripheral itself -- the audio pump does, in C, on its own task --
        # needs the port and pin numbers and a way to power the codec WITHOUT
        # a stream being opened, because two owners of one I2S channel is the
        # failure that sounds like silence. `audiodev.pump` reads both off
        # this object rather than importing board_peripherals, which it must
        # not: audiodev sits under the board, not beside it.
        self.wire = wire
        self.audio_power = audio_power

    @property
    def i2s(self):
        return self._i2s

    def _open(self):
        self._i2s = _open_i2s(self._i2s_factory)
        if hasattr(self._i2s, "open"):
            self._i2s.open()
        self._poll = _arm_i2s_asyncio(self._i2s)
        self.lost_bytes = 0
        self._clock_start_ms = None

    def _close(self):
        i2s = self._i2s
        poll = self._poll
        self._i2s = None
        self._async_stream = None
        self._poll = None
        if poll is not None and i2s is not None:
            try:
                poll.unregister(i2s)
            except (OSError, KeyError, ValueError):
                pass
        _close_i2s(i2s)

    def queued_size(self):
        """Estimate the bytes still queued for the DAC.

        ``machine.I2S`` can't say how full its DMA ring is, so this is a
        byte clock: bytes written minus the rate times the time since the
        first write. While the stream is kept fed it holds. On an ESP32-P4,
        refilled every 10-40 ms for 90 s, it stayed within 11 ms of what a
        refill found had played (median 1 ms), with no drift. Each time the
        ring runs dry, the clock clamps at zero and doesn't match the DMA
        exactly when it restarts. Over a long stream with frequent
        underruns it can read well above the real fill: in a 60 s intercom
        run with about 12 underruns a minute it read 150-240 ms while the
        ring held under 100 ms. Treat it as an upper bound for
        backpressure, not as a latency measurement.
        """
        return max(self._backlog(), 0)

    def _backlog(self):
        if self._clock_start_ms is None:
            return 0
        elapsed = ticks_diff(ticks_ms(), self._clock_start_ms)
        return self._written_bytes - elapsed * self.format.rate * self.format.frame_size // 1000

    def _drain(self):
        # Wait, in short slices, for the byte clock to say the ring has played out.
        n = 200
        while n and self.queued_size():
            _pace_sleep_ms(10)
            n -= 1
        # The stream has ended: the quiet after it is not loss.
        self._clock_start_ms = None

    def _poll_i2s(self):
        try:
            self._poll.poll(0)
        except (OSError, TypeError, ValueError, AttributeError):
            pass

    def service(self):
        self._poll_i2s()

    def _start(self):
        # A write after the clock ran dry is a gap in a running stream.
        dry = min(self._backlog(), 0)
        self.lost_bytes -= dry
        self._written_bytes -= dry
        if self._clock_start_ms is None:
            self._clock_start_ms = ticks_ms()
            self._written_bytes = 0

    def _write(self, buf):
        self._start()
        self._poll_i2s()
        written = self._i2s.write(buf)
        # machine.I2S returns None on EAGAIN (DMA full, 0 bytes). That is
        # not "wrote the whole buffer" — counting it as len(buf) would
        # freeze queued_size() at a fake full ring and starve the DAC.
        count = min(written or 0, len(buf))
        self._written_bytes += count
        return count

    async def _awrite(self, buf):
        if sys.implementation.name == "micropython":
            if self._async_stream is None:
                self._async_stream = asyncio.StreamWriter(self._i2s)
            self._start()
            self._async_stream.write(buf)
            await self._async_stream.drain()
            self._written_bytes += len(buf)
            return len(buf)
        return await super()._awrite(buf)


class I2SPCMInput(PCMInput):
    """Capture through ``machine.I2S`` (or any object with ``readinto``)."""

    def __init__(self, i2s, format, **kwargs):
        super().__init__(format, **kwargs)
        self._i2s_factory = i2s
        self._i2s = None
        self._async_stream = None

    @property
    def i2s(self):
        return self._i2s

    def _open(self):
        self._i2s = _open_i2s(self._i2s_factory)
        if hasattr(self._i2s, "open"):
            self._i2s.open()

    def _close(self):
        i2s = self._i2s
        self._i2s = None
        self._async_stream = None
        _close_i2s(i2s)

    def _readinto(self, buf):
        return self._i2s.readinto(buf)

    async def _areadinto(self, buf):
        if sys.implementation.name == "micropython":
            if self._async_stream is None:
                self._async_stream = asyncio.StreamReader(self._i2s)
            return await self._async_stream.readinto(buf)
        return await super()._areadinto(buf)


def pcm_out(i2s, format, **kwargs):
    """Build an `I2SPCMOutput` around *i2s* (instance or factory).

    ``wire=`` (the board's `I2SWire <audiodev.I2SWire>`) and ``audio_power=``
    (its power role) are what let the audio pump take the peripheral over on
    esp32. Sample playback through the I2S pump requires ``wire=``.
    """
    return I2SPCMOutput(i2s, format, **kwargs)


def pcm_in(i2s, format, **kwargs):
    """Build an `I2SPCMInput` around *i2s* (instance or factory)."""
    return I2SPCMInput(i2s, format, **kwargs)
