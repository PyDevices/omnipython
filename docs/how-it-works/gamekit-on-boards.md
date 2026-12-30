# Gamekit on ESP32 boards

Install Gamekit from the [OmniPython library index](https://lib.omnipython.org/)
on a board with a framebuffer screen. On firmware with no frozen copy of
Gamekit, run this at the REPL:

```python
import omip
omip.install("gamekit")
```

The desktop package provides the same `import gamekit` through
`pip install omnipython-desktop`.

## Pygame Zero scripts

If a script imports `pgzrun`, `pgzero` or the board's pygame stand-in, use
`omip.install("gamekit-compat")` on the board. That package brings Gamekit with
it. On a desktop, Gamekit supplies the game API through `gamekit.run()`.

## Upgrading firmware

MicroPython can find a frozen Gamekit before the copy in `/lib`. Reboot into
the updated firmware before checking the installed copy. At the REPL, use
`print(gamekit.__file__)` after importing Gamekit to see where it loaded from.

To return to a 0.10.x library, install its exact Gamekit version from the index
and use matching versions of Gamekit and its compatibility package. The
[0.10.0 guide](https://github.com/PyDevices/omnipython/blob/v0.10.0/docs/how-it-works/gamekit-on-boards.md)
describes the original packaging.
