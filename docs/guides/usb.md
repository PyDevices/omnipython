# USB, both ways round

A board can be what a computer plugs into, or what a keyboard, drive, MIDI
controller, speaker or camera plugs into. Each role is a package here, one
directory each, installed with `omip`:

| Package | Import | What it gives you |
|---|---|---|
| [`usb-core`](https://github.com/PyDevices/omnipython/tree/main/packages/usb/usb-core) | `usb.core`, `usb.util`, `usb_host` | Talk to USB devices from the board's host port, in PyUSB's and CircuitPython's shape |
| [`usbdev-host-msc`](https://github.com/PyDevices/omnipython/tree/main/packages/usb/usbdev-host-msc) | `usbdev.host.msc` | Mount a flash drive |
| [`usbdev-host-hid`](https://github.com/PyDevices/omnipython/tree/main/packages/usb/usbdev-host-hid) | `usbdev.host.hid` | Read a keyboard or mouse: keys, buttons and movement named the way `adafruit_hid` names them. `usbdev.host.hid_generic` reads a gamepad or joystick |
| [`usbdev-host-cdc`](https://github.com/PyDevices/omnipython/tree/main/packages/usb/usbdev-host-cdc) | `usbdev.host.cdc` | A USB serial device: a CDC-ACM port, or a CH340, CP210x, FTDI or PL2303 adapter |
| [`usbdev-host-audio`](https://github.com/PyDevices/omnipython/tree/main/packages/usb/usbdev-host-audio) | `usbdev.host.audio` | Play to a USB speaker, record from a USB microphone |
| [`usbdev-host-video`](https://github.com/PyDevices/omnipython/tree/main/packages/usb/usbdev-host-video) | `usbdev.host.video` | Frames from a USB webcam |
| [`usbdev-host-mtp`](https://github.com/PyDevices/omnipython/tree/main/packages/usb/usbdev-host-mtp) | `usbdev.host.mtp` | Photos and files off a phone or a camera, over MTP |
| [`usbdev-host-dfu`](https://github.com/PyDevices/omnipython/tree/main/packages/usb/usbdev-host-dfu) | `usbdev.host.dfu` | Read the flash of a board sitting in its DFU bootloader |
| [`usbdev-host-net`](https://github.com/PyDevices/omnipython/tree/main/packages/usb/usbdev-host-net) | `usbdev.host.net` | The internet through a phone's USB tethering |
| [`usbdev-device-audio`](https://github.com/PyDevices/omnipython/tree/main/packages/usb/usbdev-device-audio) | `usbdev.device.audio` | The board as a USB sound card, a microphone, or both as a headset |
| [`usbdev-device-video`](https://github.com/PyDevices/omnipython/tree/main/packages/usb/usbdev-device-video) | `usbdev.device.video` | The board as a USB webcam, YUY2 or MJPEG |
| [`usbdev-device-mtp`](https://github.com/PyDevices/omnipython/tree/main/packages/usb/usbdev-device-mtp) | `usbdev.device.mtp` | The board's files on the computer, while the board keeps using them |
| [`usbdev-device-msc`](https://github.com/PyDevices/omnipython/tree/main/packages/usb/usbdev-device-msc) | `usbdev.device.msc` | The board as a USB drive, from any block device |
| [`usbdev-device-net`](https://github.com/PyDevices/omnipython/tree/main/packages/usb/usbdev-device-net) | `usbdev.device.net` | A network link to the computer over the cable, with no Wi-Fi |

CircuitPython's `usb_hid`, so `adafruit_hid` types and moves the mouse, is
[`usb_hid`](https://github.com/PyDevices/omnipython/blob/main/lib/usb_hid.py), which comes with OmniPython and runs over
micropython-lib's `usb-device-hid`.

MIDI is [`midiports`](https://github.com/PyDevices/omnipython/blob/main/packages/midiports/README.md): `midiports.usb_device` and
`midiports.usb_host`. It installs by name the same way.

Each package is in the OmniPython index under the name in the table, and one
install brings what it builds on with it, including `usb-device` from
micropython-lib for the device packages:

```python
import omip
omip.install("usbdev-host-msc")     # brings usb-core with it
omip.install("usbdev-device-msc")   # brings usb-device with it
```

A board config or your own `manifest.py` can `require("usb-core")` by the same
names. To install whatever is on `main`, fetch the directory from GitHub instead:

```python
omip.install("github:PyDevices/omnipython/packages/usb/usbdev-host-msc")
```

## What your firmware needs

The host packages run on a OmniPython firmware built with
`usbhost`, the C module under `usb.core`, on an ESP32-S2, S3, P4 or S31, or on
the Arduino GIGA R1 Display Shield's USB-A port, where it runs on TinyUSB's
host with no isochronous transfers: a drive, keyboard or MIDI controller works
there, and audio, video and tethering don't. The device packages run on MicroPython's own `machine.USBDevice`; audio and video
also need the OmniPython overlay's streaming endpoints (`USBDevice.Ring`,
`USBDevice.stream()`), which move their packets in C from the USB interrupt.
Both come with omnipython-builds' `build.py`.

Which classes each package drives, which boards run them and what a board
can't do are in two tables: [USB support](../reference/usb-support.md), one section for the host and one for the device.

## Choose the USB device port on a generic ESP32-P4

Use a generic ESP32-P4 MicroPython image from
[OmniPython firmware 2026.12.29.2](https://github.com/PyDevices/omnipython-builds/releases/tag/firmware-2026.12.29.2)
or later with runtime USB routing. The dedicated `WIFI6_DEV_KIT_H2` image
and the `P4X_EYE` image supplied with older firmware use fixed USB routing.
On an ESP32-P4X-EYE running a compatible generic `C6_WIFI` image, the board
config selects high-speed mode.

Check your board's USB wiring before choosing a mode. In your
`board_peripherals.py`, set `USB_DEVICE_MODE` to one of these values.

| Value | Device route |
|---|---|
| `"high"` | High-speed controller |
| `"full"` | Full-speed controller on its default PHY |
| `"full-phy0"` | Full-speed controller routed to GPIO24 and GPIO25 |

Import `board_config` to save the choice, then reset the board. Firmware
reads the saved choice at boot. A custom board config that does its own
peripheral setup can call `boarddev.configure_usb_device(board_peripherals)`
to save it during import.

A board with no saved choice starts in high-speed mode. Omitting
`USB_DEVICE_MODE` leaves any saved choice in place. Set it to `"high"`,
load the config and reset to return to high-speed mode.

## The board as a USB device

```python
import usb.device
from usbdev.device.audio import SpeakerInterface

spk = SpeakerInterface()                         # 48 kHz stereo 16-bit
usb.device.get().init(spk, builtin_driver=True)  # the REPL stays on the cable
```

`init()` re-enumerates the board, because a USB device can't change what it
is in place. Pass `product_str=boarddev.name()` and the computer lists the
board under [its name](board-name.md); `usb_hid.enable()` and
`midiports.usb_device.ports()` do that for you. Put several interfaces in one `init()` to present them together.
A controller has a fixed number of endpoints (the ESP32-S3 drives IN
endpoints 1 to 4, and the REPL's serial port takes two), and `init()` refuses
a set that doesn't fit before anything changes:

```text
ValueError: 2 IN endpoints left (4 on this chip, the REPL's serial port takes 2): NCMInterface needs 2, MIDIInterface needs 1
```

`builtin_driver=False` leaves out the REPL's serial port for that set, which
frees its two endpoints. The REPL stays on the UART and WebREPL, and the next
reset brings the serial port back.

`usb_hid` also has a gamepad and a pointer that says where it is, as a touch
screen does, in the shape of CircuitPython's custom `usb_hid.Device`s:

```python
import struct
import usb_hid
from usb_hid import Device

usb_hid.enable((Device.GAMEPAD, Device.ABSOLUTE_POINTER))
# Buttons 1 and 3, the hat pointing east, X at full left.
Device.GAMEPAD.send_report(struct.pack("<HBbbbb", 0b101, 3, -127, 0, 0, 0))
# X and Y run 0 to 32767 across the screen; this is the middle.
Device.ABSOLUTE_POINTER.send_report(struct.pack("<BHH", 0, 16384, 16384))
```

[`usb_hid_gamepad.py`](https://github.com/PyDevices/omnipython/blob/main/examples/usb_hid_gamepad.py)
and
[`usb_hid_absolute_pointer.py`](https://github.com/PyDevices/omnipython/blob/main/examples/usb_hid_absolute_pointer.py)
run each through its controls. Windows ignores a pointer report that is all
zeros, so ask for 1, 1 where you mean the top-left corner.

`usbdev-device-net` gives the computer a network link to the board over the
cable. The board runs a DHCP server on the link, so the computer gets an
address by itself, and sockets, WebREPL and web servers on the board work over
it as over Wi-Fi:

```python
import usb.device
from usbdev.device.net import NCMInterface

net = NCMInterface()
usb.device.get().init(net, builtin_driver=True)
print(net.nic.ipconfig("addr4"))  # the board's address on the link
```

[`usb_device_net_simpletest.py`](https://github.com/PyDevices/omnipython/blob/main/examples/usb_device_net_simpletest.py)
serves a web page over it. To send more than a page, use asyncio or
non-blocking sockets with `select`: USB is serviced between Python steps, and a
blocking `send` holds it up. On an ESP32-P4, 200 KB took about 30 seconds
through a blocking socket and 2 seconds through a non-blocking one.

`usbdev-device-msc` serves a RAM disk, an SD card or a flash partition: anything
with `readblocks`, `writeblocks` and `ioctl`. When the computer ejects it,
the board can mount it again.

A drive hands the whole card to the computer, so the board can't use it
meanwhile. `usbdev-device-mtp` shares files instead: the board shows up on the
computer as a portable device under its name, like a phone or a camera, with
its flash and, while they're mounted, its SD card and USB drive. The computer
browses, copies, deletes, renames and makes folders, one request at a time,
while the board's programs keep reading and writing the same files:

```python
import usb.device
from usbdev.device.mtp import MTPInterface

mtp = MTPInterface()                   # named after the board
usb.device.get().init(mtp, builtin_driver=True)
```

A file the computer sends arrives under a hidden name and takes its own name
once it's whole, so a program never opens half of it. When a program adds,
removes or grows a file in a folder the computer is showing, call
`mtp.refresh()` and the computer's window follows. Listing a folder on
flash takes a while, so `mtp.refresh(50)` spends about 50 ms and carries on
from there on the next call, the folder the computer listed last first; the
picker below does that once a second. Copies run in USB callbacks a few kilobytes at a
time: a large one slows the board's program a little and doesn't stop it.
On an ESP32-S3 at full speed, a copy from the board runs at about 250 KB/s,
and a copy to it as fast as the board writes its flash, about 40 KB/s.

To let a picker turn these on, register `usbdev.device.endpoints`, from the
`usbdev-device-endpoints` package. The board's keyboard, mouse, gamepad and
network adapter are listed under `keys.out`, `pointer.out`, `gamepad.out` and
`net.out`, each as "Connected USB host". "Share over USB" (`storage.out`)
lists the two ways to share files: "Files, as a portable device" and, on a
board with an SD card, "SD card, as a drive", then "Not shared" to stop.
Choosing one starts the port with every role chosen, so a keyboard and the
shared files run together:

```python
import endpointkit
from usbdev.device import endpoints

endpoints.register()
endpointkit.select("storage.out", "usb-device-storage-out:files")  # the board's files
endpointkit.select("storage.out", "usb-device-storage-out:0")      # or the SD card, as a drive
endpointkit.select("storage.out", "usb-device-storage-out:off")    # stop sharing
```

Call `endpointkit.find_device("usb:local")` to get the board's **USB port**
and the roles it offers. Each role keeps its own endpoint and selection.

A board whose config has an `audio_out` or a `pcm_in` is also listed under
`soundcard.out`: "Speaker", "Microphone", or "Headset" for both as one
device, the way a call app on the computer expects them. One is on at a time,
and the computer's volume and mute set the board's volume and its
microphone's gain.

The webcam and sound card use [background tasks](background-tasks.md) from
`multimer`, installed with `usbdev-device-endpoints` from the OmniPython
package index. The webcam checks for frames with the camera's shortest timeout.
A program that never waits gets as much of the processor as the webcam does, so
the webcam slows while it runs: on an ESP32-P4, from 25 frames a second to
about 17 at 640x480. A wait in `multimer.sleep_ms()` or at the prompt brings it
back to 25.
The sound card uses the microphone's async read when available. A microphone
with a blocking read can hold up the prompt and other tasks until it returns.

Use `with endpointkit.batch():` to reconnect USB once with all chosen roles,
keeping serial. USB roles start off by default. Once you configure the
endpointkit store, set `endpoints.port.keep_on_start = True` to save the
switch and your active roles, including USB MIDI, across restarts. Set it to
`False` to clear the saved USB roles. The card as a drive is refused while
the board has it mounted. A program that calls `usb.device.get().init()`
itself takes the port over: the roles the picker chose let go and show as
off, and choosing one again takes the port back.

If your program registers only a MIDI provider on the shared port, call
`endpoints.port.bind_registry(registry)` with the registry the provider uses.
Bind it before registering the provider so it can read the startup setting.
See the [shared port reference](../reference/usb-support.md#device-shared-port-settings).

On an ESP32-S2 or S3 the USB host is the same port, so the board is either a
USB device or a USB host, never both. While a program runs the host there,
choosing a role is refused and says why. While a role is on,
`usb.core.start()` and `find()` raise `USBError` instead of taking the port.
`usb.core.shares_port()` identifies the ESP32-S2 and S3. Some ESP32-P4
boards also use the same controller for both roles. See [starting the USB
host](#the-board-as-a-usb-host).

A microphone is the same stream the other way round. Write 16-bit stereo
frames into `mic.mic`, a ring, at the sample rate, and the computer records
them. A headset is both in one device, and `ring` and `mic` are the two
directions:

```python
from usbdev.device.audio import HeadsetInterface, MicrophoneInterface

mic = MicrophoneInterface()      # the computer records from the board
headset = HeadsetInterface()     # it plays to the board and records from it
```

[`usb_device_audio_simpletest.py`](https://github.com/PyDevices/omnipython/blob/main/examples/usb_device_audio_simpletest.py)
sends a tone, and
[`usb_device_audio_headset.py`](https://github.com/PyDevices/omnipython/blob/main/examples/usb_device_audio_headset.py)
plays back whatever the computer plays. The microphone sends one millisecond of
sound a frame, so keep its ring a few milliseconds ahead and don't let a
garbage collection stall the loop that feeds it: on a board with a big heap one
takes about 20 ms. A speaker or a microphone takes one IN endpoint number and a
headset takes two. The ESP32-S3 and the ESP32-P4 at full speed have IN
endpoints 1 to 4 and the REPL takes two, so a headset fills what's left.

The sound card sizes its packets from the link's speed: 196 bytes a
millisecond at full speed, and at high speed 28 bytes every 125 us for the
speaker and 196 a millisecond for the microphone. A board can't
know which until a computer has configured it, so it starts with the
controller's fastest guess and, if the computer is full speed, rewrites its
endpoints and re-enumerates once, the first time it plays. If you know the
link, say so and skip that step: `SpeakerInterface(high_speed=False)`.
`packet=` sets the packet size in bytes.

The sound card wants TinyUSB 0.19 or later, which re-arms its endpoint in the
USB interrupt. The ESP32-P4, S3 and S2 builds all carry 0.21.

On an ESP32-P4 at high speed, writing to the board's own flash while the sound
card plays costs about 80 ms of audio per 8 KB written: an erase keeps the
cache off for about 35 ms a sector, and the USB interrupt can't run until it
ends ([#451](https://github.com/PyDevices/omnipython-builds/issues/451)).
The ESP32-P4X-EYE's image lets the flash controller pause an erase when the
CPU reads flash, and it loses nothing. On the other P4 boards, keep what you
record in RAM and write it out after the stream stops.

### On CircuitPython

CircuitPython fixes its USB roles before your program starts and changes them
only after a reset, so a tick is a request for the next start. Register
`usbdev.device.cpusb` instead of `endpoints`, and a picker lists the keyboard,
mouse, gamepad and the CIRCUITPY drive under the board's **USB port**:

```python
from usbdev.device import cpusb

cpusb.register()
```

The first time, the ticks are what CircuitPython started with. Each tick you
change writes a marked block into `boot.py` (`usbdev.device.cpboot`) that turns
on exactly the ticked roles at every start, and sets `caps["reset"]` on the
endpoint until the board has reset. The block leaves the serial console alone,
and it keeps every other line of your `boot.py`.

A program can only write `boot.py` while the computer doesn't have the drive
writable. Where it can't, the endpoints are unavailable and `caps["why"]` says
to add `import storage; storage.remount("/", False)` to `boot.py` once and
reset. If the block fails at a start (a firmware without a gamepad role, say),
USB stays as CircuitPython sets it and `caps["why"]` gives the reason.
USB MIDI isn't part of this: `midiports` offers it.

A set of roles that needs more endpoints than the chip has sends CircuitPython
to safe mode. `usbdev.device.cpboot` also writes a marked block into
`safemode.py`, which CircuitPython runs there: it resets the board, and that
start turns the keyboard, mouse and gamepad off, keeps the drive, and puts the
reason in `caps["why"]`. Untick a role and reset. The start after the one with
the reason applies your ticks again. Your program has nothing to call for this,
and roles that fit stay on whatever your `code.py` does.

## The board as a USB host

```python
import usb.core
from usbdev.host.msc import Drive
import vfs

drive = Drive(usb.core.find(custom_match=Drive.match))
vfs.mount(vfs.VfsFat(drive), "/usb")
```

Start the host with the classes you'll stream
(`usb.core.start(classes=("uvc",))` for a camera, `("uac",)` for a speaker):
the controller's FIFO split is fixed while the host runs. A plain
`usb.core.start()`, like `find()`, joins a host that's running already, at
its speed and with its classes, so an app opened from a launcher shares the
launcher's host instead of restarting it. It returns True only when it
started the host, and only then is the host yours to `usb.core.stop()`. A loop that polls
an endpoint every frame can read with
`dev.read(ep, buf, timeout=1, raise_on_timeout=False)`, as on CircuitPython:
"nothing yet" returns 0 and allocates nothing. The transfer stays armed
between reads, so nothing that arrives in between is lost. With `timeout=-1`
the read doesn't wait at all, which brings an idle poll down to microseconds. `usb.core.running()` and
`usb.core.stats()` say whether the host is up and what it has seen.
Adafruit's `adafruit_usb_host_midi` runs on it unchanged.

When a USB host has configured the board as a device on the same controller,
`usb.core.start()` and a `find()` that needs to start the host raise
`USBError` with `errno.EBUSY`. The connected host can be a computer, another
board or any other USB host. On boards with a separate device controller,
the two ports can work at the same time.

If your program can wait for the port, catch EBUSY and try again later.

```python
import errno
import usb.core

try:
    usb.core.start()
except usb.core.USBError as exc:
    if exc.errno != errno.EBUSY:
        raise
    print("A USB host is using this port. Try again after it disconnects.")
```

An `App` already retries when looking for mice and keyboards. On some boards
the firmware still sees the device as configured after you unplug the cable.
If the port stays busy, restart the board with the USB host disconnected.

A board with no radio can get online through a phone. Turn on USB tethering
on an Android phone, plug it into the board's high-speed host port, and:

```python
from usbdev.host.net import Tether

net = Tether()
net.active(True)        # the phone gives the board an address by DHCP
```

Sockets, `requests` and `mip` then work over it, on an ESP32-P4 (directly or
through a high-speed hub) or on an ESP32-S3, whose host port is full speed.
It speaks RNDIS, which Samsung and
many other Android phones use, and CDC-ECM, which a USB Ethernet adapter or a board
presenting one uses: `Tether.match` takes either, and `net.kind` says which it found.
CDC-NCM and iPhone tethering are not implemented, nor are the adapters whose chips
need a driver of their own.

A USB-serial adapter reads and writes the same way whatever chip is inside it. `Serial` takes
a CDC-ACM port, a microcontroller's own console say, or a CH340/CH341, CP210x, FTDI or PL2303
adapter, and asks the chip for the baud rate and for DTR and RTS in the way that chip understands:

```python
import usb.core
from usbdev.host.cdc import Serial

port = Serial(usb.core.find(custom_match=Serial.match), baudrate=115200)
print(port.chip)                     # "CH34x", "CP210x", "FT232R", "CDC-ACM", ...
port.write(b"hello\r\n")
print(port.read(64))
```

`Serial.match` doesn't take a CDC-ECM or NCM network device, which has the same class as a serial
port but no serial requests.

A program built on `appdev.App` gets a keyboard and mouse on the host port
without reading them itself: see
[mice and keyboards on a board](the-app-loop.md#mice-and-keyboards-on-a-board).
To read one yourself: a keyboard or mouse plugged into the host port comes back as events, with
the key and button names `adafruit_hid` uses, so code that reads a keyboard
here compares against the same `Keycode.A` that code sending one uses:

```python
import usb.core
from usbdev.host.hid import Device, KEYBOARD, KEY_DOWN
from usbdev.host.hid_codes import Keycode

kbd = Device(usb.core.find(custom_match=Device.match(KEYBOARD)), KEYBOARD)
while True:
    ev = kbd.read(50)                       # None if nothing happened
    if ev and ev[0] == KEY_DOWN and ev[1] == Keycode.A:
        print("a was pressed, modifiers", ev[2])
```

`read(timeout_ms)` returns one event at a time, as a tuple whose first item
says what it is. One report can make several events (a chord), so a program
that drains them calls `read()` until it gets `None`.

| Event | What it holds |
|---|---|
| `(KEY_DOWN, keycode, modifiers)` and `(KEY_UP, keycode, modifiers)` | `keycode` is the `Keycode` value, and the modifier keys are events too (`Keycode.LEFT_SHIFT` and the rest). `modifiers` is a bit mask of the modifiers held after that report: `Keycode.modifier_bit(Keycode.LEFT_SHIFT)` is the bit to test. |
| `(CONSUMER_DOWN, code, 0)` and `(CONSUMER_UP, code, 0)` | A media key, as a `ConsumerControlCode` value: volume, mute, play/pause, next track. |
| `(MOUSE_EVENT, buttons, dx, dy, wheel)` | `buttons` is the mask of `Mouse.LEFT_BUTTON`, `RIGHT_BUTTON`, `MIDDLE_BUTTON`, `BACK_BUTTON` and `FORWARD_BUTTON` held; `dx`, `dy` and `wheel` are how far it moved since the last report. A report that changes nothing makes no event. |

`usbdev.host.hid_codes` carries `Keycode`, `ConsumerControlCode` and `Mouse`'s
button names with `adafruit_hid`'s values (a test compares them), so you don't
need `adafruit_hid` installed on the board; if it is, its constants are the
same numbers. `kbd.modifiers` and `kbd.buttons` hold what is down right now,
`kbd.set_leds(0b010)` lights Caps Lock, and `Device(dev, MOUSE)` reads a
mouse.

By default a device is read in boot protocol, which every keyboard and mouse
speaks and which needs no report descriptor read: eight modifier bits and six
keys; or buttons with `x`, `y` and a wheel when the mouse sends one. That is
all a keyboard sends in boot protocol, so its media keys don't arrive.
`Device(dev, KEYBOARD, boot=False)` asks for report protocol and reads the
descriptor instead: media keys on the same interface, a mouse that
sends 12 or 16 bits of movement, a wheel and extra buttons, and a keyboard or
mouse with a report ID. A media-key interface of its own is
`Device(dev, KEYBOARD, boot=False, interface=n)`. It reads the standard
shapes (modifiers with a key array, buttons with `x`, `y` and wheel, a
media-key array or one bit per key) and raises a `ValueError` for a device
whose descriptor it can't, such as a keyboard that reports a bit per key; use
boot protocol for that one.

A gamepad or joystick comes back as events too, whatever its report layout, because
`usbdev.host.hid_generic` reads the buttons, axes and hats from the device's own report
descriptor:

```python
import usb.core
from usbdev.host.hid_generic import Gamepad, BUTTON_DOWN, AXIS, HAT, Axis

pad = Gamepad(usb.core.find(custom_match=Gamepad.match))
while True:
    ev = pad.read(50)                       # None if nothing happened
    if ev and ev[0] == BUTTON_DOWN:
        print("button", ev[1])
    elif ev and ev[0] == AXIS and ev[1] == Axis.X:
        print("left stick", pad.scaled(Axis.X))     # -1.0 to 1.0
    elif ev and ev[0] == HAT:
        print("hat", ev[2])                         # 0 up, clockwise, -1 centred
```

The first report gives an event for every axis and hat, so a program learns where each rests.
It doesn't read a D-pad reported as four buttons or an array of buttons, and a controller that needs a start-up message before it sends full reports (a
DualShock 4, a Switch Pro controller) doesn't work.

This decoder is tested against report descriptors, with the events worked out by hand, and on
an ESP32-S31 with a generic full-speed HID gamepad in the PS3 layout: buttons, hat and sticks
come through.

Values on a vendor page, such as the pressure bytes and motion sensors a pad in the PS3 layout
sends after its sticks, make no events. `pad.extras` holds each one's latest value, in report
order, and `pad.extra_info` its usage and range. A report that moves only those still adds one
to `pad.reports`:

```python
tilt = pad.extras[12]        # the first motion value on a PS3-layout pad, 0 to 1023
```

Up to 0.7.6, `read()` returned the report's raw bytes. It no longer
does; the CHANGELOG has the details.

A microcontroller sitting in its DFU bootloader (an Arduino GIGA after a double tap of reset, an STM32 held
in its system bootloader) can be read the same way, a block at a time. Each alternate setting is one memory, and
for an STM32 the address is a flash address:

```python
import hashlib
import usb.core
from usbdev.host.dfu import Dfu

dfu = Dfu(usb.core.find(custom_match=Dfu.match))
print(dfu.alternates())                         # [(0, "Internal Flash"), (1, "External Flash"), ...]
digest = hashlib.sha256()
for chunk in dfu.chunks(0x08000000, 0x1000):    # a multiple of dfu.transfer_size from the start
    digest.update(chunk)
print(digest.hexdigest())
```

`usbdev.host.dfu` only reads. It sends no download or erase and doesn't tell the bootloader to leave, so the
board stays in its bootloader, and unchanged, until it's reset.

A bootloader reads from its own address pointer, and only a download can move
it. An STM32's ROM bootloader starts at the memory's first address. An Arduino
GIGA's starts at its firmware, 0x08040000, so on a GIGA the read above returns
the first bytes of firmware0.

A USB speaker or microphone can also stand in for a board's own codec, as an
audiodev output or input, so code written for `audio_out` and `pcm_in` runs
on it unchanged:

```python
from usbdev.host import audio

out = audio.audio_out()       # an audiodev AudioOut on the first USB speaker
out.play(synth)               # a synthio.Synthesizer, a RawSample, an audiodsp graph
while out.playing:
    out.service()             # or out.attach(app) to feed it from the app's timer

mic = audio.pcm_in()          # an audiodev PCMInput on the first USB microphone
n = mic.readinto(buf)         # what has arrived, in whole frames; 0 if nothing yet
```

`pcm_out()` and `pcm_in()` start the host for audio if it isn't running, wait
up to three seconds for a device, and take an `audiodev.AudioFormat` to
choose the stream (the device's best offer if you leave it out). Volume and
gain are in software. They need audiodev, which OmniPython firmware carries.

Many USB microphones and speakers also have a gain and a mute of their own,
and a quiet microphone often starts at its lowest gain. `volume_range()`
says what the device takes, in dB, and `volume()` and `mute()` read and set
it:

```python
mic = audio.pcm_in()
print(mic.microphone.volume_range())    # (0.0, 23.8125, 0.1875), or None
mic.microphone.volume(20)               # returns what the device took
```

A microphone that arrives muted is unmuted as it starts.

A speaker or microphone that doesn't take the rate or channel count you ask
for still opens. It runs at the nearest 16-bit stream it offers, and the
sound is converted as it passes: `pcm_out(AudioFormat(22050, 1, 16))` plays a
22.05 kHz mono MP3 on a 44.1 kHz stereo headset, and
`pcm_in(AudioFormat(16000, 1, 16))` hands you 16 kHz from a 48 kHz
microphone. Going down a rate, each sample is the average of the device's
samples in its span; going up, it's drawn on a straight line between them.
Neither filters the way a resampler built for music does, so where the
device takes your format, ask for that. The audio pump sends samples to the
speaker unchanged. When conversion is needed, `audio_out()` constructs the
player with `pump=False` so the interpreter thread can convert the samples.

`audio_out()` keeps 80 ms of sound queued, so a note sounds soon after it's
struck. Nothing is rendered while the interpreter collects garbage, though,
and on a board with an 8 MB PSRAM heap a collection takes 260 to 300 ms, so
the speaker goes quiet through each one. If your program draws a busy screen
or makes a lot of garbage, and a moment's delay doesn't matter, as with music
behind an animation, ask for `audio_out(latency="buffered")`: it keeps 300 ms
queued, which carries the speaker through a collection.

If you feed a hosted speaker from the interpreter while it also draws or
talks to the network, open it with `Speaker(dev, ring_ms=2000)` and write
what `space()` says fits. Audio made in C by another native module can skip
the interpreter: `Speaker.c_sink()` hands that module a sink it writes from
its own task. A microphone can too: `Microphone.start(ring)` with an
[`audiodev.pump.Ring`](audio.md#streaming-and-metering) feeds the pump straight from the bus. The pump takes
the microphone's own rate and channels, so open it at a format it offers.

The ESP32-P4's and the ESP32-S31's host ports are high speed, and their hosts
do split transactions, so a keyboard or MIDI controller works behind a
high-speed hub and a drive or camera on the same hub keeps its high speed. A
P4 firmware built on ESP-IDF's own host library can't, and there a keyboard
behind a hub needs `usb.core.start(full_speed=True)`. On the ESP32-P4 WIFI6
DEV-KIT, whose onboard hub nothing in software can power off, choose the
speed once per power-up: a restart at the other speed can leave
the hub dead until the board loses power, so `usb.core.start()` refuses it
and says so. Stopping and starting at the same speed is fine.

Keyboards and MIDI controllers behind a hub on the ESP32-P4, the DEV-KIT's
hub, the host's limits, and why its events are drained rather than called back
are on the host's own page, in omnipython-builds'
`modules/usbhost/docs/host.md`.

### Find what's plugged in

`usbdev.host.endpoints` lists every device on the host port under the role it
plays, and keeps the list current as you plug things in and pull them out.
It's the `usbdev-host-endpoints` package, and the lists are `endpointkit`'s, so
a picker or the status bar shows them with everything else the board can
connect to:

```python
import endpointkit
from usbdev.host import endpoints

endpoints.register()            # starts the host port if it isn't running
while True:
    if endpointkit.poll():      # something came or went
        for kind in endpoints.KINDS:
            for ep in endpointkit.endpoints(kind):
                print(kind, ep.label)
```

Call `endpointkit.devices("usb")` to see the USB devices and their services.
Interfaces on the same plugged-in device share a `usb:<vid>:<pid>:<serial>`
device ID. The serial field is empty when the device has no serial number.
If attached devices have identical IDs, later ones get a numeric suffix.

A headset shows up under `audio.out` and `audio.in`, a keyboard with a
touchpad under `keys` and `pointer`, a flash drive, or a phone or camera
sharing its photos, under `storage`, and a phone sharing its connection under
`net`. Choosing the phone brings its tethering up
and moves the board's traffic onto it. Each poll
reads only the host's plug and unplug counters, so it's cheap to call from a
timer: about 0.2 ms of an idle poll on an ESP32-S31 is USB's. Choosing an endpoint doesn't open the device: read the
choice, and open it with its class driver as above, using
`endpoints.device(ep)` for the `usb.core.Device`.

### Make it the board's audio

A store-bought USB sound card, such as a USB-C headphone dongle, USB speakers
or a headset, can be the board's audio for every app at once. Replace the
board's audio roles in `main.py`, before the app is imported:

```python
import board_peripherals
import boarddev
from usbdev.host import audio

boarddev.replace_role(board_peripherals, "audio_out", audio.audio_out)
boarddev.replace_role(board_peripherals, "pcm_out", audio.pcm_out)
boarddev.replace_role(board_peripherals, "pcm_in", audio.pcm_in)

import my_app
```

An app that calls `board_peripherals.audio_out()` when it plays now gets the
sound card. [Replacing a role at run time](../boards/board-contract.md#replacing-a-role-at-run-time)
says why that works, what an app must not do, and what happens to the board's
`AUDIO_OUT` capability. [`usb_host_audio_main.py`](https://github.com/PyDevices/omnipython/blob/main/examples/usb_host_audio_main.py)
is a `main.py` that does this and plays three notes before starting your app.

Things to know before you buy or plug in:

- The ESP32-S2 and S3 host at full speed only, so a USB Audio 2.0 device that
  works only at high speed won't play there. Most dongles are USB Audio 1.0 at
  full speed. The ESP32-P4's port takes either speed.
- Leave `format` out. The output takes the sound card's own rate and doesn't
  resample, so an app that asks for 44100 Hz fails on a card that offers only
  48000. Read `out.format` to see what it took.
- The host port has to supply 5 V to the sound card.
- Volume is in software: the output scales the samples before they're sent.
- A headset's buttons are a HID interface beside its audio. The host's
  channels are few on the S3, so starting the host for `hid` as well costs one
  of them; the host's page has the budget.
- On a board whose only USB port carries the REPL, the host takes that port.
  Reach the board over its UART or WebREPL instead.
- On a board with its own codec, the sound card replaces it for every app that
  goes through the roles.
- `pcm_in` replaces the board's microphone the same way, from the sound
  card's microphone.

On CircuitPython, the host builds for the ESP32-P4. On the Waveshare
ESP32-P4-WIFI6-DEV-KIT, a webcam and a wireless keyboard-and-mouse dongle
have enumerated behind the hub with `full_speed=True`, and the dongle's HID
requests were answered. Drives and streams haven't been tried there; phone
tethering is left out because the port has no network yet. Other CircuitPython
builds get `_usbhost` without the host. See the [usbhost README](https://github.com/PyDevices/omnipython-builds/tree/main/modules/usbhost#usbhost).

## A computer as the host

The DFU, HID, MTP, CDC and MSC host packages also run on a computer, so the
code that reads a bootloader, a keyboard or a serial port from a board does the
same from a PC. `pip install omnipython-desktop` installs them, with PyUSB
underneath. Take the device from PyUSB's `usb.core.find` and hand it to the
package as you would on a board:

```python
import usb.core
from usbdev.host.dfu import Dfu

dfu = Dfu(usb.core.find(custom_match=Dfu.match))
print(dfu.alternates())      # an Arduino GIGA: [(0, 'Internal Flash  2MB'), (1, 'Ext RAW  Flash 16MB'), ...]
data = dfu.read(0x08000000, 0x10000)
```

On Linux your user has to be allowed to open the device, which a udev rule
does, such as `SUBSYSTEM=="usb", ATTR{idVendor}=="2341", MODE="0666"` in a
file under `/etc/udev/rules.d/`. The package takes the interface it uses from
the kernel's driver (`usbhid` for a keyboard, `cdc_acm` for a serial port,
`usb-storage` for a drive) and gives it back on `close()`. While a program
holds a keyboard, its keys go to the program and not to the desktop.

On Windows, find the device with `libusb_package.find`, which takes the same
arguments and brings the libusb DLL that `omnipython-desktop` installs there:

```python
import libusb_package
from usbdev.host.dfu import Dfu

dfu = Dfu(libusb_package.find(custom_match=Dfu.match))
```

libusb opens a device on Windows only through the WinUSB driver. A bootloader
or a USB-serial chip with no driver of its own needs WinUSB installed for it
first, with [Zadig](https://zadig.akeo.ie/) for example. A keyboard, a mouse,
a phone or a drive is held by its Windows driver, so libusb can't open it
there: read those from Linux or from a board.

A phone over MTP opens a session and gives its `device_info()` on a computer,
but a Samsung phone may not share its files there. It shares its storage only
with a host its MTP service recognises, and Windows' own MTP driver presents
itself as one. `usbdev.host.mtp` doesn't, and neither does libmtp, so the phone
asks "Allow access to phone data?" on every connection, and anything that lists
files raises `NoStorageError` until it's answered. In testing, the phone's
handling of that answer kept its storage from appearing, so reading a Samsung
phone's files from a computer needs the phone's owner to allow access each
time, and hasn't been done unattended.

A read that times out on a computer cancels its transfer, as libusb does, so a
report that arrives in the same instant can be lost. A board keeps the
transfer armed instead.

## Examples

Start with [`usb_core_simpletest.py`](https://github.com/PyDevices/omnipython/blob/main/examples/usb_core_simpletest.py)
to see the vendor and product IDs on the host port.
[`usbdev_host_endpoints_simpletest.py`](https://github.com/PyDevices/omnipython/blob/main/examples/usbdev_host_endpoints_simpletest.py)
lists those devices by function.
[`usbdev_device_endpoints_simpletest.py`](https://github.com/PyDevices/omnipython/blob/main/examples/usbdev_device_endpoints_simpletest.py)
lists the functions the board itself can offer a computer.

One script per use, device and host, beside the C module in
omnipython-builds' `modules/usbhost/examples/`.

The smallest program for each device package is in
[`examples/`](https://github.com/PyDevices/omnipython/tree/main/examples):
`usb_device_cdc_simpletest.py`, `usb_device_midi_simpletest.py`,
`usb_device_net_simpletest.py`, `usb_device_audio_simpletest.py` and
`usb_device_video_simpletest.py`.
