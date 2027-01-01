# Your first program

This program draws three rectangles. It runs unchanged on a desktop and on a
board, because everything that differs between them is in the board config.

```python
from board_config import display_drv

w, h = display_drv.width, display_drv.height
print("display:", w, "x", h)

display_drv.fill(0x0000)
display_drv.fill_rect(16, 16, w - 32, h // 2 - 24, 0xF800)
display_drv.fill_rect(16, h // 2 + 8, w // 2 - 24, h // 2 - 24, 0x07E0)
display_drv.fill_rect(w // 2 + 8, h // 2 + 8, w // 2 - 24, h // 2 - 24, 0x001F)
display_drv.show()
```

In [PyDevices Workbench](https://workbench.pydevices.com/?vm=1), replace the
contents of `main.py` with this program. Click the **Run** button (the play
icon in the toolbar), or press **F5**.

Save it as `hello.py` and run it with `python -i hello.py` on a desktop, or
copy it to a board and run it there. The `-i` leaves Python at its prompt when
the program ends, so the window stays open until you leave the prompt
(Ctrl-D, or Ctrl-Z then Enter in Python on Windows).
`micropython -i hello.py` does the same. On a desktop it prints:

```text
display: 800 x 480
```

and opens a window with this in it:

![A red rectangle above a green one and a blue one, on black](../images/hello.png)

## What each line does

`from board_config import display_drv` loads the board config. On a desktop
that's the one `omnipython-desktop` installed, which opens a window; on a board
it's the one you installed for that board, which sets up its display bus and
panel. Either way you get `display_drv`, the display to draw on.

`display_drv.width` and `display_drv.height` are the screen's size in pixels.
The program works out its rectangles from them, so it fits any screen.

`fill` paints the whole screen one color, and `fill_rect(x, y, w, h, color)`
paints a rectangle. Colors are 16-bit RGB565: `0xF800` is red, `0x07E0` green,
`0x001F` blue.

`show()` puts what you drew on the screen. A desktop window or a
framebuffer-backed panel needs it; on a panel that draws as you go it does
nothing, so call it anyway and the program works on both.

## Next

- [Bring up a board](../guides/bring-up-a-board.md) when yours has no board
  config yet.
- [Displays](../guides/displays.md) for everything `display_drv` can do.
- [Write an application](../guides/write-an-application.md) to add touch,
  keys and a main loop.
