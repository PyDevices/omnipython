# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

import time as _time

from micropython import const

_FT6x36_ADDR = const(0x38)

_DEV_MODE_REG = const(0x00)
_GEST_ID_REG = const(0x01)
_TD_STATUS_REG = const(0x02)
_P1_XH_REG = const(0x03)
_P1_XL_REG = const(0x04)
_P1_YH_REG = const(0x05)
_P1_YL_REG = const(0x06)
_P1_WEIGHT_REG = const(0x07)
_P1_MISC_REG = const(0x08)
_P2_XH_REG = const(0x09)
_P2_XL_REG = const(0x0A)
_P2_YH_REG = const(0x0B)
_P2_YL_REG = const(0x0C)
_P2_WEIGHT_REG = const(0x0D)
_P2_MISC_REG = const(0x0E)
_TH_GROUP_REG = const(0x80)
_TH_DIFF_REG = const(0x85)
_CTRL_REG = const(0x86)
_TIMEENTERMONITOR_REG = const(0x87)
_PERIODACTIVE_REG = const(0x88)
_PERIODMONITOR_REG = const(0x89)
_RADIAN_VALUE_REG = const(0x91)
_OFFSET_LEFT_RIGHT_REG = const(0x92)
_OFFSET_UP_DOWN_REG = const(0x93)
_DISTANCE_LEFT_RIGHT_REG = const(0x94)
_DISTANCE_UP_DOWN_REG = const(0x95)
_DISTANCE_ZOOM_REG = const(0x96)
_LIB_VER_H_REG = const(0xA1)
_LIB_VER_L_REG = const(0xA2)
_CIPHER_REG = const(0xA3)
_G_MODE_REG = const(0xA4)
_PWR_MODE_REG = const(0xA5)
_FIRMID_REG = const(0xA6)
_FOCALTECH_ID_REG = const(0xA8)
_RELEASE_CODE_ID_REG = const(0xAF)
_STATE_REG = const(0xBC)

GESTURE_NO_GESTRUE = const(0)
GESTURE_MOVE_UP = const(1)
GESTURE_MOVE_LEFT = const(2)
GESTURE_MOVE_DOWN = const(3)
GESTURE_MOVE_RIGHT = const(4)
GESTURE_ZOOM_IN = const(5)
GESTURE_ZOOM_OUT = const(6)

POLLING_MODE = const(0x00)
TRIGGER_MODE = const(0x01)

# Power modes (``power_mode``). Monitor mode scans slowly and goes back to
# active, raising INT, at a touch; hibernate stops scanning until the chip
# is reset, so on a board with no reset line it ends touch until power-off.
POWER_ACTIVE = const(0x00)
POWER_MONITOR = const(0x01)
POWER_HIBERNATE = const(0x03)


class FT6x36:
    """
    FocalTech Self-Capacitive Touch Panel Controller module

    Args:
        i2c (I2C): The board I2C object
        address (int): The I2C address
        rst (Pin): The reset Pin object
        max_points (int): How many fingers the chip reports: 2 for an
            FT6x36, up to 5 for an FT5x06
    """

    def __init__(self, i2c, address: int = _FT6x36_ADDR, rst=None, max_points: int = 2) -> None:
        self._i2c = i2c
        self._address = address
        self._rst = rst
        self._read_buffer = bytearray(4)
        self._write_buffer = bytearray(1)
        self._status = bytearray(1)
        self.max_points = max_points
        self._points = memoryview(bytearray(6 * max_points))

    def get_gesture(self) -> int:
        """
        Get Gesture events. Should be a value of:

        * ``GESTURE_NO_GESTRUE``: No Gesture
        * ``GESTURE_MOVE_UP``: Move Up
        * ``GESTURE_MOVE_RIGHT``: Move Right
        * ``GESTURE_MOVE_DOWN``: Move Down
        * ``GESTURE_MOVE_LEFT``: Move Left
        * ``GESTURE_ZOOM_IN``: Zoom In
        * ``GESTURE_ZOOM_OUT``: Zoom Out
        """
        gesture = self._i2c.readfrom_mem(self._address, _GEST_ID_REG, 1)[0]
        return {
            0x10: GESTURE_MOVE_UP,
            0x14: GESTURE_MOVE_RIGHT,
            0x18: GESTURE_MOVE_DOWN,
            0x1C: GESTURE_MOVE_LEFT,
            0x48: GESTURE_ZOOM_IN,
            0x49: GESTURE_ZOOM_OUT,
        }.get(gesture, GESTURE_NO_GESTRUE)

    def get_positions(self) -> list:
        positions = []
        status = self._i2c.readfrom_mem(self._address, _TD_STATUS_REG, 1)[0]
        # Some FocalTech firmware (an FT5426-family part on a KeDei 5" DSI
        # panel) reports 0xFF here with nothing touching; read as 15 points it
        # was a permanent phantom press. This driver reads at most two.
        num_points = 0 if status == 0xFF else status & 0x0F
        if num_points > 0:
            positions.append(self._get_p1())
        if num_points > 1:
            positions.append(self._get_p2())
        return positions

    def read_points(self):
        """Return contacts as ``((x, y, 0, id), ...)`` or ``()`` when up.

        One read for the count and, while a finger touches, one for every
        point, which stops at the last point's coordinates: the bus is often
        at 100 kHz, where each byte costs about 0.1 ms. The id is the chip's
        own, so a finger keeps it while another lifts.
        """
        self._i2c.readfrom_mem_into(self._address, _TD_STATUS_REG, self._status)
        n = self._status[0] & 0x0F  # 0xFF, nothing ready, reads as 15
        if n == 0 or n > self.max_points:
            return ()
        b = self._points[: 6 * n - 2]
        self._i2c.readfrom_mem_into(self._address, _P1_XH_REG, b)
        return tuple(
            ((b[i] & 0x0F) << 8 | b[i + 1], (b[i + 2] & 0x0F) << 8 | b[i + 3], 0, b[i + 2] >> 4)
            for i in range(0, 6 * n, 6)
        )

    @property
    def theshold(self) -> int:
        """
        Threshold for touch detection.
        """
        return self._i2c.readfrom_mem(self._address, _TH_GROUP_REG, 1)[0]

    @theshold.setter
    def theshold(self, val: int) -> None:
        self._write_buffer[0] = val
        self._i2c.writeto_mem(self._address, _TH_GROUP_REG, self._write_buffer)

    @property
    def monitor_time(self) -> int:
        """
        The time period of switching from Active mode to Monitor mode when there is no touching.
        """
        return self._i2c.readfrom_mem(self._address, _TIMEENTERMONITOR_REG, 1)[0]

    @monitor_time.setter
    def monitor_time(self, val: int) -> None:
        self._write_buffer[0] = val
        self._i2c.writeto_mem(self._address, _TIMEENTERMONITOR_REG, self._write_buffer)

    @property
    def active_period(self) -> int:
        """
        Report rate in Active mode.
        """
        return self._i2c.readfrom_mem(self._address, _PERIODACTIVE_REG, 1)[0]

    @active_period.setter
    def active_period(self, val: int) -> None:
        self._write_buffer[0] = val
        self._i2c.writeto_mem(self._address, _PERIODACTIVE_REG, self._write_buffer)

    @property
    def monitor_period(self) -> int:
        """
        Report rate in Monitor mode.
        """
        return self._i2c.readfrom_mem(self._address, _PERIODMONITOR_REG, 1)[0]

    @monitor_period.setter
    def monitor_period(self, val: int) -> None:
        self._write_buffer[0] = val
        self._i2c.writeto_mem(self._address, _PERIODMONITOR_REG, self._write_buffer)

    @property
    def library_version(self):
        """
        Library Version info.
        """
        buffer = self._i2c.readfrom_mem(self._address, _LIB_VER_H_REG, 2)
        return buffer[0] << 8 | buffer[1]

    @property
    def firmware_version(self) -> int:
        """
        Firmware Version.
        """
        return self._i2c.readfrom_mem(self._address, _FIRMID_REG, 1)

    @property
    def interrupt_mode(self) -> int:
        """
        Interrupt mode for valid data. Should be a value of:

        * ``POLLING_MODE``: Interrupt Polling mode
        * ``TRIGGER_MODE``:  Interrupt Trigger mode
        """
        return self._i2c.readfrom_mem(self._address, _G_MODE_REG, 1)[0]

    @interrupt_mode.setter
    def interrupt_mode(self, val: int) -> None:
        self._write_buffer[0] = val
        self._i2c.writeto_mem(self._address, _G_MODE_REG, self._write_buffer)

    @property
    def power_mode(self) -> int:
        """
        Current power mode: ``POWER_ACTIVE``, ``POWER_MONITOR`` or
        ``POWER_HIBERNATE``. Set ``POWER_MONITOR`` to save power while
        still waking on a touch; the chip enters it by itself after
        ``monitor_time`` seconds without one. ``POWER_HIBERNATE`` needs a
        reset to come back.
        """
        return self._i2c.readfrom_mem(self._address, _PWR_MODE_REG, 1)[0]

    @power_mode.setter
    def power_mode(self, val: int) -> None:
        self._write_buffer[0] = val
        self._i2c.writeto_mem(self._address, _PWR_MODE_REG, self._write_buffer)

    @property
    def vendor_id(self) -> None:
        """
        Chip Selecting.
        """
        return self._i2c.readfrom_mem(self._address, _CIPHER_REG, 1)[0]

    @property
    def panel_id(self) -> None:
        """
        FocalTech's Panel ID.
        """
        return self._i2c.readfrom_mem(self._address, _FOCALTECH_ID_REG, 1)[0]

    def reset(self) -> None:
        """
        Hardware reset touch screen.
        """
        if self._rst is None:
            return
        self._rst.off()
        _time.sleep_ms(1)
        self._rst.on()

    def _get_p1(self) -> tuple:
        self._i2c.readfrom_mem_into(self._address, _P1_XH_REG, self._read_buffer)
        return (
            (self._read_buffer[0] << 8 | self._read_buffer[1]) & 0x0FFF,
            (self._read_buffer[2] << 8 | self._read_buffer[3]) & 0x0FFF,
        )

    def _get_p2(self) -> tuple:
        self._i2c.readfrom_mem_into(self._address, _P2_XH_REG, self._read_buffer)
        return (
            (self._read_buffer[0] << 8 | self._read_buffer[1]) & 0x0FFF,
            (self._read_buffer[2] << 8 | self._read_buffer[3]) & 0x0FFF,
        )
