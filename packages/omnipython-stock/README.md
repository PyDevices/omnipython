# omnipython-stock

omnipython-stock is the part of OmniPython that runs on the official
MicroPython-compatible and CircuitPython-compatible firmware, with nothing
built in: displays, widgets, a display in the browser, timers, input, Wi-Fi
and discovery, in one install.

On a board with Wi-Fi, once `omip` is on it
([Install](../../docs/get-started/install.md)):

```python
import omip

omip.install("omnipython-stock")
```

This installs compiled `.mpy` files from the package index, using about half
the flash of source: approximately 1.08 MB versus 1.97 MB on a filesystem
with 4 KB blocks. You can also use
`mip.install("omnipython-stock", index="https://lib.omnipython.org", target="lib")`
or run `mcuctl omip omnipython-stock` from your computer. To install source
from `main`, use
`omip.install("github:PyDevices/omnipython/packages/omnipython-stock")`.

That's about 140 files. On MicroPython it also brings the buses the panel
drivers talk through: `spibus`, `i2cbus` and `i80bus` for 8080 parallel
panels. CircuitPython uses its own `FourWire`, `I2CDisplayBus` and
`ParallelBus`.

`alarm` needs MicroPython 1.29 or newer on an ESP32.

A board config installed after it with `omip` takes its libraries from this
package, rather than installing `omnipython` over it. Its display and input
work. `audio_out` and Bluetooth audio need OmniPython firmware, and so does
`pcm_out` on a board whose codec needs a master clock; each says so when you
ask for it.

This puts a display in any browser on the board's network:

```python
import multimer
import wifi_manager
from displaydev.remotedisplay import RemoteDisplay

wifi_manager.connect()
display = RemoteDisplay(320, 240, port=8080)
display.fill_rect(0, 0, 160, 120, 0xF800)
display.fill_rect(160, 0, 160, 120, 0x07E0)
display.show()
multimer.sleep_ms(120000)
```

```text
wifi_manager: joining my-network
wifi_manager: connected to my-network as 192.0.2.20
displaydev: Initializing RemoteDisplay...
displaydev: RemoteDisplay initialized.
displaydev.remotedisplay: Display at http://192.0.2.20:8080/display/ and http://omnipython-c6d8c0.local:8080/display/
```

The page shows red and green side by side.

[Docs](../../docs/stack.md) · [Examples](../pdwidgets/examples) · [Roadmap](../../ROADMAP.md)

OmniPython is made by [PyDevices](https://pydevices.com).
