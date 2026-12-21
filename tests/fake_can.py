# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""A fake ``machine.CAN`` for the canio tests, in the shapes of ``extmod/machine_can.c``.

``send()`` returns a transmit buffer index, or None when the queue is full, and
raises ``OSError`` when the controller is bus-off.  ``recv()`` returns a list
of ``[id, memoryview, flags, errors]``, or None.  A remote frame comes back
with a memoryview of zeros as long as its DLC.  ``set_filters()`` takes None
(everything), an empty list (nothing) or ``(id, mask, flags)`` tuples whose
extended flag has to agree, like the controller's own; it ignores the remote
flag, as the ESP32's single filter does.  Each controller number has one
object: opening it again sets that object up afresh.
"""

clock = [0]


def ticks_ms():
    return clock[0]


def ticks_diff(a, b):
    return a - b


def sleep_ms(ms):
    clock[0] += ms


class FakeCAN:
    MODE_NORMAL = 0
    MODE_SLEEP = 1
    MODE_LOOPBACK = 2
    MODE_SILENT = 3
    MODE_SILENT_LOOPBACK = 4

    STATE_STOPPED = 0
    STATE_ACTIVE = 1
    STATE_WARNING = 2
    STATE_PASSIVE = 3
    STATE_BUS_OFF = 4

    FLAG_RTR = 1 << 0
    FLAG_EXT_ID = 1 << 1
    FLAG_UNORDERED = 1 << 4

    RECV_ERR_FULL = 1 << 0
    RECV_ERR_OVERRUN = 1 << 1

    TX_QUEUE_LEN = 8
    FILTERS_MAX = 4

    unsupported_modes = ()
    instances = []
    controllers = {}

    def __new__(cls, can_id, **kwargs):
        return FakeCAN.controllers.setdefault(can_id, object.__new__(cls))

    def __init__(self, can_id, **kwargs):
        self.can_id = can_id
        self.kwargs = kwargs
        if kwargs.get("mode", self.MODE_NORMAL) in self.unsupported_modes:
            raise ValueError("mode")
        self.filters = None
        self.rx = []
        self.sent = []
        self.counters = [0, 0, 0, 0, 0, 0, 0, 0]
        self.bus_state = self.STATE_ACTIVE
        self.queue_full = False
        self.restarts = 0
        self.deinited = False
        FakeCAN.instances.append(self)

    def set_filters(self, filters):
        if self.bus_state == self.STATE_STOPPED:
            raise OSError(22, "EINVAL")
        if self.bus_state == self.STATE_BUS_OFF:
            raise OSError(5, "EIO")
        self.filters = filters if filters is None else list(filters)

    def _passes(self, can_id, flags):
        if self.filters is None:
            return True
        for fid, mask, fflags in self.filters:
            if (fflags & self.FLAG_EXT_ID) == (flags & self.FLAG_EXT_ID) and (can_id & mask) == (fid & mask):
                return True
        return False

    def inject(self, can_id, data, flags=0):
        """A frame arriving from the bus; kept only if the filters pass it."""
        if self._passes(can_id, flags):
            self.rx.append((can_id, bytes(data), flags))

    def send(self, can_id, data, flags=0):
        if self.bus_state == self.STATE_BUS_OFF:
            raise OSError(19)
        if self.queue_full:
            return None
        self.sent.append((can_id, bytes(data), flags))
        if self.kwargs.get("mode") in (self.MODE_LOOPBACK, self.MODE_SILENT_LOOPBACK):
            self.inject(can_id, data, flags)
        return len(self.sent) % self.TX_QUEUE_LEN

    def recv(self, arg=None):
        if not self.rx:
            return None
        can_id, data, flags = self.rx.pop(0)
        if flags & self.FLAG_RTR:
            data = bytes(len(data))
        return [can_id, memoryview(bytearray(data)), flags, 0]

    def state(self):
        return self.bus_state

    def get_counters(self, list=None):
        return self.counters

    def restart(self):
        self.restarts += 1
        self.bus_state = self.STATE_ACTIVE

    def deinit(self):
        self.deinited = True
