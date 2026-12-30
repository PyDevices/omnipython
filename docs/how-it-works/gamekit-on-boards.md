# Gamekit on ESP32 boards

Install Gamekit from the [OmniPython library index](https://lib.omnipython.org/)
on a board with a framebuffer screen. On firmware with no frozen copy of
Gamekit, run this at the REPL:

```python
import omip
omip.install("gamelibs")
```

On Python 3.11 and later, the desktop package provides the same
`import gamekit` through `pip install omnipython-desktop`.

## Games

On a board, run `omip.install("games")` to install the games and launcher.
To install Slingshot Moon by itself, use `omip.install("game-slingshot-moon")`.
The install brings the game library with it.

To play on a desktop, follow the [desktop installation guide](https://github.com/PyDevices/games/blob/main/docs/get-started/play-on-desktop.md).

## Pygame Zero scripts

If a script imports `pgzrun`, `pgzero` or the board's pygame stand-in, use
`omip.install("gamelibs-compat")` on the board. That package brings Gamekit with
it. On a desktop, Gamekit supplies the game API through `gamekit.run()`.

## Upgrading firmware

MicroPython can find a frozen Gamekit before the copy in `/lib`. Reboot into
the updated firmware before checking the installed copy. At the REPL, use
`print(gamekit.__file__)` after importing Gamekit to see where it loaded from.

Returning to a 0.10.x installation uses the packages from that release. The
[0.10.0 guide](https://github.com/PyDevices/omnipython/blob/v0.10.0/docs/how-it-works/gamekit-on-boards.md)
describes the original packaging.
