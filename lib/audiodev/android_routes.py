# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""List a phone's sound routes as endpointkit endpoints, for ``audio.out`` and ``audio.in``.

On Android, `audiodev.endpoints.register` lists these in place of the host's
device names: the phone's speaker and microphone, a headset or USB sound
card plugged in, and Bluetooth audio that is connected. Each is a row in a
picker, and the list follows what is plugged in or unplugged::

    from audiodev import android_routes

    outputs, inputs = android_routes.register()

``System default`` is first and means "let Android decide". Choosing an
output asks Android to send the phone's sound there
(``AudioManager.setCommunicationDevice``, API 31 and up), and choosing
``System default`` lets go. Android moves music by itself when a headset
connects, so a program plays through `audiodev` as it always did: every
endpoint's ``caps["device"]`` is None, and the choice acts on the phone,
not on the stream.

Android lets an app direct a recording only on the ``AudioRecord`` that
opens it, which SDL opens inside its own code. A microphone chosen under
``audio.in`` is listed as chosen, and no recording follows it yet.

It needs pyjnius, which the Android runner carries.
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

# AudioManager.GET_DEVICES_INPUTS and GET_DEVICES_OUTPUTS.
_INPUTS = 1
_OUTPUTS = 2

# The first Android with setCommunicationDevice (Android 12).
_ROUTING_API = 31

# AudioDeviceInfo types worth listing: what a picker calls each, and whether it
# is part of the phone. Telephony, remote submix and the tuners are plumbing.
_TYPES = {
    1: ("Phone earpiece", True),
    2: ("Phone speaker", True),
    3: ("Wired headset", False),
    4: ("Wired headphones", False),
    5: ("Line in/out", False),
    6: ("Digital line", False),
    7: ("Bluetooth call audio", False),
    8: ("Bluetooth audio", False),
    9: ("HDMI", False),
    10: ("HDMI ARC", False),
    11: ("USB audio", False),
    12: ("USB accessory", False),
    13: ("Dock", False),
    15: ("Phone microphone", True),
    22: ("USB headset", False),
    23: ("Hearing aid", False),
    24: ("Phone speaker", True),
    26: ("Bluetooth LE headset", False),
    27: ("Bluetooth LE speaker", False),
    29: ("HDMI eARC", False),
}

_ticks_ms = getattr(time, "ticks_ms", None)
_ticks_diff = getattr(time, "ticks_diff", None)
if _ticks_ms is None:

    def _ticks_ms():
        return int(time.monotonic() * 1000)

    def _ticks_diff(a, b):
        return a - b


def _audio_manager():
    if autoclass is None:
        raise OSError("Android audio routes need pyjnius (add pyjnius to the APK)")
    activity = autoclass("org.kivy.android.PythonActivity").mActivity
    if activity is None:
        raise OSError("the Android activity isn't ready")
    return activity.getSystemService("audio")


def _sdk():
    if autoclass is None:
        raise OSError("Android audio routes need pyjnius (add pyjnius to the APK)")
    return autoclass("android.os.Build$VERSION").SDK_INT


class Routes(endpointkit.Provider):
    """The phone's playback or capture routes.

    Args:
        capture (bool): microphones when True, outputs when False.
        manager: Android's ``AudioManager``, to stand in for it in a test;
            the phone's own when None.
        rescan_ms (int): how often `poll` lists the routes again.
    """

    def __init__(self, capture=False, manager=None, rescan_ms=RESCAN_MS):
        endpointkit.Provider.__init__(
            self, "audio.in" if capture else "audio.out", "android-in" if capture else "android-out"
        )
        self.capture = capture
        self.rescan_ms = rescan_ms
        self._manager = manager
        self._infos = {}  # local id -> AudioDeviceInfo
        self._last = _ticks_ms()
        self._seen = None

    def _am(self):
        if self._manager is None:
            self._manager = _audio_manager()
        return self._manager

    def scan(self):
        self._last = _ticks_ms()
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
            label, builtin = _TYPES[kind]
            name = str(info.getProductName() or "")
            where = str(info.getAddress() or "")
            if builtin and where:
                label = "%s (%s)" % (label, where)  # the phone's bottom and back microphones
            elif not builtin and name:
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
        if _ticks_diff(_ticks_ms(), self._last) < self.rescan_ms:
            return None
        before = self._seen
        found = self.scan()
        return found if self._seen != before else None

    def apply(self, endpoint, chosen):
        if not self.capture:
            self._route(endpoint, chosen)
        endpoint.state = endpointkit.CONNECTED if chosen else endpointkit.AVAILABLE

    def _route(self, endpoint, chosen):
        if _sdk() < _ROUTING_API:
            if chosen and endpoint.local_id != "default":
                raise OSError("Android before version 12 moves sound by itself: plug in or connect the device")
            return
        am = self._am()
        if not chosen or endpoint.local_id == "default":
            am.clearCommunicationDevice()
        else:
            try:
                taken = am.setCommunicationDevice(self._infos[endpoint.local_id])
            except Exception as exc:  # noqa: BLE001 - Android refuses with a long Java trace
                raise OSError("Android won't send sound to %s" % endpoint.label) from exc
            if not taken:
                raise OSError("Android won't send sound to %s" % endpoint.label)


_providers = []


def register(registry=None):
    """Register the phone's outputs and inputs; returns ``(outputs, inputs)``.

    Registering again returns the providers already registered.
    """
    if not _providers:
        registry = registry or endpointkit.registry
        _providers.append(registry.register(Routes(False)))
        _providers.append(registry.register(Routes(True)))
    return _providers[0], _providers[1]
