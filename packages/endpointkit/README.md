# endpointkit

One list of everything a device can connect to, by kind, and one choice per
kind for the whole device: where audio goes, which MIDI ports are in, which
network carries traffic, which camera, which cast target. It runs on
MicroPython and desktop Python and draws nothing, so a script can list and
pick, and a picker on screen can sit on top.

```python
import endpointkit
from endpointkit.fake import FakeProvider

endpointkit.register(FakeProvider("audio.out", "i2s", [("0", "Headphone jack")], ("i2s.0",)))
speaker = FakeProvider("audio.out", "a2dp", [("spk", "Speaker")], ("radio.bt",), delay=2)
endpointkit.register(speaker)

endpointkit.subscribe("audio.out", lambda event, kind: print(event, kind))
endpointkit.select("audio.out", "a2dp:spk")  # chosen now, used when found

while not endpointkit.selected("audio.out"):
    endpointkit.poll()  # call this from a timer in a real program

for ep in endpointkit.endpoints("audio.out"):
    print(ep.id, ep.label, ep.state)
print("playing on", speaker.started)
```

prints

```text
selection audio.out
endpoints audio.out
selection audio.out
i2s:0 Headphone jack available
a2dp:spk Speaker available
playing on ['spk']
```

`FakeProvider` stands in for a transport with no hardware behind it. A real
transport is a `Provider` subclass in the library that owns it: it says which
kind it provides, which shared resources it takes (a radio, the USB port, an
I2S bus), what it finds, and how to start and stop an endpoint.

On a computer, these register the real ones:

| Kind | Register with |
|---|---|
| `audio.out`, `audio.in` | `from audiodev import endpoints; endpoints.register()` |
| `midi.in`, `midi.out` | `from midiports import endpoints; endpoints.register()` |
| `cast.target` (Rokus) | `from castdisplay import endpoints; endpoints.register()` |
| `keys`, `pointer`, `gamepad` | `from displaydev import endpoints; endpoints.register()` |
| `net` (reported, never changed) | `import hostnet; hostnet.register()` |
| `camera` (CPython, with ffmpeg) | `import hostcamera; hostcamera.register()`; `hostcamera.open_camera(hostcamera.device()).take()` is a JPEG |

On a board with Wi-Fi, `from endpointkit.providers import wifi; wifi.register()` lists the
networks in range under `net`, and a picker joins them, asking for a new
network's password ([Wi-Fi guide](../../docs/guides/wifi.md#join-from-a-picker)).
On one with an Ethernet port too, `from endpointkit.providers import eth; eth.register()` adds it
as `eth:0`, and choosing it moves the board's traffic there with Wi-Fi left up
([Ethernet and back](../../docs/guides/wifi.md#move-traffic-to-ethernet-and-back)).
On a board, `from audiodev import endpoints; endpoints.route(board_peripherals)`
lists the board's own sound output under `audio.out` and makes its
`audio_out` play wherever `audio.out` is chosen: a USB speaker that
`usbdev.host.endpoints` lists, or Bluetooth headphones or a speaker that
`audiodev.bt_audio.register()` finds on firmware with btclassic. Until a
chosen one is connected, the board's own output plays. A speaker chosen
before a restart connects again without a scan, while the board is still
paired with it.
A phone playing to the board is listed too, under `media` ("Now playing"),
labelled with its track: `bt_audio.open_remote(endpointkit.selected("media")[0])`
plays, pauses and skips it, reads the track, and sets its volume.
On a board with Bluetooth, `from endpointkit.providers import bthid; bthid.register()` lists Bluetooth
keyboards, mice and gamepads under `keys`, `pointer` and `gamepad`, to pair
from a picker and read with `endpointkit.providers.bthid.read` and `endpointkit.providers.bthid.pad`
([Bluetooth keyboards, mice and gamepads](../../docs/guides/bluetooth-input.md)).
Boards that each run `from endpointkit.providers import espnow; espnow.register()` find one
another over ESP-NOW under a new kind, `espnow.peer`, and
`endpointkit.providers.espnow.send` and `endpointkit.providers.espnow.recv` talk to the ones chosen
([endpointkit.providers.espnow](../../packages/endpointkit/endpointkit/providers/espnow.py)).
On firmware with the `openthread` module, `from endpointkit.providers import thread;
thread.register()` lists Thread networks under `thread.net`: one board
forms a network with `endpointkit.providers.thread.form("name")`, and the others join it from
a picker with its dataset or network key ([endpointkit.providers.thread](../../packages/endpointkit/endpointkit/providers/thread.py)).

On a board with a LoRa radio in its board config, `from endpointkit.providers import lora;
lora.register()` lists it under `lora.radio`; `endpointkit.providers.lora.open_radio(915.0)`
powers it at the frequency you name and sends and hears packets
([endpointkit.providers.lora](../../packages/endpointkit/endpointkit/providers/lora.py)). `from medialink import endpoints;
endpoints.register()` lists the medialink peers on the network under `audio.out`,
`audio.in` and `camera`, to talk to, listen to and watch from a picker
([medialink](../../docs/guides/medialink.md#choose-a-peer-from-a-picker)).

A phone sharing its connection over the USB host port is listed under `net`
as "<phone> (USB tethering)", and choosing it moves the board's traffic there
(`usbdev.host.endpoints`, with `usbdev-host-net`). On a Pico W or Pico 2 W,
`from endpointkit.providers import bt; bt.register()` lists each paired phone's Bluetooth
tethering under `net` the same way.

When the board is the device, plugged into a computer or paired with one,
the endpoint is the computer at the other end, and the kind says what flows,
seen from the board. What the board's programs read or play keeps its usual
kind: MIDI from the computer is `midi.in`. What the board offers itself as
gets `.out`, since the plain kind is what the board reads: `keys.out`,
`pointer.out` and `gamepad.out` ("Keyboard to", "Mouse to", "Gamepad to"),
`storage.out`, `net.out`, `camera.out` and `soundcard.out`. Their providers are named
`<transport>-device-<kind>`, as `usb-device-keys-out`, so they never meet a
host-side `usb-keys` ([endpointkit.device](endpointkit/device.py)).
`from usbdev.device import endpoints; endpoints.register()` lists what the board
can be over USB, and `from endpointkit.providers import btdevice; btdevice.register()` its Bluetooth
keyboard, mouse and gamepad. With Classic Bluetooth, you can choose the
keyboard and mouse together. They share one device that also sends media keys.

The kinds are `audio.out`, `audio.in`, `midi.in`, `midi.out`, `net`,
`cast.target`, `camera`, `gamepad`, `keys`, `pointer`, `lora.radio` and `assistant` (the
chat server an assistant app talks to). `add_kind("storage", MANY,
"Storage", "sd_card")` adds another, with what a person calls it and its
Material Symbols icon, so a picker shows it like the built-in ones;
`title(kind)` and `icon(kind)` read them back. Each kind also has a
`group(kind)`, where a person finds it: Connections' `GROUPS` ("Sound",
"MIDI", "Screens", "Links"), or `SETTINGS` for what the device keeps set up
(the network, paired keyboards, storage, the board as a keyboard to a
computer). `add_kind` takes one as its fifth argument, and `grouped("Sound")`
lists a group's kinds. A choice that would stop something using the same resource raises
`Conflict` naming what it stops, so you can ask first and pass
`confirm=True`. When two endpoints in one choice need the same resource, as
two Bluetooth speakers do, the later one replaces the earlier. An endpoint
in the `NEEDS_PAIRING` state (a Wi-Fi network not yet joined, a Bluetooth device) says in `asks` whether pairing wants a
`PASSWORD` or a `PIN`, and `pair("wlan:cafe", "its password")` hands that to
its provider, which keeps it; `select` it after. A program can `pin` a kind
for itself while it runs. Set a
file with `set_store` and choices survive a restart.

Plug and play is on by default for `audio.out`, `audio.in`, `midi.in`,
`gamepad`, `keys` and `pointer`. Use `registry.auto(kind)` to read the
switch and `registry.set_auto(kind, on)` to save it. To turn every kind off
on a board, set `PLUG_AND_PLAY = 0` in `settings.toml` before starting it.

When a new device can be used, its audio output goes to the front of the
choice and its MIDI input joins the other inputs. A microphone replaces the
current input unless the board is chosen as a Bluetooth speaker.
Pins still take priority. Bluetooth audio is eligible once the device is
bonded and connected. An endpoint that would conflict with a choice waits
for an explicit pick.
Gamepads, keyboards and pointers keep their input rules.
The registry leaves their choices alone.

The first scan can promote a device already plugged in at startup if the
kind has no saved choice. A saved choice keeps its order on the first scan,
even if it leaves out a plugged-in device. Choosing no endpoint explicitly
also survives the restart. Losing a choice to a resource conflict or a
provider's retention rules leaves that kind available for auto-choice at
startup. A later arrival can still be chosen automatically. Unplugging leaves
the choice saved. Output falls through to the next connected choice or to
built-in audio. Input falls back to built-in audio until the chosen microphone
returns.

Subscribe to `AUTO` to hear when the registry makes an automatic choice.
`registry.last_auto(kind)` gives you the new endpoint ID and the previous
list of IDs, or None if there is no automatic choice to undo. Undo with
`registry.select(kind, previous_ids)`. Selecting another output, turning off a device's service, or using Undo can
leave out a present endpoint that plug and play would otherwise pick. The
store remembers one such endpoint per kind across restarts. It becomes
eligible again when you choose it yourself or the registry sees it unplugged.

Use the same registry to save preferences for a device by its stable id.
Call `registry.set_device_setting(device_id, key, value)` with a JSON
value, then read it with `registry.device_setting(device_id, key, default)`.
Pass `None` as the value to clear the setting. You can read a saved setting as
soon as the store loads, before the device is discovered.

Use `with endpointkit.batch():` (or `with registry.batch():`) to make several
choices together. The outermost block applies the final choices, then calls
each provider's `settled()` once so shared work can finish before subscribers
hear about the changes. Choices made before an exception still take effect
when the block exits.

`SERVICES` maps names like "Audio" and "Keyboard" to tuples of endpoint kinds
for each role. `USE` means using a service on a peer, and `OFFER` means
providing a service to it. Call `service_of(kind)` to look up the name, or
get `None` for a kind outside the table. These names are also on `Registry`.
Use `"Screen"` with `USE` to enable a `cast.target` on a device.

Providers can declare a `transport` such as `"usb"`, a `role` of `USE` or
`OFFER`, and `pairs = True` if they can discover peers for pairing. The
transport and role start as `None`, and `pairs` starts as `False`.

Call `devices(transport=None)` to list devices, or pass a transport such
as `"bt"` to filter the list. An endpoint contributes when its provider declares
a transport and it has a shared `Endpoint.device` id such as `"bt:AABBCC"`.
A `Device` has `id`, `name`, `transport`, `state` and `services`. Its name
comes from the first matching endpoint. Its state is the first present out of
`CONNECTED`, `AVAILABLE`, `NEEDS_PAIRING` and `UNAVAILABLE`.

Call `find_device(id)` for one device or `None`, and `services(device_id)` for
its services or an empty list. A `Service` has `key`, `role`, `kind`,
`endpoint`, `enabled` and `state`. Each endpoint with a mapped kind and
role contributes one service. `Service.enabled` reflects the endpoint's saved tick.

Pass `include_saved=True` to `devices` or `find_device` to include absent
devices that have an enabled endpoint, a device setting or a name you set.
Each absent row has state `UNAVAILABLE` and an empty service list. It uses your
saved name, the last observed name or the device ID, in that order. When no
transport has been observed, the transport comes from the ID prefix. Clearing
the last tick, setting or name removes the absent row at the next save.

Call `enable(device_id, service, role)` to turn on a service, using a name
from `SERVICES` such as `"Audio"` and a role of `USE` or `OFFER`. It chooses
the endpoint for a `MANY` kind or when a `ONE` kind has no choice yet. A
second endpoint for a `ONE` kind can be enabled and chosen later. Pass
`on=False` to turn the service off and remove its endpoint from the choice.
Handle `Conflict` and pass `confirm=True` as with `select`.

Read enabled endpoint IDs with `enabled(kind)`. Calling `select` enables
its choices. Clearing a choice leaves it enabled, and a temporary pin
leaves the saved lists alone. Call `forget(device_id)` to clear a live or
absent device's saved name, settings, ticks and choices in one save. For each
live endpoint, the registry calls `Provider.forget(local_id)`. Providers can
override that hook to remove a pairing. An unknown device raises `ValueError`.
These functions are also on `Registry`.

Call `registry.discover(True)` to start discovery on providers with
`pairs = True` and `registry.discover(False)` to stop it. Providers implement
`Provider.discover(on)` and report peers through the usual endpoint updates.
Call `poll()` and look for devices in state `NEEDS_PAIRING`, each tagged
with its provider's transport. Call `registry.pair_device(id, secret=None)`
with the device ID and the PIN or password its pairing endpoint asks for.
Pairing sends `DEVICES` and leaves services off so you can enable them
individually. An unknown device or a device that doesn't need pairing raises
`ValueError`.

The JSON store has `auto` and `enabled` maps beside `selection`, all keyed by kind.
When there are declined endpoints, a `declined` map holds their IDs by kind.
Older stores enable their saved choices when loaded. The provider's
retention rules apply to both maps in a file store. A choice keeps its
selection entry even when none of its IDs can be saved.

Pass a decoded store with `selection`, `enabled`, `auto`, `declined` and `devices` to
`set_store` to restore state from your own storage. It adds the saved
ticks to the current ones, including ticks for absent endpoints. Choices
that conflict are skipped while their saved ticks are kept. Pass
`on_save=save` to receive the full store as a dict on each save, once for
a batch that saves. Preserve the full snapshot when saving it so the registry
can match restored ticks to their devices before discovery. Ticks from older
stores without this association can be listed by device once the provider
reports the device. Importing alone makes no writes, and a dict passed without
a callback keeps the existing writer.

Subscribe to a kind, or pass `None` for all kinds, and watch for `DEVICES`
when a kind's device endpoints, labels, states, ticks or plug-and-play switch
change. Changes to
a saved name or the presence of settings can also send `DEVICES` with kind
`None` to subscribers watching all kinds.

Install on a board with `mip`:

```python
import mip
mip.install("github:PyDevices/omnipython/packages/endpointkit")
```

Run its checks from the repo root with `python packages/endpointkit/tests/run.py`
or `micropython packages/endpointkit/tests/run.py`.

Providers can set `caps["device_name"]` when the device name differs from the
endpoint label, such as when a media endpoint names the current track.
Set `resource_group` to a name when endpoints share a role across peers.
Endpoints that need the same resource conflict unless they belong to the
same group. When `resource_group` is `None`, each endpoint uses its device
as its group.

## Providers

`endpointkit.providers` holds the providers that put a board's real
connections in the list: `wifi`, `eth`, `bt`, `thread`, `espnow`, `lora`,
`endpointkit.providers.btdevice`, `endpointkit.providers.bthid`, `endpointkit.providers.webserial` and `endpointkit.providers.boardserial`. Import one and register
it, for example `from endpointkit.providers import wifi` then
`wifi.register()`. They use OmniPython's library, so install `omnipython`
beside them.

Try listing the board's [serial ports](../../examples/boardserial_simpletest.py),
[LoRa radio](../../examples/lora_simpletest.py) or
[paired phones for tethering](../../examples/bt_simpletest.py).
You can also [scan for Bluetooth input devices](../../examples/bthid_simpletest.py)
or [see which ones the board can act as](../../examples/btdevice_simpletest.py).
