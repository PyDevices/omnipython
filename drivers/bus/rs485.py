# SPDX-FileCopyrightText: 2026 Brad Barnett / PyDevices
#
# SPDX-License-Identifier: MIT
"""RS485 as a UART (+ optional driver-enable pin), on ``machine`` or CircuitPython's ``busio``."""

try:
    from machine import UART, Pin
except ImportError:  # CircuitPython
    import busio
    import digitalio

    UART = None


class RS485:
    """UART wrapper for SP3485-style automatic or DE-pin half-duplex links.

    Boards with hardware auto-direction (Waveshare S3 Touch LCD) omit ``de``.
    """

    def __init__(self, uart_id, *, tx, rx, baudrate=115200, de=None, bits=8, parity=None, stop=1):
        """``uart_id`` is ignored on CircuitPython, where ``tx`` and ``rx`` (``board`` pins) pick the UART."""
        if UART is None:
            if parity is not None:  # machine's 0 and 1 are even and odd
                parity = busio.UART.Parity.ODD if parity else busio.UART.Parity.EVEN
            self.uart = busio.UART(tx, rx, baudrate=baudrate, bits=bits, parity=parity, stop=stop)
            self._de = None
            if de is not None:
                pin = digitalio.DigitalInOut(de)
                pin.switch_to_output(value=False)
                self._de = lambda v: setattr(pin, "value", bool(v))
            return
        self.uart = UART(
            uart_id,
            baudrate=baudrate,
            bits=bits,
            parity=parity,
            stop=stop,
            tx=Pin(tx) if not isinstance(tx, Pin) else tx,
            rx=Pin(rx) if not isinstance(rx, Pin) else rx,
        )
        self._de = None
        if de is not None:
            self._de = de if isinstance(de, Pin) else Pin(de, Pin.OUT, value=0)

    def write(self, buf):
        if self._de is not None:
            self._de(1)
        n = self.uart.write(buf)
        if self._de is not None:
            try:
                self.uart.flush()
            except AttributeError:
                pass
            self._de(0)
        return n

    def read(self, n=-1):
        """Up to *n* bytes, or with no *n*, all there are; None if none came."""
        if n < 0:
            return self.uart.read()
        return self.uart.read(n)

    def readline(self):
        return self.uart.readline()

    def any(self):
        if UART is None:
            return self.uart.in_waiting
        return self.uart.any()
