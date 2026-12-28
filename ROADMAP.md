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
- Swapping the display on a board with a display connector: the board's config
  takes one file per display it fits, and where the display can say what it is,
  as Raspberry Pi DSI displays can over I2C, the right one loads by itself.

## Packages

- `icons` ships its font as a `.ttf` that ttfio reads in place, from ROMFS where
  there is one, instead of a 91 KB bytes literal; `lv.SYMBOL` is the documented
  fallback on firmware without ttfio.
- Faster Pygame Zero games on boards: more of the games gamekit runs reach a
  playable frame rate on the ESP32-P4, S3 and S31, as their slowest drawing and
  per-pixel work moves onto native paths.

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
- An MCP2222 breakout's GPIO, I2C and SPI from a board's USB host, so a board
  can reach parts on its STEMMA QT port as if they were wired to its own pins.
- On CircuitPython, a MIDI tick among the USB port's roles, so `boot.py`
  turns `usb_midi` on where the chip has the endpoints. An ESP32-S3 starts
  with it off, and today only a hand edit to `boot.py` turns it on.

## Stock firmware

- A smaller ROMFS image of the stock library with each release, for boards whose
  partition is under 512 KB, stock samd, nrf and most mimxrt boards among them.

## Running code

- One concurrency model: library code runs as asyncio tasks, stepped in the
  background by a multimer timer, so the REPL answers while they run. Library
  modules stop starting threads, `endpointkit.providers.wifi` first.
- LVGL apps keep their pace through an automatic garbage collection. Today
  `appdev.lvgl.event_loop` waits as long as a slow pass took, so one 54 ms
  collection on an ESP32-S3's PSRAM heap can double the gap between passes.

## Wi-Fi

- Stop reading an old `secrets.py` for Wi-Fi: `settings.toml` and remembered
  networks only, and drop `wifi.connect_from_secrets()`.

## Casting

- Cast to a Chromecast or a Google TV: find it on the network and have it
  play a link or a live screen, as a DLNA renderer does today.
- Cast to an Apple TV or an AirPlay speaker: send a picture or sound with
  AirPlay, listed under **Cast to** beside the Rokus and DLNA renderers.
- Open an app on a TV, such as YouTube or Netflix, with DIAL: castdisplay finds
  the TV in the same network search it uses for DLNA renderers, and you pick the
  app to launch.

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
