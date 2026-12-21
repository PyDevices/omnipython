# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""
``canio`` for MicroPython: CircuitPython's CAN bus API on ``machine.CAN``.

Code written for CircuitPython sends and receives frames unchanged::

    import canio

    with canio.CAN(tx=20, rx=19, baudrate=500_000, loopback=True) as can:
        with can.listen(timeout=1) as listener:
            can.send(canio.Message(id=0x123, data=b"hello"))
            message = listener.receive()
            print(hex(message.id), message.data)

On CircuitPython the native ``canio`` module is used instead, so nothing here
runs there.

Pins
----
On ESP32, ``tx`` and ``rx`` are GPIO numbers and are handed to
``machine.CAN``, which routes the controller to them.  On every other port the
board fixes the pins, so pass ``None`` for both; a pin number raises
``ValueError``, because ``machine.CAN`` can't move them.

How it differs from CircuitPython
---------------------------------
* ``tx`` and ``rx`` are GPIO numbers, not ``microcontroller.Pin`` objects, and
  are ``None`` on a port with fixed pins (above).
* ``CAN(..., controller=1)`` is extra: the ``machine.CAN`` controller number.
* One ``Listener`` at a time, as on CircuitPython's ESP32 port.  A second
  ``listen()`` raises ``ValueError`` until the first is deinitialised.
* Matching is done here in software, so a ``Match`` list of any length works
  and a remote frame is matched by id like a data frame.  The controller's own
  filters get the same list as a first pass when it fits
  (``machine.CAN.FILTERS_MAX``) and accept everything when it doesn't.
* ``in_waiting()`` is 0 or 1: a frame is taken off the controller when it is
  asked for, and held until ``receive()`` returns it.
* ``loopback`` with ``silent`` asks for ``MODE_SILENT_LOOPBACK``, which raises
  ``ValueError`` on a controller that has none (the ESP32's).
* ``send()`` raises ``ValueError`` for an id that doesn't fit its kind, and
  ``RuntimeError`` when the controller is bus-off or has no
  free transmit slot for the id.  A second frame with an id that is still
  queued is refused by controllers that can't keep the order.
* A receive overrun (``machine.CAN.RECV_ERR_OVERRUN``) isn't reported.
* ``transmit_error_count`` and ``receive_error_count`` raise
  ``NotImplementedError`` if the controller has no such counter.
"""

import sys

if sys.implementation.name == "circuitpython":
    # CircuitPython's own canio module is native.  Finding this file instead
    # means the build has no CAN controller, and the code below can only fail.
    raise ImportError("no canio: this CircuitPython build has no CAN controller (no native canio module)")

from time import sleep_ms, ticks_diff, ticks_ms

from machine import CAN as _CAN

_STANDARD_ID_BITS = 0x7FF
_EXTENDED_ID_BITS = 0x1FFFFFFF
# The controller numbers that open CAN objects hold.  machine.CAN gives every
# caller the same object for a number, so a second CAN would take over the first.
_in_use = set()

_DEINIT_MESSAGE = "Object has been deinitialized and can no longer be used. Create a new object."


def _runtime_pins():
    """True on a port whose ``machine.CAN`` takes ``tx`` and ``rx`` pin numbers."""
    return sys.platform == "esp32"


class BusState:
    """The state of the CAN bus, as in CircuitPython's ``canio.BusState``."""

    def __init__(self, name):
        self._name = name

    def __repr__(self):
        return "BusState." + self._name


BusState.ERROR_ACTIVE = BusState("ERROR_ACTIVE")
BusState.ERROR_WARNING = BusState("ERROR_WARNING")
BusState.ERROR_PASSIVE = BusState("ERROR_PASSIVE")
BusState.BUS_OFF = BusState("BUS_OFF")


def _data_bytes(data):
    """Copy ``data`` (any buffer) into ``bytes`` of 0 to 8 bytes."""
    data = bytes(memoryview(data))
    if len(data) > 8:
        raise ValueError("data must be 0 to 8 bytes long")
    return data


class Message:
    """A CAN data frame: ``id``, up to eight bytes of ``data`` and ``extended``.

    Args:
        id (int): The frame's identifier.
        data (bytes): The payload, 0 to 8 bytes.
        extended (bool): True for a 29-bit identifier, False for an 11-bit one.
    """

    def __init__(self, id, data, extended=False):
        self.id = id
        self.extended = extended
        self._data = _data_bytes(data)

    @property
    def data(self):
        return self._data

    @data.setter
    def data(self, value):
        self._data = _data_bytes(value)


class RemoteTransmissionRequest:
    """A CAN remote frame: a request for the ``length`` bytes sent under ``id``.

    Args:
        id (int): The identifier asked for.
        length (int): How many bytes are asked for, 0 to 8.
        extended (bool): True for a 29-bit identifier, False for an 11-bit one.
    """

    def __init__(self, id, length, extended=False):
        self.id = id
        self.extended = extended
        self._length = 0
        self.length = length

    @property
    def length(self):
        return self._length

    @length.setter
    def length(self, value):
        value = int(value)
        if value < 0 or value > 8:
            raise ValueError("RemoteTransmissionRequests limited to 8 bytes")
        self._length = value


class Match:
    """An identifier filter for `CAN.listen`.

    A frame matches when its extended flag equals ``extended`` and its id
    agrees with ``id`` on every bit set in ``mask``.

    Args:
        id (int): The identifier to match.
        mask (int): The bits of the identifier that must agree, or None for
            all of them.
        extended (bool): True to match 29-bit identifiers, False for 11-bit.
    """

    def __init__(self, id, mask=None, extended=False):
        id_bits = _EXTENDED_ID_BITS if extended else _STANDARD_ID_BITS
        if mask is None:
            mask = id_bits
        if id & ~id_bits:
            raise ValueError("id out of range")
        if mask & ~id_bits:
            raise ValueError("mask out of range")
        self._id = id
        self._mask = mask
        self._extended = bool(extended)

    @property
    def id(self):
        return self._id

    @property
    def mask(self):
        return self._mask

    @property
    def extended(self):
        return self._extended


class Listener:
    """Receives the frames that match a list of `Match` objects.

    Make one with `CAN.listen`, not directly.  `receive` waits up to
    ``timeout`` seconds for a frame and returns it as a `Message` or a
    `RemoteTransmissionRequest`, or None.  A listener is also an iterable
    that yields frames until none arrives within ``timeout``.
    """

    def __init__(self, can, matches, timeout):
        self._can = can
        self._matches = matches
        self._pending = None
        self._timeout_ms = 0
        self.timeout = timeout
        controller = can._controller
        # The controller's filters are a first pass; _accepts() has the last say.
        if matches and len(matches) <= controller.FILTERS_MAX:
            controller.set_filters([(m.id, m.mask, controller.FLAG_EXT_ID if m.extended else 0) for m in matches])
        else:
            controller.set_filters(None)
        can._filters_stale = False  # these filters replace the ones a restart would clear

    @property
    def timeout(self):
        """Seconds that `receive` waits for a frame."""
        self._check()
        return self._timeout_ms / 1000

    @timeout.setter
    def timeout(self, seconds):
        self._timeout_ms = int(-(-(seconds * 1000) // 1))

    def _check(self):
        if self._can is None:
            raise ValueError(_DEINIT_MESSAGE)
        self._can._check()

    def _accepts(self, can_id, extended):
        if not self._matches:
            return True
        for match in self._matches:
            if match.extended == extended and (can_id & match.mask) == (match.id & match.mask):
                return True
        return False

    def _fetch(self):
        """Hold the next matching frame in ``_pending``; True if there is one."""
        if self._pending is not None:
            return True
        controller = self._can._controller
        while True:
            frame = controller.recv()
            if frame is None:
                return False
            can_id, data, flags, _errors = frame
            extended = bool(flags & controller.FLAG_EXT_ID)
            if not self._accepts(can_id, extended):
                continue
            if flags & controller.FLAG_RTR:
                self._pending = RemoteTransmissionRequest(can_id, len(data), extended)
            else:
                self._pending = Message(can_id, bytes(data), extended)
            return True

    def receive(self):
        """Read a frame, waiting up to ``timeout`` seconds.

        Returns:
            Message: The frame, as a `Message` or a `RemoteTransmissionRequest`,
            or None if none came in time.
        """
        self._check()
        if not self._fetch():
            start = ticks_ms()
            while not self._fetch():
                if ticks_diff(ticks_ms(), start) > self._timeout_ms:
                    return None
                sleep_ms(1)
        message = self._pending
        self._pending = None
        return message

    def in_waiting(self):
        """The number of frames waiting: 0, or 1 when one is held."""
        self._check()
        return 1 if self._fetch() else 0

    def __iter__(self):
        return self

    def __next__(self):
        message = self.receive()
        if message is None:
            raise StopIteration
        return message

    def deinit(self):
        """Stop listening, so another `Listener` can start."""
        can = self._can
        self._can = None
        if can is not None and can._listener is self:
            can._listener = None
            if can._controller is not None:
                can._clear_filters()

    def __enter__(self):
        self._check()
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.deinit()


class CAN:
    """A CAN bus controller.

    Args:
        tx (int): The GPIO to transmit on (ESP32), or None where the board
            fixes the pins.
        rx (int): The GPIO to receive on (ESP32), or None where the board
            fixes the pins.
        baudrate (int): The bit rate of the bus in Hz.  Every device on the
            bus must agree.
        loopback (bool): Receive the frames sent, with no other node on the
            bus.  On ESP32 ``rx`` still has to see ``tx``: use a transceiver's
            two pins, or one free GPIO for both.
        silent (bool): Receive without driving the bus, to sniff it.
        auto_restart (bool): Restart communications after a bus-off.
        controller (int): The ``machine.CAN`` controller number.

    Raises:
        ValueError: A pin is given on a port with fixed pins, or none on ESP32,
            or the controller can't run the mode asked for, or another `CAN`
            has the controller open.
    """

    def __init__(self, tx, rx, *, baudrate=250000, loopback=False, silent=False, auto_restart=False, controller=1):
        if _runtime_pins():
            if not isinstance(tx, int) or not isinstance(rx, int):
                raise ValueError("tx and rx must be GPIO numbers on esp32")
            pins = {"tx": tx, "rx": rx}
        else:
            if tx is not None or rx is not None:
                raise ValueError("this port fixes the CAN pins: pass None for tx and rx")
            pins = {}
        if loopback and silent:
            mode = _CAN.MODE_SILENT_LOOPBACK
        elif loopback:
            mode = _CAN.MODE_LOOPBACK
        elif silent:
            mode = _CAN.MODE_SILENT
        else:
            mode = _CAN.MODE_NORMAL
        if controller in _in_use:
            raise ValueError("All CAN peripherals are in use")
        self._controller = _CAN(controller, bitrate=baudrate, mode=mode, **pins)
        self._number = controller
        _in_use.add(controller)
        try:
            # Nothing is received until a Listener asks for it.
            self._controller.set_filters([])
        except Exception:
            self._listener = None
            self.deinit()
            raise
        self._baudrate = baudrate
        self._loopback = bool(loopback)
        self._silent = bool(silent)
        self._listener = None
        self._filters_stale = False
        self._auto_restart = False
        self.auto_restart = auto_restart

    def _check(self):
        if self._controller is None:
            raise ValueError(_DEINIT_MESSAGE)

    def _bus_off(self):
        return self._controller.state() == _CAN.STATE_BUS_OFF

    def _clear_filters(self):
        """Accept nothing again.  A bus-off controller refuses (OSError), so
        the clear waits for the restart instead of hiding the caller's error.
        A stopped one has no filters to clear."""
        if self._controller.state() == _CAN.STATE_STOPPED:
            return
        try:
            self._controller.set_filters([])
        except OSError:
            if not self._bus_off():
                raise
            self._filters_stale = True

    def _restart_controller(self):
        self._controller.restart()
        if self._filters_stale:
            self._filters_stale = False
            self._controller.set_filters([])

    @property
    def auto_restart(self):
        """True to restart communications after a bus-off."""
        self._check()
        return self._auto_restart

    @auto_restart.setter
    def auto_restart(self, value):
        self._check()
        self._auto_restart = bool(value)
        if self._auto_restart and self._bus_off():
            self._restart_controller()

    @property
    def baudrate(self):
        """The bit rate, as asked for (read-only)."""
        self._check()
        return self._baudrate

    @property
    def loopback(self):
        """True if the controller receives what it sends (read-only)."""
        self._check()
        return self._loopback

    @property
    def silent(self):
        """True if the controller never drives the bus (read-only)."""
        self._check()
        return self._silent

    def _counter(self, index):
        value = self._controller.get_counters()[index]
        if value is None:
            raise NotImplementedError("this CAN controller has no error counters")
        return value

    @property
    def transmit_error_count(self):
        """The transmit error counter (TEC) (read-only)."""
        self._check()
        return self._counter(0)

    @property
    def receive_error_count(self):
        """The receive error counter (REC) (read-only)."""
        self._check()
        return self._counter(1)

    @property
    def state(self):
        """The bus state, one of the `BusState` values (read-only)."""
        self._check()
        state = self._controller.state()
        if state == _CAN.STATE_ACTIVE:
            return BusState.ERROR_ACTIVE
        if state == _CAN.STATE_WARNING:
            return BusState.ERROR_WARNING
        if state == _CAN.STATE_PASSIVE:
            return BusState.ERROR_PASSIVE
        if state == _CAN.STATE_BUS_OFF:
            return BusState.BUS_OFF
        raise RuntimeError("the CAN controller is stopped")

    def restart(self):
        """Restart the controller if it is in the bus-off state."""
        self._check()
        if self._bus_off():
            self._restart_controller()

    def listen(self, matches=None, *, timeout=10):
        """Start receiving the frames that match any of ``matches``.

        Args:
            matches (list): `Match` objects, or None or empty to accept every
                frame.
            timeout (float): Seconds that `Listener.receive` waits.

        Returns:
            Listener: The listener.

        Raises:
            ValueError: A listener is already running.
            TypeError: An item of ``matches`` isn't a `Match`.
        """
        self._check()
        if self._listener is not None:
            raise ValueError("All RX FIFOs in use")
        matches = [] if matches is None else list(matches)
        for match in matches:
            if not isinstance(match, Match):
                raise TypeError("matches must contain Match objects")
        self._listener = Listener(self, matches, timeout)
        return self._listener

    def send(self, message):
        """Send a `Message` or `RemoteTransmissionRequest`.

        Raises:
            TypeError: ``message`` is neither.
            ValueError: The id doesn't fit 11 bits, or 29 when ``extended``.
            RuntimeError: The bus is off, or the message could not be queued.
        """
        self._check()
        if isinstance(message, Message):
            flags = 0
            data = message.data
        elif isinstance(message, RemoteTransmissionRequest):
            flags = _CAN.FLAG_RTR
            data = bytes(message.length)
        else:
            raise TypeError("message must be of type Message or RemoteTransmissionRequest, not %s" % type(message).__name__)
        if message.extended:
            flags |= _CAN.FLAG_EXT_ID
        if message.id < 0 or message.id & ~(_EXTENDED_ID_BITS if message.extended else _STANDARD_ID_BITS):
            raise ValueError("id out of range")
        if self._auto_restart and self._bus_off():
            self._restart_controller()
        try:
            slot = self._controller.send(message.id, data, flags)
        except OSError as exc:
            raise RuntimeError("the CAN bus is off or the controller is stopped: %r" % exc)
        if slot is None:
            raise RuntimeError("the transmit queue is full, or holds a frame with this id")

    def deinit(self):
        """Free the controller and its pins."""
        controller = self._controller
        if controller is None:
            return
        if self._listener is not None:
            # Its filters go with the controller, so there is nothing to clear.
            self._listener._can = None
            self._listener = None
        self._controller = None
        _in_use.discard(self._number)
        controller.deinit()

    def __enter__(self):
        self._check()
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.deinit()
