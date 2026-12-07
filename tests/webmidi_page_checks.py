# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""A browser page's MIDI ports in endpointkit, against a fake Web MIDI.

Runs on the MicroPython WebAssembly build under node (``wasm_node_run.mjs``),
where ``js`` is the real FFI and the fake ``navigator.requestMIDIAccess`` is
JavaScript, so promises settle between the checks' awaits as they do on a
page. Each check is a coroutine taking an ``Air``, as the runner expects.
"""

import sys

try:
    _here = __file__
except NameError:  # pragma: no cover
    _here = sys.argv[0]
_dir = _here.rsplit("/", 1)[0] if "/" in _here else "."
sys.path.insert(0, _dir + "/../packages/endpointkit")
sys.path.insert(0, _dir + "/../packages/midiports")

import asyncio

import js

import endpointkit
from midiports import endpoints, webmidi

TESTS = []


class Air:
    """Nothing: these checks need no radio."""


class Failed(Exception):
    pass


def check(fn):
    TESTS.append(fn)
    return fn


def expect(cond, message="expectation failed"):
    if not cond:
        raise Failed(message)


# A Web MIDI stand-in: two ports a direction, a permission, and an answer.
_FAKE = """(permission, answer, present, ua, outputs) => {
    class Port {
        constructor(type, id, name) {
            Object.assign(this, {type, id, name, state: 'connected', sent: [], opened: 0});
            this.heard = {};
        }
        addEventListener(type, fn) { (this.heard[type] ||= new Set()).add(fn); }
        removeEventListener(type, fn) { this.heard[type]?.delete(fn); }
        open() { this.opened++; return Promise.resolve(this); }
        send(data) { this.sent.push(Array.from(data)); }
        fire(bytes, ms) { for (const fn of this.heard.midimessage || []) fn({data: new Uint8Array(bytes), timeStamp: ms}); }
    }
    const access = {
        inputs: new Map(), outputs: new Map(), heard: {},
        addEventListener(type, fn) { (this.heard[type] ||= new Set()).add(fn); },
        removeEventListener(type, fn) { this.heard[type]?.delete(fn); },
    };
    const fake = {access, asked: 0};
    const status = {state: permission, onchange: null};
    fake.grant = () => { status.state = 'granted'; if (status.onchange) status.onchange(); };
    fake.plug = (type, id, name) => {
        const map = type === 'input' ? access.inputs : access.outputs;
        let port = map.get(id);
        if (!port) { port = new Port(type, id, name); map.set(id, port); }
        port.state = 'connected';
        for (const fn of access.heard.statechange || []) fn({port});
        return port;
    };
    fake.unplug = (type, id) => {
        const port = (type === 'input' ? access.inputs : access.outputs).get(id);
        port.state = 'disconnected';
        for (const fn of access.heard.statechange || []) fn({port});
    };
    fake.sent = (id) => JSON.stringify(access.outputs.get(id).sent);
    fake.plug('input', 'i1', 'Keys');
    fake.plug('input', 'i2', 'Pads');
    if (outputs) { fake.plug('output', 'o1', 'Synth'); fake.plug('output', 'o2', 'Loopback'); }
    const nav = present ? {
        requestMIDIAccess: () => {
            fake.asked++;
            return answer === 'yes' ? Promise.resolve(access) : Promise.reject(new Error(answer === 'no' ? 'Permission denied' : answer));
        },
        permissions: {query: () => Promise.resolve(status)},
        userAgent: ua,
    } : {userAgent: ua};
    Object.defineProperty(globalThis, 'navigator', {value: nav, configurable: true, writable: true});
    return fake;
}"""


def fresh(permission="prompt", answer="yes", present=True, ua="", outputs=True):
    """A new fake page and a new registry with the page's MIDI registered."""
    fake = js.eval(_FAKE)(permission, answer, present, ua, outputs)
    webmidi._access.clear()
    endpoints._providers.clear()
    reg = endpointkit.Registry()
    ins, outs = endpoints.register(reg)
    return fake, reg, ins, outs


async def settle(reg, rounds=5):
    for _ in range(rounds):
        await asyncio.sleep(0.01)
        reg.poll()


def mine(reg, kind):
    """Web MIDI's endpoints of *kind*: the tabs and Bluetooth have their own checks."""
    return [ep for ep in reg.endpoints(kind) if ep.id.startswith("webmidi-")]


def labels(reg, kind):
    return [(ep.label, ep.state) for ep in mine(reg, kind)]


@check
async def no_web_midi_says_so(air):
    fake, reg, ins, outs = fresh(present=False)
    await settle(reg)
    for kind in ("midi.in", "midi.out"):
        eps = mine(reg, kind)
        expect(len(eps) == 1, "%s lists %r" % (kind, eps))
        expect(eps[0].state == endpointkit.UNAVAILABLE, "%s is %s" % (kind, eps[0].state))
        expect(eps[0].caps.get("why").startswith("This browser has no Web MIDI. Use Chrome, Edge or Firefox"), "why %r" % eps[0].caps.get("why"))
    reg.select("midi.in", "webmidi-midi-in:allow")
    expect(reg.find("webmidi-midi-in:allow").error, "choosing it is refused")


@check
async def asks_only_when_tapped(air):
    fake, reg, ins, outs = fresh(permission="prompt")
    await settle(reg)
    expect(fake.asked == 0, "the browser was asked before anyone tapped")
    allow = mine(reg, "midi.in")
    expect(len(allow) == 1 and allow[0].state == endpointkit.NEEDS_PAIRING, "before: %r" % allow)
    expect(allow[0].caps.get("grant") is True, "it's a browser grant")
    reg.pair(allow[0].id)
    await settle(reg)
    expect(fake.asked == 1, "asked %d times" % fake.asked)
    expect(labels(reg, "midi.in") == [("Keys", "available"), ("Pads", "available")], "in: %r" % labels(reg, "midi.in"))
    expect(labels(reg, "midi.out") == [("Synth", "available"), ("Loopback", "available")], "out: %r" % labels(reg, "midi.out"))


@check
async def allowed_before_lists_at_once(air):
    fake, reg, ins, outs = fresh(permission="granted")
    await settle(reg)
    expect(fake.asked == 1, "asked %d times" % fake.asked)
    expect([l for l, _ in labels(reg, "midi.in")] == ["Keys", "Pads"], "in: %r" % labels(reg, "midi.in"))


@check
async def allowed_elsewhere_lists_at_once(air):
    fake, reg, ins, outs = fresh(permission="prompt")
    await settle(reg)
    expect(fake.asked == 0, "asked before anything allowed it")
    fake.grant()  # another request on the page, or the site settings
    await settle(reg)
    expect([l for l, _ in labels(reg, "midi.out")] == ["Synth", "Loopback"], "out: %r" % labels(reg, "midi.out"))


@check
async def refused_says_why(air):
    fake, reg, ins, outs = fresh(answer="no")
    await settle(reg)
    reg.pair("webmidi-midi-out:allow")
    await settle(reg)
    ep = reg.find("webmidi-midi-out:allow")
    expect(ep is not None and ep.state == endpointkit.UNAVAILABLE, "after no: %r" % ep)
    expect("denied" in ep.caps.get("why", ""), "why %r" % ep.caps.get("why"))


@check
async def chosen_input_reads_with_stamps(air):
    fake, reg, ins, outs = fresh(permission="granted")
    await settle(reg)
    reg.select("midi.in", "webmidi-midi-in:Pads")
    merged = endpoints.merged_in()
    expect(reg.find("webmidi-midi-in:Pads").state == endpointkit.CONNECTED, "Pads connected")
    fake.access.inputs.get("i1").fire([0x90, 60, 100], 1.0)  # Keys isn't chosen
    fake.access.inputs.get("i2").fire([0x90, 64, 90], 2.5)
    fake.access.inputs.get("i2").fire([0x80, 64, 0], 3.0)
    got = merged.read()
    expect(got == b"\x90\x40\x5a\x80\x40\x00", "read %r" % (got,))
    expect(merged.take_timestamp() == 2500, "first stamp")
    expect(merged.take_timestamp() == 3000, "second stamp")
    expect(fake.access.inputs.get("i2").opened >= 1, "the port was opened")


@check
async def replugged_input_is_read_again(air):
    fake, reg, ins, outs = fresh(permission="granted")
    await settle(reg)
    reg.select("midi.in", "webmidi-midi-in:Keys")
    merged = endpoints.merged_in()
    fake.unplug("input", "i1")
    await settle(reg)
    expect(reg.find("webmidi-midi-in:Keys") is None, "gone while unplugged")
    expect(reg.chosen("midi.in") == ["webmidi-midi-in:Keys"], "still chosen")
    fake.plug("input", "i1", "Keys")
    await settle(reg)
    fake.access.inputs.get("i1").fire([0xB0, 7, 127], 9.0)
    expect(merged.read() == b"\xb0\x07\x7f", "read after the replug")


@check
async def chosen_outputs_hear_whole_messages(air):
    fake, reg, ins, outs = fresh(permission="granted")
    await settle(reg)
    reg.select("midi.out", ["webmidi-midi-out:Synth", "webmidi-midi-out:Loopback"])
    out = endpoints.fan_out()
    out.write(b"\x90\x3c")  # half a note: held
    expect(fake.sent("o1") == "[]", "half a message went out")
    out.write(b"\x64")
    expect(fake.sent("o1") == "[[144,60,100]]", "Synth got %s" % fake.sent("o1"))
    expect(fake.sent("o2") == "[[144,60,100]]", "Loopback got %s" % fake.sent("o2"))
    reg.select("midi.out", "webmidi-midi-out:Synth")
    out.write(b"\x80\x3c\x00")
    expect(fake.sent("o2") == "[[144,60,100]]", "a port let go still hears")


MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Safari/605.1.15"
LINUX = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36"
WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Edg/130.0"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1"


@check
async def hosts_are_told_apart(air):
    for ua, want in ((MAC, "mac"), (LINUX, "linux"), (WINDOWS, "windows"), (IPHONE, "ios"), ("", "other")):
        fresh(ua=ua)
        expect(webmidi.host() == want, "%r is %r" % (ua, webmidi.host()))


@check
async def the_computers_synth_is_the_board_synth(air):
    for name in ("General MIDI Synth", "Microsoft GS Wavetable Synth", "FLUID Synth (1234)", "Synth input port (1234:0)", "TiMidity port 0"):
        expect(webmidi.synth_name(name), "%s should be recognised" % name)
    expect(not webmidi.synth_name("Midi Through"), "Midi Through is no synth")
    fake, reg, ins, outs = fresh(permission="granted")
    fake.plug("output", "o3", "General MIDI Synth")
    await settle(reg)
    got = labels(reg, "midi.out")
    expect(got[0] == ("Board synth (General MIDI Synth)", "available"), "out: %r" % got)
    expect([l for l, _ in got[1:]] == ["Synth", "Loopback"], "the rest follow: %r" % got)
    expect(mine(reg, "midi.out")[0].caps.get("synth") is True, "marked as a synth")
    reg.select("midi.out", mine(reg, "midi.out")[0].id)
    endpoints.fan_out().write(b"\x90\x3c\x64")
    expect(fake.sent("o3") == "[[144,60,100]]", "the synth got %s" % fake.sent("o3"))


@check
async def no_outputs_says_how_to_add_one(air):
    want = (
        (MAC, "IAC bus", "softsynth"),
        (LINUX, "FluidSynth", "SoundFont"),
        (WINDOWS, "General MIDI Synth", "loopMIDI"),
    )
    for ua, first, second in want:
        fake, reg, ins, outs = fresh(permission="granted", ua=ua, outputs=False)
        await settle(reg)
        eps = mine(reg, "midi.out")
        expect(len(eps) == 1 and eps[0].state == endpointkit.UNAVAILABLE, "out: %r" % labels(reg, "midi.out"))
        text = eps[0].caps.get("why")
        expect(first in text and second in text, "%r says %r" % (ua, text))
        reg.select("midi.out", eps[0].id)
        expect(eps[0].error, "choosing it is refused")
        fake.plug("output", "o9", "FLUID Synth (7)")  # the synth is started
        await settle(reg)
        got = labels(reg, "midi.out")
        expect(got == [("Board synth (FLUID Synth (7))", "available")], "after: %r" % got)


@check
async def safari_is_told_to_use_another_browser(air):
    for ua, words in ((MAC, ("Chrome, Edge or Firefox", "IAC bus")), (IPHONE, ("iPhone", "computer"))):
        fake, reg, ins, outs = fresh(present=False, ua=ua)
        await settle(reg)
        text = mine(reg, "midi.out")[0].caps.get("why")
        for w in words:
            expect(w in text, "%r should say %r: %r" % (ua, w, text))


@check
async def only_midi_through_still_says_how_to_add_a_synth(air):
    fake, reg, ins, outs = fresh(permission="granted", ua=LINUX, outputs=False)
    fake.plug("output", "t1", "Midi Through:Midi Through Port-0 14:0")
    await settle(reg)
    got = labels(reg, "midi.out")
    expect(len(got) == 2 and got[0][1] == "available", "out: %r" % got)
    expect(got[1] == ("No MIDI output", "unavailable"), "out: %r" % got)
    expect("FluidSynth" in mine(reg, "midi.out")[1].caps["why"], "says how")
    fake.plug("output", "f1", "FLUID Synth (99):Synth input port (99:0) 128:0")
    await settle(reg)
    expect(len(mine(reg, "midi.out")) == 2 and mine(reg, "midi.out")[0].caps.get("synth"), "the synth takes its place: %r" % labels(reg, "midi.out"))


@check
async def a_browser_that_cannot_reach_midi_says_what_to_load(air):
    fake, reg, ins, outs = fresh(answer="Platform dependent initialization failed.", ua=LINUX)
    await settle(reg)
    reg.pair("webmidi-midi-out:allow")
    await settle(reg)
    why = reg.find("webmidi-midi-out:allow").caps.get("why")
    expect("snd-seq" in why and "FluidSynth" in why, "why %r" % why)
