# OmniPython

This library is the part of OmniPython that talks to hardware: displays, touch,
audio, USB, Bluetooth LE, Wi-Fi and timers, with one board config per board
and the same program on MicroPython-compatible boards, CircuitPython-compatible
boards, a desktop, a browser and an Android phone.

## Get started

- [Install](get-started/install.md)
- [Your first program](get-started/first-program.md)
- [Questions](faq.md)

## Guides

- [Bringing up a board](guides/bring-up-a-board.md)
- [App and board config](guides/write-an-application.md)
- [Displays](guides/displays.md)
- [Show a display in a browser](guides/show-a-display-in-a-browser.md)
- [appdev](guides/the-app-loop.md)
- [multimer](guides/timers.md)
- [Run things in the background](guides/background-tasks.md)
- [Upgrade multimer from OmniPython 0.5](guides/upgrade-multimer-from-0.5.md)
- [Move your Wi-Fi settings out of secrets.py](guides/upgrade-wifi-from-secrets.md)
- [Portable audio](guides/audio.md)
- [USB, both ways round](guides/usb.md)
- [bledev: Bluetooth Low Energy](guides/bluetooth-le.md)
- [Bluetooth LE: REPL, files, pairing, MIDI and HID](guides/bluetooth-le-services.md)
- [Bluetooth keyboards, mice and gamepads](guides/bluetooth-input.md)
- [The board's name](guides/board-name.md)
- [wifi_manager](guides/wifi.md)
- [mdns](guides/mdns.md)
- [Sleep and wake](guides/sleep-and-wake.md)
- [medialink: audio between devices](guides/medialink.md)
- [hmilink: any screen as a device's front panel](guides/hmilink.md)
- [mp4mux: video and sound into an MP4 file](guides/mp4mux.md)
- [Using LVGL with OmniPython](guides/lvgl.md)
- [vtterm: a terminal on a display](guides/vtterm.md)
- [castdisplay: cast an app to a TV](https://github.com/PyDevices/apps/blob/main/docs/guides/cast-to-a-tv.md)
- [omnipython-desktop](guides/run-on-the-desktop.md)
- [Direct MicroPython WebAssembly](guides/run-in-the-browser.md)
- [PyScript and Pyodide](guides/run-in-pyscript.md)
- [Android](guides/run-on-android.md)
- [Jupyter Notebook](guides/run-in-jupyter.md)
- [Run the tests](guides/run-the-tests.md)
- [Troubleshooting](guides/troubleshooting.md)

## Reference

- [The stack: everything you can import or run](stack.md)
- [USB support](reference/usb-support.md)
- [CircuitPython APIs on MicroPython and CPython](reference/circuitpython-apis.md)
- [Bluetooth LE support](reference/bluetooth-le-support.md)
- [vtterm escape codes](reference/vtterm-escape-codes.md)
- [vtterm keys](reference/vtterm-keys.md)
- [castdisplay](https://github.com/PyDevices/apps/blob/main/docs/reference/castdisplay.md)
- [API reference](https://docs.omnipython.org/en/latest/reference/index.html)
- [Other modules](modules.md)
- [omip package.json](reference/omip-package-json.md)
- [Board peripherals contract](boards/board-contract.md)
- [Board configs](boards/board-configs.md)
- [Tested boards](boards/tested-boards.md)
- [Arduino GIGA R1 WiFi with the Display Shield](boards/arduino-giga-display-shield.md)
- [Display drivers](boards/display-drivers.md)
- [Touch drivers](boards/touch-drivers.md)
- [Wokwi hardware reference](boards/wokwi.md)

## How it works

- [How OmniPython fits together](how-it-works/index.md)
- [Architecture](how-it-works/architecture.md)
- [The PyDevices ecosystem](how-it-works/ecosystem.md)
- [Display backend internals](how-it-works/displaydev-internals.md)
- [multimer internals: the dispatcher and the wake sources](how-it-works/multimer-internals.md)
- [bledev internals: writing a backend](how-it-works/bledev-internals.md)
- [vtterm internals](how-it-works/vtterm-internals.md)
- [gamekit on ESP32 boards](how-it-works/gamekit-on-boards.md)
- [How casting works](https://github.com/PyDevices/apps/blob/main/docs/how-it-works/casting.md)

## Changelog

- [Changelog](changelog.md)
