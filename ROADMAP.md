# Roadmap

OmniPython is heading toward covering more of the hardware a board can carry,
with each kind of peripheral described honestly by its role.

## Boards

- CircuitPython backlights that dim. Today every CircuitPython board only
  switches its backlight on and off; a `pwmio` path lets the brightness setting
  dim each board whose backlight pin can do PWM.
- The Seeed Round Display's other parts on the QT Py ESP32-S3 and QT Py RP2040:
  its backlight switch, PCF8563 clock, microSD and battery reading get roles, so
  apps can dim the screen, keep time and read files.
- Ethernet on the ESP32-P4 Touch LCD 4B, which carries the same IP101 PHY as the
  P4 dev kit on the same pins: an `ethernet` role brings it up wherever its
  header reaches an RJ45.
- Ethernet on CircuitPython. A board with an Ethernet port lists it under `net`
  on MicroPython and moves its traffic there from a picker; CircuitPython boards
  with a port get the same, through `endpointkit.providers.eth`.
- A NeoTrellis M4 config: the 4x8 NeoPixel grid and its keys, the ADXL343
  accelerometer and the DAC audio out get roles, so it runs apps as a light-up
  keypad.
- The WT32-SC01 Plus's speaker and RS485: its I2S amplifier and RS485 header get
  `audio_out` and `rs485` roles, as the Waveshare S3 boards already have.
- Buttons and battery on the LILYGO S3 boards: the T-HMI's battery reading and
  buttons, and the T-Display-S3's two buttons, get roles, so apps can show
  charge and take presses.

## Packages

- One mip package per family, each naming what it needs with `require()`, so a
  board that wants `wifi_manager` doesn't also take displaydev and medialink.
  `omnipython` stays, as the package that requires them all.
- A short spec for the keys omip reads in `package.json` beyond mip's own, so
  another index or tool can publish packages that omip installs.
- `icons` ships its font as a `.ttf` that ttfio reads in place, from ROMFS where
  there is one, instead of a 91 KB bytes literal; `lv.SYMBOL` is the documented
  fallback on firmware without ttfio.

## Audio

- A board role for encoded audio. Chips such as the VS1053 decode MP3, Ogg or
  MIDI themselves and encode from a mic, so they get a role of their own
  beside `pcm_out` and `pcm_in` instead of passing as PCM.
- One way to play on a board, CircuitPython's `audiobusio` and `audioio`, with
  audiodev's transports on a computer. `AudioOut` raises when the pump faults,
  instead of falling back to the older path.

## USB

- The HID, CDC and MSC host drivers on CircuitPython's own `usb.core` (RP2040,
  i.MX): they lack only `configuration_descriptor()` and the private
  `_release_all()` there. Audio, video and net need the usbhost engine.

## Stock firmware

- `omnipython-stock` on the package index as well as from GitHub, so a board
  installs it compiled (`.mpy`): about half the flash the source takes.
- A ROMFS image of the library with each release, one per `.mpy` version, so a
  board with a ROMFS partition, stock samd, nrf and mimxrt among them, runs it
  in place after `mcuctl romfs deploy`.
- The install guide starts from stock MicroPython, and the stack page says which
  parts run on stock firmware and which need OmniPython's.

## Running code

- One concurrency model: library code runs as asyncio tasks, stepped in the
  background by a multimer timer, so the REPL answers while they run. Library
  modules stop starting threads, `endpointkit.providers.wifi` first.
- One log hook in place of `print()` and silenced exceptions, so a library's
  messages and failures go where your program sends them.

## Wi-Fi

- One way to join from `secrets.py`: omip joins through `wifi_manager` instead
  of its own joiner, and `wifi_manager` reads every shape omip reads today,
  the `secrets = {"ssid": ...}` dict included, so no `secrets.py` changes.
- `wifi_manager`'s setup portal on the board's shared web server at `/setup`,
  so it runs beside the remote display and hmilink on port 80.

## Casting

- Cast to a Chromecast or a Google TV: find it on the network and have it
  play a link or a live screen, as a DLNA renderer does today.
- Cast to an Apple TV or an AirPlay speaker: send a picture or sound with
  AirPlay, listed under **Cast to** beside the Rokus and DLNA renderers.

## On a computer

- Chip drivers on a PC through an FT232H or MCP2221 adapter, which Blinka
  also drives, as they run today through a u2if RP2040 bridge.
- A package can name dependencies that only a computer gets, so `omip` can
  bundle a large app such as Eye Camera with desktop MicroPython while boards
  install it by name.

## BLE

- `bledev.hid` reads report descriptors of any length. Today a board reads
  only the first 246 bytes, so a device with a longer map (an Xbox controller's
  is 283) is cut off; the fix is a long GATT read in the firmware.
- BLE MIDI through Windows MIDI Services' new Bluetooth transport: once it
  ships, a board running `bledev.midi.serve()` should open in any Windows MIDI
  app without pairing, and the BLE docs say so.

## hmilink

- A secret a panel must present before it can read or change the document, and
  encryption on the transports that can carry it, for networks you don't fully
  trust. medialink's links use the same secret to encrypt their sound and
  pictures.
- `hmilink.appkit`: an applibs.app launcher and its apps' models served over one
  transport, so a phone can see and switch apps. An app set that serves no
  panel loads none of it.

## medialink

- Hands free keeps both sides talking on a USB speakerphone that cancels its own echo
- Talk both ways at once on a videophone, on boards whose speaker and
  microphone share one I2S port: that needs a duplex I2S path.
- Decode pictures beside the sound rather than in the same loop, so a
  videophone keeps clean sound with 640x480 pictures both ways.
- One camera watched from several screens at once; today the last watcher
  to connect gets the pictures.
- A BLE transport, using ADPCM to fit its bandwidth, for boards with no
  Wi-Fi between them.

## In a browser

- A REPL page in the browser, so `bin/wasm.py -i` opens an interpreter you can
  type into. Today the browser pages run a program but take no keyboard input,
  and `-i` says so.

## vtterm

- CircuitPython's own console on the display. CircuitPython has no
  `os.dupterm`, so vtterm shows a session with another device there, not the
  board's own REPL.

Bugs, and things you need that don't work yet, go to
[issues](https://github.com/PyDevices/omnipython/issues).
