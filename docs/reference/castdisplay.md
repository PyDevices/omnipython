# castdisplay

What each module in [castdisplay](../guides/cast-to-a-tv.md) holds, what its
displays take, and how each way of casting does on each runtime.

## Modules

| Module | What it holds | Runs on |
|---|---|---|
| `castdisplay.cast_display` | `CastDisplay`: Miracast to a Roku or a Windows laptop, registered as the `cast` display backend | ESP32-P4 with `castif`; CPython with ffmpeg |
| `castdisplay.hls_display` | `HlsDisplay`: live HLS, registered as `hls` | ESP32-P4 with `castif`; CPython with ffmpeg |
| `castdisplay.camcast` | `CameraCast`: a camera on a Roku or a Windows PC, its frames straight into the encoder; `SIZES`, `crop`, `turn` | ESP32-P4 with `castif` and `cameraif`; CPython with ffmpeg and `hostcamera` |
| `castdisplay.roku_cast` | `RokuScreen`: a Roku's power, keys and inputs, and a Miracast cast to it that blocks or runs in the background | ESP32-P4 with `castif` to cast; TV control anywhere with sockets |
| `castdisplay.dlna` | `Renderer`: play a link on a DLNA TV or speaker, pause, stop, volume, and `show` an `HlsDisplay`; `find`, `didl`, `mime_for` | MicroPython, CPython |
| `castdisplay.fileserve` | `FileServer`: serve this device's files to a renderer over HTTP, with ranges, from `poll` | MicroPython, CPython |
| `castdisplay.mediaserver` | `MediaServer`: a DLNA media server for shared folders, which a TV's media player browses and plays from | MicroPython, CPython |
| `castdisplay.endpoints` | `cast.target` providers: `Rokus`, `Renderers` (DLNA), `Receivers` (what castif sends to) and `Mirror` | MicroPython, CPython |
| `castdisplay.micecast` | `Session`: the Wi-Fi Display session over MS-MICE and RTSP | MicroPython, CPython |
| `castdisplay.castfast` | the `castif` task's Python side: `make_caster`, `CastifStreamer`, `PumpFeed`, `TapFeed`, `pump_out` | ESP32-P4 with `castif` |
| `castdisplay.pycast` | `castif` on CPython: `FfmpegCaster`, `FfmpegStreamer`, `TsMux`, `CastAudio`, `CastAudioOut` | CPython with ffmpeg |
| `castdisplay.uibcinput` | `UibcInput`: a laptop's mouse, keys, touchscreen and remote as touches and keys | MicroPython, CPython |

## CastDisplay

`CastDisplay(sink, width=720, height=720, kind="windows", canvas=None, fps=30,
bitrate=3_000_000, name=None, log=None, audio=None,
audio_format=(24000, 2), audio_loop=False)`

| Argument | Meaning |
|---|---|
| `sink` | the TV's or laptop's address |
| `width`, `height` | the picture, multiples of 16 |
| `kind` | `"windows"` (Wireless Display app) or `"roku"` (Screen mirroring) |
| `canvas` | `(w, h)` of the stream, at least the picture, which is centred on black |
| `fps`, `bitrate` | the stream's |
| `name` | what the sink lists the cast as; `None` is the board's name, [`boarddev.name()`](../guides/board-name.md) |
| `log` | where session messages go (default: nowhere) |
| `audio` | `None` for silence; `True` for the app's sound; on a desktop, a file, URL or list of ffmpeg input arguments |
| `audio_format` | `(rate, channels)` the P4's audio pump drives, for `audio=True` |
| `audio_loop` | play a desktop's audio file over and over |

`stats()` returns frames encoded and sent, `fps`, `sessions` and
`idr_requests` (the keyframes the sink asked for after a loss). `pcm_out()` is
a speaker on the cast, `touch_read()` and `keypad_read()` are the laptop's
input, and `close()` ends the cast and gives the encoder back. The session
rejoins by itself when the sink goes away.

## HlsDisplay

`HlsDisplay(tv=None, width=1280, height=720, fps=20, bitrate=2_000_000,
port=8090, segments=4, log=print)`

`tv` must be `None`: the display serves the stream, and VLC or any HLS player
opens it. `url` is the playlist's address.
The playlist lists `segments` one-second segments; a player starts at the
oldest, so each adds about a second of delay. `stats()` and `close()` work as
in `CastDisplay`.

## Each method on each runtime

Frames a second reaching the screen, for testris and for the LVGL
`lv_test_timer`.

| Runtime | Miracast to a Roku | Miracast to Windows | HLS |
|---|---|---|---|
| `python` (Linux) | 30, 30 | 30 | plays |
| `python.exe` (Windows) | 30, 30 | 30 | plays |
| `micropython` (unix) | no H.264 | no H.264 | no H.264 |
| `micropython.exe` (Windows) | no H.264 | no H.264 | no H.264 |
| ESP32-P4 4" panel | -, 29 | 30 | plays |
| ESP32-S3 LCD-7 | no H.264 | no H.264 | no H.264 |

A dash is a figure not measured.

No H.264 is by design: desktop MicroPython and the S3 have no H.264 encoder,
so `CastDisplay` and `HlsDisplay` stop there with an error that says so.

Sound, recorded from a TV's speakers by a microphone:

| Runtime | Miracast to a Roku, app sound |
|---|---|
| `python` (Linux) | plays, no drift, no gaps |
| `python.exe` (Windows) | plays, no drift, no gaps |
| `micropython` (unix) | no H.264 |
| `micropython.exe` (Windows) | no H.264 |
| ESP32-P4 (the panel) | plays, no drift, no gaps |

The ESP32-P4 Wi-Fi 6 dev kit can't cast sound: its Wi-Fi barely sends while
its speaker runs, and the TV gives up on the session.
