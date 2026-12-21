# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Store named integers and byte strings across interpreter restarts."""

import sys

NVM_OFFSET = 1024
_MAGIC = b"ONV1"


def _decode(data):
    if len(data) < 6 or data[:4] != _MAGIC:
        return {}
    length = int.from_bytes(data[4:6], "little")
    if length < 6 or length > len(data):
        raise OSError("invalid NVS data")
    entries = {}
    pos = 6
    while pos < length:
        if pos + 5 > length:
            raise OSError("invalid NVS data")
        nslen, keylen, tag = data[pos:pos + 3]
        size = int.from_bytes(data[pos + 3:pos + 5], "little")
        pos += 5
        end = pos + nslen + keylen + size
        if end > length:
            raise OSError("invalid NVS data")
        namespace = bytes(data[pos:pos + nslen]).decode()
        pos += nslen
        key = bytes(data[pos:pos + keylen]).decode()
        pos += keylen
        entries[(namespace, key)] = (tag, bytes(data[pos:end]))
        pos = end
    return entries


def _encode(entries):
    data = bytearray(_MAGIC + b"\x00\x00")
    for (namespace, key), (tag, payload) in entries.items():
        ns = namespace.encode()
        name = key.encode()
        if len(ns) > 255 or len(name) > 255 or len(payload) > 65535:
            raise OSError("NVS entry too large")
        data.extend(bytes((len(ns), len(name), tag)))
        data.extend(len(payload).to_bytes(2, "little"))
        data.extend(ns)
        data.extend(name)
        data.extend(payload)
    if len(data) > 65535:
        raise OSError("NVS data too large")
    data[4:6] = len(data).to_bytes(2, "little")
    return data


class NVS:
    """Store values in a namespace; call commit to persist changes.

    Args:
        namespace: Namespace for keys.
        path: Optional file path for the file backend.
    """

    def __init__(self, namespace, path=None):
        if not isinstance(namespace, str) or not namespace or any(c in namespace for c in "/\\") or namespace in (".", ".."):
            raise ValueError("invalid namespace")
        self._namespace = namespace
        self._native = None
        self._nvm = None
        self._path = None
        self._changes = {}
        if path is None and sys.implementation.name == "micropython":
            try:
                import esp32
                if hasattr(esp32, "NVS"):
                    self._native = esp32.NVS(namespace)
                    return
            except ImportError:
                pass
        if path is None and sys.implementation.name == "circuitpython":
            try:
                import microcontroller
                self._nvm = getattr(microcontroller, "nvm", None)
            except ImportError:
                pass
        if self._nvm is not None:
            self._offset = NVM_OFFSET if len(self._nvm) >= 2048 else len(self._nvm) // 2
        elif path is not None:
            self._path = path
        elif sys.platform == "pyboard":
            self._path = "/flash/.nvs_%s.bin" % namespace
        elif sys.platform in ("linux", "darwin", "win32") or sys.implementation.name == "cpython":
            self._path = ".nvs_%s.bin" % namespace
        else:
            self._path = "/.nvs_%s.bin" % namespace
        self._entries = self._read()

    def _read(self):
        if self._nvm is not None:
            return _decode(self._nvm[self._offset:])
        try:
            with open(self._path, "rb") as source:
                return _decode(source.read())
        except OSError as exc:
            if exc.args and exc.args[0] in (2, 44):
                return {}
            raise

    def _get(self, key, tag):
        entry = self._entries.get((self._namespace, key))
        if entry is None:
            raise OSError(2, "key not found")
        if entry[0] != tag:
            raise OSError("incorrect value type")
        return entry[1]

    def _set(self, key, tag, payload):
        entry = (self._namespace, key)
        self._entries[entry] = (tag, payload)
        self._changes[entry] = (tag, payload)

    def set_i32(self, key, value):
        """Set a signed 32-bit integer."""
        if not isinstance(value, int) or not -2147483648 <= value <= 2147483647:
            raise ValueError("value must be a signed 32-bit integer")
        if self._native is not None:
            return self._native.set_i32(key, value)
        self._set(key, 1, (value & 0xFFFFFFFF).to_bytes(4, "little"))

    def get_i32(self, key):
        """Return a signed 32-bit integer."""
        if self._native is not None:
            return self._native.get_i32(key)
        value = int.from_bytes(self._get(key, 1), "little")
        return value - 0x100000000 if value & 0x80000000 else value

    def set_blob(self, key, value):
        """Set a byte string."""
        if not isinstance(value, (bytes, bytearray, memoryview)):
            raise TypeError("value must be bytes-like")
        if self._native is not None:
            return self._native.set_blob(key, value)
        self._set(key, 2, bytes(value))

    def get_blob(self, key, buffer):
        """Copy a byte string into a buffer and return its length."""
        if self._native is not None:
            return self._native.get_blob(key, buffer)
        value = self._get(key, 2)
        if len(buffer) < len(value):
            raise OSError("buffer too small")
        buffer[:len(value)] = value
        return len(value)

    def erase_key(self, key):
        """Remove a key."""
        if self._native is not None:
            return self._native.erase_key(key)
        entry = (self._namespace, key)
        if entry not in self._entries:
            raise OSError(2, "key not found")
        del self._entries[entry]
        self._changes[entry] = None

    def commit(self):
        """Persist pending changes."""
        if self._native is not None:
            return self._native.commit()
        entries = self._read()
        for key, value in self._changes.items():
            if value is None:
                entries.pop(key, None)
            else:
                entries[key] = value
        data = _encode(entries)
        if self._nvm is not None:
            # Preserve an existing Wi-Fi record made before the boundary was reserved.
            if bytes(self._nvm[:4]) == b"WSU1":
                wifi_length = int.from_bytes(self._nvm[4:6], "little")
                if 6 + wifi_length > self._offset:
                    raise OSError("Wi-Fi record overlaps NVS storage")
            if len(data) > len(self._nvm) - self._offset:
                raise OSError("NVS capacity exceeded")
            self._nvm[self._offset:self._offset + len(data)] = data
        else:
            with open(self._path, "wb") as dest:
                dest.write(data)
        self._entries = entries
        self._changes = {}
