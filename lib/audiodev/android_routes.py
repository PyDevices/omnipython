# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""List a phone's sound routes as endpointkit endpoints, for ``audio.out`` and ``audio.in``.

`audiodev.endpoints.register` lists these on Android in place of SDL's
device names: the phone's speaker and microphones, and a headset, USB sound
card or Bluetooth audio while it's connected. Choosing an output asks Android
to send the phone's sound there (``AudioManager.setCommunicationDevice``,
Android 12 and up), and ``System default`` lets go. A program still plays
through `audiodev` as before: every ``caps["device"]`` is None.

Android directs a recording only on the ``AudioRecord`` that opens it, which
SDL opens itself, so a chosen microphone is listed as chosen and no recording
follows it yet. It needs pyjnius.
"""

import time

import boarddev
import endpointkit

try:
    from jnius import autoclass
except ImportError:
    autoclass = None
#: How often, in milliseconds, `endpointkit.poll` lists the routes again.
RESCAN_MS = 3000

_INPUTS, _OUTPUTS = 1, 2  # AudioManager.GET_DEVICES_INPUTS and GET_DEVICES_OUTPUTS
_ROUTING_API = 31  # Android 12, the first with setCommunicationDevice

# AudioDeviceInfo types worth listing, as a picker names them. Telephony,
# remote submix and the tuners are plumbing. The phone's own are _BUILTIN.
_TYPES = {
    1: "Phone earpiece",
    2: "Phone speaker",
    3: "Wired headset",
    7: "Bluetooth call audio",
    8: "Bluetooth audio",
    11: "USB audio",
    15: "Phone microphone",
    22: "USB headset",
    26: "Bluetooth LE headset",
}
_BUILTIN = (1, 2, 15)


def _java(name):
    if autoclass is None:
        raise OSError("Android audio routes need pyjnius (add pyjnius to the APK)")
    return autoclass(name)


def _audio_manager():
    activity = _java("org.kivy.android.PythonActivity").mActivity
    if activity is None:
        raise OSError("the Android activity isn't ready")
    return activity.getSystemService("audio")


class Routes(endpointkit.Provider):
    """The phone's playback routes, or its capture routes when *capture*; *manager* stands in for ``AudioManager``."""

    def __init__(self, capture=False, manager=None, rescan_ms=RESCAN_MS):
        way = "in" if capture else "out"
        endpointkit.Provider.__init__(self, "audio." + way, "android-" + way)
        self.capture = capture
        self.rescan_ms = rescan_ms
        self._manager = manager
        self._infos = {}  # local id -> AudioDeviceInfo
        self._last = time.monotonic()
        self._seen = None

    def _am(self):
        if self._manager is None:
            self._manager = _audio_manager()
        return self._manager

    def scan(self):
        self._last = time.monotonic()
        found = [self.endpoint("default", "System default", caps={"backend": "android_routes", "device": None})]
        infos = {}
        try:
            devices = self._am().getDevices(_INPUTS if self.capture else _OUTPUTS)
        except Exception as exc:  # noqa: BLE001 - the system service can fail in many ways
            boarddev.log("audiodev.android_routes", "Android can't list its audio routes.", exc)
            devices = ()
        for info in devices:
            kind = info.getType()
            if kind not in _TYPES:
                continue
            label = _TYPES[kind]
            name = str(info.getProductName() or "")
            where = str(info.getAddress() or "")
            if kind in _BUILTIN and where:
                label = "%s (%s)" % (label, where)  # the phone's bottom and back microphones
            elif kind not in _BUILTIN and name:
                label = "%s (%s)" % (name, label)
            local = "%d:%s:%s" % (kind, name, where)
            n = 2
            while local in infos:  # two of the same device
                local = "%d:%s:%s #%d" % (kind, name, where, n)
                n += 1
            infos[local] = info
            found.append(self.endpoint(local, label, caps={"backend": "android_routes", "device": None, "type": kind}))
        self._infos = infos
        self._seen = [(ep.id, ep.label) for ep in found]
        return found

    def poll(self):
        if (time.monotonic() - self._last) * 1000 < self.rescan_ms:
            return None
        before = self._seen
        found = self.scan()
        return found if self._seen != before else None

    def apply(self, endpoint, chosen):
        if not self.capture:
            self._route(endpoint, chosen)
        endpoint.state = endpointkit.CONNECTED if chosen else endpointkit.AVAILABLE

    def _route(self, endpoint, chosen):
        if _java("android.os.Build$VERSION").SDK_INT < _ROUTING_API:
            if chosen and endpoint.local_id != "default":
                raise OSError("Android before version 12 moves sound by itself: plug in or connect the device")
            return
        am = self._am()
        if not chosen or endpoint.local_id == "default":
            am.clearCommunicationDevice()
        else:
            try:
                taken = am.setCommunicationDevice(self._infos[endpoint.local_id])
            except Exception:  # noqa: BLE001 - Android refuses with a long Java trace
                taken = False
            if not taken:
                raise OSError("Android won't send sound to %s" % endpoint.label)


_providers = []


def register(registry=None):
    """Register the phone's outputs and inputs, once; returns ``(outputs, inputs)``."""
    if not _providers:
        registry = registry or endpointkit.registry
        _providers.append(registry.register(Routes(False)))
        _providers.append(registry.register(Routes(True)))
    return _providers[0], _providers[1]
