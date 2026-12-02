# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""MIDI over a UART: a 5-pin DIN socket, a TRS jack, or two boards wired TX
to RX.

``machine.UART`` already has the port contract's calls: its ``read(n)``
returns ``None`` when nothing is waiting (with ``timeout=0``),
``readinto(buf, n)`` fills a buffer, and ``write(buf, n)`` takes a length. So
the output port is the UART itself, set up the way MIDI needs it, and the
input port is the same UART wrapped in ``midiports.WholeMessages``, because a
5-pin cable sends running status and ``adafruit_midi`` doesn't read it::

    from midiports import uart

    midi_in, midi_out = uart.ports(1, tx=17, rx=18)

That's 31250 baud, 8N1, and a zero read timeout so a poll never waits.
``ports`` passes anything else (``rxbuf``, ``invert``, ...) on to
``machine.UART``.

Each message is stamped with its arrival time (``midi_in.take_timestamp()``,
the package's contract) by the read that finds its first byte. The UART's
driver buffers bytes without saying when each came, so a stamp is as fine as
how often you poll, never finer than one byte's 320 us on the wire, and
every message one read finds shares its time.

``midi_in.close()`` deinits the UART, which frees its pins for both ports.

To use a UART you've already made, check its timeout is 0 and pass
``MIDI(midi_in=WholeMessages(u), midi_out=u)``.

On CircuitPython, ``ports`` makes a ``busio.UART`` the same way. It has no
UART id there, so name the pins alone::

    import board

    midi_in, midi_out = uart.ports(tx=board.TX, rx=board.RX)
"""

BAUDRATE = 31250


def ports(id=None, *, tx=None, rx=None, baudrate=BAUDRATE, **kwargs):
    """``(midi_in, midi_out)`` over UART ``id``, or over pins ``tx`` and
    ``rx`` alone on CircuitPython."""
    from . import WholeMessages

    try:
        from machine import UART
    except ImportError:
        return _busio_ports(id, tx, rx, baudrate, kwargs)
    if id is None:
        raise ValueError("machine.UART needs the UART's id, as in uart.ports(1, tx=17, rx=18)")
    if tx is not None:
        kwargs["tx"] = tx
    if rx is not None:
        kwargs["rx"] = rx
    kwargs.setdefault("timeout", 0)
    port = UART(id, baudrate=baudrate, bits=8, parity=None, stop=1, **kwargs)
    return WholeMessages(port), port


def _busio_ports(id, tx, rx, baudrate, kwargs):
    try:
        import busio  # CircuitPython
    except ImportError:
        raise ImportError("MIDI over a UART needs machine.UART (MicroPython) or busio.UART (CircuitPython)")

    from . import WholeMessages

    if id is not None:
        raise ValueError("busio.UART has no id: name the pins alone, as in uart.ports(tx=board.TX, rx=board.RX)")
    if tx is None and rx is None:
        raise ValueError("busio.UART needs a tx pin, an rx pin or both")
    kwargs.setdefault("timeout", 0)
    port = busio.UART(tx, rx, baudrate=baudrate, bits=8, parity=None, stop=1, **kwargs)
    return WholeMessages(port), port
