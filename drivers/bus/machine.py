# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Import MicroPython's ``machine.Pin``, ``I2C`` and ``SPI`` on CircuitPython.

Chip drivers written for MicroPython start with ``from machine import I2C,
Pin`` and call ``readfrom_mem``, ``pin.value()`` and the rest. CircuitPython
has no ``machine``; it has ``digitalio`` and ``busio``. Put this file in the
board's ``lib`` folder and those drivers import and run unchanged::

    from machine import I2C, Pin
    from pcf8563 import PCF8563

    i2c = I2C(0, scl=Pin(11), sda=Pin(10), freq=400_000)
    rtc = PCF8563(i2c)

A pin is a GPIO number (``Pin(11)``, which is ``microcontroller.pin.GPIO11``),
a name from ``board`` or ``microcontroller.pin`` (``Pin("SCL")``), or a
``microcontroller.Pin`` itself. ``I2C()`` and ``SPI()`` with no pins are the
board's own ``board.I2C()`` and ``board.SPI()``.

``Encoder``, ``Counter``, ``TouchPad`` and ``WDT`` also wrap the
corresponding CircuitPython peripherals when those modules are available.
Other classes, such as ``machine.ADC``, ``UART`` or ``Timer``, raise
``ImportError`` or ``AttributeError`` as it would without this file, and a
call CircuitPython can't do, such as ``Pin.irq()`` with a handler, raises
rather than doing nothing. Code that checks for ``machine`` to tell
MicroPython from CircuitPython finds this one, so check
``sys.implementation.name`` instead.

On MicroPython this file is the built-in ``machine``, untouched, so a
``lib`` folder shared by both is safe.

On a PC, the same drivers reach real chips through a USB bridge: an RP2040
board running the u2if firmware, driven by Adafruit Blinka. With
``adafruit-blinka`` and ``hidapi`` installed and ``BLINKA_U2IF=1`` set,
desktop Python builds ``I2C``, ``SPI`` and ``Pin`` the same way, on the
bridge's pins (``Pin(24)`` is the bridge's GP24). Without Blinka or a bridge,
it raises ``ImportError``, as a missing ``machine`` would.
"""

import sys

if sys.implementation.name == "micropython":
    # A file on the path shadows MicroPython's machine, so hand back the
    # built-in one: with sys.path cleared, the import below finds only it.
    _path = sys.path
    sys.path = ()
    try:
        from machine import *  # noqa: F403
    finally:
        sys.path = _path
        del _path
else:
    if sys.implementation.name != "circuitpython":
        # On a PC, Adafruit Blinka is CircuitPython's board, busio and
        # digitalio for a USB bridge, such as an RP2040 running u2if.
        try:
            import board
        except Exception as exc:  # Blinka raises NotImplementedError with no bridge
            raise ImportError(
                "no machine module on %s: for chip drivers on a PC, plug in a u2if board, "
                "pip install adafruit-blinka hidapi and set BLINKA_U2IF=1 (%s)" % (sys.implementation.name, exc)
            ) from exc
    import board
    import busio
    import digitalio
    import microcontroller

    from machinei2c import MachineI2C

    def _cpu_pin(pin):
        """The ``microcontroller.Pin`` for *pin*: a number, a name or a pin."""
        if isinstance(pin, Pin):
            return pin.id
        if isinstance(pin, microcontroller.Pin):
            return pin
        if isinstance(pin, int):
            # CircuitPython names a GPIO "GPIO11"; Blinka's RP2040 bridges name it "GP11".
            for name in ("GPIO%d" % pin, "GP%d" % pin):
                found = getattr(microcontroller.pin, name, None)
                if found is not None:
                    return found
            raise ValueError("no pin GPIO%d on this board; pass a name from board or microcontroller.pin" % pin)
        if isinstance(pin, str):
            found = getattr(board, pin, None) or getattr(microcontroller.pin, pin, None)
            if found is None:
                raise ValueError("no pin named %s in board or microcontroller.pin" % pin)
            return found
        raise TypeError("a pin is a number, a name or a microcontroller.Pin, not %r" % (pin,))

    class Pin:
        """``machine.Pin`` on a ``digitalio.DigitalInOut``.

        Args:
            id: the pin, as a GPIO number, a name or a ``microcontroller.Pin``.
            mode: `IN`, `OUT` or `OPEN_DRAIN`; leave it out to set it later
                with `init`, or to hand the pin to `I2C` or `SPI`.
            pull: `PULL_UP`, `PULL_DOWN` or None.
            value: the level an output starts at.
        """

        IN = 0
        OUT = 1
        OPEN_DRAIN = 2
        PULL_UP = 1
        PULL_DOWN = 2
        IRQ_RISING = 1
        IRQ_FALLING = 2

        def __init__(self, id, mode=-1, pull=-1, *, value=None):
            self.id = _cpu_pin(id)
            self._io = None
            if mode != -1 or pull != -1 or value is not None:
                self.init(mode, pull, value=value)

        def __repr__(self):
            return "Pin(%s)" % self.id

        def init(self, mode=-1, pull=-1, *, value=None):
            """Set the mode, the pull and, for an output, the level."""
            if self._io is None:
                self._io = digitalio.DigitalInOut(self.id)
            io = self._io
            if mode == Pin.IN:
                io.switch_to_input()
            elif mode in (Pin.OUT, Pin.OPEN_DRAIN):
                drive = digitalio.DriveMode.OPEN_DRAIN if mode == Pin.OPEN_DRAIN else digitalio.DriveMode.PUSH_PULL
                io.switch_to_output(value=bool(value), drive_mode=drive)
                value = None
            elif mode != -1:
                raise ValueError("mode %r: CircuitPython's machine.Pin takes IN, OUT or OPEN_DRAIN" % (mode,))
            if pull != -1:
                if io.direction != digitalio.Direction.INPUT:
                    raise ValueError("%s: a pull needs an input" % self.id)
                if pull is None:
                    io.pull = None
                elif pull == Pin.PULL_UP:
                    io.pull = digitalio.Pull.UP
                elif pull == Pin.PULL_DOWN:
                    io.pull = digitalio.Pull.DOWN
                else:
                    raise ValueError("pull %r: use PULL_UP, PULL_DOWN or None" % (pull,))
            if value is not None:
                self.value(value)

        def value(self, x=None):
            """The pin's level as 0 or 1, or with *x*, set an output to it."""
            if self._io is None:
                self.init(Pin.IN)
            if x is None:
                return int(self._io.value)
            if self._io.direction != digitalio.Direction.OUTPUT:
                raise ValueError("%s is an input; init(Pin.OUT) before setting it" % self.id)
            self._io.value = bool(x)
            return None

        def __call__(self, x=None):
            return self.value(x)

        def on(self):
            """Set an output high."""
            self.value(1)

        def off(self):
            """Set an output low."""
            self.value(0)

        def toggle(self):
            """Flip an output."""
            self.value(not self.value())

        def irq(self, handler=None, trigger=IRQ_FALLING | IRQ_RISING, *, hard=False):
            """Turn an interrupt off; CircuitPython has no pin interrupts to turn on.

            Raises:
                NotImplementedError: with a handler. Poll `value` instead, or
                    leave the driver's interrupt pin out.
            """
            if handler is not None:
                raise NotImplementedError("CircuitPython has no pin interrupts: poll %s.value() instead" % self.id)

        def deinit(self):
            """Release the pin."""
            if self._io is not None:
                self._io.deinit()
                self._io = None

    class I2C(MachineI2C):
        """``machine.I2C`` on a ``busio.I2C``.

        Args:
            id: MicroPython's bus number. Taken for the drivers that pass it;
                the pins choose the bus here.
            scl: the clock pin, as for `Pin`.
            sda: the data pin.
            freq: the clock rate in hertz.

        With neither pin, the bus is ``board.I2C()`` at the board's own rate.
        """

        def __init__(self, id=-1, *, scl=None, sda=None, freq=400_000, timeout=None):
            if scl is None and sda is None:
                i2c = board.I2C()
            elif scl is None or sda is None:
                raise ValueError("I2C needs both scl and sda, or neither for board.I2C()")
            else:
                i2c = busio.I2C(_cpu_pin(scl), _cpu_pin(sda), frequency=freq)
            super().__init__(i2c)

        def deinit(self):
            """Release the bus and its pins."""
            self._i2c.deinit()

    class SPI:
        """``machine.SPI`` on a ``busio.SPI``.

        Args:
            id: MicroPython's bus number. Taken for the drivers that pass it;
                the pins choose the bus here.
            baudrate: the clock rate in hertz.
            polarity: the clock's idle level, 0 or 1.
            phase: 0 to sample on the first clock edge, 1 on the second.
            bits: bits per word.
            firstbit: `MSB` only; CircuitPython sends the high bit first.
            sck: the clock pin, as for `Pin`.
            mosi: the data-out pin, or None to only read.
            miso: the data-in pin, or None to only write.

        With no pins the bus is ``board.SPI()``. The settings are applied
        before every transfer, so a display sharing the bus keeps its own.
        """

        MSB = 0
        LSB = 1

        def __init__(self, id=-1, baudrate=1_000_000, *, polarity=0, phase=0, bits=8, firstbit=MSB, sck=None, mosi=None, miso=None):
            if sck is None:
                if mosi is not None or miso is not None:
                    raise ValueError("SPI needs sck with mosi or miso, or no pins for board.SPI()")
                self._spi = board.SPI()
            else:
                self._spi = busio.SPI(
                    _cpu_pin(sck),
                    MOSI=None if mosi is None else _cpu_pin(mosi),
                    MISO=None if miso is None else _cpu_pin(miso),
                )
            self._settings = {}
            self.init(baudrate, polarity=polarity, phase=phase, bits=bits, firstbit=firstbit)

        def init(self, baudrate=None, *, polarity=None, phase=None, bits=None, firstbit=MSB):
            """Change the settings given; the rest stay as they were."""
            if firstbit != SPI.MSB:
                raise ValueError("CircuitPython's SPI sends the high bit first: firstbit must be MSB")
            for key, value in (("baudrate", baudrate), ("polarity", polarity), ("phase", phase), ("bits", bits)):
                if value is not None:
                    self._settings[key] = value

        def _lock(self):
            while not self._spi.try_lock():
                pass
            self._spi.configure(**self._settings)

        def write(self, buf):
            """Send *buf*."""
            self._lock()
            try:
                self._spi.write(buf)
            finally:
                self._spi.unlock()

        def readinto(self, buf, write=0x00):
            """Fill *buf*, sending *write* for each byte."""
            self._lock()
            try:
                self._spi.readinto(buf, write_value=write)
            finally:
                self._spi.unlock()

        def read(self, nbytes, write=0x00):
            """Read *nbytes*, sending *write* for each byte."""
            buf = bytearray(nbytes)
            self.readinto(buf, write)
            return bytes(buf)

        def write_readinto(self, write_buf, read_buf):
            """Send *write_buf* while filling *read_buf* of the same length."""
            self._lock()
            try:
                self._spi.write_readinto(write_buf, read_buf)
            finally:
                self._spi.unlock()

        def deinit(self):
            """Release the bus and its pins."""
            self._spi.deinit()

    def _optional(name):
        try:
            return __import__(name)
        except ImportError as exc:
            raise ImportError("this CircuitPython build has no %s module" % name) from exc

    class Encoder:
        """Read a quadrature encoder using CircuitPython's rotaryio."""

        def __init__(self, id, phase_a, phase_b, phases=1, *, filter_ns=0):
            self._encoder = None
            self.init(phase_a, phase_b, phases, filter_ns=filter_ns)

        def init(self, phase_a, phase_b, phases=1, *, filter_ns=0):
            """Configure the pins and number of counted phases."""
            if phases not in (1, 2, 4):
                raise ValueError("phases must be 1, 2 or 4")
            rotaryio = _optional("rotaryio")
            if self._encoder is not None:
                self._encoder.deinit()
                self._encoder = None
            self._encoder = rotaryio.IncrementalEncoder(_cpu_pin(phase_a), _cpu_pin(phase_b), divisor=4 // phases)
            self._phases = phases

        def deinit(self):
            """Release the encoder pins."""
            if self._encoder is not None:
                self._encoder.deinit()
                self._encoder = None

        def value(self, value=None):
            """Return the previous position and optionally set a new one."""
            previous = self._encoder.position
            if value is not None:
                self._encoder.position = value
            return previous

        def phases(self):
            """Return the configured number of phases."""
            return self._phases

    class Counter:
        """Count pin edges using CircuitPython's countio."""

        RISING = 1
        FALLING = 2
        UP = 1
        DOWN = -1

        def __init__(self, id, src, edge=RISING, direction=UP, *, filter_ns=0):
            self._counter = None
            self.init(src, edge, direction, filter_ns=filter_ns)

        def init(self, src, edge=RISING, direction=UP, *, filter_ns=0):
            """Configure the source pin, edge and direction."""
            if edge not in (self.RISING, self.FALLING, self.RISING | self.FALLING):
                raise ValueError("invalid edge")
            if direction not in (self.UP, self.DOWN):
                raise ValueError("invalid direction")
            countio = _optional("countio")
            edges = {self.RISING: countio.Edge.RISE, self.FALLING: countio.Edge.FALL,
                     self.RISING | self.FALLING: countio.Edge.RISE_AND_FALL}
            if self._counter is not None:
                self._counter.deinit()
                self._counter = None
            self._counter = countio.Counter(_cpu_pin(src), edge=edges[edge])
            self._direction = direction
            self._offset = 0

        def deinit(self):
            """Release the counter pin."""
            if self._counter is not None:
                self._counter.deinit()
                self._counter = None

        def value(self, value=None):
            """Return the previous count and optionally set a new one."""
            count = self._direction * self._counter.count
            previous = count + self._offset
            if value is not None:
                self._offset = value - count
            return previous

    class TouchPad:
        """Read a capacitive touch pin using touchio."""

        def __init__(self, pin):
            self._touch = _optional("touchio").TouchIn(_cpu_pin(pin))

        def read(self):
            """Return the raw touch measurement."""
            return self._touch.raw_value

        def config(self, value):
            """Set the touch threshold."""
            self._touch.threshold = value

        def deinit(self):
            """Release the touch pin."""
            self._touch.deinit()

    class WDT:
        """Reset the board if the watchdog is not fed in time."""

        def __init__(self, id=0, timeout=5000):
            if timeout <= 0:
                raise ValueError("timeout must be positive")
            watchdog = _optional("watchdog")
            self._watchdog = microcontroller.watchdog
            self._watchdog.timeout = timeout / 1000.0
            self._watchdog.mode = watchdog.WatchDogMode.RESET

        def feed(self):
            """Feed the watchdog."""
            self._watchdog.feed()
