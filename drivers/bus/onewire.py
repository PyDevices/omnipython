# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Use the MicroPython 1-Wire API with CircuitPython's onewireio."""

import sys

if sys.implementation.name == "micropython":
    _path = sys.path
    _self = sys.modules.pop("onewire", None)
    _here = __file__.rsplit("/", 1)[0] if "/" in __file__ else ""
    sys.path = [p for p in _path if p != _here and not (_here == "" and p in ("", "."))]
    try:
        from onewire import *  # noqa: F403
    finally:
        sys.path = _path
        if _self is not None:
            sys.modules["onewire"] = _self
        del _path, _here, _self
else:
    import board
    import microcontroller
    import onewireio

    def _pin(pin):
        if isinstance(pin, microcontroller.Pin):
            return pin
        if hasattr(pin, "id"):
            return _pin(pin.id)
        if isinstance(pin, int):
            for name in ("GPIO%d" % pin, "GP%d" % pin):
                result = getattr(microcontroller.pin, name, None)
                if result is not None:
                    return result
        elif isinstance(pin, str):
            result = getattr(board, pin, None) or getattr(microcontroller.pin, pin, None)
            if result is not None:
                return result
        raise ValueError("unknown pin: %r" % (pin,))

    class OneWireError(Exception):
        """A required device did not respond on the bus."""

    class OneWire:
        """Read and write a 1-Wire bus."""

        SEARCH_ROM = 0xF0
        MATCH_ROM = 0x55
        SKIP_ROM = 0xCC

        def __init__(self, pin):
            self._bus = onewireio.OneWire(_pin(pin))

        def reset(self, required=False):
            """Reset the bus and return whether a device is present."""
            present = not self._bus.reset()
            if required and not present:
                raise OneWireError("no device present")
            return present

        def readbit(self):
            """Read one bit."""
            return int(self._bus.read_bit())

        def writebit(self, value):
            """Write one bit."""
            self._bus.write_bit(bool(value))

        def readbyte(self):
            """Read a byte, least significant bit first."""
            value = 0
            for bit in range(8):
                value |= self.readbit() << bit
            return value

        def readinto(self, buf):
            """Fill a writable buffer from the bus."""
            for index in range(len(buf)):
                buf[index] = self.readbyte()

        def writebyte(self, value):
            """Write a byte, least significant bit first."""
            for bit in range(8):
                self.writebit((value >> bit) & 1)

        def write(self, buf):
            """Write every byte in a buffer."""
            for value in buf:
                self.writebyte(value)

        def select_rom(self, rom):
            """Address a device by its eight-byte ROM."""
            self.reset()
            self.writebyte(self.MATCH_ROM)
            self.write(rom)

        def scan(self):
            """Return the ROMs of devices present on the bus."""
            devices = []
            rom = bytearray(8)
            last_discrepancy = 0
            for _ in range(255):
                if not self.reset():
                    break
                self.writebyte(self.SEARCH_ROM)
                discrepancy = 0
                for index in range(1, 65):
                    bit = self.readbit()
                    complement = self.readbit()
                    if bit and complement:
                        return devices
                    if bit != complement:
                        direction = bit
                    elif index < last_discrepancy:
                        direction = (rom[(index - 1) // 8] >> ((index - 1) % 8)) & 1
                    else:
                        direction = int(index == last_discrepancy)
                    if not bit and not complement and not direction:
                        discrepancy = index
                    mask = 1 << ((index - 1) % 8)
                    if direction:
                        rom[(index - 1) // 8] |= mask
                    else:
                        rom[(index - 1) // 8] &= 255 ^ mask
                    self.writebit(direction)
                devices.append(bytes(rom))
                last_discrepancy = discrepancy
                if not discrepancy:
                    break
            return devices

        @staticmethod
        def crc8(data):
            """Return the Dallas/Maxim CRC-8 of a buffer."""
            crc = 0
            for value in data:
                for _ in range(8):
                    mix = (crc ^ value) & 1
                    crc >>= 1
                    if mix:
                        crc ^= 0x8C
                    value >>= 1
            return crc

        def deinit(self):
            """Release the bus pin."""
            self._bus.deinit()
