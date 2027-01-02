# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""endpointkit's checks, runnable on MicroPython and CPython.

    python packages/endpointkit/tests/run.py           # from the repo root, or
    micropython packages/endpointkit/tests/run.py

pytest collects ``test_all`` from here too.
"""

import json
import os
import sys

try:
    sys.path.insert(0, __file__.rsplit("/", 2)[0])
    sys.path.insert(0, __file__.rsplit("/", 4)[0] + "/lib")  # boarddev
except (NameError, IndexError):
    pass
sys.path.insert(0, os.getcwd() + "/packages/endpointkit")
sys.path.insert(0, os.getcwd() + "/lib")

import endpointkit  # noqa: E402
from endpointkit import Registry  # noqa: E402
from endpointkit.fake import FakeProvider, bench  # noqa: E402

FAILS = []


def check(cond, what):
    if not cond:
        FAILS.append(what)
        print("FAIL", what)


def raises(exc, fn, *args, **kw):
    try:
        fn(*args, **kw)
    except exc as e:
        return e
    return None


def tmpfile(name):
    getenv = getattr(os, "getenv", lambda name: None)
    base = getenv("TMPDIR") or getenv("TEMP") or "/tmp"
    path = base + "/endpointkit-%s.json" % name
    try:
        os.remove(path)
    except OSError:
        pass
    return path


def ids(eps):
    return [ep.id for ep in eps]


def t_list_and_select():
    r = Registry()
    i2s = r.register(FakeProvider("audio.out", "i2s", [("0", "Jack")], ("i2s.0",)))
    usb = r.register(FakeProvider("audio.out", "uac", [("card", "USB card")], ("usb.host",)))
    check(ids(r.endpoints("audio.out")) == ["i2s:0", "uac:card"], "endpoints in provider order")
    check(r.find("uac:card").label == "USB card", "find by id")
    check(r.find("uac:nope") is None, "find unknown is None")
    r.select("audio.out", "i2s:0")
    check(i2s.started == ["0"], "select starts the endpoint")
    r.select("audio.out", ["i2s:0", "uac:card"])
    check(i2s.started == ["0"] and usb.started == ["card"], "audio.out fans out")
    r.select("audio.out", "uac:card")
    check(i2s.started == [] and usb.started == ["card"], "dropping one stops it")
    r.select("audio.out", None)
    check(usb.started == [] and r.selection("audio.out") == [], "None chooses nothing")


def t_one_kind():
    r = Registry()
    r.register(FakeProvider("camera", "csi", [("0", "A"), ("1", "B")]))
    check(raises(ValueError, r.select, "camera", ["csi:0", "csi:1"]) is not None, "ONE kind refuses two")
    check(raises(ValueError, r.select, "nokind", "x") is not None, "unknown kind refused")


def t_slow_and_waiting():
    r = Registry()
    bt = r.register(FakeProvider("audio.out", "a2dp", [("spk", "Speaker")], ("radio.bt",), delay=3))
    check(r.endpoints("audio.out") == [], "slow provider finds nothing at first")
    r.select("audio.out", "a2dp:spk")
    check(r.selection("audio.out") == ["a2dp:spk"] and bt.started == [], "a choice can wait for its endpoint")
    check(r.selected("audio.out") == [], "selected lists only found endpoints")
    r.poll()
    r.poll()
    check(bt.started == [], "not started before found")
    check(r.poll() is True, "poll says something changed")
    check(bt.started == ["spk"], "started when found")
    check(r.poll() is False, "quiet poll")
    bt.remove("spk")
    r.poll()
    check(bt.started == [] and r.selection("audio.out") == ["a2dp:spk"], "unplug stops but keeps the choice")
    bt.add("spk", "Speaker")
    r.poll()
    check(bt.started == ["spk"], "replug starts again")


class Counting(FakeProvider):
    """A provider that counts the polls it's asked."""

    def __init__(self, name):
        FakeProvider.__init__(self, "audio.out", name, [])
        self.asked = 0

    def poll(self):
        self.asked += 1
        return FakeProvider.poll(self)


def t_spread_poll():
    r = Registry()
    ps = [r.register(Counting("p%d" % i)) for i in range(7)]
    r.poll(spread=3)
    check([p.asked for p in ps] == [1, 1, 1, 0, 0, 0, 0], "a spread poll asks a share, rounded up")
    r.poll(spread=3)
    r.poll(spread=3)
    check([p.asked for p in ps] == [1] * 7, "spread calls carry on, and ask each provider once a round")
    r.poll()
    check([p.asked for p in ps] == [2] * 7, "a plain poll asks every provider")
    ps[6].add("spk", "Speaker")
    check(r.poll(spread=3) is False and r.poll(spread=3) is False, "news waits for its provider's turn")
    check(r.poll(spread=3) is True and ids(r.endpoints("audio.out")) == ["p6:spk"], "and comes at its turn")


class Recalling(FakeProvider):
    """A provider whose devices a scan doesn't find but a call reaches, as a paired Bluetooth speaker."""

    def __init__(self, reachable):
        FakeProvider.__init__(self, "audio.out", "paired", [], ("radio.bt",))
        self.reachable = reachable
        self.asked = []

    def recall(self, local_id):
        self.asked.append(local_id)
        if local_id not in self.reachable:
            return None
        self.add(local_id, "Speaker")
        return self.endpoint(local_id, "Speaker")


def t_recall():
    path = tmpfile("recall")
    Registry(path).select("audio.out", "paired:spk")
    r = Registry()
    r.set_store(path)
    p = r.register(Recalling(["spk"]))
    check(p.started == ["spk"], "a kept choice a scan can't find starts when its provider recalls it")
    check(ids(r.endpoints("audio.out")) == ["paired:spk"], "the recalled endpoint is listed")
    r.poll()
    check(p.started == ["spk"] and ids(r.endpoints("audio.out")) == ["paired:spk"], "a poll keeps it")
    r2 = Registry()
    gone = r2.register(Recalling([]))
    r2.select("audio.out", "paired:old")
    check(gone.asked == ["old"] and gone.started == [], "an endpoint the provider can't recall waits")
    check(r2.selection("audio.out") == ["paired:old"], "and stays chosen")
    plain = r2.register(FakeProvider("audio.out", "plain", []))
    r2.select("audio.out", "plain:x")
    check(plain.started == [], "a provider without recall leaves the choice waiting")
    os.remove(path)


def t_store():
    path = tmpfile("store")
    r = Registry(path)
    p = r.register(FakeProvider("midi.in", "uart", [("1", "DIN")]))
    r.select("midi.in", ["uart:1", "ble:pad"])
    r2 = Registry()
    late = FakeProvider("midi.in", "ble", [("pad", "Pad")], delay=1)
    r2.register(late)
    r2.set_store(path)
    check(r2.chosen("midi.in") == ["uart:1", "ble:pad"], "choices come back from the store")
    r2.poll()
    check(late.started == ["pad"], "a restored choice starts when found")
    p2 = r2.register(FakeProvider("midi.in", "uart", [("1", "DIN")]))
    check(p2.started == ["1"], "a restored choice starts when its provider registers")
    with open(path, "w") as f:
        f.write("not json")
    check(Registry(path).chosen("midi.in") == [], "a broken store starts empty")
    os.remove(path)
    del p


def t_device_setting_restore():
    path = tmpfile("device-setting-restore")
    try:
        with open(path, "w") as f:
            f.write('{"devices":{"radio:peer":{"name":"Studio","gain":0,"mode":null},"bad":true}}')
        r = Registry(path)
        check(r.find_device("radio:peer") is None, "the device has not been discovered")
        check(r.device_setting("radio:peer", "name") == "Studio", "read a saved setting before discovery")
        check(r.device_setting("radio:peer", "gain", 1) == 0, "a saved zero beats the fallback")
        check(r.device_setting("radio:peer", "mode", "auto") is None, "a saved null beats the fallback")
        check(r.device_setting("radio:peer", "missing", "auto") == "auto", "a missing key uses the fallback")
        check(r.device_setting("bad", "name", "Unknown") == "Unknown", "an invalid device entry uses the fallback")
    finally:
        os.remove(path)


def t_set_device_setting_saves():
    path = tmpfile("device-setting-save")
    try:
        r = Registry(path)
        r.select("midi.in", "uart:1")
        r.set_device_setting("radio:peer", "gain", 2)
        r.set_device_setting("radio:other", "gain", 3)
        r.set_device_setting("radio:peer", "name", "Studio")
        r.set_device_setting("radio:peer", "gain", 0)
        fresh = Registry(path)
        check(fresh.device_setting("radio:peer", "gain", 1) == 0, "the setter saves the updated value")
        check(fresh.device_setting("radio:peer", "name") == "Studio", "other keys on the same device survive")
        check(fresh.device_setting("radio:other", "gain") == 3, "other devices' settings survive")
        check(fresh.chosen("midi.in") == ["uart:1"], "saving a device setting also keeps the choices")
    finally:
        os.remove(path)


def t_store_filters_restored_ids():
    path = tmpfile("restore-keeps")
    kept, dropped = "mirror:keep", "mirror:drop"
    with open(path, "w") as f:
        f.write('{"selection":{"midi.in":["mirror:keep","mirror:drop"]},'
                '"enabled":{"midi.in":["mirror:enabled"]}}')

    def provider():
        p = FakeProvider("midi.in", "mirror", [("keep", "Keep"), ("drop", "Drop"), ("enabled", "Enabled")])
        p.keeps = lambda local_id: local_id == "keep"
        return p

    try:
        early = Registry()
        p = early.register(provider())
        early.set_store(path)
        check(p.started == ["keep"], "an already registered provider filters stored choices")
        check(early.enabled("midi.in") == [kept], "the store also filters enabled ids")

        late = Registry(path)
        check(late.chosen("midi.in") == [kept, dropped], "saved choices wait for their provider")
        p = late.register(provider())
        check(p.started == ["keep"], "a late provider filters restored choices before starting")
        check(late.chosen("midi.in") == [kept] and late.enabled("midi.in") == [kept],
              "late registration drops the rejected restored ids")

        runtime = Registry(path)
        runtime.select("midi.in", dropped)
        p = runtime.register(provider())
        check(p.started == ["drop"] and runtime.enabled("midi.in") == [kept, dropped],
              "late registration keeps explicit choices and still filters restored enabled ids")

        pinned = Registry()
        pinned.pin("midi.in", dropped, "app")
        p = pinned.register(provider())
        check(p.started == ["drop"], "late registration keeps explicit runtime pins")
    finally:
        os.remove(path)


def t_import_store():
    r = Registry()
    r.register(FakeProvider("keys", "keys", [("peer", "Keyboard")], ("radio",)))
    speaker = r.register(FakeProvider("audio.out", "speaker", [("peer", "Speaker")], ("radio",)))
    r.select("keys", "keys:peer")
    r.select("midi.in", "runtime:peer")
    snapshots = []
    r.set_store({
        "selection": {"audio.out": ["speaker:peer"], "midi.in": ["late:peer"]},
        "enabled": {"audio.out": ["speaker:peer"], "midi.in": ["late:peer", "absent:tick"]},
        "devices": {"bt:peer": {"name": "Studio"}},
    }, on_save=snapshots.append)
    check(not snapshots and not speaker.started and not r.chosen("audio.out"),
          "import skips a conflicting choice without saving or starting it")
    check(r.chosen("keys") == ["keys:peer"] and r.enabled("audio.out") == ["speaker:peer"],
          "import keeps the existing choice and restores the rejected choice's tick")
    check(r.chosen("midi.in") == ["late:peer"]
          and r.enabled("midi.in") == ["runtime:peer", "late:peer", "absent:tick"],
          "decoded ticks are unioned with existing ones, including absent ids")
    late = FakeProvider("midi.in", "late", [("peer", "Pad")])
    late.keeps = lambda local_id: False
    r.register(late)
    check(not late.started and not r.chosen("midi.in") and "late:peer" in r.enabled("midi.in"),
          "a late provider can reject a restored choice while its decoded tick remains")
    r.set_store({"devices": {"bt:peer": {"gain": 1}}})
    check(not snapshots, "a second import makes no writes")
    with r.batch():
        r.set_device_setting("bt:peer", "gain", 2)
        r.select("midi.in", "runtime:peer")
    check(len(snapshots) == 1 and snapshots[0]["selection"]["midi.in"] == ["runtime:peer"]
          and snapshots[0]["enabled"]["midi.in"] == ["runtime:peer", "late:peer", "absent:tick"]
          and snapshots[0]["devices"] == {"bt:peer": {"name": "Studio", "gain": 2}},
          "a batch sends one full snapshot to the existing writer")
    r.set_device_setting("bt:peer", "gain", 3)
    check(len(snapshots) == 2 and snapshots[0]["devices"]["bt:peer"]["gain"] == 2,
          "a standalone save sends a fresh snapshot")


def t_import_keeps_file_writer():
    path = tmpfile("import-writer")
    r = Registry(path)
    r.set_store({"devices": {"bt:peer": {"name": "Studio"}}})
    check(Registry(path).device_setting("bt:peer", "name") is None, "import leaves the file untouched")
    r.select("midi.in", "keys:peer")
    try:
        check(Registry(path).device_setting("bt:peer", "name") == "Studio", "later saves use the file")
    finally:
        os.remove(path)


def t_saved_devices():
    r = Registry()
    events = []
    r.subscribe(None, lambda event, kind: events.append((event, kind)))
    peer = "bt:AABBCC"
    r.set_store({"devices": {peer: {"name": "Studio"}, "usb:port": {"keep_on_start": True}}})
    dev = r.find_device(peer, include_saved=True)
    check(not r.devices() and r.find_device(peer) is None and dev is not None
          and (dev.name, dev.transport, dev.state, dev.services) == ("Studio", "bt", endpointkit.UNAVAILABLE, []),
          "saved rows are opt-in and have a name and transport without services")
    check(ids(r.devices("bt", include_saved=True)) == [peer] and ids(r.devices("usb", include_saved=True)) == ["usb:port"],
          "saved rows match the transport, including rows with only a setting")
    part = r.register(_DevicePart("audio.out", "Speaker", endpointkit.USE))
    check(ids(r.devices("bt", include_saved=True)) == [peer] and r.find_device(peer, include_saved=True).services,
          "a live device takes the place of the saved row")
    r.unregister(part)
    events[:] = []
    r.set_device_setting(peer, "name", "Office")
    check(r.find_device(peer, include_saved=True).name == "Office", "a rename changes the saved row")
    r.set_device_setting(peer, "name", None)
    check(r.find_device(peer, include_saved=True) is None and not r.devices("bt", include_saved=True)
          and events == [(endpointkit.DEVICES, None)] * 2, "renaming and clearing notify device subscribers")


def t_clear_saved_setting():
    peer = "bt:AABBCC"
    r = Registry()
    snapshots = []
    r.set_store({}, on_save=snapshots.append)
    r.set_device_setting(peer, "gain", 3)
    check(ids(r.devices(include_saved=True)) == [peer] and snapshots[-1]["devices"] == {peer: {"gain": 3}},
          "a setting alone keeps an absent row and saves its value")
    r.set_device_setting(peer, "gain", None)
    check(not r.devices(include_saved=True), "clearing the last setting drops the absent row")
    check(snapshots[-1]["devices"] == {}, "clearing the last setting drops the device from the save")


def t_saved_ticks():
    peer = "bt:AABBCC"
    r = Registry()
    snapshots = []
    r.set_store({"devices": {"bt:empty": {}, "bt:blank": {"name": ""}}}, on_save=snapshots.append)
    mic = r.register(_DevicePart("audio.in", "Mic", endpointkit.USE))
    r.enable(peer, "Audio", endpointkit.USE)
    r.select("audio.in", None)
    r.unregister(mic)
    for registry in (r, Registry()):
        if registry is not r:
            registry.set_store(snapshots[-1])
        dev = registry.find_device(peer, include_saved=True)
        check(dev is not None and (dev.name, dev.state, dev.services) == ("Mic", endpointkit.UNAVAILABLE, []),
              "a tick alone keeps an absent row with its last observed name")
        check(ids(registry.devices("bt", include_saved=True)) == [peer],
              "listing includes tick-only rows and excludes empty and blank entries")
    check(snapshots[-1]["devices"] == {}, "a save drops empty settings and blank names")
    r.register(mic)
    r.enable(peer, "Audio", endpointkit.USE, on=False)
    r.unregister(mic)
    restored = Registry()
    restored.set_store(snapshots[-1])
    check(not r.devices(include_saved=True) and not restored.devices(include_saved=True),
          "clearing the last tick drops the row in memory and after reload")


def t_forget_saved_device():
    peer = "bt:AABBCC"
    r = Registry()
    mic = r.register(_DevicePart("audio.in", "Mic", endpointkit.USE))
    speaker = r.register(_DevicePart("audio.out", "Speaker", endpointkit.USE))
    other = r.register(_DevicePart("audio.in", "Other", endpointkit.USE, device="bt:other"))
    r.enable(peer, "Audio", endpointkit.USE)
    r.enable("bt:other", "Audio", endpointkit.USE)
    r.select("audio.in", mic.items[0].id)
    r.set_device_setting(peer, "name", "Studio")
    r.set_device_setting(peer, "gain", 0)
    r.unregister(mic)
    r.unregister(speaker)

    snapshots = []
    events = []
    r.set_store({}, on_save=snapshots.append)
    r.subscribe(None, lambda event, kind: events.append((event, kind)))
    error = raises(ValueError, r.forget, peer)
    check(error is None and r.find_device(peer, include_saved=True) is None
          and r.device_setting(peer, "name") is None and r.device_setting(peer, "gain") is None,
          "forget removes an absent device's name, settings and row")
    check(r.enabled("audio.in") == [other.items[0].id] and not r.enabled("audio.out")
          and not r.chosen("audio.in") and not r.chosen("audio.out"),
          "forget removes only the absent device's ticks and choices")
    check(len(snapshots) == 1 and snapshots[0]["devices"] == {}, "forget saves the cleared state once")
    check(set(events) == {(endpointkit.DEVICES, None), (endpointkit.DEVICES, "audio.in"),
                          (endpointkit.DEVICES, "audio.out"), (endpointkit.SELECTION, "audio.in"),
                          (endpointkit.SELECTION, "audio.out")} and len(events) == 5,
          "forget sends the existing device and selection events once")



def t_store_forgets():
    path = tmpfile("forget")
    r = Registry(path)
    shy = FakeProvider("cast.target", "mirror", [("browser", "Browser")])
    shy.remember = False
    r.register(shy)
    r.select("cast.target", "mirror:browser")
    check(shy.started == ["browser"], "a provider that isn't remembered still starts")
    r2 = Registry()
    r2.set_store(path)
    check(r2.chosen("cast.target") == [], "its choice isn't saved")
    os.remove(path)


def t_conflicts():
    r = Registry()
    bt = r.register(FakeProvider("audio.out", "a2dp", [("spk", "Speaker")], ("radio.bt",)))
    pan = r.register(FakeProvider("net", "btpan", [("phone", "Phone")], ("radio.bt",)))
    r.register(FakeProvider("net", "eth", [("0", "Ethernet")], ("eth.0",)))
    r.select("audio.out", "a2dp:spk")
    stops, shared = r.conflicts("net", "btpan:phone")
    check(ids(stops) == ["a2dp:spk"] and shared == ["radio.bt"], "conflicts names what stops")
    e = raises(endpointkit.Conflict, r.select, "net", "btpan:phone")
    check(e is not None and ids(e.stops) == ["a2dp:spk"], "select raises Conflict")
    check(r.selection("net") == [] and bt.started == ["spk"], "a refused choice changes nothing")
    r.select("net", "eth:0")
    check(r.conflicts("net", "eth:0") == ([], []), "no conflict with what it replaces")
    r.select("net", "btpan:phone", confirm=True)
    check(bt.started == [] and r.selection("audio.out") == [], "confirm stops the other")
    check(pan.started == ["phone"], "confirm starts the new one")
    two = r.register(FakeProvider("audio.out", "i2s", [("a", "A"), ("b", "B")], ("i2s.0",)))
    check(raises(endpointkit.Conflict, r.select, "audio.out", ["i2s:a", "i2s:b"]) is not None, "two of one choice sharing a bus")
    del two


def t_later_of_one_choice_wins():
    # Two Bluetooth speakers take the one A2DP link; built-in audio takes none of it.
    r = Registry()
    bt = r.register(FakeProvider("audio.out", "a2dp", [("a", "Speaker A"), ("b", "Speaker B")], ("bt.a2dp",)))
    i2s = r.register(FakeProvider("audio.out", "i2s", [("0", "Built-in")], ("i2s.0",)))
    r.select("audio.out", "a2dp:a")
    both = ["a2dp:a", "a2dp:b"]
    stops, shared = r.conflicts("audio.out", both)
    check(ids(stops) == ["a2dp:a"] and shared == ["bt.a2dp"], "the earlier speaker is the one that stops")
    e = raises(endpointkit.Conflict, r.select, "audio.out", both)
    check(e is not None and ids(e.stops) == ["a2dp:a"], "Conflict names the speaker being replaced")
    check(r.chosen("audio.out") == ["a2dp:a"] and bt.started == ["a"], "a refused choice keeps the first speaker")
    r.select("audio.out", both, confirm=True)
    check(r.chosen("audio.out") == ["a2dp:b"] and bt.started == ["b"], "confirm replaces the first speaker")
    r.select("audio.out", ["a2dp:b", "i2s:0"])
    check(r.chosen("audio.out") == ["a2dp:b", "i2s:0"], "built-in audio and a speaker play together")
    check(bt.started == ["b"] and i2s.started == ["0"], "both outputs start")
    r.select("audio.out", ["a2dp:b", "i2s:0", "a2dp:a"], confirm=True)
    check(r.chosen("audio.out") == ["i2s:0", "a2dp:a"] and bt.started == ["a"], "the speaker swaps, built-in stays")
    r.pin("audio.out", ["a2dp:a", "a2dp:b"], "player", confirm=True)
    check(r.pinned("audio.out") == ("player", ["a2dp:b"]), "a pin keeps the later speaker too")


class _Part(endpointkit.Provider):
    # One kind of a device that serves several, like a keyboard with a touchpad.
    def __init__(self, kind, devices):
        endpointkit.Provider.__init__(self, kind, "hid-" + kind, ("radio.hid",))
        self.devices = devices

    def scan(self):
        return [self.endpoint(d, d, device=d) for d in self.devices]


def t_one_device_under_two_kinds():
    r = Registry()
    r.register(_Part("keys", ["combo", "pad"]))
    r.register(_Part("pointer", ["combo"]))
    r.select("keys", "hid-keys:combo")
    check(r.conflicts("pointer", "hid-pointer:combo") == ([], []), "parts of one device share its resources")
    r.select("pointer", "hid-pointer:combo")
    check(r.selection("keys") == ["hid-keys:combo"], "choosing its other part stops nothing")
    stops, shared = r.conflicts("keys", "hid-keys:pad")
    check(ids(stops) == ["hid-pointer:combo"] and shared == ["radio.hid"], "another device still conflicts")


def t_pins():
    r = Registry()
    p = r.register(FakeProvider("cast.target", "roku", [("tv", "TV"), ("den", "Den")]))
    r.select("cast.target", "roku:tv")
    r.pin("cast.target", "roku:den", "video")
    check(p.started == ["den"] and r.pinned("cast.target") == ("video", ["roku:den"]), "a pin wins")
    r.select("cast.target", "roku:tv")
    check(p.started == ["den"] and r.chosen("cast.target") == ["roku:tv"], "choosing under a pin saves but waits")
    r.unpin("video")
    check(p.started == ["tv"] and r.pinned("cast.target") is None, "unpin brings the choice back")


def t_subscriptions():
    r = Registry()
    seen = []

    def cb(event, kind):
        seen.append((event, kind))

    def bad(event, kind):
        raise RuntimeError("subscriber bug")

    r.subscribe(None, bad)
    r.subscribe("audio.out", cb)
    p = r.register(FakeProvider("audio.out", "i2s", [("0", "Jack")]))
    check(("endpoints", "audio.out") in seen, "hears endpoints")
    r.register(FakeProvider("camera", "csi", [("0", "Cam")]))
    check(not [s for s in seen if s[1] == "camera"], "hears only its kind")
    del seen[:]
    r.select("audio.out", "i2s:0")
    check(seen == [("selection", "audio.out")], "hears selection, after a failing subscriber")
    del seen[:]
    p.set_state("0", endpointkit.CONNECTED)
    r.poll()
    check(seen == [("state", "audio.out")], "hears state")
    r.unsubscribe(cb)
    del seen[:]
    r.select("audio.out", None)
    check(seen == [], "unsubscribe")


def t_errors():
    r = Registry()
    p = r.register(FakeProvider("audio.out", "uac", [("card", "Card")], fail=("card",)))
    seen = []
    r.subscribe("audio.out", lambda e, k: seen.append(e))
    r.select("audio.out", "uac:card")
    ep = r.find("uac:card")
    check(ep.error == "Card won't start", "a failed start is recorded")
    check("error" in seen, "subscribers hear the error")
    p.fail = []
    r.select("audio.out", "uac:card")
    check(ep.error is None and p.started == ["card"], "a retry clears the error")


def t_new_kinds_and_unregister():
    r = Registry()
    fakes = bench(r, delay=1)
    check(r.endpoints("espnow.peer") == [], "ESP-NOW peers arrive slowly")
    r.poll()
    check(ids(r.endpoints("espnow.peer")) == ["espnow:a", "espnow:b"], "a new kind with no core change")
    r.select("thread.net", "thread:home")
    check(fakes["thread"].started == ["home"], "Thread joins")
    check(raises(ValueError, endpointkit.add_kind, "thread.net", endpointkit.MANY) is not None, "a kind keeps its count")
    r.select("net", "eth:0")
    r.unregister(fakes["eth"])
    check(fakes["eth"].started == [] and r.endpoints("net")[0].id == "wlan:home", "unregister stops and forgets")
    check(r.selection("net") == ["eth:0"], "unregister keeps the choice")
    check(raises(ValueError, r.register, FakeProvider("net", "wlan")) is not None, "provider names are unique")


def t_titles_and_icons():
    built_in = ["audio.out", "audio.in", "midi.in", "midi.out", "net", "cast.target",
                "camera", "gamepad", "keys", "pointer", "assistant"]
    check(all(k in endpointkit.KINDS and k in endpointkit.NAMES for k in built_in)
          and endpointkit.kinds()[:len(built_in)] == built_in, "every built-in kind has a count, a title and its place")
    check(endpointkit.title("audio.out") == "Audio out" and endpointkit.icon("audio.out") == "volume_up",
          "a built-in kind's title and icon")
    check(endpointkit.KINDS["assistant"] == endpointkit.ONE and endpointkit.title("assistant") == "Assistant",
          "the assistant kind takes one")
    check(endpointkit.title("nowhere") == "nowhere" and endpointkit.icon("nowhere") == endpointkit.OTHER_ICON,
          "an unknown kind is its own name, with the other icon")
    endpointkit.add_kind("test.named", endpointkit.MANY, "Named things", "hub")
    check(endpointkit.title("test.named") == "Named things" and endpointkit.icon("test.named") == "hub",
          "add_kind takes a title and an icon")
    endpointkit.add_kind("test.named", endpointkit.MANY)
    check(endpointkit.title("test.named") == "Named things", "adding it again keeps them")
    endpointkit.add_kind("test.plain")
    check(endpointkit.title("test.plain") == "test.plain" and endpointkit.icon("test.plain") == endpointkit.OTHER_ICON,
          "a kind added bare is its own name")
    order = endpointkit.kinds()
    check(order[:3] == ["audio.out", "audio.in", "midi.in"] and order.index("test.named") < order.index("test.plain"),
          "kinds() lists the built-in kinds first, then the rest as added: %r" % (order,))


def t_groups():
    check(endpointkit.group("audio.out") == "Sound" and endpointkit.group("midi.out") == "MIDI"
          and endpointkit.group("cast.target") == "Screens" and endpointkit.group("serial") == "Links",
          "each Connections kind has its group")
    check(all(endpointkit.group(k) == endpointkit.SETTINGS
              for k in ("net", "keys", "pointer", "gamepad", "assistant", "storage", "keys.out", "storage.out")),
          "what the device keeps set up is in Settings")
    check(all(endpointkit.group(k) in endpointkit.GROUPS + (endpointkit.SETTINGS,) for k in endpointkit.kinds()),
          "every built-in kind is in a group or in Settings")
    check(endpointkit.group("nowhere") == endpointkit.OTHER_GROUP, "an unknown kind goes with the links")
    endpointkit.add_kind("test.grouped", endpointkit.MANY, "Grouped", "hub", "Screens")
    check(endpointkit.group("test.grouped") == "Screens", "add_kind takes a group")
    endpointkit.add_kind("test.grouped", endpointkit.MANY)
    check(endpointkit.group("test.grouped") == "Screens", "adding it again keeps it")
    endpointkit.add_kind("test.grouped2", endpointkit.MANY)
    check(endpointkit.group("test.grouped2") == endpointkit.OTHER_GROUP, "a kind added bare goes with the links")
    check(endpointkit.grouped("Sound")[:2] == ["audio.out", "audio.in"] and "test.grouped" in endpointkit.grouped("Screens"),
          "grouped lists a group's kinds in their order: %r" % (endpointkit.grouped("Screens"),))


def t_service_kinds():
    use, offer = endpointkit.USE, endpointkit.OFFER
    provider = endpointkit.Provider("audio.in", "plain")
    check(provider.transport is None and provider.role is None and not provider.pairs,
          "providers opt in to transport, role and pairing")
    check(use != offer, "use and offer are distinct roles")
    check(endpointkit.SERVICES["Audio"][use] == ("audio.out", "audio.in")
          and endpointkit.SERVICES["Audio"][offer] == ("audio.in", "soundcard.out"),
          "a kind can be used and offered under the same service")
    check(endpointkit.SERVICES["MIDI"][use] == endpointkit.SERVICES["MIDI"][offer]
          == ("midi.in", "midi.out"), "MIDI uses the same kinds in both roles")
    check(endpointkit.SERVICES.get("Screen") == {use: ("cast.target",), offer: ()}
          and endpointkit.service_of("cast.target") == "Screen", "Screen is a use-only cast service")
    for service, roles in endpointkit.SERVICES.items():
        for kinds in roles.values():
            for kind in kinds:
                check(endpointkit.service_of(kind) == service, "%s belongs to %s" % (kind, service))
    check(endpointkit.service_of("keys.out") == "Keyboard"
          and endpointkit.service_of("media") == "Now Playing"
          and endpointkit.service_of("assistant") is None, "look up offer, use and unmapped kinds")


def t_pairing():
    r = Registry()
    fakes = bench(r, delay=0)
    seen = []
    r.subscribe("net", lambda e, k: seen.append(e))
    cafe = r.find("wlan:cafe")
    check(cafe.state == endpointkit.NEEDS_PAIRING and cafe.asks == endpointkit.PASSWORD,
          "a network that needs its password says so")
    check(r.find("wlan:home").asks is None, "one already joined asks nothing")
    e = raises(ValueError, r.pair, "wlan:cafe", "latte")
    check(e is not None and "Wrong password" in str(e) and cafe.state == endpointkit.NEEDS_PAIRING,
          "a wrong password is refused, with why")
    got = r.pair("wlan:cafe", "espresso")
    check(got is cafe and cafe.state == endpointkit.AVAILABLE and "state" in seen,
          "the right one joins, and subscribers hear the new state")
    check(r.selection("net") == [], "pairing doesn't choose")
    check(r.pair("btpan:phone").state == endpointkit.AVAILABLE, "a device that asks nothing pairs with nothing typed")
    check(raises(ValueError, r.pair, "wlan:nowhere") is not None, "an endpoint that isn't found can't pair")
    plain = endpointkit.Provider("net", "plain")
    plain.scan = lambda: [plain.endpoint("x", "Plain")]
    r.register(plain)
    check(raises(ValueError, r.pair, "plain:x") is not None, "a provider that doesn't pair refuses")
    check(("pair", "cafe") in fakes["wlan"].log, "the provider did the pairing")


class _DevicePart(endpointkit.Provider):
    transport = "bt"

    def __init__(self, kind, name, role, state=endpointkit.AVAILABLE, device="bt:AABBCC", caps=None):
        super().__init__(kind, name)
        self.role = role
        self.items = [self.endpoint("peer", name, state, device=device, caps=caps)]

    def scan(self):
        return self.items

    def poll(self):
        return self.items


def t_auto_settings():
    path = tmpfile("auto")
    try:
        r = Registry(path)
        expected = {"audio.out", "audio.in", "gamepad", "keys", "pointer", "midi.in"}
        check({kind for kind in endpointkit.KINDS if r.auto(kind)} == expected,
              "plug and play defaults to sound, input and MIDI in")
        r.set_auto("audio.out", False)
        r.set_auto("midi.out", True)
        restored = Registry(path)
        check(not restored.auto("audio.out") and restored.auto("midi.out"),
              "file stores restore the per-kind switches")
        snapshots = []
        restored.set_store({"auto": {"gamepad": False}}, on_save=snapshots.append)
        restored.set_auto("keys", False)
        check(snapshots[-1]["auto"] == {
            "audio.out": False, "midi.out": True, "gamepad": False, "keys": False,
        }, "decoded settings merge and saves include all switches")
        # Other tests can reimport boarddev while Registry keeps its original module.
        boarddev = endpointkit.boarddev
        env_int = boarddev.env_int
        try:
            boarddev.env_int = lambda name, default: 0 if name == "PLUG_AND_PLAY" else env_int(name, default)
            off = Registry(path)
            check(not any(off.auto(kind) for kind in endpointkit.KINDS),
                  "the board setting overrides the per-kind switches")
        finally:
            boarddev.env_int = env_int
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def t_auto_choices():
    r = Registry()
    kind = "audio.out"
    snapshots = []
    r.set_store({"selection": {kind: ["usb-a:peer", "usb-b:peer"]}}, on_save=snapshots.append)

    def speaker(name):
        provider = _DevicePart(kind, name, endpointkit.USE, device="usb:" + name)
        provider.transport = "usb"
        return r.register(provider)

    events = []
    r.subscribe(kind, lambda event, kind: events.append((event, kind)))
    speaker("usb-b")
    speaker("usb-a")
    old = ["usb-a:peer", "usb-b:peer"]
    check(r.chosen(kind) == old and not r.last_auto(kind), "saved choices keep their order on first scan")

    new = _DevicePart(kind, "usb-c", endpointkit.USE, device="usb:usb-c")
    new.transport = "usb"
    items, new.items = new.items, []
    r.register(new)
    new.items = items
    r.poll()
    change = r.last_auto(kind)
    check(change == ("usb-c:peer", old) and r.chosen(kind) == ["usb-c:peer"] + old,
          "a new device after the first scan is promoted with its undo choice")
    check(len(snapshots) == 1 and snapshots[0]["selection"][kind] == r.chosen(kind),
          "promotion saves the ordered choice")
    check(events.count((r.AUTO, kind)) == 1 and r.AUTO == endpointkit.AUTO == "auto",
          "one automatic choice sends AUTO")
    change[1].clear()
    r.select(kind, r.last_auto(kind)[1])
    r.poll()
    check(r.chosen(kind) == old and events.count((r.AUTO, kind)) == 1,
          "undo restores the choice and polling does not promote the endpoint again")
    restored = Registry(snapshots[-1])
    headset = _DevicePart(kind, "usb-c", endpointkit.USE, device="usb:usb-c")
    headset.transport = "usb"
    restored.register(headset)
    check(restored.chosen(kind) == old and restored.last_auto(kind) is None,
          "a decoded snapshot keeps the declined headset from taking over")
    r.pin(kind, old[0], "app")
    new.items = []
    r.poll()
    new.items = [new.endpoint("peer", "New speaker", device="usb:usb-c")]
    r.poll()
    check(r.selection(kind) == old[:1] and r.chosen(kind) == ["usb-c:peer"] + old,
          "replug promotes an unchosen device without taking over a pin")
    r.set_auto(kind, False)
    speaker("usb-d")
    check(r.chosen(kind) == ["usb-c:peer"] + old, "a disabled kind ignores arrivals")


def t_auto_undo_survives_restart():
    path = tmpfile("undo")
    kind = "audio.out"
    previous = ["built-in:peer"]
    declined = "usb-headset:peer"

    def headset():
        provider = _DevicePart(kind, "usb-headset", endpointkit.USE, device="usb:headset")
        provider.transport = "usb"
        return provider

    try:
        r = Registry(path)
        r.select(kind, previous)
        r.register(headset())
        check(r.chosen(kind) == [declined] + previous, "the headset takes over before Undo")
        with r.batch():
            r.select(kind, r.last_auto(kind)[1])
        check(r.chosen(kind) == previous, "Undo restores the previous output")

        restored = Registry(path)
        plugged = headset()
        items, plugged.items = plugged.items, []
        restored.register(plugged)
        plugged.items = items
        restored.poll()
        kept = restored.chosen(kind) == previous and restored.last_auto(kind) is None
        check(kept, "restart does not promote a headset declined with Undo")
        if not kept:
            return

        plugged.items = []
        restored.poll()
        replugged = Registry(path)
        replugged.register(plugged)
        plugged.items = items
        replugged.poll()
        check(replugged.chosen(kind) == [declined] + previous,
              "an observed unplug clears the saved decline so a replug promotes the headset")

        replugged.select(kind, replugged.last_auto(kind)[1])
        replugged.select(kind, declined)
        check(replugged.chosen(kind) == [declined], "a manual pick chooses the declined headset")
        with open(path) as f:
            check(kind not in json.load(f).get("declined", {}), "choosing the headset clears its saved decline")
        plugged.items = []
        replugged.poll()
        replugged.select(kind, previous)
        picked = Registry(path)
        plugged.items = []
        picked.register(plugged)
        plugged.items = items
        picked.poll()
        check(picked.chosen(kind) == [declined] + previous,
              "picking by hand clears the saved decline for future automatic choices")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def t_manual_choice_survives_late_discovery():
    kind = "audio.out"
    board = ["built-in:peer"]
    path = tmpfile("manual-late-discovery")
    try:
        for how in ("select", "select-present", "untick"):
            r = Registry(path)
            if how == "select-present":
                r.set_auto(kind, False)
            headset = _DevicePart(kind, "usb-headset", endpointkit.USE, device="usb:headset")
            headset.transport = "usb"
            r.register(headset)
            items = headset.items
            if how == "select-present":
                r.set_auto(kind, True)
            else:
                r.select(kind, ["usb-headset:peer"] + board)
            if how != "untick":
                r.select(kind, board)
            else:
                r.enable("usb:headset", endpointkit.service_of(kind), endpointkit.USE, on=False)
            check(r.chosen(kind) == board, how + ": the board is selected before reset")

            restored = Registry(path)
            headset.items = []
            restored.register(headset)
            headset.items = items
            restored.poll()
            check(restored.chosen(kind) == board and restored.last_auto(kind) is None,
                  how + ": a headset left out of the choice stays off after reset")
            with open(path) as f:
                check(json.load(f)["selection"][kind] == board, how + ": discovery leaves the saved board choice alone")

            other = _DevicePart(kind, "usb-other", endpointkit.USE, device="usb:other")
            other.transport = "usb"
            items, other.items = other.items, []
            restored.register(other)
            other.items = items
            restored.poll()
            check(restored.last_auto(kind) == ("usb-other:peer", board),
                  how + ": a different device remains eligible for automatic selection")
    finally:
        os.remove(path)


def t_manual_choice_declines_latest_viable_arrival():
    kind = "audio.out"
    snapshots = []
    r = Registry()
    r.set_store({}, on_save=snapshots.append)
    first = _DevicePart(kind, "usb-first", endpointkit.USE, device="usb:first")
    last = _DevicePart(kind, "usb-last", endpointkit.USE, device="usb:last")
    first.transport = last.transport = "usb"
    with r.batch():
        r.register(first)
        r.register(last)
    latest, _ = r.last_auto(kind)
    r.select(kind, ["built-in:peer"])
    check(snapshots[-1].get("declined") == {kind: latest},
          "a manual choice declines the endpoint an arrival would promote")


def t_saved_choice_during_arrival():
    kind = "audio.out"
    usb = "usb-headset:peer"
    path = tmpfile("boot")
    real_open = open
    try:
        for saved in (["built-in:peer"], [usb, "built-in:peer"], []):
            for when in ("before", "during", "first scan"):
                with open(path, "w") as f:
                    json.dump({"selection": {kind: saved}, "enabled": {kind: saved}}, f)
                with open(path) as f:
                    snapshot = f.read()
                r = Registry()
                headset = _DevicePart(kind, "usb-headset", endpointkit.USE, device="usb:headset")
                headset.transport = "usb"

                def arrive(*args):
                    endpointkit.open = real_open
                    r.register(headset)
                    return real_open(*args)

                if when == "before":
                    r.register(headset)
                elif when == "during":
                    endpointkit.open = arrive
                r.set_store(path)
                if when == "first scan":
                    r.register(headset)
                check(r.chosen(kind) == saved and r.last_auto(kind) is None,
                      "%s: boot keeps %r, with no automatic choice" % (when, saved))
                check(r.enabled(kind) == saved, "%s: boot keeps the saved ticks" % when)
                with open(path) as f:
                    check(f.read() == snapshot, "%s: boot leaves the file alone" % when)
                if usb not in saved:
                    items, headset.items = headset.items, []
                    r.poll()
                    headset.items = items
                    r.poll()
                    check(r.last_auto(kind) == (usb, saved),
                          "%s: a later replug can be undone to the saved choice" % when)
    finally:
        endpointkit.open = real_open
        os.remove(path)


def t_store_overlaps_automatic_pick():
    kind = "audio.out"
    usb = "usb-headset:peer"
    board = "built-in:peer"

    class Overlap(Registry):
        restore = None

        def _restore_now(self, phase):
            if self.restore is not None and self.phase == phase:
                restore, self.restore = self.restore, None
                restore()

        def _make_room(self, kind, ids, confirm):
            ids = super()._make_room(kind, ids, confirm)
            self._restore_now("before choice")
            return ids

        def _select(self, kind, ids, confirm, *, explicit):
            super()._select(kind, ids, confirm, explicit=explicit)
            self._restore_now("after choice")

        def _notify(self, event, kind):
            super()._notify(event, kind)
            if event == endpointkit.AUTO:
                self._restore_now("after Undo")

    for phase in ("before choice", "after choice", "after Undo"):
        for saved, expected, promoted in (
            ({"selection": {kind: [usb, board]}}, [usb, board], False),
            ({"selection": {kind: [board]}, "declined": {kind: usb}}, [board], False),
            ({"declined": {kind: usb}}, [], False),
            ({"auto": {kind: False}}, [], False),
            ({}, [usb], True),
        ):
            desc = "%s, saved %r" % (phase, saved)
            r = Overlap()
            r.phase = phase
            events, writes = [], []
            r.subscribe(kind, lambda event, _kind: events.append(event))
            r.restore = lambda: r.set_store(saved, on_save=writes.append)
            headset = _DevicePart(kind, "usb-headset", endpointkit.USE, device="usb:headset")
            headset.transport = "usb"
            r.register(headset)

            check(r.restore is None, desc + ": restore ran during the pick")
            check(r.chosen(kind) == expected and r.enabled(kind) == expected,
                  desc + ": the saved choice and settings govern the arrival")
            change = (usb, []) if promoted else None
            check(r.last_auto(kind) == change and (endpointkit.AUTO in events) == promoted,
                  desc + ": only a pick allowed by the restored settings can be undone")
            check(len(writes) == int(promoted), desc + ": a displaced pick never saves")


def t_store_survives_failed_pick():
    kind = "audio.out"
    usb = "usb-headset:peer"
    board = "built-in:peer"
    saved = {"selection": {kind: [board]}, "declined": {kind: usb}}
    events, writes = [], []

    class FailedPick(Registry):
        failed = False

        def _notify(self, event, kind):
            super()._notify(event, kind)
            if event == endpointkit.AUTO and not self.failed:
                self.failed = True
                self.set_store(saved, on_save=writes.append)
                raise RuntimeError("automatic pick failed")

    reg = FailedPick()
    reg.subscribe(kind, lambda event, _kind: events.append(event))
    headset = _DevicePart(kind, "usb-headset", endpointkit.USE, device="usb:headset")
    headset.transport = "usb"
    error = raises(RuntimeError, reg.register, headset)
    check(str(error) == "automatic pick failed", "the pick still reports its original error")
    check(reg.chosen(kind) == [board] and reg.enabled(kind) == [board],
          "a failed pick still restores the saved route and ticks")
    check(reg.last_auto(kind) is None and endpointkit.AUTO not in events,
          "a failed pick leaves no automatic choice to undo")
    check(not writes, "a failed pick doesn't overwrite the store")
    reg.set_auto(kind, False)
    check(len(writes) == 1 and writes[0].get("declined") == saved["declined"],
          "the restored writer and decline remain in effect")


def t_store_omits_incidental_empty_choices():
    path = tmpfile("missing-choice")
    kind = "audio.out"
    usb = "usb:peer"

    def headset():
        provider = _DevicePart(kind, "usb", endpointkit.USE, device="usb:headset")
        provider.transport = "usb"
        return provider

    try:
        r = Registry(path)
        r.register(FakeProvider(kind, "speaker", [("jack", "Speaker")], resources=("codec",)))
        r.register(FakeProvider("audio.in", "mic", [("jack", "Mic")], resources=("codec",)))
        r.select(kind, "speaker:jack")
        r.select("audio.in", "mic:jack", confirm=True)
        with open(path) as f:
            check(kind not in json.load(f)["selection"], "a conflict leaves no saved output choice")
        restored = Registry(path)
        restored.register(headset())
        check(restored.chosen(kind) == [usb], "a conflict-cleared output can be auto-picked on boot")

        r.select(kind, [])
        with open(path) as f:
            check(json.load(f)["selection"].get(kind) == [], "an explicit empty output is saved")
        restored = Registry(path)
        restored.register(headset())
        check(restored.chosen(kind) == [] and restored.last_auto(kind) is None,
              "an explicit empty output wins over boot discovery")

        rejected = FakeProvider(kind, "temporary", [("jack", "Temporary speaker")])
        rejected.remember = False
        r.register(rejected)
        r.select(kind, "temporary:jack")
        with open(path) as f:
            check(json.load(f)["selection"].get(kind) == [], "an explicit choice stays saved after filtering its ids")
        restored = Registry(path)
        restored.register(headset())
        check(restored.chosen(kind) == [] and restored.last_auto(kind) is None,
              "a filtered explicit choice wins over boot discovery")

        for late in (False, True):
            with open(path, "w") as f:
                json.dump({"selection": {kind: ["temporary:jack"]}}, f)
            restored = Registry(path) if late else Registry()
            restored.register(rejected)
            if not late:
                restored.set_store(path)
            restored.register(headset())
            check(restored.chosen(kind) == [usb], "a rejected restore leaves initial auto-choice available")
    finally:
        os.remove(path)


def t_later_store_preserves_auto_ticks():
    kind = "audio.out"
    for before in (True, False):
        r = Registry()
        headset = _DevicePart(kind, "usb", endpointkit.USE, device="usb:headset")
        headset.transport = "usb"
        if before:
            r.register(headset)
        r.set_store({})
        if not before:
            r.register(headset)
        r.set_store({"selection": {kind: ["built-in:peer"]}})
        check(r.enabled(kind) == ["usb:peer", "built-in:peer"],
              "later imports preserve ticks from arrivals before and after the first store")


def t_arrival_during_missing_store():
    path = tmpfile("missing")
    kind = "audio.out"
    r = Registry()
    headset = _DevicePart(kind, "usb-headset", endpointkit.USE, device="usb:headset")
    headset.transport = "usb"
    real_open = open

    def arrive(*args):
        endpointkit.open = real_open
        r.register(headset)
        return real_open(*args)

    endpointkit.open = arrive
    try:
        r.set_store(path)
        check(r.last_auto(kind) == ("usb-headset:peer", []),
              "an arrival during a missing store read still takes effect")
    finally:
        endpointkit.open = real_open
        os.remove(path)


def t_auto_input_kinds():
    r = Registry()
    for kind in ("gamepad", "keys", "pointer", "audio.in", "midi.in", "midi.out"):
        r.select(kind, "prior:peer")
        r.register(_DevicePart(kind, "new-" + kind, endpointkit.USE, endpointkit.CONNECTED))
        want = ["prior:peer"]
        if kind == "audio.in":
            want = ["new-audio.in:peer"]
        if kind == "midi.in":
            want.append("new-midi.in:peer")
        check(r.chosen(kind) == want, "%s has the expected plug and play choice" % kind)
    mic = r.last_auto("audio.in")
    if mic is not None:
        r.select("audio.in", mic[1])
    check(r.chosen("audio.in") == ["prior:peer"], "undo restores the previous microphone")


def t_auto_undo_same_device():
    kind = "audio.in"
    previous = ["built-in:mic"]
    snapshots = []
    r = Registry()
    r.set_store({}, on_save=snapshots.append)
    r.select(kind, previous)
    headset = _DevicePart(kind, "usb-mic", endpointkit.USE, device="usb:headset")
    headset.transport = "usb"
    r.register(headset)
    original = r.last_auto(kind)[1]
    headset.items = [headset.endpoint("second", "Headset microphone", device="usb:headset")]
    r.poll()
    check(r.last_auto(kind) == ("usb-mic:second", ["usb-mic:peer"]),
          "the headset's second automatic switch reports its immediate predecessor")
    r.select(kind, original)
    check(snapshots[-1].get("declined") == {kind: "usb-mic:second"},
          "one Undo for both switches saves the latest endpoint as declined")


def t_auto_keeps_bluetooth_sink():
    r = Registry()
    r.select("audio.in", "bt-in:sink")
    mic = _DevicePart("audio.in", "usb-mic", endpointkit.USE, device="usb:mic")
    mic.transport = "usb"
    r.register(mic)
    check(r.chosen("audio.in") == ["bt-in:sink"] and r.last_auto("audio.in") is None,
          "a USB microphone leaves the chosen Bluetooth sink in place")


def t_auto_preserves_pending_restore():
    r = Registry()
    r.set_store({"selection": {"audio.out": ["late:peer"]}})
    first = _DevicePart("audio.out", "first", endpointkit.USE, endpointkit.CONNECTED)
    items, first.items = first.items, []
    r.register(first)
    first.items = items
    r.poll()
    late = _DevicePart("audio.out", "late", endpointkit.USE)
    late.remember = False
    late.items = []
    r.register(late)
    check(r.chosen("audio.out") == ["first:peer"], "auto does not make a pending saved choice explicit")


class _PairingPart(_DevicePart):
    pairs = True

    def __init__(self, transport, kind="keys", asks=None):
        super().__init__(kind, transport + "-" + kind, endpointkit.USE)
        self.transport = transport
        self.peer = transport + ":AABBCC"
        self.asks = asks
        self.items = []
        self.discovery_calls = []
        self.pair_calls = []

    def discover(self, on):
        self.discovery_calls.append(on)
        if not self.pair_calls:
            self.items = [self.endpoint("peer", self.name, endpointkit.NEEDS_PAIRING,
                                        asks=self.asks, device=self.peer)] if on else []

    def pair(self, endpoint, secret=None):
        self.pair_calls.append((endpoint.id, secret))
        self.items = [self.endpoint("peer", self.name, device=self.peer)]


def t_discover_providers():
    r = Registry()
    classic = r.register(_PairingPart("bt"))
    ble = r.register(_PairingPart("ble"))
    plain = _PairingPart("other")
    plain.pairs = False
    r.register(plain)
    r.discover(True)
    r.discover(False)
    check(classic.discovery_calls == [True, False] and ble.discovery_calls == [True, False]
          and not plain.discovery_calls, "discovery starts and stops only providers that opt in")


def t_discover_device_rows():
    r = Registry()
    classic = r.register(_PairingPart("bt"))
    ble = r.register(_PairingPart("ble"))
    r.discover(True)
    r.poll()
    state = endpointkit.NEEDS_PAIRING
    check([(d.id, d.state, d.transport) for d in r.devices()] ==
          [(classic.peer, state, "bt"), (ble.peer, state, "ble")], "discovery lists both transports for pairing")
    r.discover(False)
    r.poll()
    check(r.devices() == [], "providers can withdraw unpaired rows when scanning stops")


def t_pair_device_services_and_event():
    r = Registry()
    keys = r.register(_PairingPart("bt"))
    pointer = r.register(_PairingPart("bt", "pointer"))
    pad = r.register(_DevicePart("gamepad", "Pad", endpointkit.USE, device=keys.peer))
    other = r.register(_DevicePart("keys", "Other", endpointkit.USE, device="bt:other"))
    r.enable(keys.peer, "Gamepad", endpointkit.USE)
    r.unregister(pad)
    keys.discover(True)
    pointer.discover(True)
    r.poll()
    r.enable("bt:other", "Keyboard", endpointkit.USE)
    r.enable(keys.peer, "Mouse", endpointkit.USE)
    events = []

    def changed(event, kind):
        if event == endpointkit.DEVICES:
            device = r.find_device(keys.peer)
            events.append((kind, device.state, [s.enabled for s in device.services]))

    r.subscribe(None, changed)
    r.pair_device(keys.peer)
    check(keys.pair_calls == [(keys.items[0].id, None)] and not pointer.pair_calls,
          "device pairing delegates once to its pairing endpoint")
    check(r.enabled("keys") == r.chosen("keys") == [other.items[0].id]
          and not r.enabled("pointer") and not r.chosen("pointer")
          and not r.enabled("gamepad") and not r.chosen("gamepad"),
          "pairing clears live and absent ticks while another device keeps its choice")
    check(("keys", endpointkit.AVAILABLE, [False, False]) in events
          and all(state == endpointkit.AVAILABLE and ticks == [False, False] for _, state, ticks in events),
          "device events expose the paired row with its services off")


def t_pair_device_passes_secret():
    r = Registry()
    peer = r.register(_PairingPart("ble", asks=endpointkit.PIN))
    peer.discover(True)
    r.poll()
    r.pair_device(peer.peer, "0427")
    check(peer.pair_calls == [(peer.items[0].id, "0427")], "device pairing passes the requested PIN")
    r.discover(False)
    r.poll()
    device = r.find_device(peer.peer)
    check(device is not None and device.state == endpointkit.AVAILABLE and not r.enabled("keys"),
          "the paired device stays listed without ticks when discovery stops")


def t_pair_device_refuses_unknown_and_paired():
    r = Registry()
    known = r.register(_DevicePart("keys", "Paired", endpointkit.USE))
    calls = []
    known.pair = lambda ep, secret: calls.append(ep.id)
    missing = raises(ValueError, r.pair_device, "bt:unknown")
    paired = raises(ValueError, r.pair_device, "bt:AABBCC")
    check(missing is not None and "isn't found" in str(missing), "an unknown device cannot pair")
    check(paired is not None and "doesn't need pairing" in str(paired) and not calls,
          "an already paired device never calls the provider")


def t_resource_groups():
    r = Registry()
    for name, device, group in (
        ("receive", "bt:AABBCC", "receive"),
        ("send", "bt:AABBCC", "send"),
        ("remote", "bt:DDEEFF", "receive"),
        ("legacy-a", "bt:AABBCC", None),
        ("legacy-b", "bt:AABBCC", None),
    ):
        part = _DevicePart("audio.out", name, endpointkit.USE, device=device)
        if group is not None:
            part.resource_group = group
        part.items = [part.endpoint("peer", name, device=device, resources=("radio.bt",))]
        r.register(part)

    stops, shared = r.conflicts("audio.out", ["receive:peer", "send:peer"])
    check(ids(stops) == ["receive:peer"] and shared == ["radio.bt"],
          "different groups on one device conflict over a shared resource")
    check(r.conflicts("audio.out", ["receive:peer", "remote:peer"]) == ([], []),
          "the same group can share a resource across devices")
    check(r.conflicts("audio.out", ["legacy-a:peer", "legacy-b:peer"]) == ([], []),
          "providers with no group still share resources on one device")


def t_device_services():
    r = Registry()
    use, offer = endpointkit.USE, endpointkit.OFFER
    audio = r.register(_DevicePart("audio.out", "Speaker", use))
    r.register(_DevicePart("keys", "Keys", use, endpointkit.NEEDS_PAIRING))
    r.register(_DevicePart("audio.in", "Sink", offer, endpointkit.CONNECTED))
    legacy = _DevicePart("audio.out", "Legacy", use, device="bt:legacy")
    legacy.transport = None
    r.register(legacy)
    r.register(_DevicePart("audio.out", "Missing", use, device=None))
    cast = _DevicePart("cast.target", "TV", use, device="cast:tv")
    cast.transport = "cast"
    r.register(cast)
    r.register(_DevicePart("assistant", "Assistant", use, device="bt:assistant"))

    devices = r.devices("bt")
    check(len(devices) == 2 and isinstance(devices[0], endpointkit.Device),
          "a shared device id groups endpoints of several kinds and providers")
    dev = devices[0]
    check((dev.id, dev.name, dev.transport, dev.state)
          == ("bt:AABBCC", "Speaker", "bt", endpointkit.CONNECTED),
          "the device takes the first label and its strongest reported state")
    check([d.id for d in r.devices()] == ["bt:AABBCC", "cast:tv", "bt:assistant"]
          and r.find_device("bt:legacy") is None and r.services("missing") == []
          and r.services("bt:assistant") == [], "devices require a transport and id, and may have no mapped services")
    screen = r.devices("cast")[0]
    check((screen.id, screen.name, screen.transport) == ("cast:tv", "TV", "cast"),
          "a cast target appears as a device")
    check([(s.key, s.role, s.kind, s.enabled) for s in screen.services]
          == [("Screen", use, "cast.target", False)], "the Screen tick starts off")
    if screen.services:
        r.enable(screen.id, "Screen", use)
        check(r.services(screen.id)[0].enabled and r.enabled("cast.target") == ids(cast.items),
              "the Screen tick enables the cast target")
    check([(s.key, s.role, s.kind) for s in dev.services] == [
        ("Audio", use, "audio.out"), ("Keyboard", use, "keys"), ("Audio", offer, "audio.in"),
    ], "each mapped endpoint has a service with the provider's role")
    service = r.services(dev.id)[0]
    check(isinstance(service, endpointkit.Service) and service.endpoint is audio.items[0]
          and service.state == endpointkit.AVAILABLE and not service.enabled,
          "a service exposes the registry endpoint and its state")
    r.pin("audio.out", service.endpoint.id, "test")
    check(not r.services(dev.id)[0].enabled, "a pin does not enable a service")
    r.select("audio.out", service.endpoint.id)
    check(r.find_device(dev.id).services[0].enabled, "the saved choice enables a service")


def t_enabled_choices():
    r = Registry()
    use = endpointkit.USE
    first, second = "bt:AABBCC", "bt:DDEEFF"
    r.register(_DevicePart("audio.in", "Mic", use))
    r.register(_DevicePart("audio.out", "Speaker", use))
    r.register(_DevicePart("audio.in", "OtherMic", use, device=second))
    r.register(_DevicePart("audio.out", "OtherSpeaker", use, device=second))
    r.register(_DevicePart("audio.in", "Sink", endpointkit.OFFER, device=second))
    events = []
    r.subscribe("audio.in", lambda e, k: events.append((e, r.enabled(k))))
    r.enable(first, "Audio", use)
    r.enable(second, "Audio", use)
    check(r.chosen("audio.in") == ["Mic:peer"] and r.enabled("audio.in") == ["Mic:peer", "OtherMic:peer"],
          "a second ONE device is enabled without replacing the first")
    check(r.chosen("audio.out") == ["Speaker:peer", "OtherSpeaker:peer"], "MANY selects both devices")
    check([(s.role, s.enabled) for s in r.services(second) if s.kind == "audio.in"]
          == [(use, True), (endpointkit.OFFER, False)], "a tick applies only to its role")
    check((endpointkit.DEVICES, ["Mic:peer", "OtherMic:peer"]) in events, "enabling alone sends DEVICES")
    r.select("audio.in", "Sink:peer")
    check("Sink:peer" in r.enabled("audio.in"), "select ticks a service that was off")
    r.enable(second, "Audio", use, on=False)
    check(r.chosen("audio.out") == ["Speaker:peer"] and r.enabled("audio.in") == ["Mic:peer", "Sink:peer"],
          "unticking clears that device's selections and keeps the other role")
    r.select("audio.in", None)
    check(r.enabled("audio.in") == ["Mic:peer", "Sink:peer"], "clearing a choice leaves its tick")
    check(raises(ValueError, r.enable, second, "Keyboard", use) is not None, "unknown service refused")


def t_enable_conflict():
    r = Registry()
    use = endpointkit.USE
    peer = "bt:DDEEFF"
    r.register(_DevicePart("audio.out", "Speaker", use, device=peer))
    sink = _DevicePart("keys", "Keys", use)
    mic = _DevicePart("audio.in", "Mic", use, device=peer)
    sink.items[0].resources = mic.items[0].resources = ("bt.a2dp",)
    r.register(sink)
    r.register(mic)
    r.select("audio.in", None)
    r.select("audio.out", "waiting:speaker")
    r.pin("keys", "Keys:peer", "recorder")
    check(raises(endpointkit.Conflict, r.enable, peer, "Audio", use) is not None,
          "a tick that would stop a pinned endpoint asks")
    check(r.enabled("audio.out") == ["waiting:speaker"] and not r.enabled("audio.in"),
          "a refused multi-kind tick changes neither kind")
    r.enable(peer, "Audio", use, confirm=True)
    check("Speaker:peer" in r.chosen("audio.out") and r.chosen("audio.in") == ["Mic:peer"],
          "confirm keeps the saved choices for both kinds")


def t_enabled_store_and_forget():
    path = tmpfile("enabled")
    with open(path, "w") as f:
        f.write('{"selection":{"audio.in":["Mic:peer"]}}')
    r = Registry(path)
    check(r.enabled("audio.in") == ["Mic:peer"], "old stores load their choices as enabled before providers")
    use = endpointkit.USE
    first, second = "bt:AABBCC", "bt:DDEEFF"
    mic = r.register(_DevicePart("audio.in", "Mic", use))
    r.register(_DevicePart("audio.in", "OtherMic", use, device=second))
    ephemeral = _DevicePart("audio.out", "Ephemeral", use, device=second)
    ephemeral.remember = False
    r.register(ephemeral)
    r.enable(second, "Audio", use)
    restored = Registry(path)
    check(restored.enabled("audio.in") == ["Mic:peer", "OtherMic:peer"]
          and restored.chosen("audio.in") == ["Mic:peer"], "a saved tick survives without becoming a choice")
    check(not restored.enabled("audio.out") and not restored.chosen("audio.out"), "non-kept endpoints are never saved")
    forgotten = []
    mic.forget = forgotten.append
    r.set_device_setting(first, "gain", 0)
    r.forget(first)
    check(forgotten == ["peer"] and not r.chosen("audio.in") and r.enabled("audio.in") == ["OtherMic:peer"],
          "forget clears both lists and gives the provider the local id")
    check(Registry(path).enabled("audio.in") == ["OtherMic:peer"]
          and Registry(path).device_setting(first, "gain") is None, "live forget saves the cleared ticks and settings")
    check(raises(ValueError, r.forget, "bt:unknown") is not None, "an unknown device cannot be forgotten")
    with open(path, "w") as f:
        f.write('{"selection":{"audio.in":["Mic:peer"]},"enabled":{"audio.in":["OtherMic:peer"]}}')
    check(Registry(path).enabled("audio.in") == ["OtherMic:peer", "Mic:peer"],
          "a choice missing from an enabled list is enabled on load")
    os.remove(path)


def t_device_name():
    r = Registry()
    r.register(_DevicePart("audio.out", "Speaker", endpointkit.USE, caps={"device_name": "Headset"}))
    r.register(_DevicePart("keys", "Keyboard", endpointkit.USE, device="bt:DDEEFF"))
    check([d.name for d in r.devices()] == ["Headset", "Keyboard"],
          "a device uses its advertised name or falls back to the endpoint label")


def t_device_name_event():
    r = Registry()
    part = r.register(_DevicePart("audio.out", "Speaker", endpointkit.USE, caps={"device_name": "Headset"}))
    events = []

    def changed(event, kind):
        events.append((event, kind, r.find_device("bt:AABBCC").name))

    r.subscribe("audio.out", changed)
    part.items = [part.endpoint("peer", "Speaker", device="bt:AABBCC", caps={"device_name": "Office headset"})]
    polled = r.poll()
    quiet = not r.poll()
    check(polled and quiet and events == [(endpointkit.DEVICES, "audio.out", "Office headset")],
          "a name-only update raises one device event with the new name")


def t_device_events():
    r = Registry()
    part = _DevicePart("audio.out", "Speaker", endpointkit.USE)
    items = part.items
    part.items = []
    r.register(part)
    events = []

    def changed(event, kind):
        if event == endpointkit.DEVICES:
            events.append((kind, [d.id for d in r.devices()]))

    r.subscribe("audio.out", changed)
    part.items = items
    check(r.poll() and not r.poll(), "a repeated poll does not change the device view")
    part.items = [part.endpoint("peer", "Speaker", device="bt:DDEEFF")]
    check(r.poll() and r.find_device("bt:AABBCC") is None,
          "moving an endpoint to another device changes the device view")
    part.items = []
    check(r.poll() and events == [
        ("audio.out", ["bt:AABBCC"]), ("audio.out", ["bt:DDEEFF"]), ("audio.out", []),
    ], "device events see each new list after a poll")


def t_module_devices():
    part = endpointkit.register(_DevicePart("keys", "Module", endpointkit.USE, device="bt:module"))
    try:
        dev = endpointkit.find_device("bt:module")
        check(any(d.id == dev.id for d in endpointkit.devices("bt"))
              and endpointkit.services(dev.id)[0].endpoint is part.items[0],
              "the module device functions read the module registry")
        endpointkit.enable(dev.id, "Keyboard", endpointkit.USE)
        check(part.items[0].id in endpointkit.enabled("keys"), "the module enables a service")
        endpointkit.forget(dev.id)
        check(part.items[0].id not in endpointkit.enabled("keys"), "the module forgets a live device")
        endpointkit.unregister(part)
        endpointkit.registry.set_device_setting(dev.id, "mode", "manual")
        saved = endpointkit.find_device(dev.id, include_saved=True)
        error = raises(ValueError, endpointkit.forget, dev.id)
        check(saved is not None and error is None and endpointkit.find_device(dev.id, include_saved=True) is None
              and endpointkit.registry.device_setting(dev.id, "mode", "cleared") == "cleared",
              "the module finds and forgets an absent device with only a setting")
        check(Registry.Device is endpointkit.Device and Registry.Service is endpointkit.Service
              and Registry.DEVICES == endpointkit.DEVICES, "the Registry exposes the device types and event")
    finally:
        endpointkit.unregister(part)


def t_module_registry():
    endpointkit.add_kind("test.kind")
    p = endpointkit.register(FakeProvider("test.kind", "modfake", [("x", "X")]))
    endpointkit.select("test.kind", "modfake:x")
    check(ids(endpointkit.registry.selected("test.kind")) == ["modfake:x"], "module functions use the device's registry")
    endpointkit.unregister(p)


def t_batch():
    r = Registry()
    log = []

    class Part(FakeProvider):
        def apply(self, ep, chosen):
            log.append((ep.id, chosen))
            FakeProvider.apply(self, ep, chosen)

        def settled(self):
            log.append((self.name, "settled"))

    r.register(Part("audio.out", "speaker", [("x", "Speaker")], ("radio",)))
    r.register(Part("keys", "keyboard", [("x", "Keyboard")], ("radio",)))
    log.clear()
    r.select("keys", "keyboard:x")
    check(log.count(("keyboard", "settled")) == 1, "a plain select settles the provider once")
    log.clear()
    r.subscribe(None, lambda event, kind: log.append((kind, event)))
    with r.batch():
        r.select("audio.out", "speaker:x", confirm=True)
        with r.batch():
            r.select("audio.out", None)
            r.select("audio.out", "speaker:x")
        check(not log, "a nested batch holds applications and notifications")
    check(log[:4] == [("keyboard:x", False), ("speaker:x", True),
                      ("speaker", "settled"), ("keyboard", "settled")],
          "the batch stops before starting, applies the final choice once and settles once")
    check(len(log) == 6 and all(event == endpointkit.SELECTION for _, event in log[4:]),
          "the batch tells subscribers after the providers settle")
    log.clear()
    try:
        with r.batch():
            r.select("audio.out", None)
            raise ValueError("leave the batch")
    except ValueError:
        pass
    check(log[0] == ("speaker:x", False), "leaving on error still applies the recorded choices")


def t_batch_settled_error():
    r = Registry()
    p = r.register(FakeProvider("audio.out", "speaker", [("x", "Speaker")]))

    def fail():
        raise ValueError("could not settle")
    p.settled = fail
    events = []
    r.subscribe(None, lambda event, kind: events.append(event))
    with r.batch():
        r.select("audio.out", "speaker:x")
    check(r.find("speaker:x").error == "could not settle" and endpointkit.ERROR in events,
          "a settlement failure reaches the endpoint and its subscribers")
    p.settled = lambda: None
    p.started = []
    with r.batch():
        r.select("audio.out", "speaker:x")
    check(p.started == ["x"] and r.find("speaker:x").error is None, "a failed application can be retried")


def t_shared_settled_error():
    r = Registry()
    events = []
    finished = []

    class Shared:
        dirty = False

        def settled(self):
            if self.dirty:
                self.dirty = False
                raise ValueError("shared setup failed")

    shared = Shared()

    class Part(FakeProvider):
        def apply(self, ep, chosen):
            FakeProvider.apply(self, ep, chosen)
            shared.dirty = True

        def settled(self):
            shared.settled()

    part = r.register(Part("audio.out", "speaker", [("x", "Speaker")]))
    other = r.register(FakeProvider("keys", "keyboard", [("x", "Keyboard")]))
    other.settled = lambda: finished.append(True)
    r.subscribe(None, lambda event, kind: events.append((event, kind)))
    try:
        with r.batch():
            r.select("audio.out", "speaker:x")
            r.select("keys", "keyboard:x")
    except ValueError as exc:
        check(False, "shared settlement escaped the batch: %s" % exc)
    check(finished == [True], "a shared failure leaves other providers free to settle")
    check(r.find("speaker:x").error == "shared setup failed", "shared failure reaches the endpoint")
    check((endpointkit.ERROR, "audio.out") in events and (endpointkit.SELECTION, "keys") in events,
          "a shared failure still delivers queued events")
    part.started = []
    with r.batch():
        r.select("audio.out", "speaker:x")
    check(part.started == ["x"], "the endpoint with a shared failure can be applied again")


def test_all():
    del FAILS[:]
    for name, fn in sorted(globals().items()):
        if name.startswith("t_"):
            fn()
    assert not FAILS, FAILS


if __name__ == "__main__":
    test_all()
    print("endpointkit: all checks passed on", sys.implementation.name)
