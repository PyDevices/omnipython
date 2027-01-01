# multimer

One `machine.Timer`-shaped `Timer`, one clock, and one dispatcher, on every
interpreter OmniPython runs on: CPython, MicroPython (boards, unix, windows,
wasm) and CircuitPython.

Canonical source: [omnipython/lib/multimer](https://github.com/PyDevices/omnipython/tree/main/lib/multimer).

For a complete program to start from, see [multimer_simpletest.py](https://github.com/PyDevices/omnipython/blob/main/examples/multimer_simpletest.py).

## Install

### CPython (PyPI)

```bash
pip install omnipython
```

`omnipython` is one distribution covering the whole core `lib/` tree.

### MicroPython (MIP)

```python
import omip

omip.install("multimer")
```

`omip` comes with OmniPython firmware. On other MicroPython firmware, run
`mip.install("github:PyDevices/omnipython/lib/omip.py")` once to put it on the board.

## Quick start

```python
import multimer
from multimer import Timer

tim = Timer(-1)
tim.init(mode=Timer.PERIODIC, period=500, callback=lambda t: print("tick"))

multimer.sleep_ms(3000)      # or end the script and look at it from >>>
multimer.report()
```

Callbacks run on the main thread at a safe point on every host; the script
can end and the timers keep firing at the prompt. Importing `multimer`
touches nothing until the first timer is armed.

### Threads on ESP32

A callback on a board can run on any Python thread, on top of that thread's
stack, and a `_thread` on ESP32 gets only 5 KB by default. So when the first
timer is armed, multimer raises `_thread`'s default to 12 KB (a larger setting
is left alone). A thread started before that keeps the smaller stack. If you
start one that early, set the size yourself first:

```python
import _thread

_thread.stack_size(12 * 1024)
_thread.start_new_thread(draw_loop, ())
```

On a board without PSRAM, each thread's stack comes from the internal RAM that
Wi-Fi also uses, so the larger size means fewer threads. On an ESP32-S3 without
PSRAM running MicroPython v1.30.0, with the Wi-Fi interface active, 5 threads
started at 5 KB and 2 at 12 KB before `OSError: can't create thread`. A program
that needs more can set a smaller size after arming its first timer, at the
risk that a callback landing on one of those threads overflows its stack.

Calling `_thread.stack_size()` with no argument sets the default back to 5 KB
as it returns it. To read it and keep it, pass the value back:
`size = _thread.stack_size(); _thread.stack_size(size)`.

**Everything else — the wake sources per host, `hold()`, `schedule()`,
`keepalive`, `repl()` for hosts with no prompt, and the introspection — is in
[docs/guides/timers.md](https://github.com/PyDevices/omnipython/blob/main/docs/guides/timers.md).**

## Links

- [Documentation — multimer](https://github.com/PyDevices/omnipython/blob/main/docs/guides/timers.md)
- [Run things in the background](../../docs/guides/background-tasks.md)
- [Source](https://github.com/PyDevices/omnipython/tree/main/lib/multimer)
- [Issues](https://github.com/PyDevices/omnipython/issues)
- Related: `omnipython-pygraphics`, `omnipython-desktop`

## License

MIT — see [LICENSE](https://github.com/PyDevices/omnipython/blob/main/LICENSE).
