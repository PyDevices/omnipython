# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Share the board's files with a computer over USB as a portable device (MTP).

The computer lists the board beside its phones and cameras, and copies files
to and from it, while the board keeps its filesystems mounted and its
programs keep reading and writing them::

    import usb.device
    from usbdev.device.mtp import MTPInterface

    mtp = MTPInterface(name="My board")
    usb.device.get().init(mtp, builtin_driver=True)

Each folder in *storages* that exists is one storage on the computer: the
board's flash at ``/`` and, while they're mounted, an SD card at ``/sd`` and
a USB flash drive at ``/usb``. Unlike a USB drive (``usbdev.device.msc``), the
computer never sees blocks, only files: every request it makes is answered
from the board's own filesystem, between the board's own reads and writes.

A file the computer sends is written beside its destination under a hidden
name and renamed into place once it is whole, so a program on the board
reading that name sees the old file or the new one, never half of it.
Objects are numbered the first time the computer lists their folder. When
the board adds, removes or resizes a file in a folder the computer has
listed, `refresh` tells the computer, which then shows the change; call it
every second or two while the board writes files (the picker's provider in
``usbdev.device.endpoints`` does). Listing a folder can be slow on a board's
flash, a few hundred milliseconds for a folder of apps, so a program that
shouldn't wait gives `refresh` a time budget, and each call carries on
where the last one stopped.

Copying runs in the board's USB callbacks, a few kilobytes per callback, so
a large copy slows the program on the board a little rather than stopping it.
"""

import os
import struct
import time

from micropython import const

try:
    from time import ticks_diff, ticks_ms
except ImportError:  # CPython, in the tests
    def ticks_ms():
        return int(time.monotonic() * 1000)

    def ticks_diff(a, b):
        return a - b

from usb.device.core import Interface, split_bmRequestType

try:
    import machine
except ImportError:  # CPython, in the tests
    machine = None

try:
    import boarddev
except ImportError:  # a board without a board config names itself generically
    boarddev = None

_CLASS_STILL_IMAGE = const(0x06)
_SUBCLASS_STILL_IMAGE = const(0x01)
_PROTOCOL_PTP = const(0x01)
_EP_IN_FLAG = const(0x80)
_EVENT_LEN = const(28)

_REQ_TYPE_CLASS = const(0x01)
_REQ_CANCEL = const(0x64)
_REQ_DEVICE_RESET = const(0x66)
_REQ_GET_DEVICE_STATUS = const(0x67)
_STAGE_SETUP = const(1)
_STAGE_ACK = const(3)

# Container types.
_COMMAND = const(1)
_DATA = const(2)
_RESPONSE = const(3)
_EVENT = const(4)

# Operations.
_GET_DEVICE_INFO = const(0x1001)
_OPEN_SESSION = const(0x1002)
_CLOSE_SESSION = const(0x1003)
_GET_STORAGE_IDS = const(0x1004)
_GET_STORAGE_INFO = const(0x1005)
_GET_NUM_OBJECTS = const(0x1006)
_GET_OBJECT_HANDLES = const(0x1007)
_GET_OBJECT_INFO = const(0x1008)
_GET_OBJECT = const(0x1009)
_DELETE_OBJECT = const(0x100B)
_SEND_OBJECT_INFO = const(0x100C)
_SEND_OBJECT = const(0x100D)
_GET_DEVICE_PROP_DESC = const(0x1014)
_GET_DEVICE_PROP_VALUE = const(0x1015)
_SET_DEVICE_PROP_VALUE = const(0x1016)
_GET_PARTIAL_OBJECT = const(0x101B)
_GET_OBJECT_PROPS_SUPPORTED = const(0x9801)
_GET_OBJECT_PROP_DESC = const(0x9802)
_GET_OBJECT_PROP_VALUE = const(0x9803)
_SET_OBJECT_PROP_VALUE = const(0x9804)
_GET_OBJECT_PROP_LIST = const(0x9805)
_SET_OBJECT_PROP_LIST = const(0x9806)
_SEND_OBJECT_PROP_LIST = const(0x9808)
_SET_OBJECT_REFERENCES = const(0x9811)

_OPERATIONS = (
    _GET_DEVICE_INFO, _OPEN_SESSION, _CLOSE_SESSION, _GET_STORAGE_IDS, _GET_STORAGE_INFO,
    _GET_NUM_OBJECTS, _GET_OBJECT_HANDLES, _GET_OBJECT_INFO, _GET_OBJECT, _DELETE_OBJECT,
    _SEND_OBJECT_INFO, _SEND_OBJECT, _GET_DEVICE_PROP_DESC, _GET_DEVICE_PROP_VALUE,
    _GET_PARTIAL_OBJECT, _GET_OBJECT_PROPS_SUPPORTED, _GET_OBJECT_PROP_DESC,
    _GET_OBJECT_PROP_VALUE, _SET_OBJECT_PROP_VALUE, _GET_OBJECT_PROP_LIST,
)

# Operations whose data comes from the computer: one this class doesn't
# serve still has its data read and dropped before the answer.
_DATA_OUT_OPS = (
    _SEND_OBJECT_INFO, _SEND_OBJECT, _SET_DEVICE_PROP_VALUE, _SET_OBJECT_PROP_VALUE,
    _SET_OBJECT_PROP_LIST, _SEND_OBJECT_PROP_LIST, _SET_OBJECT_REFERENCES,
)

# Operations that change the board's files.
_CHANGES = (_DELETE_OBJECT, _SEND_OBJECT_INFO, _SEND_OBJECT, _SET_OBJECT_PROP_VALUE,
            _SET_OBJECT_PROP_LIST, _SEND_OBJECT_PROP_LIST)

# Responses.
_OK = const(0x2001)
_GENERAL_ERROR = const(0x2002)
_SESSION_NOT_OPEN = const(0x2003)
_OPERATION_NOT_SUPPORTED = const(0x2005)
_PARAMETER_NOT_SUPPORTED = const(0x2006)
_INCOMPLETE_TRANSFER = const(0x2007)
_INVALID_STORAGE_ID = const(0x2008)
_INVALID_OBJECT_HANDLE = const(0x2009)
_DEVICE_PROP_NOT_SUPPORTED = const(0x200A)
_STORE_FULL = const(0x200C)
_STORE_READ_ONLY = const(0x200E)
_ACCESS_DENIED = const(0x200F)
_NO_VALID_OBJECT_INFO = const(0x2015)
_INVALID_PARENT_OBJECT = const(0x201A)
_INVALID_PARAMETER = const(0x201D)
_SESSION_ALREADY_OPEN = const(0x201E)
_TRANSACTION_CANCELLED = const(0x201F)
_INVALID_OBJECT_PROP_CODE = const(0xA801)
_INVALID_OBJECT_PROP_VALUE = const(0xA803)
_GROUP_UNSUPPORTED = const(0xA807)
_DEPTH_UNSUPPORTED = const(0xA808)

# Events.
_CANCEL_TRANSACTION = const(0x4001)
_OBJECT_ADDED = const(0x4002)
_OBJECT_REMOVED = const(0x4003)
_STORE_ADDED = const(0x4004)
_STORE_REMOVED = const(0x4005)
_OBJECT_INFO_CHANGED = const(0x4007)
_EVENTS = (_OBJECT_ADDED, _OBJECT_REMOVED, _STORE_ADDED, _STORE_REMOVED, _OBJECT_INFO_CHANGED)

# The one device property: the name the computer shows.
_DEVICE_FRIENDLY_NAME = const(0xD402)

# Object properties.
_PROP_STORAGE_ID = const(0xDC01)
_PROP_OBJECT_FORMAT = const(0xDC02)
_PROP_PROTECTION_STATUS = const(0xDC03)
_PROP_OBJECT_SIZE = const(0xDC04)
_PROP_OBJECT_FILE_NAME = const(0xDC07)
_PROP_DATE_MODIFIED = const(0xDC09)
_PROP_PARENT_OBJECT = const(0xDC0B)
_PROP_PERSISTENT_UID = const(0xDC41)
_PROP_NAME = const(0xDC44)

_UINT16 = const(0x0004)
_UINT32 = const(0x0006)
_UINT64 = const(0x0008)
_UINT128 = const(0x000A)
_STR = const(0xFFFF)

# Each property's type, and whether the computer may set it (a rename).
_PROPS = {
    _PROP_STORAGE_ID: (_UINT32, 0),
    _PROP_OBJECT_FORMAT: (_UINT16, 0),
    _PROP_PROTECTION_STATUS: (_UINT16, 0),
    _PROP_OBJECT_SIZE: (_UINT64, 0),
    _PROP_OBJECT_FILE_NAME: (_STR, 1),
    _PROP_DATE_MODIFIED: (_STR, 0),
    _PROP_PARENT_OBJECT: (_UINT32, 0),
    _PROP_PERSISTENT_UID: (_UINT128, 0),
    _PROP_NAME: (_STR, 0),
}
_PROP_ORDER = (
    _PROP_STORAGE_ID, _PROP_OBJECT_FORMAT, _PROP_PROTECTION_STATUS, _PROP_OBJECT_SIZE,
    _PROP_OBJECT_FILE_NAME, _PROP_DATE_MODIFIED, _PROP_PARENT_OBJECT, _PROP_PERSISTENT_UID,
    _PROP_NAME,
)

# Object formats: a folder, a file of no particular kind, and the kinds a
# computer gives its own icons to, by file extension.
_UNDEFINED = const(0x3000)
_ASSOCIATION = const(0x3001)
_FORMATS = {
    "txt": 0x3004, "py": 0x3004, "json": 0x3004, "csv": 0x3004, "md": 0x3004,
    "htm": 0x3005, "html": 0x3005, "aif": 0x3007, "aiff": 0x3007, "wav": 0x3008,
    "mp3": 0x3009, "avi": 0x300A, "mpg": 0x300B, "bmp": 0x3804, "gif": 0x3807,
    "jpg": 0x3801, "jpeg": 0x3801, "png": 0x380B, "tif": 0x380D, "tiff": 0x380D,
}
_PLAYBACK_FORMATS = (_UNDEFINED, _ASSOCIATION, 0x3004, 0x3005, 0x3007, 0x3008, 0x3009,
                     0x300A, 0x300B, 0x3801, 0x3804, 0x3807, 0x380B, 0x380D)

_ALL = const(0xFFFFFFFF)
_ROOT = const(0)
_DIR = const(0x4000)

# What a file on its way in is called until it is whole: names starting with
# it are left out of every listing.
PART = ".mtp-part-"

#: The folders shared by default, each as one storage while it exists.
STORAGES = (("/", "Flash"), ("/sd", "SD card"), ("/usb", "USB drive"))

_IDLE = const(0)
_DATA_IN = const(1)
_DATA_OUT = const(2)
_STATUS = const(3)


class MTPInterface(Interface):
    """The board's files as a portable device on the computer.

    Args:
        storages (sequence): ``(folder, label)`` pairs, each shared as one
            storage while the folder exists; `STORAGES` when None.
        name (str): what the computer calls the device; ``boarddev.name()``,
            or "MicroPython board", when None.
        manufacturer (str): the maker the computer shows in the device's
            properties.
        readonly (bool): refuse every write, delete and rename.
        bulk_len (int): the bulk endpoints' packet size, 64 at full speed and
            512 at high speed.
        buffer_size (int): bytes moved per USB transfer; a multiple of
            *bulk_len*.
        interface_str (str): the interface's name in the USB descriptors.
    """

    def __init__(
        self,
        storages=None,
        *,
        name=None,
        manufacturer="PyDevices",
        readonly=False,
        bulk_len=64,
        buffer_size=4096,
        interface_str="MTP",
    ):
        super().__init__()
        self.storages = tuple(storages) if storages is not None else STORAGES
        self.name = name or _board_name()
        self.manufacturer = manufacturer
        self.readonly = readonly
        self.bulk_len = bulk_len
        self.interface_str = interface_str
        self._buf = bytearray(buffer_size)
        self._mv = memoryview(self._buf)
        self._cmd = bytearray(bulk_len)
        self._resp = bytearray(32)
        self._ctrl = bytearray(6)
        self.ep_out = self.ep_in = self.ep_event = None
        self._state = _IDLE
        self._session = 0
        self._events = []
        self._file = None
        self._objects = {}   # handle -> [storage index, parent handle, name, is folder, size]
        self._by_name = {}   # (storage index, parent handle, name) -> handle
        self._listed = {}    # (storage index, parent handle) -> when the computer last listed it
        self._stamp = 0
        self._sweep = None   # the folders `refresh` has yet to look at this round
        self._scan = None    # [folder key, its entries, the listing so far, (edits, stamp) when it started]
        self._edits = 0      # changes the computer has made, so a listing it raced is dropped
        self._present_now = ()
        self._code = 0
        self._next = 1
        self._incoming = None
        self._seen_storages = None
        #: Counts, for a test or a status display.
        self.commands = 0
        self.errors = 0
        self.files_sent = 0
        self.files_received = 0

    # -- descriptors

    def desc_cfg(self, desc, itf_num, ep_num, strs):
        if self.interface_str:
            strs.append(self.interface_str)
            istr = len(strs) - 1
        else:
            istr = 0
        desc.interface(itf_num, 3, _CLASS_STILL_IMAGE, _SUBCLASS_STILL_IMAGE, _PROTOCOL_PTP, istr)
        self.ep_out = ep_num
        self.ep_in = ep_num | _EP_IN_FLAG
        self.ep_event = (ep_num + 1) | _EP_IN_FLAG
        desc.endpoint(self.ep_out, "bulk", self.bulk_len, 0)
        desc.endpoint(self.ep_in, "bulk", self.bulk_len, 0)
        desc.endpoint(self.ep_event, "interrupt", _EVENT_LEN, 6)

    def num_eps(self):
        return 2  # a bulk pair on one number, the event endpoint on the next

    # -- lifecycle

    def on_open(self):
        super().on_open()
        self._end_transaction()
        self._session = 0
        self._events = []
        self._sweep = self._scan = None
        self._arm_command()

    def on_reset(self):
        super().on_reset()
        self._end_transaction()
        self._session = 0
        self._events = []
        self._sweep = self._scan = None

    def on_interface_control_xfer(self, stage, request):
        bmRequestType, bRequest, _, _, _ = struct.unpack("BBHHH", request)
        _, req_type, _ = split_bmRequestType(bmRequestType)
        if req_type != _REQ_TYPE_CLASS:
            return False
        if bRequest == _REQ_CANCEL:
            if stage == _STAGE_SETUP:
                return self._ctrl
            if stage == _STAGE_ACK:
                self._cancel()
            return True
        if bRequest == _REQ_DEVICE_RESET:
            if stage == _STAGE_ACK:
                self._end_transaction()
                self._session = 0
            return True
        if bRequest == _REQ_GET_DEVICE_STATUS:
            if stage == _STAGE_SETUP:
                return struct.pack("<HH", 4, _OK)
            return True
        return False

    # -- what the board tells the computer

    def refresh(self, budget_ms=None):
        """Tell the computer what changed on the board in the folders it has
        listed: files and folders added or removed, files whose size moved,
        and storages that came or went (a card mounted or unmounted).

        Args:
            budget_ms (int): stop after about this many milliseconds, having
                listed at least one entry, and carry on from there on the
                next call; every folder in one call when None. The folder
                the computer listed last is looked at first each round.

        Returns:
            int: how many changes were sent.
        """
        if not self._session or not self.is_open():
            self._sweep = self._scan = None
            return 0
        start = ticks_ms()
        sent = 0
        if self._sweep is None:
            sent += self._storages_changed()
            # The newest first: what the person is looking at now.
            order = sorted(self._listed.items(), key=lambda kv: -kv[1])
            self._sweep = [key for key, _ in order]
        while True:
            if self._scan is None:
                if not self._sweep:
                    self._sweep = None
                    return sent
                key = self._sweep.pop(0)
                if key not in self._listed:
                    continue  # its folder went with one handled before it
                if key[0] not in self._present_now:
                    del self._listed[key]
                    continue
                try:
                    entries = _entries(self._path(key[0], key[1]))
                except (OSError, KeyError):
                    # The folder itself is gone; its parent's listing says so.
                    self._listed.pop(key, None)
                    continue
                self._scan = [key, entries, [], (self._edits, self._listed[key])]
            key, entries, got, then = self._scan
            try:
                got.append(next(entries))
            except StopIteration:
                self._scan = None
                if then == (self._edits, self._listed.get(key)):
                    sent += self._changed(key, got)
                # Otherwise the computer changed files, or listed this folder
                # itself, while it was listed here: the next round looks again.
            except OSError:
                self._scan = None
                self._listed.pop(key, None)
            if budget_ms is not None and ticks_diff(ticks_ms(), start) >= budget_ms:
                return sent

    def _storages_changed(self):
        sent = 0
        present = self._present()
        if self._seen_storages is not None:
            for i in present:
                if i not in self._seen_storages:
                    self._event(_STORE_ADDED, _sid(i))
                    sent += 1
            for i in self._seen_storages:
                if i not in present:
                    self._event(_STORE_REMOVED, _sid(i))
                    for h in [h for h, o in self._objects.items() if o[0] == i]:
                        self._forget(h)
                    sent += 1
        self._seen_storages = present
        self._present_now = present
        return sent

    def _changed(self, key, entries):
        """Compare the folder *key* as just listed (*entries*) with what the
        computer was told, and send the differences."""
        index, parent = key
        before = {}
        for h, o in self._objects.items():
            if o[0] == index and o[1] == parent:
                before[h] = o[4]
        now = self._children(index, parent, entries)
        sent = 0
        for h in now:
            if h not in before:
                self._event(_OBJECT_ADDED, h)
                sent += 1
            elif before[h] != self._objects[h][4]:
                self._event(_OBJECT_INFO_CHANGED, h)
                sent += 1
        for h in before:
            if h not in now and h not in self._objects:
                self._event(_OBJECT_REMOVED, h)
                sent += 1
        return sent

    def _event(self, code, *params):
        n = 12 + 4 * len(params)
        buf = bytearray(n)
        struct.pack_into("<IHHI", buf, 0, n, _EVENT, code, _ALL)
        for i, p in enumerate(params):
            struct.pack_into("<I", buf, 12 + 4 * i, p)
        if len(self._events) < 32:
            self._events.append(buf)
        self._next_event()

    def _next_event(self, *args):
        if not self._events or not self.is_open() or self.xfer_pending(self.ep_event):
            return
        try:
            self.submit_xfer(self.ep_event, self._events.pop(0), self._next_event)
        except RuntimeError:
            self._events = []

    # -- the command loop

    def _arm_command(self):
        if self.is_open() and not self.xfer_pending(self.ep_out):
            self._state = _IDLE
            self._submit(self.ep_out, self._cmd, self._command_done)

    def _command_done(self, ep, result, n):
        if result != 0:
            return  # the device is going away; on_open starts over
        if n < 12:
            # A zero-length packet after a data phase, or noise: wait for the next.
            self._arm_command()
            return
        length, kind, code, tid = struct.unpack_from("<IHHI", self._cmd, 0)
        if kind != _COMMAND:
            self._arm_command()
            return
        count = (min(length, n) - 12) // 4
        params = [0, 0, 0, 0, 0]
        for i in range(min(count, 5)):
            params[i] = struct.unpack_from("<I", self._cmd, 12 + 4 * i)[0]
        self._run(code, tid, params)

    def _run(self, code, tid, params):
        self.commands += 1
        if code in _CHANGES:
            self._edits += 1
        self._code = code
        self._tid = tid
        self._cancelled = False
        self._result = (_OK,)
        handler = _HANDLERS.get(code)
        if not self._session and code not in (_GET_DEVICE_INFO, _OPEN_SESSION):
            handler = None
            answer = _SESSION_NOT_OPEN
        else:
            answer = _OPERATION_NOT_SUPPORTED
        if handler is None:
            self.errors += 1
            if code in _DATA_OUT_OPS:
                self._receive(None, lambda: self._respond(answer))
            else:
                self._respond(answer)
            return
        try:
            handler(self, params)
        except Exception as exc:  # noqa: BLE001 - one bad request mustn't stop the device
            self.errors += 1
            if self._state == _IDLE:
                answer = _answer_for(exc)
                if code in _DATA_OUT_OPS:
                    # The computer sends the data whatever the answer.
                    self._receive(None, lambda: self._respond(answer))
                else:
                    self._respond(answer)

    # -- data to the computer

    def _send(self, payload, result=(_OK,)):
        """Send *payload* (bytes) as the data phase, then *result* as the response."""
        mv = memoryview(payload)
        pos = [0]

        def fill(dst):
            n = len(dst)
            dst[:] = mv[pos[0] : pos[0] + n]
            pos[0] += n

        self._send_with(len(payload), fill, result)

    def _send_with(self, size, fill, result=(_OK,)):
        """Send *size* bytes that *fill* writes into each buffer it's given."""
        self._result = result
        self._left = size
        self._fill = fill
        self._total = 12 + size
        self._zlp = False
        struct.pack_into("<IHHI", self._buf, 0, self._total, _DATA, self._code, self._tid)
        k = min(len(self._buf) - 12, size)
        if k:
            fill(self._mv[12 : 12 + k])
        self._left -= k
        self._state = _DATA_IN
        self._submit(self.ep_in, self._mv[: 12 + k], self._data_in_done)

    def _data_in_done(self, ep, result, n):
        if result != 0 or self._state != _DATA_IN:
            return
        if self._left:
            k = min(len(self._buf), self._left)
            try:
                self._fill(self._mv[:k])
            except Exception:  # noqa: BLE001 - the computer still expects every byte announced
                self._zero(k)
                self._result = (_INCOMPLETE_TRANSFER,)
            self._left -= k
            self._submit(self.ep_in, self._mv[:k], self._data_in_done)
        elif self._total % self.bulk_len == 0 and not self._zlp:
            # A data phase that ends on a packet boundary ends with an empty packet.
            self._zlp = True
            self._submit(self.ep_in, b"", self._data_in_done)
        else:
            self._close_file()
            self._respond(*self._result)

    def _zero(self, k):
        for i in range(k):
            self._buf[i] = 0

    # -- data from the computer

    def _receive(self, sink, done):
        """Read a data phase, handing each piece to *sink* (or dropping it
        when None), then call *done*."""
        self._sink = sink
        self._done = done
        self._first = True
        self._left = 0
        self._failed = None
        self._want = self.bulk_len
        self._state = _DATA_OUT
        self._submit(self.ep_out, self._mv[: self.bulk_len], self._data_out_done)

    def _data_out_done(self, ep, result, n):
        if result != 0 or self._state != _DATA_OUT:
            return
        mv = self._mv
        if self._cancelled and 12 <= n < self.bulk_len and _is_command(mv, n):
            # The computer cancelled and moved on: this is its next command.
            self._abandon_incoming()
            self._cmd[:n] = mv[:n]
            self._command_done(self.ep_out, 0, n)
            return
        if self._first:
            if n < 12:
                self._submit(self.ep_out, mv[: self.bulk_len], self._data_out_done)
                return
            length, kind = struct.unpack_from("<IH", self._buf, 0)
            self._first = False
            self._left = length - n if length > n else 0
            piece = mv[12:n]
        else:
            self._left = self._left - n if self._left > n else 0
            piece = mv[:n]
        if self._sink is not None and self._failed is None and len(piece):
            try:
                self._sink(piece)
            except OSError as exc:
                self._failed = exc
        if self._left and n == self._want:
            k = min(len(self._buf), self._left)
            self._want = k
            self._submit(self.ep_out, mv[:k], self._data_out_done)
        else:
            # Every byte announced, or a short packet: the computer is done.
            # A data phase that ends on a packet boundary is followed by an
            # empty packet, which the computer may send before it reads the
            # response: the read for the next command takes it.
            self._arm_command()
            self._done()

    # -- the response

    def _respond(self, code, *params):
        if self._code in _CHANGES:
            self._edits += 1
        n = 12 + 4 * len(params)
        struct.pack_into("<IHHI", self._resp, 0, n, _RESPONSE, code, self._tid)
        for i, p in enumerate(params):
            struct.pack_into("<I", self._resp, 12 + 4 * i, p)
        self._state = _STATUS
        self._submit(self.ep_in, memoryview(self._resp)[:n], self._response_done)

    def _response_done(self, ep, result, n):
        self._state = _IDLE
        if result == 0:
            self._arm_command()

    def _submit(self, ep, buf, cb):
        # The computer resets the bus when it gives up on a request, which
        # closes the endpoints under us; on_open starts over.
        try:
            self.submit_xfer(ep, buf, cb)
        except RuntimeError:
            self._end_transaction()

    def _cancel(self):
        self._cancelled = True
        if self._state == _DATA_IN:
            self._close_file()
            self._state = _IDLE
            self._arm_command()

    def _end_transaction(self):
        self._close_file()
        self._abandon_incoming()
        self._state = _IDLE

    def _close_file(self):
        f, self._file = self._file, None
        if f is not None:
            try:
                f.close()
            except OSError:
                pass

    def _abandon_incoming(self):
        incoming, self._incoming = self._incoming, None
        if incoming is not None and incoming[3] is not None:
            self._close_file()
            _remove(incoming[3])
            self._forget(incoming[0])

    # -- the objects

    def _present(self):
        """The indexes of the storages whose folders exist now."""
        out = []
        for i, (folder, _) in enumerate(self.storages):
            if folder == "/" or _is_dir(folder):
                out.append(i)
        return out

    def _storage(self, sid):
        i = (sid >> 16) - 1
        if sid & 0xFFFF != 1 or i < 0 or i >= len(self.storages) or i not in self._present():
            raise _Fail(_INVALID_STORAGE_ID)
        return i

    def _object(self, handle):
        o = self._objects.get(handle)
        if o is None:
            raise _Fail(_INVALID_OBJECT_HANDLE)
        return o

    def _path(self, index, handle):
        names = []
        while handle:
            o = self._objects[handle]
            names.append(o[2])
            handle = o[1]
        path = self.storages[index][0].rstrip("/")
        while names:
            path += "/" + names.pop()
        return path or "/"

    def _children(self, index, parent, entries=None):
        """List *parent*'s folder on the board, numbering what's new and
        forgetting what's gone. Returns the handles in it.

        *entries* is the folder as `refresh` listed it; without them the
        computer asked, and the folder is listed now."""
        folder = self._path(index, parent)
        prefix = folder.rstrip("/") + "/"
        others = [f.rstrip("/") for i, (f, _) in enumerate(self.storages) if i != index]
        found = []
        if entries is None:
            entries = _list(folder)
            self._stamp += 1
            self._listed[(index, parent)] = self._stamp
        for name, is_dir, size in entries:
            if name.startswith(PART):
                continue
            if is_dir and (prefix + name) in others:
                continue  # another storage's folder: it's listed as its own storage
            key = (index, parent, name)
            h = self._by_name.get(key)
            if h is None:
                h = self._next
                self._next += 1
                self._objects[h] = [index, parent, name, is_dir, size]
                self._by_name[key] = h
            else:
                o = self._objects[h]
                o[3] = is_dir
                o[4] = size
            found.append(h)
        incoming = self._incoming[0] if self._incoming is not None else None
        for h, o in list(self._objects.items()):
            if o[0] == index and o[1] == parent and h not in found and h != incoming:
                self._forget(h)
        return found

    def _handles(self, index, parent, fmt):
        if parent == _ALL:
            handles = self._children(index, _ROOT)
        elif parent == _ROOT:
            # Every object in the storage, folder by folder.
            handles = []
            todo = [_ROOT]
            while todo:
                for h in self._children(index, todo.pop()):
                    handles.append(h)
                    if self._objects[h][3]:
                        todo.append(h)
        else:
            o = self._object(parent)
            if o[0] != index or not o[3]:
                raise _Fail(_INVALID_PARENT_OBJECT)
            handles = self._children(index, parent)
        if fmt:
            handles = [h for h in handles if self._format(h) == fmt]
        return handles

    def _forget(self, handle):
        gone = [handle]
        while gone:
            h = gone.pop()
            o = self._objects.pop(h, None)
            if o is None:
                continue
            self._by_name.pop((o[0], o[1], o[2]), None)
            if o[3]:
                self._listed.pop((o[0], h), None)
                gone.extend(c for c, co in self._objects.items() if co[1] == h and co[0] == o[0])

    def _format(self, handle):
        o = self._objects[handle]
        if o[3]:
            return _ASSOCIATION
        dot = o[2].rfind(".")
        if dot < 0:
            return _UNDEFINED
        return _FORMATS.get(o[2][dot + 1 :].lower(), _UNDEFINED)

    def _stat(self, handle):
        o = self._objects[handle]
        try:
            st = os.stat(self._path(o[0], handle))
        except OSError:
            self._forget(handle)
            raise _Fail(_INVALID_OBJECT_HANDLE)
        o[4] = 0 if o[3] else st[6]
        return o[4], st[8]

    def _writable(self):
        if self.readonly:
            raise _Fail(_STORE_READ_ONLY)

    # -- datasets

    def _device_info(self, p):
        b = bytearray()
        b += struct.pack("<HIH", 100, 6, 100)
        _put_str(b, "microsoft.com: 1.0;")
        b += struct.pack("<H", 0)
        _put_array16(b, _OPERATIONS)
        _put_array16(b, _EVENTS)
        _put_array16(b, (_DEVICE_FRIENDLY_NAME,))
        _put_array16(b, ())
        _put_array16(b, _PLAYBACK_FORMATS)
        _put_str(b, self.manufacturer)
        _put_str(b, self.name)
        _put_str(b, _firmware())
        _put_str(b, _serial())
        self._send(b)

    def _open_session(self, p):
        if self._session:
            self._respond(_SESSION_ALREADY_OPEN, self._session)
            return
        if not p[0]:
            raise _Fail(_INVALID_PARAMETER)
        self._session = p[0]
        self._seen_storages = self._present()
        self._respond(_OK)

    def _close_session(self, p):
        self._session = 0
        self._respond(_OK)

    def _storage_ids(self, p):
        b = bytearray()
        _put_array32(b, [_sid(i) for i in self._present()])
        self._send(b)

    def _storage_info(self, p):
        i = self._storage(p[0])
        folder, label = self.storages[i]
        st = os.statvfs(folder)
        unit = st[1] or st[0]
        b = bytearray()
        b += struct.pack("<HHH", 3 if i == 0 else 4, 2, 1 if self.readonly else 0)
        b += struct.pack("<QQI", unit * st[2], unit * st[4], _ALL)
        _put_str(b, label)
        _put_str(b, label)
        self._send(b)

    def _object_list(self, p):
        if p[0] == _ALL:
            indexes = self._present()
        else:
            indexes = [self._storage(p[0])]
        handles = []
        for i in indexes:
            handles.extend(self._handles(i, p[2], p[1]))
        return handles

    def _num_objects(self, p):
        self._respond(_OK, len(self._object_list(p)))

    def _object_handles(self, p):
        b = bytearray()
        _put_array32(b, self._object_list(p))
        self._send(b)

    def _object_info(self, p):
        h = p[0]
        o = self._object(h)
        size, mtime = self._stat(h)
        b = bytearray()
        b += struct.pack("<IHHIHIIIIIII", _sid(o[0]), self._format(h), 0, min(size, _ALL), 0, 0, 0, 0, 0, 0, 0, o[1])
        b += struct.pack("<HII", 1 if o[3] else 0, 0, 0)
        _put_str(b, o[2])
        _put_str(b, _date(mtime))
        _put_str(b, _date(mtime))
        _put_str(b, "")
        self._send(b)

    def _get_object(self, p, offset=0, most=None):
        h = p[0]
        o = self._object(h)
        if o[3]:
            raise _Fail(_INVALID_OBJECT_HANDLE)
        size, _ = self._stat(h)
        path = self._path(o[0], h)
        f = open(path, "rb")
        if offset:
            f.seek(offset)
        n = max(0, size - offset)
        if most is not None:
            n = min(n, most)
        self._file = f

        def fill(dst):
            got = f.readinto(dst)
            got = got or 0
            # A file the board cut short since it was listed: the computer
            # was promised the size it was told, so the rest is zeros.
            while got < len(dst):
                more = f.readinto(dst[got:])
                if not more:
                    for i in range(got, len(dst)):
                        dst[i] = 0
                    break
                got += more

        self.files_sent += 1
        if most is None:
            self._send_with(n, fill)
        else:
            self._send_with(n, fill, (_OK, n))

    def _get_partial_object(self, p):
        self._get_object(p, p[1], p[2])

    def _delete_object(self, p):
        self._writable()
        h = p[0]
        if h == _ALL:
            raise _Fail(_PARAMETER_NOT_SUPPORTED)
        o = self._object(h)
        _remove(self._path(o[0], h))
        self._forget(h)
        self._respond(_OK)

    def _send_object_info(self, p):
        info = bytearray()

        def collect(piece):
            info.extend(piece)

        def done():
            self._result = (_OK,)
            try:
                self._take_object_info(p, info)
            except Exception as exc:  # noqa: BLE001
                self.errors += 1
                self._respond(_answer_for(exc))

        self._receive(collect, done)

    def _take_object_info(self, p, info):
        self._writable()
        self._abandon_incoming()
        if len(info) < 53:
            raise _Fail(_INVALID_PARAMETER)
        if p[0]:
            index = self._storage(p[0])
        elif p[1] not in (_ROOT, _ALL):
            index = self._object(p[1])[0]
        else:
            index = self._present()[0]
        parent = _ROOT if p[1] in (_ROOT, _ALL) else p[1]
        if parent:
            po = self._object(parent)
            if po[0] != index or not po[3]:
                raise _Fail(_INVALID_PARENT_OBJECT)
        fmt = struct.unpack_from("<H", info, 4)[0]
        size = struct.unpack_from("<I", info, 8)[0]
        name, _ = _get_str(info, 52)
        if not name or "/" in name or name in (".", "..") or name.startswith(PART):
            raise _Fail(_INVALID_PARAMETER)
        folder = self._path(index, parent)
        path = (folder.rstrip("/") + "/" + name) if folder != "/" else "/" + name
        key = (index, parent, name)
        h = self._by_name.get(key)
        if h is None:
            h = self._next
            self._next += 1
        if fmt == _ASSOCIATION:
            if not _is_dir(path):
                os.mkdir(path)
            self._objects[h] = [index, parent, name, True, 0]
            self._by_name[key] = h
            self._respond(_OK, _sid(index), p[1], h)
            return
        self._objects[h] = [index, parent, name, False, size]
        self._by_name[key] = h
        part = (folder.rstrip("/") + "/" if folder != "/" else "/") + PART + name
        self._incoming = [h, path, size, None, part]
        self._respond(_OK, _sid(index), p[1], h)

    def _send_object(self, p):
        incoming = self._incoming
        if incoming is None:
            self._receive(None, lambda: self._respond(_NO_VALID_OBJECT_INFO))
            return
        self._writable()
        part = incoming[4]
        self._file = open(part, "wb")
        incoming[3] = part

        def write(piece):
            self._file.write(piece)

        def done():
            self._close_file()
            self._incoming = None
            h, path = incoming[0], incoming[1]
            if self._failed is not None:
                _remove(part)
                self._forget(h)
                self.errors += 1
                self._respond(_answer_for(self._failed))
                return
            try:
                _replace(part, path)
            except OSError as exc:
                _remove(part)
                self._forget(h)
                self.errors += 1
                self._respond(_answer_for(exc))
                return
            self.files_received += 1
            o = self._objects.get(h)
            if o is not None:
                o[4] = _size(path)
            self._respond(_OK)

        self._receive(write, done)

    def _device_prop_desc(self, p):
        if p[0] != _DEVICE_FRIENDLY_NAME:
            raise _Fail(_DEVICE_PROP_NOT_SUPPORTED)
        b = bytearray(struct.pack("<HHB", _DEVICE_FRIENDLY_NAME, _STR, 0))
        _put_str(b, self.name)
        _put_str(b, self.name)
        b.append(0)
        self._send(b)

    def _device_prop_value(self, p):
        if p[0] != _DEVICE_FRIENDLY_NAME:
            raise _Fail(_DEVICE_PROP_NOT_SUPPORTED)
        b = bytearray()
        _put_str(b, self.name)
        self._send(b)

    def _object_props_supported(self, p):
        b = bytearray()
        _put_array16(b, _PROP_ORDER)
        self._send(b)

    def _object_prop_desc(self, p):
        prop = p[0]
        if prop not in _PROPS:
            raise _Fail(_INVALID_OBJECT_PROP_CODE)
        kind, settable = _PROPS[prop]
        b = bytearray(struct.pack("<HHB", prop, kind, 0 if self.readonly else settable))
        _put_value(b, kind, "" if kind == _STR else 0)
        b += struct.pack("<IB", 0, 0)
        self._send(b)

    def _prop(self, h, prop):
        o = self._objects[h]
        if prop == _PROP_STORAGE_ID:
            return _sid(o[0])
        if prop == _PROP_OBJECT_FORMAT:
            return self._format(h)
        if prop == _PROP_PROTECTION_STATUS:
            return 0
        if prop == _PROP_OBJECT_SIZE:
            return self._stat(h)[0]
        if prop in (_PROP_OBJECT_FILE_NAME, _PROP_NAME):
            return o[2]
        if prop == _PROP_DATE_MODIFIED:
            return _date(self._stat(h)[1])
        if prop == _PROP_PARENT_OBJECT:
            return o[1]
        if prop == _PROP_PERSISTENT_UID:
            return (o[0] << 32) | h
        raise _Fail(_INVALID_OBJECT_PROP_CODE)

    def _object_prop_value(self, p):
        self._object(p[0])
        prop = p[1]
        if prop not in _PROPS:
            raise _Fail(_INVALID_OBJECT_PROP_CODE)
        b = bytearray()
        _put_value(b, _PROPS[prop][0], self._prop(p[0], prop))
        self._send(b)

    def _set_object_prop_value(self, p):
        value = bytearray()

        def collect(piece):
            value.extend(piece)

        def done():
            try:
                self._rename(p[0], p[1], value)
            except Exception as exc:  # noqa: BLE001
                self.errors += 1
                self._respond(_answer_for(exc))

        self._receive(collect, done)

    def _rename(self, h, prop, value):
        self._writable()
        o = self._object(h)
        if prop not in (_PROP_OBJECT_FILE_NAME, _PROP_NAME):
            raise _Fail(_ACCESS_DENIED)
        name, _ = _get_str(value, 0)
        if not name or "/" in name or name.startswith(PART):
            raise _Fail(_INVALID_OBJECT_PROP_VALUE)
        old = self._path(o[0], h)
        new = old[: old.rfind("/") + 1] + name
        os.rename(old, new)
        self._by_name.pop((o[0], o[1], o[2]), None)
        o[2] = name
        self._by_name[(o[0], o[1], name)] = h
        self._respond(_OK)

    def _object_prop_list(self, p):
        h, fmt, prop, group, depth = p
        if prop == 0:
            raise _Fail(_GROUP_UNSUPPORTED)
        if depth == 0:
            if h in (_ROOT, _ALL):
                handles = []
            else:
                self._object(h)
                handles = [h]
        elif depth == 1:
            if h in (_ROOT, _ALL):
                handles = []
                for i in self._present():
                    handles.extend(self._children(i, _ROOT))
            else:
                o = self._object(h)
                if not o[3]:
                    raise _Fail(_INVALID_PARENT_OBJECT)
                handles = self._children(o[0], h)
        else:
            raise _Fail(_DEPTH_UNSUPPORTED)
        if fmt:
            handles = [x for x in handles if self._format(x) == fmt]
        if prop == _ALL:
            props = _PROP_ORDER
        elif prop in _PROPS:
            props = (prop,)
        else:
            raise _Fail(_INVALID_OBJECT_PROP_CODE)
        b = bytearray(4)
        count = 0
        for x in handles:
            for code in props:
                try:
                    value = self._prop(x, code)
                except _Fail:
                    continue  # gone since it was listed
                kind = _PROPS[code][0]
                b += struct.pack("<IHH", x, code, kind)
                _put_value(b, kind, value)
                count += 1
        struct.pack_into("<I", b, 0, count)
        self._send(b)


class _Fail(Exception):
    """A request refused with an MTP response code."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


_HANDLERS = {
    _GET_DEVICE_INFO: MTPInterface._device_info,
    _OPEN_SESSION: MTPInterface._open_session,
    _CLOSE_SESSION: MTPInterface._close_session,
    _GET_STORAGE_IDS: MTPInterface._storage_ids,
    _GET_STORAGE_INFO: MTPInterface._storage_info,
    _GET_NUM_OBJECTS: MTPInterface._num_objects,
    _GET_OBJECT_HANDLES: MTPInterface._object_handles,
    _GET_OBJECT_INFO: MTPInterface._object_info,
    _GET_OBJECT: MTPInterface._get_object,
    _GET_PARTIAL_OBJECT: MTPInterface._get_partial_object,
    _DELETE_OBJECT: MTPInterface._delete_object,
    _SEND_OBJECT_INFO: MTPInterface._send_object_info,
    _SEND_OBJECT: MTPInterface._send_object,
    _GET_DEVICE_PROP_DESC: MTPInterface._device_prop_desc,
    _GET_DEVICE_PROP_VALUE: MTPInterface._device_prop_value,
    _GET_OBJECT_PROPS_SUPPORTED: MTPInterface._object_props_supported,
    _GET_OBJECT_PROP_DESC: MTPInterface._object_prop_desc,
    _GET_OBJECT_PROP_VALUE: MTPInterface._object_prop_value,
    _SET_OBJECT_PROP_VALUE: MTPInterface._set_object_prop_value,
    _GET_OBJECT_PROP_LIST: MTPInterface._object_prop_list,
}


def _answer_for(exc):
    if isinstance(exc, _Fail):
        return exc.code
    if isinstance(exc, OSError):
        err = exc.args[0] if exc.args else 0
        if err == 28:  # ENOSPC
            return _STORE_FULL
        if err in (2, 20):  # ENOENT, ENOTDIR
            return _INVALID_OBJECT_HANDLE
        if err in (1, 13, 30):  # EPERM, EACCES, EROFS
            return _ACCESS_DENIED
    return _GENERAL_ERROR


def _is_command(mv, n):
    length, kind = struct.unpack_from("<IH", mv, 0)
    return kind == _COMMAND and length == n


def _sid(index):
    return ((index + 1) << 16) | 1


def _list(folder):
    """``(name, is folder, size)`` for each entry in *folder*."""
    return list(_entries(folder))


def _entries(folder):
    """``(name, is folder, size)`` for each entry in *folder*, one at a time."""
    try:
        entries = os.ilistdir(folder)
    except AttributeError:  # CPython
        for name in os.listdir(folder):
            st = os.stat(folder.rstrip("/") + "/" + name)
            is_dir = bool(st[0] & _DIR)
            yield (name, is_dir, 0 if is_dir else st[6])
        return
    for e in entries:
        is_dir = e[1] == _DIR
        yield (e[0], is_dir, 0 if is_dir or len(e) < 4 else e[3])


def _is_dir(path):
    try:
        return bool(os.stat(path)[0] & _DIR)
    except OSError:
        return False


def _size(path):
    try:
        return os.stat(path)[6]
    except OSError:
        return 0


def _remove(path):
    """Remove a file, or a folder and everything in it."""
    if _is_dir(path):
        for name, is_dir, _ in _list(path):
            _remove(path.rstrip("/") + "/" + name)
        os.rmdir(path)
    else:
        try:
            os.remove(path)
        except OSError as exc:
            if not exc.args or exc.args[0] != 2:
                raise


def _replace(part, path):
    try:
        os.rename(part, path)
    except OSError:
        # A filesystem that won't rename over a file: remove it first.
        os.remove(path)
        os.rename(part, path)


def _date(secs):
    if not secs:
        return ""
    try:
        t = time.gmtime(secs)
    except (OverflowError, OSError, ValueError):
        return ""
    return "%04d%02d%02dT%02d%02d%02d" % tuple(t[:6])


def _put_str(b, text):
    if not text:
        b.append(0)
        return
    units = []
    for ch in text:
        c = ord(ch)
        if c > 0xFFFF:
            c -= 0x10000
            units.append(0xD800 | (c >> 10))
            units.append(0xDC00 | (c & 0x3FF))
        else:
            units.append(c)
        if len(units) >= 254:
            break
    b.append(len(units) + 1)
    for u in units:
        b += struct.pack("<H", u)
    b += b"\x00\x00"


def _get_str(buf, offset):
    n = buf[offset]
    units = struct.unpack_from("<%dH" % n, buf, offset + 1) if n else ()
    chars = []
    i = 0
    while i < len(units) and units[i]:
        u = units[i]
        if 0xD800 <= u < 0xDC00 and i + 1 < len(units):
            u = 0x10000 + ((u - 0xD800) << 10) + (units[i + 1] - 0xDC00)
            i += 1
        chars.append(chr(u))
        i += 1
    return "".join(chars), offset + 1 + 2 * n


def _put_array16(b, values):
    b += struct.pack("<I", len(values))
    for v in values:
        b += struct.pack("<H", v)


def _put_array32(b, values):
    b += struct.pack("<I", len(values))
    for v in values:
        b += struct.pack("<I", v)


def _put_value(b, kind, value):
    if kind == _STR:
        _put_str(b, value)
    elif kind == _UINT16:
        b += struct.pack("<H", value)
    elif kind == _UINT32:
        b += struct.pack("<I", value)
    elif kind == _UINT64:
        b += struct.pack("<Q", value)
    else:
        b += struct.pack("<QQ", value & 0xFFFFFFFFFFFFFFFF, value >> 64)


def _board_name():
    if boarddev is None:
        return "MicroPython board"
    return boarddev.name() or "MicroPython board"


def _firmware():
    try:
        return os.uname().release
    except AttributeError:
        return "1.0"


def _serial():
    if machine is not None and hasattr(machine, "unique_id"):
        return "".join("%02X" % x for x in machine.unique_id())
    return "0"
