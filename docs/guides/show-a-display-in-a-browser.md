# Show a display in a browser

A board can show its screen in any browser on its network, and take clicks
and keys from there. This works two ways:

- A board with no screen gets one. `RemoteDisplay` is a display with no panel
  behind it, and every app runs on it unchanged, LVGL included.
- A board with a screen shows it in the browser too. `mirror` attaches to a
  display that keeps the whole frame in memory: the `FBDisplay` panels (MIPI
  DSI, RGB). What the browser shows is what the panel shows.

One browser at a time. A second one takes over, and the first page says so.
With a password set, the page asks for it before it shows anything.

## A board with no screen

Home and apps using `appdev.load_board_config()` start a 480x320 browser
display automatically when no `board_config` is installed. The automatic
fallback requires Wi-Fi: connect Wi-Fi first (or configure `wifi_manager` so
it can join), then set `OMNIPYTHON_REMOTE_PASSWORD` in `settings.toml` on
CircuitPython, or run `webrepl_setup` or set that variable on MicroPython. The
browser asks for the password before showing the display. When the fallback
starts, it prints one line naming where to look:

```text
No board_config: RemoteDisplay at http://192.168.1.150/display/
```

Set `OMNIPYTHON_WIDTH`, `OMNIPYTHON_HEIGHT` or `OMNIPYTHON_REMOTE_PORT` to
change the size or port. [Boards with no display](../boards/board-configs.md#headless-boards)
list the boards' peripheral packages. When you fit a display, install its
board config instead.

Scripts that import `board_config` directly (or boards online only by wired
Ethernet) can install the optional `nodisplay/remote-display` package beside
the board's peripheral package:

```python
import mip
mip.install("github:PyDevices/omnipython/board_configs/nodisplay/remote-display")
```

To write your own instead, in the board's `board_config.py`:

```python
from displaydev.remotedisplay import RemoteDisplay

display_drv = RemoteDisplay(800, 480)
host_read = display_drv.get_events
```

When the board starts, it prints where to look:

```text
displaydev.remotedisplay: Display at http://192.168.1.150/display/
```

Open that address in a browser. The display lives at `/display` on the
board's web server, port 80, beside the board's other services, and the
board's own address opens it when it's the only one. The clicks, the wheel and the keys you use on
the page reach the app as the board's own input. A manual `RemoteDisplay`
needs Wi-Fi or another network up before the display opens, and the frame takes
width x height x 2 bytes of RAM: 750 KB at 800x480.

## A board that has a screen

After the board makes its display, add:

```python
from displaydev.remotedisplay import mirror

host_read = mirror(display_drv).read
```

The browser's clicks and keys reach the app beside the panel's own touch.

## Ask for a password

Anyone on the network can open the page and use the app, unless you give the
server a password:

```python
import webrepl_cfg

host_read = mirror(display_drv, password=webrepl_cfg.PASS).read
```

`RemoteDisplay` takes the same `password=`. The page asks for it once and
keeps it while the tab is open, so a reconnect doesn't ask again. A wrong one
closes the connection, and the browser already viewing carries on. The
password goes over the WebSocket, not in the address, but the network sees it
as plain text, as it does WebREPL's.

## From a cast picker

Programs that list cast targets with `endpointkit` can offer the mirror as one
more choice:

```python
from castdisplay.endpoints import register_mirror

register_mirror()
```

It lists "Mirror to a browser" under `cast.target`. Choosing it starts the
mirror behind the board's WebREPL password (`PASS` in `webrepl_cfg.py`), and
the endpoint's `caps["url"]` says where to look. A board with no WebREPL
password lists it as unavailable, and never mirrors open. The choice isn't
saved: after a restart the mirror is off. With LVGL, the browser's pointer
becomes an LVGL input of its own; pass `push_key=` (`applibs.app.keys.push` in an
applibs.app program) for its keys.

## Watch it in VLC

Open `http://<the board's address>/display/stream.mjpg` in VLC (Media > Open Network
Stream), or in any player that takes Motion JPEG. The player only watches, and
counts as the one viewer. With a password, the player asks for it as a
login: any user name, the password as the password.

The stream needs `jpegio` in the firmware. An ESP32-P4 encodes on its JPEG
engine, 17 ms for an 800x480 frame, so the player sees every change. Other
boards encode in software, about half a second a frame on an ESP32-S3. The
server leaves the app four times that between frames, so a player sees a new
picture every two seconds or so.

To cast to a TV instead, see [castdisplay](https://github.com/PyDevices/apps/blob/main/docs/guides/cast-to-a-tv.md).

## How fast it is

The server reads the frame from memory when it sends, not when the app draws.
A slow network or a closed browser never slows the app or the panel: updates
merge until the network takes them. Only the tiles that changed are sent: as
runs of equal pixels, or a palette of up to 16 colours, where that is smaller
than the pixels themselves.

On an ESP32-P4 a large change, an eighth of the screen or more, goes as one
JPEG from the chip's engine, and the exact pixels follow once that part stops
changing. On an 800x480 home screen the first whole picture reached the
browser in 83 ms, and the exact one in 0.4 s against 1.6 s without JPEG.
`jpeg_changes` turns it on with a software encoder (`True`) or off (`False`).

Measured with an 800x480 LVGL app and a 400x400 spinner turning:

| | ESP32-S3 RGB panel, mirrored |
|---|---|
| The panel, no browser | 24 frames a second |
| The panel, with a browser | 15 frames a second |
| The browser | 9.6 updates a second, 36 KB/s |

A clock face that changes once a second sends about one 6 to 13 KB update a
second. The whole frame is also compared every two seconds, so drawing the
display wasn't told about (a program writing `framebuffers()` directly) still
reaches the browser; `sweep_ms` sets how often.

## Options

`RemoteDisplay(width, height, port=None, period_ms=40, sweep_ms=2000,
path="/display", password=None)` and `mirror(display, port=None,
period_ms=40, sweep_ms=2000, password=None)` take the same server options:

| Option | What it does |
|---|---|
| `port` | The board's web server port, when the server isn't running yet. Default 80. |
| `path` | Where the display lives on that server. Default `/display`. |
| `period_ms` | How often the server looks for changes and sends them. |
| `sweep_ms` | How often it compares the whole frame. |
| `password` | What the page and a video player must give first. |

The server is `display_drv.server` (or what `mirror` returns). Its `url` says
where to look, `connected` says whether a viewer is attached, `quality` (70)
sets the JPEG quality, and `jpeg_changes` says whether large changes go as
JPEG.
