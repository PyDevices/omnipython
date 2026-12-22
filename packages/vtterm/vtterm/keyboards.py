# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Keyboards on the USB host port, over BLE and on the display itself, read from a timer.

Each source has ``poll()``, which never waits and returns a list of
``inputevents.Key`` records (possibly empty), ``status``, a line saying what it's
connected to, and ``close()``. Sources look for a keyboard on their own and
find it again after it's unplugged or switched off.
"""

import inputevents
import keycodes

# Imported once here: on MicroPython, importing a built-in module such as
# time inside a function looks for a file of that name on every call, which
# took 77 ms a time on an ESP32-S3 and starved the REPL.
from .console import ticks_diff, ticks_ms

#: How often a source with no keyboard looks for one, in ms.
LOOK_MS = 1000


def _now():
    return ticks_ms()


def _due(last, ms):
    return last is None or ticks_diff(ticks_ms(), last) >= ms


class UsbKeyboard:
    """A keyboard on the board's USB host port, in boot protocol.

    Starting the host takes the port: a board whose REPL is on its native
    USB loses that until `close`.
    """

    def __init__(self):
        import usb.core
        from usbdev.host import hid

        self._core = usb.core
        self._hid = hid
        usb.core.start(classes=("hid",))
        self.kbd = None
        self.status = "USB: no keyboard yet"
        self._looked = None

    def _look(self):
        hid = self._hid
        self._looked = _now()
        dev = self._core.find(custom_match=hid.Device.match(hid.KEYBOARD))
        if dev is None:
            return
        self.kbd = hid.Device(dev, protocol=hid.KEYBOARD, boot=True)
        self.status = "USB: %s %s" % (dev.manufacturer or "%04x" % dev.idVendor, dev.product or "%04x" % dev.idProduct)

    def poll(self):
        KEY_DOWN, KEY_UP = self._hid.KEY_DOWN, self._hid.KEY_UP
        if self.kbd is None:
            if _due(self._looked, LOOK_MS):
                self._look()
            return []
        out = []
        try:
            while True:
                ev = self.kbd.read(1)  # ms; 0 would wait forever, as in pyusb
                if not ev:
                    break
                kind, usage = ev[0], ev[1]
                if kind != KEY_DOWN and kind != KEY_UP:
                    continue
                pressed = inputevents.KEYDOWN if kind == KEY_DOWN else inputevents.KEYUP
                mod = keycodes.hid_modifiers(ev[2])
                if 0xE0 <= usage <= 0xE7:
                    code = keycodes.HID_MODIFIERS[usage - 0xE0][1]
                else:
                    code = keycodes.hid_keycode(usage)
                if code is not None:
                    out.append(inputevents.Key(pressed, keycodes.keyname(code), code, mod, usage, None))
        except self._core.USBError:
            # Unplugged: look again.
            self._drop()
            self.status = "USB: keyboard gone"
        return out

    def _drop(self):
        kbd, self.kbd = self.kbd, None
        if kbd is not None:
            try:
                kbd.close()
            except Exception:
                pass

    def close(self):
        self._drop()
        self._core.stop()


class BleKeyboard:
    """The first BLE keyboard advertising the HID service, as a host.

    bledev runs on asyncio, and the REPL runs no event loop, so `poll` runs
    the loop's ready tasks for one pass each time it's called.
    """

    def __init__(self, timeout_ms=8000):
        import asyncio

        import bledev
        import bledev.auto

        self._asyncio = asyncio
        # bledev's step, which every link that pumps shares: a poll that lands
        # inside another link's tasks starts no second loop.
        self._step = bledev.step
        self.ble = bledev.auto.adapter()
        self.host = None
        self.status = "BLE: looking for a keyboard"
        self.timeout_ms = timeout_ms
        self._task = asyncio.create_task(self._keep())
        self._closed = False

    async def _keep(self):
        import bledev.hid

        while not self._closed:
            try:
                host = await bledev.hid.connect(self.ble, timeout_ms=self.timeout_ms)
            except Exception as e:  # noqa: BLE001 - none near, or it went away: say so and look again
                self.status = "BLE: %s" % (e,) if str(e) else "BLE: no keyboard found"
                await self._asyncio.sleep_ms(LOOK_MS)
                continue
            self.host = host
            name = getattr(host.connection, "name", None) or "keyboard"
            self.status = "BLE: %s" % name
            # poll() drops self.host when a read fails; this loop watches its own copy.
            while not self._closed and self.host is host and host.connection.is_connected():
                await self._asyncio.sleep_ms(200)
            self.host = None
            try:
                await host.close()
            except Exception:  # noqa: BLE001 - it's gone either way
                pass
            if not self._closed:
                self.status = "BLE: keyboard gone"

    def _pump(self):
        self._step()

    def poll(self):
        self._pump()
        host = self.host
        if host is None:
            return []
        try:
            return [e for e in host.poll() if hasattr(e, "key")]
        except Exception as e:  # noqa: BLE001 - the link dropped; _keep finds it again
            self.status = "BLE: %s" % (e,)
            self.host = None
            return []

    def close(self):
        self._closed = True
        host, self.host = self.host, None
        if host is not None:
            try:
                self._asyncio.run(host.close())
            except Exception:
                pass
        self._task.cancel()
        try:
            self._pump()
        except Exception:
            pass


class DisplayKeyboard:
    """The keys typed on the display itself: a desktop window's keyboard, or
    the browser showing a RemoteDisplay. While it's open they come here, not
    to LVGL's focused widget.

    Raises:
        ImportError: the display has no keys of its own to give (only touch),
            or there's no LVGL display.
    """

    def __init__(self):
        from appdev import lvgl
        lvgl.start()

        self._driver = lvgl
        self._events = []
        # One bound method, kept: give_back_keys finds it by equality.
        self._take = self._events.append
        if not lvgl.take_keys(self._take):
            raise ImportError("this display has no keyboard of its own")
        self.status = "Display: typing here"

    def poll(self):
        out, self._events[:] = list(self._events), []
        return out

    def close(self):
        self._driver.give_back_keys(self._take)


def start_all():
    """Start every keyboard source this board can have.

    Returns:
        tuple: ``(sources, missing)``: the sources that started, and a line
        for each that couldn't, saying why.
    """
    out, missing = [], []
    try:
        out.append(DisplayKeyboard())
    except (ImportError, AttributeError):
        pass  # a panel with no keyboard of its own isn't worth a line
    for name, cls in (("USB", UsbKeyboard), ("BLE", BleKeyboard)):
        try:
            out.append(cls())
        except ImportError:
            missing.append("%s: not in this firmware" % name)
        except Exception as e:  # noqa: BLE001 - one source failing leaves the other
            missing.append("%s: %s" % (name, e))
    return out, missing
