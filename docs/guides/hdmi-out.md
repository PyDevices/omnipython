# Show a P4 board on an HDMI monitor with an LT8912B

The Lontium LT8912B turns MIPI DSI video into HDMI or DVI. Adafruit sells it
on a small board (product 6539) with a 22-pin DSI connector, an HDMI port and
pads for reset, hot-plug and I2S audio; Olimex and M5Stack make others. The
`lt8912b` driver's `LT8912B` is a `mipidsi.Display` that sets the bridge up
over I2C before the ESP32-P4 starts sending it video. It takes the same
arguments as Adafruit's CircuitPython `adafruit_lt8912b.LT8912B`; see
[Coming from Adafruit's driver](#coming-from-adafruits-driver).

It runs Home at 1280x720 on a TV from a Waveshare ESP32-P4-WIFI6, with the
board's camera and speaker working beside it.
[What isn't proven](#what-isnt-proven) lists what hasn't run yet.

## Wire it

On Waveshare's ESP32-P4-WIFI6, a 22-pin DSI cable runs straight from the
board's DSI connector to Adafruit's. It carries two data lanes, the clock,
3.3 V and I2C on GPIO 7 (SDA) and 8 (SCL). The ESP32-P4-WIFI6-DEV-KIT's
connector has 15 pins, so it needs a 15-to-22-pin cable, the kind Raspberry
Pi 5 displays use.

The cable has no reset or hot-plug line. Both are optional: the board pulls
reset up, and the driver reads hot-plug from the bridge. The board config
leaves reset unwired (`BRIDGE_RST = None`). To wire it, run the adapter's RST
pad (JP2 pin 7) to a free GPIO, such as GPIO 47 on the Pico header's pin 22,
and name it there. Hot-plug is the same: run the HPD pad to a free GPIO and
name it in the board config.

Run the I2C bus at 100 kHz. At 400 kHz the adapter's level shifters corrupt
some of the bridge's writes, and the monitor finds no signal. The driver reads
back what it writes and raises an `OSError` naming the register, and the
board configs open the bus at 100 kHz for you.

Adafruit's board has a DDC switch that joins the monitor's DDC lines to the
cable's I2C. Leave it off unless you want the monitor's EDID: with it on, a
monitor that answers at 0x48 to 0x4A takes the bridge's writes.

## See a picture first

The bridge can draw a blue grid by itself, with no DSI video, which proves
the wiring, the bridge and the monitor before anything else. This needs only
I2C, so any firmware will do:

```python
import omip
omip.install("lt8912b")
```

then run [`lt8912b_test_pattern.py`](https://github.com/PyDevices/omnipython/blob/main/examples/lt8912b_test_pattern.py).
An I2C scan shows 0x48, 0x49, 0x4A and 0x4B, and the chip ID reads `12b2`.
It uses `lt8912b.Bridge`, the I2C side of the driver alone.

Then [`lt8912b_simpletest.py`](https://github.com/PyDevices/omnipython/blob/main/examples/lt8912b_simpletest.py)
draws colour bars from the board itself, over DSI.
[Bring up a board](bring-up-a-board.md) shows how to put `omip` on the board.

## Install the board config

```python
import omip
omip.install("github:PyDevices/omnipython/board_configs/fbdisplay/esp32-p4-wifi6_lt8912b-hdmi")
```

or `esp32-p4-wifi6-dev-kit_lt8912b-hdmi` for the DEV-KIT. Pins, mode and
audio are constants at the top of its `board_config.py`.

The bridge takes RGB888 video and needs the DSI lanes kept in high speed
through blanking. `LT8912B` asks `mipidsi` for both (`output_color_depth=24`
and `low_power_blanking=False`); the framebuffer stays RGB565 and the P4
converts it on the way out. Firmware whose `mipidsi` lacks those options
raises a `TypeError` naming the one it refuses.

## Pick a mode

The ESP32-P4 makes its pixel clock by dividing 240 MHz by a whole number, so
most standard clocks aren't available. `fit()` takes the next clock up and
widens the horizontal front porch so the line and frame rates stay what the
monitor expects. Each of the P4's two lanes carries at most 1.5 Gbps, and
RGB888 needs 24 bits a pixel:

| Mode | Pixel clock sent | Line, pixels | Refresh | Per lane, two lanes |
|---|---|---|---|---|
| `640x480p60` | 26.67 MHz (240 / 9) | 847 | 59.97 Hz | 320 Mbps |
| `800x600p60` | 40 MHz (exact) | 1056 | 60.32 Hz | 480 Mbps |
| `1024x768p60` | 80 MHz (240 / 3) | 1654 | 60.01 Hz | 960 Mbps |
| `1280x720p60` | 80 MHz (240 / 3) | 1778 | 59.99 Hz | 960 Mbps |
| `1920x1080p30` | 80 MHz (240 / 3) | 2370 | 30.00 Hz | 960 Mbps |
| `1920x1080p60` | refused | | | 1782 Mbps needed |

`check()` refuses a mode the lanes can't carry and says by how much.
A padded mode announces video code 0, meaning no standard code, because its
timing isn't the CEA one. If a monitor or TV handles it badly, set `VIC` in
the board config to the standard code (4 for 720p60), or pass `vic=` to
`fit()`. `mode.timing()` gives the arguments `LT8912B` takes, so
`LT8912B(bus, i2c, **mode.timing())` starts any mode.

Set `MODE = "edid"` in the board config to pick the largest mode the
monitor lists that fits; that needs the DDC switch on. In your own program,
`best_mode(parse_edid(read_edid(i2c)), 2)` does the same, before you make
the `LT8912B`. Your own timing is a
`Mode(...)`, and goes through `fit()` and `check()` like the rest.

A fitted mode isn't a CEA mode any more, so the bridge announces no video
code. Monitors take it on the line and frame rates; some TVs want the code.

## With no monitor

The board starts the same way with nothing plugged into the HDMI port: the
bridge is set up and the video runs, so a monitor plugged in later shows the
picture straight away. `fb.hot_plug_detected` says whether one is there now,
and `fb.status()` gives it as `"hpd"` with the video's lock and timing.

So you can still use the board, the config shows the screen in a browser
when no monitor is connected at start. Open `http://<the board's address>/`,
give the WebREPL password (`PASS` in `webrepl_cfg.py`), and the browser's
clicks and keys reach the app as the monitor's mouse and keyboard would.
`BROWSER` at the top of `board_config.py` sets when: `"unplugged"` (the
default), `"always"`, or `None` for never. A board with no WebREPL password
never shows it, and says so at start. One browser at a time; the details are
in [Show a display in a browser](show-a-display-in-a-browser.md).

At 1280x720 on an ESP32-P4-WIFI6, a browser watching the Info app's spinner
got about 21 updates a second, and the screen itself ran at 28.6 frames a
second against 28.9 with no browser. The browser display takes about 0.8 MB
of RAM.

## HDMI, DVI and audio

The bridge sends DVI unless you ask for HDMI (`hdmi=True`) or audio
(`audio=`), both arguments of `LT8912B`. Audio
comes in as I2S, with no master clock, on the board's BCK, LRC and DIN pads,
and goes out in the HDMI stream. It's experimental: no public document
covers this chip's audio registers, so `Audio(rate, bits, recipe)` offers
three register sets, `"a"` first. The driver's `Audio` docstring says where
each came from.

## Coming from Adafruit's driver

A program written for `adafruit_lt8912b` keeps its `LT8912B(bus, i2c, ...)`
call: the timing arguments, `reset`, `hsync_positive`, `vsync_positive`,
`vic` and `aspect_ratio` mean the same, and `width`, `height` and
`hot_plug_detected` read the same. The bridge is set up in the same order,
then the DSI video starts, then the bridge locks to it. Three things
differ:

- **The bus.** `mipidsi.Bus(minimum_frequency=)` works as it does there, and
  `LT8912B` reads `bus.num_lanes` and `bus.frequency` from it. `check()` gives
  the rate to ask for. The bus may run faster than that, because the PHY makes
  only certain rates, and the bridge is checked against the rate it reports.
- **The framebuffer.** It's RGB565, and the bridge gets RGB888 on the wire,
  which saves memory. `color_depth=24` asks for an RGB888 framebuffer, as with
  Adafruit's driver.
- **The board's own modules.** Adafruit's examples draw with `displayio`
  and `framebufferio` and find pins in `board`. Here you draw with the
  display's `fill_rect` and `blit`, or through displaydev's `FBDisplay`,
  and name pins with `machine.Pin`.

What `LT8912B` adds: `audio=` and `hdmi=`, `hpd=` for a wired hot-plug pin,
`status()`, and `bridge`, the `Bridge` underneath with its test pattern.
The driver also checks the chip ID before it writes anything, and after
the video starts it resets the bridge's receiver as well as reseeding its
pixel clock, because the clock generator locks only when it is reset with
video running.

## What isn't proven

On the ESP32-P4-WIFI6, with the cable alone (no reset or hot-plug wire) and
the DDC switch off, the bridge locks to the board's `1280x720p60` video at
80 MHz with the widened porches, in burst mode, and a TV shows it as DVI. The
bridge's own test pattern shows at 640x480 too. Not yet run:

- the DEV-KIT and its 15-to-22-pin cable;
- HDMI mode (`hdmi=True`) and every audio recipe;
- `MODE = "edid"` with a monitor and the bridge on one bus;
- the other modes in the table, and non-burst mode (`non_burst=True`).
