# Examples

The smallest program that shows each of OmniPython's core libraries working.
Each one says in its docstring what it needs and where it has been run.

| Example | What it shows |
|---|---|
| [appdev_simpletest.py](appdev_simpletest.py) | A timer, a tap and a key driving a box on the screen |
| [appdev_lvgl_simpletest.py](appdev_lvgl_simpletest.py) | A greeting on the LVGL screen for two seconds |
| [appdev_touch_calibrate.py](appdev_touch_calibrate.py) | Finding the touch_rotation_table for a board_config by touching four corners |
| [audiodev_simpletest.py](audiodev_simpletest.py) | Four notes from synthio through the board's speaker |
| [audiodev_mp3_player.py](audiodev_mp3_player.py) | Every MP3 file in a folder on the microSD card, one after another |
| [audiodev_voice_recorder.py](audiodev_voice_recorder.py) | The board's microphone recorded to a WAV file on the microSD card |
| [backends_simpletest.py](backends_simpletest.py) | Which display drivers OmniPython tries on this platform |
| [bledev_simpletest.py](bledev_simpletest.py) | The Bluetooth LE devices advertising nearby, on a board or a laptop |
| [bledev_battery_simpletest.py](bledev_battery_simpletest.py) | Showing a battery level and device details to any Bluetooth LE app |
| [bledev_cyclingpower_simpletest.py](bledev_cyclingpower_simpletest.py) | Being a cycling power meter for bike apps |
| [bledev_cyclingspeed_simpletest.py](bledev_cyclingspeed_simpletest.py) | Being a cycling speed and cadence sensor for bike apps |
| [bledev_environmental_simpletest.py](bledev_environmental_simpletest.py) | Being a weather sensor any Bluetooth LE app can read |
| [bledev_heartrate_simpletest.py](bledev_heartrate_simpletest.py) | Being a heart rate monitor for fitness apps |
| [bledev_improv_simpletest.py](bledev_improv_simpletest.py) | Letting a phone or computer set up the board's Wi-Fi over Bluetooth |
| [bledev_repl_simpletest.py](bledev_repl_simpletest.py) | Reaching the board's REPL over Bluetooth, behind a password |
| [bledev_filetransfer_simpletest.py](bledev_filetransfer_simpletest.py) | Copying files to and from the board over Bluetooth |
| [bledev_private_address.py](bledev_private_address.py) | Advertising under an address that changes |
| [bledev_runningspeed_simpletest.py](bledev_runningspeed_simpletest.py) | Being a running foot pod for fitness apps |
| [bledev_central_simpletest.py](bledev_central_simpletest.py) | Reading a Bluetooth LE counter and writing it a message |
| [bledev_hid_host_simpletest.py](bledev_hid_host_simpletest.py) | Reading the keys a Bluetooth keyboard sends |
| [bledev_hid_keyboard_simpletest.py](bledev_hid_keyboard_simpletest.py) | Being a Bluetooth keyboard, with Adafruit's adafruit_hid |
| [bledev_midi_controller_simpletest.py](bledev_midi_controller_simpletest.py) | Playing notes on a Bluetooth MIDI instrument |
| [bledev_midi_instrument_simpletest.py](bledev_midi_instrument_simpletest.py) | Being a Bluetooth MIDI instrument that prints the notes it gets |
| [bledev_nus_client_simpletest.py](bledev_nus_client_simpletest.py) | Sending lines over a Bluetooth serial link and reading the answers |
| [bledev_nus_server_simpletest.py](bledev_nus_server_simpletest.py) | Answering lines sent over a Bluetooth serial link |
| [bledev_peripheral_simpletest.py](bledev_peripheral_simpletest.py) | Serving a Bluetooth LE counter for a phone or a board to read |
| [boarddev_simpletest.py](boarddev_simpletest.py) | What hardware a board offers, and a setting made before it starts |
| [boardserial_simpletest.py](boardserial_simpletest.py) | The board's UART and Bluetooth serial ports |
| [httpserver_simpletest.py](httpserver_simpletest.py) | A greeting served on port 8080 |
| [bt_simpletest.py](bt_simpletest.py) | Paired phones for Bluetooth tethering |
| [btdevice_simpletest.py](btdevice_simpletest.py) | Bluetooth input devices the board can act as |
| [bthid_simpletest.py](bthid_simpletest.py) | Nearby Bluetooth keyboards, mice and gamepads |
| [camera_sensors_simpletest.py](camera_sensors_simpletest.py) | Whichever camera is fitted, opened, with one frame grabbed |
| [canio_simpletest.py](canio_simpletest.py) | A CAN frame sent and read back on one board, with no transceiver |
| [canio_two_boards.py](canio_two_boards.py) | A counter sent over a CAN bus from one board to another |
| [displaydev_simpletest.py](displaydev_simpletest.py) | Boxes and a label drawn straight on the display |
| [endpointkit_simpletest.py](endpointkit_simpletest.py) | Listing what a device can connect to, and a choice that would stop another one |
| [endpointkit_desktop.py](endpointkit_desktop.py) | Your computer's sound devices, MIDI ports and network, as they come and go |
| [espnowpeers_simpletest.py](espnowpeers_simpletest.py) | Boards nearby found over ESP-NOW, each sent a hello |
| [ethnet_simpletest.py](ethnet_simpletest.py) | A board's Ethernet port beside its Wi-Fi, ready to carry traffic |
| [events_simpletest.py](events_simpletest.py) | Input events, told apart by type, and one of your own |
| [frame_recorder_simpletest.py](frame_recorder_simpletest.py) | A desktop display recorded to an MP4 video |
| [hmilink_simpletest.py](hmilink_simpletest.py) | Two front panels kept in step with one device |
| [hmilink_device_simpletest.py](hmilink_device_simpletest.py) | A device's settings served over Wi-Fi for panels to show and change |
| [hmilink_panel_simpletest.py](hmilink_panel_simpletest.py) | A panel that connects to a device and turns its volume up |
| [hostcamera_simpletest.py](hostcamera_simpletest.py) | A photo from your computer's camera, saved as a JPEG |
| [hostnet_simpletest.py](hostnet_simpletest.py) | The network your computer is on, as an endpoint |
| [icons_simpletest.py](icons_simpletest.py) | A Material Symbols icon drawn at two sizes and printed as text |
| [icons_display.py](icons_display.py) | A grid of icons with their names on the display |
| [keys_simpletest.py](keys_simpletest.py) | Key names, a Ctrl+S shortcut, and a USB keyboard's codes |
| [lora_simpletest.py](lora_simpletest.py) | The LoRa radio in the board configuration |
| [lt8912b_simpletest.py](lt8912b_simpletest.py) | Colour bars on an HDMI monitor through an LT8912B bridge, drawn by the board over DSI |
| [lt8912b_test_pattern.py](lt8912b_test_pattern.py) | An LT8912B bridge's own test pattern, with no DSI video |
| [mdns_simpletest.py](mdns_simpletest.py) | A web service advertised on the network, and the others that answer |
| [medialink_simpletest.py](medialink_simpletest.py) | A frame of sound sent from one link to another |
| [mp4mux_simpletest.py](mp4mux_simpletest.py) | Two seconds of a 440 Hz tone written to an MP4 file |
| [multimer_simpletest.py](multimer_simpletest.py) | Two timers at once, stopped by a third |
| [orientation_simpletest.py](orientation_simpletest.py) | The screen turned to whichever way up the board is held |
| [remotedisplay_simpletest.py](remotedisplay_simpletest.py) | A display you see and use in a web browser |
| [sockets_simpletest.py](sockets_simpletest.py) | Opening a TCP socket and reading lines from a stream |
| [ssdp_simpletest.py](ssdp_simpletest.py) | What's on the network, and the board in Windows' Network folder |
| [threadnet_simpletest.py](threadnet_simpletest.py) | A Thread network formed on one board and joined from another |
| [usb_core_simpletest.py](usb_core_simpletest.py) | Vendor and product IDs on a USB host port |
| [usb_device_audio_headset.py](usb_device_audio_headset.py) | Being a USB headset that plays back what the computer plays to it |
| [usb_device_audio_simpletest.py](usb_device_audio_simpletest.py) | Being a USB microphone that sends a tone |
| [usb_device_cdc_simpletest.py](usb_device_cdc_simpletest.py) | A second USB serial port that shouts back what you type |
| [usb_device_midi_simpletest.py](usb_device_midi_simpletest.py) | Being a USB MIDI device that plays a scale and shows what it hears |
| [usb_device_net_simpletest.py](usb_device_net_simpletest.py) | A network link to your computer over the USB cable |
| [usb_device_video_simpletest.py](usb_device_video_simpletest.py) | Being a USB webcam that shows a moving grey ramp |
| [usb_host_endpoints.py](usb_host_endpoints.py) | What's plugged into the board's USB host port, by kind, as you plug and unplug |
| [usb_host_audio_main.py](usb_host_audio_main.py) | A USB sound card made the board's audio before your app starts |
| [usb_hid_simpletest.py](usb_hid_simpletest.py) | Being a USB mouse that moves the pointer around a square |
| [usb_hid_absolute_pointer.py](usb_hid_absolute_pointer.py) | Moving your computer's pointer to the corners of the screen and around a circle |
| [usb_hid_gamepad.py](usb_hid_gamepad.py) | Being a USB gamepad that works through its buttons, hat and axes |
| [usbdev_device_endpoints_simpletest.py](usbdev_device_endpoints_simpletest.py) | USB functions the board can offer a computer |
| [usbdev_host_endpoints_simpletest.py](usbdev_host_endpoints_simpletest.py) | USB devices on the host port, grouped by function |
| [vtterm_simpletest.py](vtterm_simpletest.py) | A color terminal and, where available, the board's REPL |
| [webserial_simpletest.py](webserial_simpletest.py) | A board's REPL reached over Web Serial from a browser page |
| [wifi_ap_simpletest.py](wifi_ap_simpletest.py) | A Wi-Fi network of the board's own, with a page for visitors |
| [wifi_simpletest.py](wifi_simpletest.py) | The networks in range, then joining yours |
| [wifi_station_simpletest.py](wifi_station_simpletest.py) | Joining a board's own network and reading its page |
| [wifi_manager_simpletest.py](wifi_manager_simpletest.py) | Joining a known network, and choosing whether the radio may sleep |
| [wifinet_simpletest.py](wifinet_simpletest.py) | The Wi-Fi networks in range, as endpoints a picker shows |

The ones that come in pairs, such as a central and a peripheral, are two
ends of one link: run each on its own board, or put a phone or a laptop at
the other end. midiports, palettes and pdwidgets keep
theirs in their own `examples/` folders, under `packages/`.
The full apps are in the [apps repo](https://github.com/PyDevices/apps).
