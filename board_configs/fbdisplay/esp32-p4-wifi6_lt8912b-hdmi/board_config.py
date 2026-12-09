# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Waveshare ESP32-P4-WIFI6 with an LT8912B DSI to HDMI board - MicroPython

Made for Adafruit's LT8912B board (product 6539) on a 22-pin DSI cable. The
cable carries two data lanes, the clock, 3.3 V and the I2C pair; it has no
reset or hot-plug line, so those stay unwired unless you run them from the
board's pads. Everything that depends on wiring is in the block below.

The rest of the board works as with any other display: the ES8311 and its
speaker connector, the microphone, the MIPI-CSI camera, microSD, Wi-Fi and
Bluetooth, from ``board_peripherals``.

The DSI host divides a 240 MHz clock by a whole number, so 720p runs at
80 MHz with a wider front porch: 1778 pixels a line instead of 1650, the
same 45 kHz and 60 Hz a monitor expects. Each lane then runs at 960 Mbps.

``fb`` is an ``lt8912b.LT8912B``, with the same class and
constructor as Adafruit's CircuitPython driver. It sends RGB888 with the
lanes held in high speed through blanking, which needs a ``mipidsi`` with
``output_color_depth`` and ``low_power_blanking``; an older one names the
argument it refuses. The bridge's own test pattern needs no DSI video:
``lt8912b.Bridge`` shows it.

Started with no monitor on the HDMI port, it shows the screen in a browser
as well, where the board can be used without one: see ``BROWSER``.
"""

from machine import Pin

from displaydev.fbdisplay import FBDisplay
from lt8912b import LT8912B, MODES, best_mode, check, fit, parse_edid, read_edid

try:
    from mipidsi import Bus
except ImportError as exc:
    raise NotImplementedError("MIPI DSI requires displayif mipidsi cmod (esp32p4 port)") from exc

# -- Wiring -------------------------------------------------------------------
# The DSI connector J2 (Waveshare ESP32-P4-WIFI6 schematic): pin 2 is
# ESP_I2C_SDA (GPIO 7), pin 3 ESP_I2C_SCL (GPIO 8), and only D0 and D1 are
# wired. That is the board I2C, shared with the codec and camera; on
# Adafruit's board the cable's I2C is level-shifted to the bridge.
LANES = 2
# Not on the cable (J2 pins 5 and 6 are unconnected). The adapter pulls RST
# up to 3.3 V, so None works: the bridge is reset over I2C instead. To wire
# it, run the adapter's RST pad (JP2 pin 7) to a free GPIO, such as 47 on the
# Pico header's pin 22, and put the number here. HPD (low while a monitor is
# connected) works the same way; None reads hot-plug from the bridge.
BRIDGE_RST = None
BRIDGE_HPD = None
# I2S for HDMI audio, to the adapter's BCK, LRC and DIN pads: your choice of
# pins (these are free on the header). Used only when HDMI_AUDIO is set; the
# bridge has no MCLK input.
I2S_SCK = 20
I2S_WS = 21
I2S_SD = 22

# -- Video ------------------------------------------------------------------
# A name from lt8912b.MODES, or "edid" for the best mode the monitor offers
# that two lanes carry (needs the board's DDC switch on).
MODE = "1280x720p60"
# The video code a padded mode announces: 0 for none, or the standard code
# (4 for 720p60) if a monitor or TV handles that better.
VIC = 0
HDMI = None  # None: DVI, or HDMI when HDMI_AUDIO is set. True forces HDMI.
HDMI_AUDIO = None  # experimental: lt8912b.Audio(48000, 16) with I2S on the pins above
# The driver asks mipidsi for RGB888 on the wire and no drop to low power
# between lines. If the picture won't hold, add "non_burst": True and
# "continuous_clock": True, which the bridge's datasheet asks for.
DSI_OPTIONS = {}

# -- Browser ----------------------------------------------------------------
# Show the screen in a browser too, at http://<the board's address>/, where
# its clicks and keys reach the app: "unplugged" when no monitor is connected
# at start, "always", or None for never. It asks for the WebREPL password
# (PASS in webrepl_cfg.py), and stays off on a board that has none.
BROWSER = "unplugged"

# The board's sound: "es8311", its own codec on the speaker connector, or
# "pico-audio" for a Pico-Audio on the header.
AUDIO = "es8311"

from board_peripherals import PERIPHERALS, i2c as _board_i2c, load_peripherals  # noqa: E402,F401

# One I2C controller for the bridge, the codec and the camera's SCCB, at
# 100 kHz: faster, the adapter's level shifters flip bits in the bridge's
# registers and the screen stays dark (the driver reads them back and says so).
i2c = _board_i2c(freq=100_000)

if MODE == "edid":
    mode = best_mode(parse_edid(read_edid(i2c)), LANES)
else:
    mode = fit(MODES[MODE], vic=VIC)
lane_rate = check(mode, LANES)

display_bus = Bus(minimum_frequency=lane_rate, num_lanes=LANES, ldo_chan=3, ldo_voltage_mv=2500)
# Sets the bridge up, starts the DSI video, then locks the bridge to it.
fb = LT8912B(
    display_bus,
    i2c,
    reset=None if BRIDGE_RST is None else Pin(BRIDGE_RST),
    hpd=None if BRIDGE_HPD is None else Pin(BRIDGE_HPD),
    hdmi=HDMI,
    audio=HDMI_AUDIO,
    **mode.timing(),
    **DSI_OPTIONS,
)

display_drv = FBDisplay(fb)

if BROWSER == "always" or (BROWSER == "unplugged" and not fb.hot_plug_detected):
    try:
        from webrepl_cfg import PASS
    except ImportError:
        print("board_config: no browser display: it needs a WebREPL password in webrepl_cfg.py")
    else:
        from displaydev.remotedisplay import mirror

        host_read = mirror(display_drv, password=PASS).read
elif BROWSER not in ("unplugged", None):
    raise ValueError('BROWSER is "unplugged", "always" or None, not %r' % (BROWSER,))

load_peripherals(globals())
