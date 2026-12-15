# hmilink

Any screen as a device's front panel. A device holds the true state of
something (a synth rack, a song) as one JSON document. Any number of front
panels show and change it: the device's own screen, a phone's browser, a
control app. They all speak one small contract, so no two screens disagree
with the sound, and a new panel never means touching the device's code.

On the device, give it a model and a transport, and poll it between audio
blocks, so every edit lands on a block boundary:

```python
import hmilink
from hmilink import tcp

device = hmilink.Device(model)                 # a model: describe, apply, telemetry, command
device.add(tcp.serve(page="index.html"))       # a phone opens http://<ip>/hmi/
while True:
    rack.step()
    pcm.write(block)
    device.poll()
```

The device answers at `/hmi` on the board's web server, port 80, beside
the board's other services ([`omnipython.webserver`](https://github.com/PyDevices/omnipython/blob/main/lib/omnipython/webserver.py)).
`tcp.serve(9000)` gives it a port of its own instead.

On a panel, connect and draw from the document; send ops as the user moves
things:

```python
panel = hmilink.Panel(tcp.connect("192.168.1.42"))
panel.on_op = redraw_one
panel.on_tele = light_leds
while True:
    panel.poll()
    ...
    panel.set("/modules/vco1/params/range", 0.5)
```

The contract is in [`hmilink/__init__.py`](https://github.com/PyDevices/omnipython/blob/main/lib/hmilink/__init__.py)'s docstring: a document changed by
JSON Patch ops with JSON Pointer paths, numbered and echoed to every panel;
lossy telemetry; commands and events; and a self-description that says
what the document holds, never how to lay it out.

Every panel ends up with the device's order. A panel that gets an op out of
order, or whose early edit to a list (or to an item in one, by index) crossed
another panel's, asks for the whole document again rather than guess
(`panel.stats["resyncs"]`).

[`examples/hmilink_simpletest.py`](https://github.com/PyDevices/omnipython/blob/main/examples/hmilink_simpletest.py) runs a device and two panels in one program.
[`hmilink_device_simpletest.py`](https://github.com/PyDevices/omnipython/blob/main/examples/hmilink_device_simpletest.py) and
[`hmilink_panel_simpletest.py`](https://github.com/PyDevices/omnipython/blob/main/examples/hmilink_panel_simpletest.py) are the
same over Wi-Fi, one on each board, and the device serves a browser a slider.

Transports are swappable and neither side knows which carries it:

| Transport | Device | Panel |
|---|---|---|
| Wi-Fi, TCP (one frame per line) | `tcp.serve()` | `tcp.connect(host)` |
| Wi-Fi, a browser (the page at `/hmi/`, WebSocket at `/hmi/ws`) | `tcp.serve(page=...)` | the page |
| In-process (the device's own screen; tests) | `local.serve()` | `local.connect(listener)` |
| A UART or USB CDC | `stream.link(uart)` | `stream.link(uart)` |
| Bluetooth LE, the Nordic UART service | `ble.serve("rack")` | `ble.connect("rack")` |
| A web page, over WebSerial or Web Bluetooth | `stream.link(web.stream(port))` | `stream.link(web.stream(port))`, or `Link` in JavaScript |
| Wi-Fi, OSC over UDP (a phone's OSC controller app, TouchOSC) | `osc.serve(8000)` | the app |

Over Bluetooth, the board advertises and a laptop, a phone's browser or
another board connects. When a laptop or a browser holds the document and a
board is its panel, the board advertises with `ble.advertise("desk")` and
the laptop's device adds `ble.connect("desk")`. OmniPython firmware with
Bluetooth includes `bledev`. On stock firmware, install it before importing
`hmilink.ble`.

```python
import omip

omip.install("bledev")
```

On desktop Python, run `pip install "omnipython[ble]"`. Each `poll()` runs the
Bluetooth tasks, so a program with no event loop needs nothing more. If you
use an event loop, give it time between polls.
[`hmilink/ble.py`](https://github.com/PyDevices/omnipython/blob/main/lib/hmilink/ble.py)'s docstring has the rest.

On a web page, [`hmilink/hmilink.js`](https://github.com/PyDevices/omnipython/blob/main/lib/hmilink/hmilink.js) opens a board through
WebSerial or Web Bluetooth from a click. A page written in JavaScript speaks
hmilink with its `Link`. Python running in the page (MicroPython's
WebAssembly build, or Pyodide) wraps the port with `hmilink.web.stream()`
and runs a device or a panel over `stream.link()`, as
[`hmilink/web.py`](https://github.com/PyDevices/omnipython/blob/main/lib/hmilink/web.py) shows.

Announce the device and a panel finds it without its address.
`tcp.serve(page="index.html", announce=True)` announces the board's
name over mDNS and SSDP, so a phone opens `http://<name>.local/hmi/`, an mDNS
browser app lists the page, and so does the Network folder in Windows' File
Explorer. On a panel, `tcp.find()` returns `(name, (ip, port))` for each
device it hears, and `tcp.find("kitchen")` just that one. It uses each of the
`mdns` module (built into CircuitPython and OmniPython firmware, and brought
to a computer by `omnipython-desktop`) and OmniPython's `omnipython.ssdp` that the device
has. CircuitPython finds over SSDP but can't announce over it.

With OSC, the controller app needs no code from you. Point it at the
board's address and port 8000, and each control's message becomes an op on
the path it names: a fader that sends `/synth/cutoff 0.5` sets the
document's `/synth/cutoff`. An app with fixed addresses maps them with
`osc.serve(8000, routes={"/1/fader1": "/synth/cutoff"})`. The board sends
every change back, so a fader moved on another panel moves on the phone
too. [`hmilink/osc.py`](https://github.com/PyDevices/omnipython/blob/main/lib/hmilink/osc.py)'s docstring has the rest.

To let the person turn OSC on from Connections, in whichever app is open,
register it as an endpointkit kind with `hmilink.endpoints.register()`.
Connections then lists "OSC on port 8000" under MIDI, and choosing it
opens the port and says the address to send to. An app hands its device
over with `stop = endpoints.serve(device)` and calls `stop()` when it
closes; the port stays open between apps, and the newest one gets what
arrives. [`hmilink/endpoints.py`](https://github.com/PyDevices/omnipython/blob/main/lib/hmilink/endpoints.py)'s docstring has the rest.

Use it on a network you trust. hmilink has no encryption and no passwords, so
anyone who can reach the device's port can read its document and change it.
Keep it off public and guest Wi-Fi, and don't forward its port to the internet.

Runs on MicroPython, CircuitPython and CPython, with no threads, and no
asyncio except under the Bluetooth transport. [`tests/hmilink_checks.py`](https://github.com/PyDevices/omnipython/blob/main/tests/hmilink_checks.py) runs on all three (CircuitPython has no
sockets on the desktop, so the TCP checks are skipped there).

This is a preview: it isn't released yet, and the names may still change.
