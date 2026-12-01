# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Run I2C chip drivers written for MicroPython on CircuitPython.

MicroPython's drivers talk to ``machine.I2C``: ``readfrom_mem``,
``writeto_mem``, ``readfrom`` and the rest. CircuitPython's ``busio.I2C``
has none of those and wants a lock around every transfer. `MachineI2C`
wraps a ``busio.I2C`` in the ``machine.I2C`` calls, so the driver runs
unchanged::

    import board
    from machinei2c import MachineI2C
    from bma423 import BMA423

    imu = BMA423(MachineI2C(board.I2C()))

On MicroPython, pass the ``machine.I2C`` itself; there is nothing to wrap.
"""


class MachineI2C:
    """A ``busio.I2C`` with ``machine.I2C``'s calls.

    Args:
        i2c: a ``busio.I2C``, such as ``board.I2C()``.
    """

    def __init__(self, i2c):
        self._i2c = i2c

    def _lock(self):
        while not self._i2c.try_lock():
            pass

    def scan(self):
        """The addresses that answer, as a list."""
        self._lock()
        try:
            return self._i2c.scan()
        finally:
            self._i2c.unlock()

    def readfrom_into(self, addr, buf, stop=True):
        """Fill *buf* from the device at *addr*."""
        self._lock()
        try:
            self._i2c.readfrom_into(addr, buf)
        finally:
            self._i2c.unlock()

    def readfrom(self, addr, nbytes, stop=True):
        """Read *nbytes* from the device at *addr*."""
        buf = bytearray(nbytes)
        self.readfrom_into(addr, buf)
        return bytes(buf)

    def writeto(self, addr, buf, stop=True):
        """Write *buf* to the device at *addr*; returns how many bytes went."""
        self._lock()
        try:
            self._i2c.writeto(addr, buf)
        finally:
            self._i2c.unlock()
        return len(buf)

    def writevto(self, addr, vector, stop=True):
        """Write the buffers in *vector* to the device at *addr* as one transfer."""
        return self.writeto(addr, b"".join(bytes(b) for b in vector))

    def readfrom_mem_into(self, addr, memaddr, buf, *, addrsize=8):
        """Fill *buf* from register *memaddr* of the device at *addr*."""
        reg = memaddr.to_bytes(addrsize // 8, "big")
        self._lock()
        try:
            self._i2c.writeto_then_readfrom(addr, reg, buf)
        finally:
            self._i2c.unlock()

    def readfrom_mem(self, addr, memaddr, nbytes, *, addrsize=8):
        """Read *nbytes* from register *memaddr* of the device at *addr*."""
        buf = bytearray(nbytes)
        self.readfrom_mem_into(addr, memaddr, buf, addrsize=addrsize)
        return bytes(buf)

    def writeto_mem(self, addr, memaddr, buf, *, addrsize=8):
        """Write *buf* to register *memaddr* of the device at *addr*."""
        self.writeto(addr, memaddr.to_bytes(addrsize // 8, "big") + bytes(buf))
