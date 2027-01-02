## v0.11.1.dev7 (2027-01-02)

- Library lock: carry audiodsp 0.7.1.dev7 (#1876)
- docs: stack page follows the apps-small row (#1875)

## v0.11.1.dev6 (2027-01-02)

- Document round displays and accept the browser panel shape (#1873)

## v0.11.1.dev5 (2027-01-02)

- audiodev: paused stays false when the output's pause raises (#1871)
- endpointkit: keep saved choices during an in-progress auto-pick (#1869)
- STMPE610: retry an invalid hardware SPI chip ID once (#1868)
- endpointkit: keep manual audio choices over late USB discovery (#1865)
- omip: check module origins when probing firmware (#1863)
- Release workflows: verification waits for PyPI's file list (#1862)

## v0.11.1.dev4 (2027-01-02)

- Library lock: carry audiodsp 0.7.1.dev6 (#1858)
- medialink: connect()'s stub says the link's retries set its default count (#1859)
- Bluetooth and MediaLink: keep a speaker's link; retry a lost hello (#1849)
- Release workflows: verification waits for PyPI's index (#1857)

## v0.11.1.dev3 (2027-01-01)

- endpointkit: save empty choices only when explicitly cleared (#1854)
- Identify the Workbench Run control in the first-program guide (#1855)
- omip: honor dependencies installed ahead of firmware (#1852)
- endpointkit: keep saved connections through startup (#1853)
- multimer: how many threads fit at 12 KB on an ESP32 without PSRAM (#1850)
- endpointkit: remember a device declined with Undo after a restart (#1848)
- USB: one install line for the HID examples; CircuitPython host in the guide (#1846)

## v0.11.1.dev2 (2027-01-01)

- midiports: make new providers available before callbacks (#1844)
- releases: verify published OmniPython packages (#1842)
- Getting started: try the examples in Workbench (#1843)
- appdev tests: keep the service tick out of the LVGL poll test (#1841)
- drivers.toml: a new key waits for a release that reads it (#1840)
- appdev: let board configs control USB host startup (#1834)
- Drivers: bring the libraries a driver imports (#1839)
- appdev: follow USB and Bluetooth gamepads (#1832)
- endpointkit: choose sound and MIDI devices as they arrive (#1833)
- endpointkit: forget paired Bluetooth input devices (#1835)

## v0.11.1.dev1 (2027-01-01)

- Gate: count other jobs named gate or evaluate (#1829)
- audiodev: play the new tail when the old pump has just stopped (#1827)
- Docs: regenerate Stack for the Games cutover (#1828)
- Index: mark the packages that need LVGL, numpy, USB host, CAN or a camera (#1826)
- omip: refuse a package whose firmware needs the board lacks (#1824)
- Driver packages: index-deps brings the libraries a driver imports (#1823)
- pcd8544: keep it with the CircuitPython-only drivers (#1822)
- omip: catch a package folder that hides a native module (#1820)
- Gate: decide from events and never hold a runner while other checks wait (#1819)
- multimer: on ESP32, give new threads 12 KB of stack so a callback doesn't reset the board (#1815)
- http-display 0.1.2: the displaydev 0.11.0 floor (#1814)

## v0.11.0 (2027-01-01)

- frequencyio: measure counter windows in microseconds (#1813)
- usb_hid: installing it on MicroPython also brings usb-device-hid (#1812)
- omip: protect native modules and keep desktop packages off boards (#1809)
- lib-lock.json: audiodsp v0.7.1.dev4 (#1806)
- ESP32-P4 Touch LCD 4B: the mck probe never runs on firmware with the pump driver (#1802)
- audiodev: I2S byte clock counts the ESP32 DMA ring's silent first lap (#1798)
- omip: say which native build a reinstall keeps (#1793)
- omip: use armv6m natives on soft-float ARM firmware (#1792)
- FeatherS3 board configs: battery divider is 442k over 160k (#1801)
- omip: suggest the app- name when a bare app name is missing (#1794)
- ESP32-P4 4B: the speaker plays on stock MicroPython by clocking the ES8311 from BCLK (#1797)
- omip: native installs on MicroPython v1.30.0 and later releases (#1799)
- audiodev: I2S output estimates lost_bytes from its byte clock (#1775)
- Stock ROMFS image: pdwidgets, ch422g and ili9341 install from the index (#1796)
- httpserver stubs: Route.remove says an announcement keeps the server up (#1791)
- httpserver: keep announced boards serving after the last route (#1790)
- audiodev: AudioOut plays a large single block in full over a PaceOutput (#1778)
- audiodev: a board's pcm_out().write() waits for room instead of dropping (#1774)
- Bring-up guide: stock firmware needs omnipython-stock for a display's bus module (#1783)
- httpserver: announce() lets the board's page answer before the first route (#1785)
- FeatherWing HX8357 on FeatherS3: LEDs, BOOT button, battery, UART, microSD, USB device and sleep roles (#1772)
- WT32-SC01 Plus config: usb_device says what's missing (#1780)
- WT32-SC01 Plus: speaker, RS485, USB device and sleep roles (#1770)
- Hosyond ESP32-S3 2.8: speaker, microphone, UART, sleep and USB device roles (#1769)
- audiodev: I2S write() waits for DMA room instead of failing (#1768)
- docs: stack page links jpegio, pixelops and tsmux to their own repositories (#1766)
- docs: stack page links svgio, pymunk and picotts to their own repositories (#1765)
- CI: a gate job that waits for every other check (#1764)
- docs: stack page lists the native module repositories; gamekit links at v0.10.1.dev4 (#1763)
- Stack page: list the packages the index serves today (#1761)
- Dependency floors: generate OmniPython requirements from one source (#1758)
- FeatherS3: share DMA SPI with FeatherWing touch (#1759)
- Package workflows: validate publish tags and watch all stubs (#1757)
- Gamekit: move the engine to gamelibs for 0.11.0 (#1754)
- displaydev: serve browser displays as HttpDisplay (#1755)
- 0.11.0: Rename boardweb to httpserver (#1753)
- SDL2: load Homebrew dylibs on macOS (#1760)
- boarddev: configure ESP-Hosted SDIO wiring and P4X-EYE generic C6_WIFI support (#1756)
- appdev.lvgl: retire DIRECT displays before painting released framebuffers (#1752)
- Document Gamekit background Vorbis decoding on ESP32-P4 (#1751)

## v0.10.1.dev4 (2026-12-30)

- Library lock: pin audiodsp 0.7.1.dev3 (#1749)
- gamekit: use the native Vorbis worker for eligible files (#1737)
- P4 board configs: document compatible firmware (#1747)
- P4 firmware: document USB device routing and variant selection (#1748)
- Release interpreters: micropython for macOS on Apple silicon (#1646)
- XIAO ESP32S3: nodisplay board config (#1622)
- Hosyond ESP32-S3 2.8 inch touch display: board config (#1621)
- Dev Kit board packages: supply SDMMC settings (#1746)

## v0.10.1.dev3 (2026-12-29)

- Pin audiodsp libraries to 0.7.1.dev2 (#1744)

## v0.10.1.dev2 (2026-12-28)

- Select P4 USB device routing from the board config (#1741)

## v0.10.1.dev1 (2026-12-28)

- Pin audiodsp libraries to 0.7.1.dev1 (#1739)
- gamekit: document ESP32-P4 speed, Ogg on ESP32 and longer music buffers (#1738)
- gamekit: a board's touch panel is the left mouse button (#1729)
- gamekit: Game.close() forgets the finished game's hooks (#1736)
- gamekit: a game can take the display's size, and an Actor can be sized in pixels (#1735)
- gamekit: a host can give a game its audio output (#1734)
- gamekit: Game.close() finishes a game so the next one starts clean (#1733)
- gamekit: audio is serviced while the panel presents the frame (#1722)
- gamekit: pad buttons dismiss the controls card, and pads can be remapped (#1732)
- gamekit: fixed60 chooses itself; slow updates no longer spiral (#1731)
- P4 DEV-KIT: the 3.5 mm jack is differential, so feed mixers one channel (#1727)
- Board config: esp32-p4-eth with the lcdwiki 5-DSI-A display (#1724)
- Locks: audioinstruments 0.6.0 and applibs 0.3.0 (#1721)
- fbdisplay: refresh_period_ms follows the panel's own frame period (#1718)
- board configs: wlan and ble roles on the Wi-Fi boards that lacked them (#1719)
- gamekit: labels that fit, itemgetter, star-import random, longer loop buffers (#1711)
- gamekit: call update once a frame, with fixed60 for 60 Hz logic (#1710)
- gamekit: draw shapes and text in the sprite batch (#1709)
- gamekit: draw a frame's sprites in one call (#1706)
- Network discovery: boards without a Wi-Fi radio start without a stall (#1715)
- Board config: nodisplay/esp32-p4-eth for the Waveshare ESP32-P4-ETH (#1716)
- gamekit: storage.save() writes the file on MicroPython (#1705)
- gamekit: clear, copy and enlarge frames on the P4 accelerator (#1698)

## v0.10.0 (2026-12-28)

- Roadmap: swapping the display on a board with a display connector (#1713)
- Floors and lock: the pygraphics, audiodsp and audioeffects finals (#1703)
- gamekit: stubs match pcm_for_mixer and call_with_seconds (#1707)

## v0.10.0rc63 (2026-12-27)

- gamekit: games sent with mcuctl run keep their frame rate on MicroPython (#1696)

## v0.10.0rc62 (2026-12-27)

- gamekit audio: free the sample-rate converter when its voice stops (#1693)

## v0.10.0rc61 (2026-12-27)

- gamekit: sound on speakers that offer only some rates (Tab5, CoreS3) (#1691)
- gamekit: a game run from the computer works on a MicroPython board (#1690)

## v0.10.0rc60 (2026-12-27)

- gamekit: sound on a board's own speaker with nothing to register (#1686)
- gamekit: compressed music and sounds no longer stop after a few frames (#1685)
- CI: the board smoke test runs on unix MicroPython instead of skipping (#1681)
- Locks: follow the newest releases the Release firmware run built from (#1665)

## v0.10.0rc59 (2026-12-25)

- tests: retry pinned adafruit fetches on transient 5xx and 429 (#1679)
- rp2040-touch-lcd-1.28: tested on Waveshare RP2040-Touch-LCD-1.28 (#1678)

## v0.10.0rc58 (2026-12-25)

- P4 dev kit, KeDei 5": a pixel clock its one DSI lane can carry (#1673)
- Roadmap: LVGL apps keep their pace through a garbage collection (#1672)

## v0.10.0rc57 (2026-12-25)

- boardssdp: answer M-SEARCH bursts without stalling the scheduler (#1670)
- pgzrun: claim Python 3.6 so games that check for it start (#1668)
- CI: check a Release pull request's version and changelog (#1663)

## v0.10.0rc56 (2026-12-25)

- gamekit: load and scale pictures natively where pngio and pygraphics can (#1656)

## v0.10.0rc55 (2026-12-25)

- Locks: follow the newest releases the Release firmware run built from (#1660)
- um_feathers3: tested on a FeatherS3 (#1659)
- P4 dev kit: ethernet() withdraws the BOOT button role (#1655)
- usb_hid: gamepad and other devices no longer present as a boot keyboard (#1657)

## v0.10.0rc54 (2026-12-25)

- mark_tested: a speakerless board's audio_out is skipped, and --skip adds to the defaults (#1653)
- appdev.lvgl: idle touch reads skip their Python work, so LVGL turns more often (#1652)
- esp32_generic: tested on a QT Py ESP32 Pico with no panel (#1650)

## v0.10.0rc53 (2026-12-24)

- board configs: headless board_peripherals for five boards with add-on screens (#1648)

## v0.10.0rc52 (2026-12-24)

- Release interpreters: micropython for Linux aarch64 (#1639)
- Qualia ESP32-S3 RGB666: a board package for use with no panel (#1644)
- S31 touch LCD 4.3C: sdcard() says when the SD slot is held (#1640)
- gamekit: PNG alpha read in a fraction of the time; scaled copies sized to the screen (#1637)
- P4 boards: sdcard() says when the SD slot is held (#1633)
- bq27220: a gauge that is off the bus reads as no battery (#1636)
- tests: the next() scan skips host tools, docs and manifests (#1635)
- omip: board-side install runs on CircuitPython (#1634)
- Android guide: describe OmniPython Apps and how it updates itself (#1628)
- install docs: verify with omip after a pip install (#1625)
- install docs: say which platforms the MicroPython desktop route covers (#1626)

## v0.10.0rc51 (2026-12-24)

- Locks: follow the newest releases the All-apps browser page run built from (#1619)
- USB: untested serial chips noted; MCP2222 and CircuitPython MIDI on the roadmap (#1618)
- Wi-Fi guides: webrepl_cfg.py also holds BASE, which opens Workbench from the board's page (#1617)

## v0.10.0rc50 (2026-12-24)

- libbuild: an app's dependency on its bundle may be a floor at or below the release (#1615)
- CONTRIBUTING: move lib-lock.json to the newest releases with one command (#1612)
- Library index: say what lib-lock.json is for (#1614)
- examples: ethnet_simpletest tested with an Ethernet link and a DHCP address (#1613)
- stack: usbdev-device-endpoints runs on CircuitPython too (#1599)
- ROADMAP: open an app on a TV with DIAL (#1611)
- P4X-EYE: the flash LED stays off at boot (#1610)

## v0.10.0rc49 (2026-12-24)

- boarddev: name() lists the OSError an Android phone raises with no files folder (#1607)
- boarddev: keep an Android phone's saved name in the app's files folder (#1606)
- midiports.android: store a late-opened device or close it under one lock (#1604)
- boarddev: name an Android phone from its ANDROID_ID (#1603)
- ci: bump actions/setup-node from 6 to 7 in the actions group (#1583)
- midiports: an Android phone's MIDI devices in the MIDI pickers (#1598)
- omip: GitHub installs of USB device packages work on CircuitPython (#1601)
- usbdev cpusb: offer USB roles on CircuitPython, applied at the next reset (#1594)
- usbdev cpboot: apply ticked USB roles at each CircuitPython start (#1591)
- audiodev: an Android phone's speaker, microphones and headsets in the sound pickers (#1592)

## v0.10.0rc48 (2026-12-24)

- Library packages: pin audiodsp rc14 (#1596)
- Docs: what a first library build and the stock ROMFS test need (#1595)
- Wi-Fi guide: Setup's phone hotspot isn't offered on CircuitPython (#1593)
- Connections: allow the microphone and the camera from the Pair list (#1590)
- Library packages: pin Apps rc35 (#1587)
- Roadmap: faster Pygame Zero games on boards (#1588)

## v0.10.0rc47 (2026-12-23)

- gamekit: Enum classes iterate on boards without @finish (#1585)

## v0.10.0rc46 (2026-12-23)

- gamekit-compat: itertools islice, product and cycle on boards (#1580)
- pygame stand-in: transform.scale onto the screen at the screen's scale, natively (#1582)
- gamekit: paint letterbox bars once per buffer (#1581)

## v0.10.0rc45 (2026-12-23)

- wifi_manager: a CircuitPython hotspot drops the station so phones can join (#1576)
- Library packages: pin Apps rc33 (#1577)

## v0.10.0rc44 (2026-12-23)

- gamekit-compat: Cavern, Memory, Stars and Tron run on MicroPython boards (#1574)
- Library packages: pin pygraphics rc6 (#1573)
- gamekit: load desktop sprites while the speaker waits (#1566)

## v0.10.0rc43 (2026-12-23)

- gamekit: reuse resized surfaces and set text between draws (#1571)
- displaydev: desktop windows scale a smaller source frame (#1570)

## v0.10.0rc42 (2026-12-23)

- gamekit: draw clipped sprites and opaque backgrounds faster (#1567)
- endpointkit: restore Bluetooth device roles when opted in (#1568)

## v0.10.0rc41 (2026-12-23)

- endpointkit: a page's grants and serial ports are devices to pair (#1560)

## v0.10.0rc40 (2026-12-23)

- omnipython-desktop: install pygraphics on macOS (#1561)
- Library packages: pin pygraphics rc5 (#1562)

## v0.10.0rc39 (2026-12-23)

- gamekit: install input modules with mip (#1559)
- gamekit: count play frames and scale the controls card (#1556)
- Stack page: Setup runs on a board with no screen too (#1557)
- SDLDisplay: reduce frame time in WSLg windows (#1554)
- Library packages: pin audiodsp rc13, instruments rc8 and Apps rc31 (#1551)
- gamekit: show a controls card before play (#1552)
- Wi-Fi guide: set a board up with the Setup app (#1553)
- gamekit: play mono sounds, and pip brings SDL2 on Linux (#1548)

## v0.10.0rc38 (2026-12-23)

- SDLDisplay: clean up after partial initialization (#1547)
- PGDisplay: present RGB565 frames with a bulk copy (#1546)

## v0.10.0rc37 (2026-12-23)

- gamekit: run Pygame Zero games with its own pygame on desktop (#1543)
- Stack: show install methods for the moved modules (#1526)
- Stack: show the Media Player and Text Editor MIP commands (#1539)

## v0.10.0rc36 (2026-12-23)

- lib-lock: applibs 0.2.1rc30 (#1540)
- endpointkit: use Classic Bluetooth keyboard and mouse together (#1538)

## v0.10.0rc35 (2026-12-23)

- endpointkit: Bluetooth keyboards, mice and gamepads pair from one scan (#1536)
- endpointkit: discover peers and pair a device from one list (#1535)
- omip: remove empty directories after package upgrades (#1534)
- wifi_manager: open a captive hotspot for an app's setup page (#1533)

## v0.10.0rc34 (2026-12-23)

- OmniPython: use Apps 0.2.1rc29 with the moved modules (#1531)

## v0.10.0rc33 (2026-12-22)

- Release PRs: changelog counts from the last v tag, not a package tag (#1530)
- Stack: find seven modules at their top-level source paths (#1529)
- wifi_manager: offer Android sign-in on CircuitPython setup Wi-Fi (#1523)
- Stack: list Media Player, Text Editor and Setup (#1521)
- wifi_manager: offer Android sign-in on ESP32 setup Wi-Fi (#1519)
- pdwidgets: prepare 0.0.27rc2 for the top-level imports (#1527)
- omnipython: finish moving the public modules to top level (#1510)

## v0.10.0rc32 (2026-12-22)

- lib-lock: pin the pymunk native module at pymunk-v0.1.0 (#1522)
- endpointkit: list and forget absent saved devices (#1520)

## v0.10.0rc31 (2026-12-22)

- wifi_manager: serve Wi-Fi setup on the board web server (#1514)
- endpointkit: a Screen service for cast targets (#1516)

## v0.10.0rc30 (2026-12-22)

- endpointkit: restore saved ticks and list absent devices (#1511)
- boardweb: add captive routing and request authorization (#1508)
- Release: hold OmniPython index and page dispatches (#1512)
- Stack: list boardweb at its top-level import (#1509)
- midiports: exercise the RTP-MIDI default name (#1507)
- usbdev: reconnect once for grouped USB roles (#1497)
- BLE MIDI: run the WebAssembly fake-radio checks under Node (#1500)

## v0.10.0rc29 (2026-12-22)

- All Apps: build with applibs from Apps 0.2.1rc28 (#1504)

## v0.10.0rc28 (2026-12-22)

- interpreters: pin omnipython-builds at e89cdfbf for Wasm Asyncify fix (#1502)

## v0.10.0rc27 (2026-12-22)

- boardweb: import the shared web server at the top level (#1494)
- midiports: group input and output services by port (#1489)
- Docs: list Now Playing and Spectrum in the stack (#1492)
- CI: run USB host endpoint checks on MicroPython (#1498)
- usbdev: group USB interfaces by device and port (#1488)
- endpointkit: apply grouped choices together (#1493)
- Docs: qrio installs with mip and runs on stock MicroPython Unix x64 (#1496)
- audiodev: group Bluetooth audio by peer address (#1485)
- endpointkit: enable device services before choosing them (#1491)
- wifi_manager: scan, join one network and check its address (#1490)

## v0.10.0rc26 (2026-12-22)

- endpointkit: list devices and their services (#1483)
- lib-lock: pin the qrio native module at qrio-v0.1.0
- endpointkit: describe provider roles and service kinds (#1482)

## v0.10.0rc25 (2026-12-22)

- CircuitPython: carry the LVGL 9.6 screen and transition fixes (#1480)
- Feather ESP32-S3 matrix (MicroPython): battery role for the MAX17048 or LC709203F (#1478)
- Stack page: Power row covers the BQ27220, MAX17048 and LC709203F fuel gauges (#1476)
- drivers: MAX17048 and LC709203F fuel gauges (#1477)

## v0.10.0rc24 (2026-12-22)

- Windows interpreter: support a default argument to next() (#1473)
- audiodev: Windows and SDL capture queued_size count what the device holds (#1472)
- Feather ESP32-S3 matrix (CircuitPython): battery role for the MAX17048 or LC709203F (#1471)
- List pixelops on the stock MicroPython stack page (#1468)
- gamekit on boards: pymunk steps 100+ bodies on the P4 main task (#1469)

## v0.10.0rc23 (2026-12-22)

- pixelops: lock the native module at pixelops-v0.1.0 (#1466)
- remotedisplay tests: pump multimer on one thread instead of racing (#1464)
- omip tests: cover Giga representation C against ARM fallbacks (#1465)
- List audiovorbis ARM targets on the stack page (#1463)
- Stack page: list jpegio and svgio as stock MicroPython packages (#1458)

## v0.10.0rc22 (2026-12-22)

- lib-lock: pin the svgio native module at svgio-v0.1.0 (#1460)
- docs: add ESP32-P4, S31, and S3 board performance table for gamekit (#1459)
- lib-lock: pin the jpegio native module at jpegio-v0.1.0 (#1457)
- Stack: show how to install tsmux and picotts on stock MicroPython (#1456)
- docs: note direct-painter buffer sync in FBDisplay.framebuffers() (#1455)

## v0.10.0rc21 (2026-12-22)

- Package index: pin native tsmux for stock MicroPython (#1453)
- Pin the picotts native release in the package index (#1452)
- docs: regenerate stack.md for pymunk row (#1443)
- gamekit: draw directly into double-buffered back buffer and use blit_alpha for text (#1442)
- docs: regenerate stack.md for ttfio mip package (#1451)
- docs: add gamekit and gamekit-compat to stack.md with simpletests (#1450)

## v0.10.0rc20 (2026-12-22)

- Package index: pin native releases with verified representations (#1445)
- canio: OmniPython's ESP32 firmware has machine.CAN from 0.10.0rc10 (#1446)
- gamekit: non-blocking browser host loop via multimer (#1444)
- gamekit: add gamekit game engine and gamekit-compat packages (#1437)
- Tests: the stock bytecode test runs on a stock interpreter (#1441)
- omip: match native packages to the firmware object representation (#1440)
- ttfio: pin the native module for the package index (#1438)
- P4X-EYE: a deep sleep that raises gives the camera and C6 enables back (#1434)
- svgio: add angle parameter to desktop and browser open() (#1435)

## v0.10.0rc19 (2026-12-21)

- alarm: sleep until a time or a pin on MicroPython, as on CircuitPython (#1428)
- Stack page: list alarm (#1426)
- T-Watch S3, P4X-EYE: sleep() takes its pin wakes back off when it raises (#1432)

## v0.10.0rc18 (2026-12-21)

- wifi_manager: join Wi-Fi from a QR code on camera boards (#1400)
- Stack: list qrio QR code decoding (#1401)
- docs: list package index install for omnipython-stock on stack page (#1429)

## v0.10.0rc17 (2026-12-21)

- omnipython-stock: publish compiled .mpy package on the package index (#1425)

## v0.10.0rc16 (2026-12-21)

- lib-lock: bump applibs to v0.2.1rc25 (#1423)
- mip index: declare missing deps for vtterm, pdwidgets, and audioeffects (#1422)
- Touch LCD 7 and 4.3: can() closes the bus when the USB-to-CAN switch fails (#1421)

## v0.10.0rc15 (2026-12-21)

- docs: specify omip package.json keys (#1417)
- docs: start install guide from stock MicroPython and mark stack rows (#1416)
- canio: CircuitPython's CAN bus API on MicroPython (#1410)

## v0.10.0rc14 (2026-12-21)

- wifi_manager: join from settings.toml on both interpreters (#1408)
- Teensy 4.1 HUB75: wire RGB and clock to the same GPIO port (#1414)
- Feather ESP32-S3 HUB75: expose lazy board peripheral roles (#1413)

## v0.10.0rc13 (2026-12-21)

- appdev: start RemoteDisplay automatically when no board_config is installed (#1411)

## v0.10.0rc12 (2026-12-21)

- small-io: cross-interpreter machine, onewire, frequencyio and nvs (#1405)
- boarddev: MicroPython boards read their options from settings.toml (#1407)

## v0.10.0rc11 (2026-12-21)

- HUB75: use FeatherWing pin maps and verify framebuffer drawing (#1402)
- Stack page: gifio installs with mip gifio (#1398)

## v0.10.0rc10 (2026-12-21)

- lib-lock: gifio-v0.1.0 native module for stock MicroPython (#1396)
- Stack page: gifio and gifio for CPython (#1395)
- gifio: play and record animated GIFs on a desktop, over Pillow (#1394)
- esp32-p4-wifi6_lt8912b-hdmi: tested and published; omip says where untested configs are (#1393)

## v0.10.0rc9 (2026-12-18)

- lib-lock: audiodsp v0.6.21rc10 (#1390)
- Stack page: Stompbox, one live effect with a bypass switch (#1384)
- Stack: Calculator joins the apps you can run (#1388)

## v0.10.0rc8 (2026-12-18)

- appdev.lvgl: apps hear Ctrl+M, F9 and other shortcuts by name (#1387)

## v0.10.0rc7 (2026-12-18)

- audiodev: volume scaling and browser cushion under Pyodide (#1385)
- stack: MultiFX replaces Stompbox (#1382)

## v0.10.0rc6 (2026-12-17)

- medialink: finding peers no longer stalls the screen for two seconds (#1380)

## v0.10.0rc5 (2026-12-17)

- lib-lock: audiodsp v0.6.21rc9 (#1377)
- lib index: stock mip installs the app libraries without recursing (#1373)
- remotedisplay: a tap's result reaches the browser sooner (#1374)

## v0.10.0rc4 (2026-12-17)

- lib-lock: apps v0.2.1rc16 (#1372)
- usbdev.host.audio: plays through Bluetooth Classic's memory squeeze (#1371)
- lib-lock: pygraphics v0.3.1rc2 (#1370)

## v0.10.0rc3 (2026-12-16)

- bledev.security: list bonded BLE peers by address (#1368)
- endpointkit: ESP-NOW and Thread stay off until their kind is scanned (#1367)
- examples: a simpletest for every module, each running where it claims (#1364)
- omip: keep files recorded under a relative path when reinstalling (#1366)

## v0.10.0rc2 (2026-12-16)

- lib-lock: audiodsp rc8 and audioeffects rc6 (#1362)
- audiocomponent: list firmware and Web support (#1360)
- docs: I2SOut's extras are on audioutility.I2SOut (#1359)
- tests: the pump fakes' comments name audioutility.I2SOut (#1358)

## v0.10.0rc1 (2026-12-16)

- lib-lock: audiodsp rc7, audioeffects rc5, audioinstruments rc6, apps rc14 (#1356)
- audiodev: keep the mixer size when sample lengths go private (#1355)
- appdev: quitting from an LVGL callback deinits LVGL without raising (#1353)
- tests: the rotation tests load DisplayDriver's _released helper (#1354)
- boarddev: a board's own light shows it is alive after import (#1351)

## v0.9.1rc16 (2026-12-15)

- lib-lock: audiocomponent and the audiodsp native modules at v0.6.21rc6 (#1349)
- audiodev: pump.health() counts a USB speaker's padded packets (#1348)
- Stack: show mip installs for native audio modules (#1346)

## v0.9.1rc15 (2026-12-15)

- lib index: audiocomponent and native modules from audiodsp v0.6.21rc5 (#1345)
- mip index: publish the audiodsp native modules by architecture (#1343)
- Giga docs: unzip the ROMFS files under the versioned firmware name (#1344)
- audiodev: use the native offline renderer on sample-only builds (#1329)
- audiodev: the health() stub says again that nothing in it raises (#1342)
- audiodev: pump health counts frames skipped to catch up (#1340)
- hmilink: show how to install Bluetooth support (#1341)
- docs: the stack page no longer lists audiopump (#1338)
- audiodev: open SDL audio devices safely on stock MicroPython (#1337)
- audiodev: Prefetch and sample_out count bytes and frames correctly (#1333)
- USB audio: wait for microphone data on the 1620:0B21 adapter (#1335)
- audiodev: use audioutility's output drivers when the firmware has them (#1334)
- docs: the stack page lists mip for audiocomponent (#1332)

## v0.9.1rc14 (2026-12-15)

- audiodev: let fixed-rate instruments choose their I2S ring (#1327)
- Install guide: omip takes CircuitPython's console off the screen for an install (#1322)
- omip: check the version of a built-in module before installing (#1326)
- lib-lock: apps at v0.2.1rc13 (#1325)
- omip: install audiocomponent with effects and instruments (#1324)

## v0.9.1rc13 (2026-12-15)

- audiodev.pump: rings, taps, park and offline rendering for programs (#1320)
- Stack page: list audiocomponent (#1321)
- audiodev: a pump fault raises AudioPumpError instead of playing on (#1319)
- medialink: resume at once after a peer restarts; Baby monitor keeps the start of a sound (#1318)
- Ecosystem map: apps says Home and Clock (#1317)
- P4 Dev Kit board configs: open the camera through cameraio (#1316)
- audiodev: listing SDL audio devices no longer crashes stock MicroPython (#1310)
- usbdev audio: stats name stream_stats' fourth field, bus errors (#1311)
- tests: each run of the HID USB checks stages its own tree (#1309)
- omip tests: stock-board checks find a stock MicroPython (#1306)

## v0.9.1rc12 (2026-12-15)

- lib-lock: applibs 0.2.1rc11 (#1304)
- usb.core: start() raises EBUSY while a USB host has the shared port (#1295)
- Stack page: audiovoices and audioanalysis run on CircuitPython, System is gone (#1303)

## v0.9.1rc11 (2026-12-15)

- Interpreters: built with audiodsp's five modules (#1301)
- lib-lock: applibs 0.2.1rc10 (#1300)
- audiodev: health()'s audio_us counts real time for mono on a stereo port (#1299)

## v0.9.1rc10 (2026-12-14)

- Stock MicroPython: a ROMFS image of the library with each release (#1293)
- audiodsp's five new modules, and audiovorbis for stock MicroPython (#1294)
- docs: the medialink guide and stack page name Link and Camera (#1289)
- usbdev.device.endpoints: CI runs its checks on MicroPython (#1292)
- USB microphone: send a packet a millisecond at high speed (#1291)
- USB webcam and sound card: run as background tasks, not threads (#1290)

## v0.9.1rc9 (2026-12-14)

- docs: the stack page lists Clock with its faces and app wheel (#1287)
- omip, libbuild: install a release's apps with that release's libraries (#1283)
- Library log: handled failures in the display, audio, BLE and MIDI code (#1284)
- lib-lock: applibs 0.2.1rc9 (#1285)
- multimer: asyncio tasks run in the background while the prompt stays free (#1276)
- wifi_manager: joins and failures reach the library log hook (#1281)
- Docs: the stack page names the mip package that installs each library (#1282)
- boarddev: one log hook for library messages and handled failures (#1278)

## v0.9.1rc8 (2026-12-14)


## v0.9.1rc7 (2026-12-13)

- library: applibs 0.2.1rc8 (#1268)
- omip: installs on a CircuitPython board with a screen take half the time (#1267)
- Docs: call a board running earful a Spotify Connect receiver (#1266)
- arduino-giga-display-shield: the accelerometer reads acceleration, as on every other board (#1265)

## v0.9.1rc6 (2026-12-11)

- lib-lock: applibs 0.2.1rc6, audioinstruments 0.5.6rc4, audioeffects 0.5.4rc3 (#1263)
- docs: the stack page lists the mip packages for applibs' parts (#1262)

## v0.9.1rc5 (2026-12-10)

- library: audioinstruments 0.5.6rc3, audioeffects 0.5.4rc2, applibs 0.2.1rc5 (#1260)
- applibs: follow the kits to their new names (#1259)
- Roadmap: omip joins Wi-Fi through wifi_manager, every secrets.py shape kept (#1258)
- Roadmap: packages, stock firmware, running code, Wi-Fi setup, audio (#1257)
- castdisplay: now published from the apps repository (#1254)
- Stack page: Bit World's folder is apps/bitworld (#1256)
- webserver: one HTTP server on port 80 that every service shares (#1255)
- pngio, jpegio: framebuf's format numbers on the desktop (#1253)
- Release interpreters: built from omnipython-builds with the new module names (#1251)
- docs: stack page lists apps' applibs libraries (#1252)
- board configs: six display configs carry their own board_peripherals (#1249)
- Round Display on XIAO ESP32C5: its own board_peripherals again (#1247)
- CI: install SDL2 on runners with empty apt sources (#1248)

## v0.9.1rc4 (2026-12-10)

- library: move modules under omnipython, endpointkit and usbdev (#1246)
- index: each subpackage of a namespace in a bundle's lib/ is its own package (#1244)
- board configs: Seeed Round Display on a XIAO ESP32C5 (#821)
- Index: publish apps-small, the apps for a board under 16 MB of flash (#1245)

## v0.9.1rc3 (2026-12-10)

- Library lock: applibs from apps 0.2.1rc3 (#1242)
- board configs: remove the DVI and HSTX boards (#1241)
- appdev.hid: a look during bthid's import waits for the next one (#1240)
- wifi_manager: share a boot deadline among the known networks (#1239)
- omip: force=True reaches only the package you name (#1236)
- omip: uninstall keeps a file another installed package lists too (#1235)
- Stack page: apps-init, the apps folder's __init__.py that every app installs (#1232)

## v0.9.1rc2 (2026-12-10)

- Library lock: applibs from apps 0.2.1rc2; remote-display 0.1.1 (#1230)
- Docs: Backline is a program copied from the apps repository (#1227)
- LILYGO T-HMI: comes up in landscape, 320x240, touch turned with it (#1226)
- Boards: a qtpy_esp32_pico package, so a bare QT Py ESP32 Pico runs Home (#1225)
- Index: publish the apps folder's own packages, such as apps-init (#1223)
- omip: a full drive or a weak link ends an install with a clear error (#1222)
- appdev.hid: follow USB host mice and keyboards from the first boot (#1221)
- Stack page: Show apps and Update install with mip (#1218)
- Library lock: applibs from apps 0.2.1rc1 (#1217)
- Board configs on CircuitPython: plain names and the DEV-KIT's peripherals (#1216)

## v0.9.1rc1 (2026-12-09)

- Library lock: pygraphics, audioinstruments and audioeffects release candidates (#1212)
- omip tests: the MicroPython swap test starts with no dependency minimums (#1213)
- omip: a reset while an update puts files in place no longer splits a set (#1211)
- omip: outdated() holds back a release the firmware's frozen copies can't run (#1209)
- omip: update with pre-releases off brings what a package needs at its newest final (#1210)
- Stack page: the Update app, and omip lists and installs newer releases (#1207)
- omip: a run clears the copies a reset left staged before it checks for room (#1206)
- appdev: USB and Bluetooth mice and keyboards in every App on a board (#1203)
- omip: outdated() and update(), with installs that land whole (#1204)
- stack: Show apps replaces Hidden apps; drop the Shell app (#1205)
- Qualia S3 RGB666: 10-row bounce buffers, so Bluetooth fits beside the display (#1201)
- esp32-p4-wifi6_lt8912b-hdmi: show the screen in a browser when no monitor is connected (#1200)
- lt8912b: HDMI and DVI out through a Lontium LT8912B, with Adafruit's API (#688)

## v0.9.1.dev8 (2026-12-09)

- Library lock: audioinstruments 0.5.6.dev1 (#1198)
- audiodev.sdl2_audio: leave SIGTERM and SIGINT alone when nothing reads SDL events (#1196)
- usb.host: a USB speaker keeps 20 ms queued ahead of the pump (#1197)
- audiodev.pump: health()'s busy time is wall time, and says so (#1193)
- PiTFT board config: find the panel's framebuffer by name (#1192)
- audiodev: SDL outputs reopen a lost device instead of raising (#1190)

## v0.9.1.dev7 (2026-12-08)

- Library lock: applibs 0.2.1.dev4 (#1188)
- bledev: one step for every Bluetooth link, so a read never nests loops (#1187)

## v0.9.1.dev6 (2026-12-08)

- endpointkit: Registry.poll(spread=n) asks a share of the providers at a time (#1184)
- wifinet: a scan runs off the status bar's poll, and a rescan look costs a millisecond (#1183)
- wifinet: a board's start doesn't wait for a Wi-Fi scan (#1182)

## v0.9.1.dev5 (2026-12-08)

- Library lock: applibs 0.2.1.dev2 (#1180)
- bledev.midi: connect asks for a 7.5 to 15 ms connection interval (#1179)

## v0.9.1.dev4 (2026-12-08)

- usb.host.audio: freezes into the desktop interpreters again (#1177)

## v0.9.1.dev3 (2026-12-08)

- Library lock: applibs 0.2.1.dev1 (#1175)
- docs: regenerate the stack page (Alarms, Files, Photos, Snake, Terminal; no Cast or REPL) (#1173)
- usb.device.endpoints: the SD card shared as a drive comes back after a restart (#1171)
- ESP32-P4 DEV-KIT: sdcard(width=1), and the smoke test writes to the card (#1170)
- bledev, midiports: servers serve again; nearby looks put the radio back off (#1169)
- castdisplay.mediaserver: offer this device's music, videos and photos to a TV's media player as a DLNA media server (#1163)
- audiodev: a pump that was stopped or lost its output ends the sample (#1165)
- audiodev: a Bluetooth source lets the pump wait out a dry ring (#1162)
- usb.host.audio: play and record at rates and channel counts a device doesn't take (#1160)
- vtterm guide: the REPL app is now Terminal (#1161)
- usb.device.endpoints: the sound card's microphone keeps every chunk (#1159)
- audiodev: a chosen Bluetooth speaker that doesn't answer is called again (#1158)
- usb.host.audio: read and set a device's own gain and mute; unmute a muted mic (#1155)
- medialink: a peer slow to answer its first hello can still be chosen (#1154)
- displaydev: a show during an SDL rotation waits for it (#1152)
- Bluetooth LE: keyboard, mouse, gamepad and nearby MIDI controllers (#1150)
- wifi_manager: share a hotspot, its name and password kept with the networks (#1148)
- audiodev: a board with no audio of its own plays on the speaker chosen under Audio out (#1141)
- castdisplay: serve this device's own files for a DLNA renderer to play (#1139)
- usb.device.endpoints: the board as a speaker, microphone or headset (#1147)
- FBDisplay: blits stop copying the rest of the frame (#1146)
- Connections: network MIDI sessions to join, and OSC as a kind (#1143)
- usb.host.endpoints: an Android phone in MTP mode is listed under storage (#1145)
- usb.device.endpoints: the board's camera as a webcam from the picker (#1142)
- Release workflows: wait until the library index records each release (#1140)
- wasm.py, pyscript.py: run without a mip checkout beside them (#1138)
- castdisplay: mirror a panel scaled to fill a TV (#1137)
- bt_audio: the hands-free unit can be shared outside Connections (#1136)
- midiports: a synth in the same program as a MIDI port (add_backend) (#1130)
- midiports: a browser lists its General MIDI synth as Board synth (#1131)
- endpointkit: each kind has a group, where a person finds it (#1129)

## v0.9.1.dev2 (2026-12-07)

- Library lock: applibs 0.2.1.dev0, audioinstruments 0.5.6.dev0, pygraphics 0.3.1.dev0 (#1133)
- endpointkit: a second Bluetooth speaker replaces the first (#1132)

## v0.9.1.dev1 (2026-12-07)

- usb.device.mtp: share the board's files with a computer as a portable device (#1123)
- SDLDisplay: windows open on Wayland with vsync on, no hang at first present (#1126)
- audiodev: a player on a Bluetooth speaker carries on when another output is chosen (#1124)
- ssdp: own_address() returns None when Wi-Fi is off on an ESP32 (#1122)
- Bluetooth speakers: one chosen before a restart connects again (#1121)
- audiodev: health() reports how busy the pump is (#1120)
- audiodev: a player that starts while the others are paused is heard (#1119)
- midiports: add RFC 6295 RTP-MIDI transport and fix Windows mDNS LAN IP (#1111)
- castdisplay: play on DLNA TVs and speakers, listed under Cast to (#1112)
- wifi_manager: scans see past a join left running in the background (#1118)
- bt_audio: the phone playing to the board as a media endpoint (#1115)
- Roadmap: desktop-only package dependencies in omip (#1116)
- pdwidgets: text stays in its box and hidden pages go idle; displaydev: native blits (#1114)
- endpointkit: LoRa radio and medialink peers as endpoints (#1113)
- Package index page: omip comes with omnipython, so mip installs it first
- Package index page: omip install line and a source link per package
- docs: the ecosystem map says where moved code lives (#1110)

## v0.9.1.dev0 (2026-12-05)

- ESP32-P4-WIFI6 with ResTouch 3.5: touch (#1108)
- ILI9488ResTouch: draw on the Pico-ResTouch-LCD-3.5 (#1107)

## v0.9.0 (2026-12-04)

- Library lock: the finals, applibs 0.2.0, audioinstruments 0.5.5, pygraphics 0.3.0 (#1105)
- Backlights: the brightness slider dims on six panels again, on OmniPython 0.8.3.dev4 or newer (#1097)
- stack: list bthid (#1104)

## v0.8.3.dev5 (2026-12-03)

Known: on an ESP32-S31, Bluetooth LE keyboards, mice and gamepads don't connect yet; Classic ones do (PyDevices/omnipython-builds#825).

- bthid: Bluetooth keyboards, mice and gamepads as endpointkit endpoints (#1087)
- pdwidgets: redraws reach the panel in one blit, not one per row (#1099)
- usb.core, usb.device.endpoints: an ESP32-S2 or S3's one USB port has one owner (#1095)
- omip: a board config can say which OmniPython it needs, and omip refuses an older one (#1096)
- pdwidgets: place widgets along a long align_to chain without recursion (#1098)
- displaydev: byteswap compiles a viper loop on MicroPython, 26x faster (#1093)
- pdwidgets: tabs, raised cards and dialogs draw what they hold (#1094)
- endpointkit: Bluetooth audio and a board's serial ports as endpoints (#1092)
- Board configs: six panels light on the 0.8.2 firmware again (#1090)
- Stack page: pngio installs with mip pngio (#1091)

## v0.8.3.dev4 (2026-12-03)

- Index: pngio's native module, and pygraphics brings it (#1083)
- midiports: a board's USB, Bluetooth and MIDI-socket links as endpoints (#1085)
- omip: native modules by architecture, with the Python package where none fits (#1082)
- castdisplay: an ESP32-P4's Miracast, HLS and RTSP targets under cast.target (#1084)
- display_driver: a window closed while LVGL is wired waits for the wiring (#1081)
- Backlights: the brightness slider dims on the P4 panel, T-Display-S3, T-RGB, S31 and DEV-KIT (#1080)
- display_driver: a quit inside an LVGL pass waits for it on CPython too (#1079)
- Touch: a panel that reports several fingers sends every finger to apps (#1078)
- display_driver: a held knob or wheel click stays held between reads (#1077)
- tests: display test modules no longer leak state into test_backends (#1076)
- P4 Pico: board config for the Pico-ResTouch-LCD-3.5 (#1069)
- pngio: MONO_HLSB in, written as a one-bit PNG (#1072)
- Roadmap: six board gaps (CircuitPython dimming, Round Display, P4 Touch LCD Ethernet, NeoTrellis M4, WT32-SC01 Plus audio and RS485, LILYGO buttons and battery) (#1075)
- Desktop: a maximised window picks the largest whole scale that keeps the panel 800x480 (#1073)
- display_driver: knob press reaches LVGL; wheel click and wheel scroll (#1071)
- Desktop: open maximised by default, the panel the window over OMNIPYTHON_SCALE (#1070)
- Board configs: RP2040-Touch-LCD-1.28 battery reads VSYS x3; Audio Kit LED lights on low (#1068)
- CircuitPython T-HMI, WT32-SC01 Plus and T-Display-S3 configs: real pin names (#1067)
- CircuitPython LCD-4.3 and LCD-7 configs: rs485 and sdcard roles (#1065)

## v0.8.3.dev3 (2026-12-03)

- omip: a file fetched by URL is copied once when its sha256 is known (#1064)
- CircuitPython board configs: the roles their MicroPython twins have (#1063)

## v0.8.3.dev2 (2026-12-03)

- omip: a full FAT drive's refused folder or record counts as full too (#1060)
- ESP32-P4 Touch-LCD-4B on CircuitPython: speaker and microphone roles (#1058)
- omip: a package that doesn't fit the drive is skipped, and the rest still land (#1056)
- stack: midiports-desktop is midiports' package for a computer (#1055)
- rs485: read() with no count works on CircuitPython (#1052)
- audiodev: Pyodide's microphone records the raw signal (#1053)

## v0.8.3.dev1 (2026-12-02)

- omip: know a board config by board_config.mpy too, as the compiled channels list it (#1051)
- audiodev: choose the speaker and microphone on a Pyodide page (#1050)
- Bring up a board: mcuctl takes -d after the command (#1049)

## v0.8.3.dev0 (2026-12-02)

- omip: CircuitPython 10 and 11 take .mpy files compiled for their major (#1046)
- usdl2: blend modes take SDL2's values, so NONE no longer blends (#1045)
- omip: a board's plain name installs its CircuitPython config there (#1044)
- usdl2: the pixel formats, blend mode and event the C module already has (#1043)
- ssdp and midiports: Cast targets and MIDI on desktop MicroPython again (#1041)
- desktop: tflite over LiteRT on CPython, and SDL joystick state in usdl2 (#1035)
- midiports: usb_midi and busio.UART ports on CircuitPython (#1037)
- machine: MicroPython's Pin, I2C and SPI on CircuitPython, for the chip drivers (#1036)
- Release interpreters: built from omnipython-builds without iconkit, omnipython-lvgl 9.6.3, and C++ for Windows (#1034)

## v0.8.2 (2026-12-02)

- Library lock: the finals, applibs 0.1.4, audioinstruments 0.5.4, audioeffects 0.5.3, pygraphics 0.2.2 (#1032)
- Android: the panel fills the screen less its system bars (#1031)
- iconkit: retired in favour of icons and ttfio; iconkit.mask is icons.mask, iconkit.gfx is icons.gfx, iconkit.lvicons is icons.lvgl (#1030)
- USB docs: a Samsung phone shares its files over MTP only with consent (#1029)
- USB support: MTP from a computer opened a session on a phone (#1028)
- DEV-KIT 7-inch DSI on CircuitPython: touch proven, unproven note removed (#1027)
- Desktop camera role on CPython, and ssdp from MicroPython on a computer (#1026)
- USB host: the DFU, HID, MTP, CDC and MSC packages run on a computer (#1025)

## v0.8.2.dev15 (2026-12-02)

- Library lock: applibs 0.1.4.dev12, whose launcher says when a folder holds no app (#1023)
- Library lock: applibs 0.1.4.dev11, with Bluetooth Receiver's track line and soundmodule's --play (#1022)

## v0.8.2.dev14 (2026-12-02)

- Library lock: applibs 0.1.4.dev10, the newest apps release (#1020)
- Board config: the DEV-KIT with a 7-inch Raspberry Pi DSI display, on CircuitPython (#1016)
- Stack page: soundmodule, sayso and Spotify run in the browser too (#1019)
- Releases: omnipython and omnipython-desktop say they need Python 3.10 (#1017)
- Stack: the omnipython-apps launcher, and Home Assistant from mip (#1018)
- Stack: picotts speaks on desktops from omnipython-audiodsp (#1015)
- ESP32-P4-WIFI6 with Pico-LCD-1.8: camera() finds an IMX219 too (#1014)

## v0.8.2.dev13 (2026-12-02)

- WinDisplay: opens on Python 3.12, and its errors are no longer hidden (#1012)
- P4 DEV-KIT board config: a 7" Raspberry Pi DSI display (800x480) (#1010)

## v0.8.2.dev12 (2026-12-01)

- Library lock: applibs 0.1.4.dev8, with Home's dark theme on every shell (#1008)
- WinDisplay: under python.exe the window shows the OmniPython mark (#1007)

## v0.8.2.dev11 (2026-12-01)

- omnipython-desktop: install on Pyodide, leaving out zeroconf, resvg-py and freetype-py (#1005)
- desktop board config: an 800 x 480 panel, 320 x 480 in a browser (#1004)
- Examples: note the simpletests that ran on OmniPython 0.8.2.dev9 (#1003)
- Stack page: omnipython-apps from PyPI (#1002)
- Stack page: CircuitPython and desktop runs for eight libraries (#1001)
- Get started: firmware link, interpreter on PATH, hello.py keeps its window (#1000)
- Stack: Home Assistant, a wall panel app (#999)

## v0.8.2.dev10 (2026-12-01)

- Library lock: applibs 0.1.4.dev7, controlkit icons without svgio (#997)
- multimer: a program run with -m ends cleanly with a timer still running (#996)

## v0.8.2.dev9 (2026-12-01)

- ROADMAP: omnipython-stock on the index, compiled (#994)
- displaydev: color_rgb keeps blue out of green (#992)
- omnipython-stock: i80bus for 8080 parallel panels on MicroPython (#993)
- ssd1331: MicroPython driver that speaks the SSD1331's own commands (#991)
- dotstar_12x6: build the strip on a SoftSPI bus (#990)
- omnipython-stock: room on a 4 MB board, and branch installs that stay in their repository (#989)
- omnipython-stock: i2cbus and displaydev.pixeldisplay for board configs (#985)
- ssd1351: MicroPython driver on displaydev's BusDisplay (#984)
- omnipython-stock: board configs install and load on stock firmware (#977)
- fetch_interpreters.sh: check every file's size and sha256 before installing (#981)
- omip: checking for a frozen module no longer runs it (#976)
- Simpletests run on stock MicroPython and CircuitPython (#973)
- wifi: a CircuitPython build with no radio gets an ImportError naming it (#972)
- spibus: the Python bus takes swap_bytes and dma, as the firmware bus does (#970)
- omnipython-stock: one install of what runs on stock firmware (#968)
- omip: a request that stalls is tried again, up to five times (#967)
- omip: a package names what only MicroPython takes under micropython (#966)
- docs: stack page lists sockets, and CircuitPython for RemoteDisplay, chatclient and the bus drivers (#965)
- Pyodide pages: the camera, stereo microphones, and no raise on a refused mic (#964)
- Run more of the libraries on stock CircuitPython (#963)
- gpiojoystick: import without appdev's old JoystickDriver base (#962)

## v0.8.2.dev8 (2026-12-01)

- Interpreters: circuitpython.exe on every release, one module list for all (#959)
- Stack page: the all-apps page, and ttfio in Pyodide (#958)
- Pyodide: ttfio draws with Pillow's FreeType, the display finds the canvas (#957)
- hostnet: imports on a build with no socket module (#956)
- hostnet: the unix port reports its address (#955)
- displays guide: link feathers for vertical scrolling (#953)
- RokuScreen: launch waits up to 25 s for a cold channel (#954)
- stack page: Vamp removed (#952)
- castdisplay: drop the Roku Companion channel; RokuScreen speaks ECP (#951)
- Release: rebuild the all-apps page at the new omnipython tag (#950)
- ROADMAP: planned work for omnipython (#949)
- CONTRIBUTING: the release steps, in place of a missing runbook link (#948)

## v0.8.2.dev7 (2026-12-01)

- medialink: hands-free turns start on a voice, not a beep or a thud (#946)
- SDLDisplay: the window shows the OmniPython mark on Linux and macOS (#945)
- WinDisplay: the window shows the interpreter's icon (#943)
- docs: the stack page gives About and Roku camera their mip names (#942)
- medialink: service the speaker while a turn plays out (#941)
- omip: a record of each installed package, versions() and uninstall() (#938)
- midiports.ble: choose which centrals may play; bledev forgets every bond (#940)
- docs: the stack page lists Chess (#939)
- usb.core: a start() that names no speed joins the running host (#937)
- castdisplay: cast a camera to a Roku or a Windows laptop, full screen (#935)
- ESP32-P4-WIFI6 Pico-LCD-1.8: room for the video encoder beside Home (#936)
- Stack page: About, the app that shows what a board is (#933)
- docs: the stack page lists FM Synth (#932)

## v0.8.2.dev6 (2026-11-30)

- Library lock: audioinstruments 0.5.4.dev2, applibs 0.1.4.dev2 (#930)
- examples: ethnet_simpletest records where it ran (#929)
- multimer: a timer signal just before time.sleep no longer waits it out (#928)
- midiports: USB MIDI input survives a full schedule queue (#926)
- midiports: the mpremote install line names the package's real path (#925)
- ROADMAP: a REPL page in the browser for wasm.py -i (#924)
- Docs: examples and comments written for users, not for agents (#923)
- examples: simpletests for the modules that had none, and style fixes (#918)
- wasm.py: -i stops with a clear error, as no REPL page exists (#921)
- wasm.py: open the local gallery page, which can run the staged file (#919)

## v0.8.2.dev5 (2026-11-30)

- display_driver: drop flushes to a released display; WinDisplay never without a framebuffer (#915)
- docs: archived repos replaced by their homes, new API pages, guide examples (#912)
- tests: the bledev contract looks for micropython on PATH or OMNIPYTHON_MICROPYTHON only; stack page lists mpvst modules and Backline's web page (#911)

## v0.8.2.dev4 (2026-11-30)

- audiodev: a Bluetooth speaker plays through the audio pump (#908)

## v0.8.2.dev3 (2026-11-30)

- display_driver: Ctrl-C during a flush no longer leaves LVGL waiting (#909)
- mark_tested: CircuitPython board configs get the same smoke test (#906)
- wifi_manager: connect(deadline_s=) bounds the whole join; wifinet keeps rejoining (#905)

## v0.8.2.dev2 (2026-11-30)

- FBDisplay: blit_rect takes any buffer, such as an offheap.Buffer (#899)
- Tested: the Qualia S3 RGB666 with the TL040HDS20 display passes its smoke test (#885) (#903)
- Index: CircuitPython board configs install by name as cp-<folder> (#902)
- omip: skip what the firmware's ROMFS carries, never prompt after prompt=False, and don't wait on micropython.org for a frozen package (#901)
- RemoteDisplay: the video stream's first picture goes on any clock (#900)
- stack: castif streams a camera over RTSP; vision no longer does (#897)
- docs: medialink finds peers over SSDP too, with Network (#895)

## v0.8.2.dev1 (2026-11-29)

- hmilink: announce and find devices over SSDP as well as mDNS (#894)
- docs: the stack page gives the mip names of five apps (#893)
- medialink: find peers by mDNS and SSDP together with Network (#892)
- RemoteDisplay: show in computers' Network folder, named after the board (#890)
- hostcamera: the planted-fault test skips plants that need ffmpeg where there is none
- hostcamera: take() raises NoPicture when no picture came in time, the camera still running
- hostcamera: a computer's cameras under camera, and JPEG pictures from the one chosen
- ssdp: list a board in computers' Network folder, and find what's on the network (#889)
- audiodev.endpoints: list the system default when a Windows build can't enumerate devices (#888)

## v0.8.2.dev0 (2026-11-29)

- omip install apps: leave out apps that say bundle false (#886)

## v0.8.1 (2026-11-26)

- Library lock: pygraphics 0.2.1, audioinstruments 0.5.3, applibs 0.1.3 (#882)
- docs: webserial on the stack page (#881)
- webserial: a browser page's serial ports under serial in endpointkit (#880)
- midiports: Bluetooth MIDI devices a browser page chooses (#879)
- Stack: Eye Camera is an app, at apps/eyecam (#876)
- stack and ecosystem pages: airwindows, apps, Watch and the System apps (#875)
- T-Watch S3: the screen sleeps as one, the clock starts from its chip, steps on (#872)
- displaydev: a browser page's camera, chosen in Connections (#874)
- displaydev: a browser page's gamepads in endpointkit (#871)
- audiodev: a browser page's speakers and microphones in endpointkit (#870)
- midiports: MIDI between the tabs of a browser page (#868)
- midiports: list a browser page's Web MIDI ports in endpointkit (#867)
- remotedisplay: the page's title is the board's name (#865)

## v0.8.1rc6 (2026-11-26)

- lib-lock: applibs at v0.1.3rc5, Home's System and Games tabs, the Touch app (#863)
- Wi-Fi changes, host names and REPL keys for a board shown in a browser (#861)
- board configs: board_peripherals for the Seeed Studio XIAO ESP32C5 (#860)
- wifi_manager: keep Wi-Fi awake with Bluetooth on, as without (#856)
- LILYGO T-HMI: touch turned to match the screen, and its y calibrated (#859)
- Waveshare ESP32-S3-Touch-LCD-4.3: taps land where you touch on MicroPython (#858)
- stmpe610: a press no longer starts where the last one ended (#857)

## v0.8.1rc5 (2026-11-25)

- lib-lock: applibs at v0.1.3rc4, font fallback, local time in the bar, SPI SD unmount (#854)
- ESP32 Audio Kit: tested (#852)
- T-Embed S3: tested, mics included (#850)
- Pimoroni Pico Plus 2 W: a board_peripherals package for the headless board (#851)

## v0.8.1rc4 (2026-11-25)

- lib-lock: applibs at v0.1.3rc3, Home and Wake word on a 170 px screen (#846)
- Boards: Feather ESP32 V2, remote-display and both QT Py ESP32 Pico configs are tested (#845)
- omip: a package the firmware has partly frozen gets only the modules it lacks (#844)
- T-RGB: the round layout for its full-circle panel, and tested (#842)
- Tested boards: the ESP32-P4X-EYE, the P4 Pico with Pico-LCD-1.8 and Pico-Audio, and remote-display on the S31 Zero (#841)
- Boards: T-HMI, T-Display-S3 and WT32-SC01 Plus are tested (#840)
- T-Embed: the microphones open on the on-board I2C again (#839)

## v0.8.1rc3 (2026-11-25)

- lib-lock: applibs at v0.1.3rc2, the release that carries per-app packages (#837)
- board configs: one remote-display config for every board with no screen (#836)
- Package library: each app and each applibs library is a package of its own (#835)

## v0.8.1rc2 (2026-11-25)

- usb-host-hid: a vendor page's usage range no longer stops the gamepad scan (#833)

## v0.8.1rc1 (2026-11-25)

- Library lock: pygraphics 0.2.1rc1, audioinstruments 0.5.3rc1, applibs 0.1.3rc1 (#831)
- lib-lock: audioinstruments 0.5.3.dev6, which plays a SoundFont bank frozen into firmware (#830)
- audiodev: a board's pcm_in records from the chosen microphone (#829)
- BLE MIDI guide: Windows MIDI Services connects without pairing; timing is tightest with Wi-Fi off (#828)

## v0.8.1.dev10 (2026-11-24)

- OmniPython: hmilink, medialink, mp4mux and usb_hid come with it (#825)
- wifi_manager: power saving off without a battery, and a remembered choice (#826)

## v0.8.1.dev9 (2026-11-24)

- omnipython-desktop: carry hmilink, mp4mux, castdisplay and vtterm (#822)
- usb.host.msc: a drive never waits on a transfer the host can't allocate (#820)
- bq27220: no battery reads missing where the board ties BIN low (#819)
- wifi_manager: keep trying when an access point refuses a password that worked (#817)
- Board contract: the battery role's properties (#816)
- mark_tested: skip usb_midi by default, so a run over USB serial keeps its console (#812)
- usb.host.audio: with no format, open a card's 16-bit stream where it has one (#815)
- BLE MIDI on Linux: BlueZ's devices open by name, and bledev.midi works beside BlueZ (#813)
- usb-host-hid: a gamepad's pressure and motion values as extras (#811)
- USB guide: the generic gamepad decoder reads a real pad on an ESP32-S31 (#810)
- Roadmap: drop RemoteDisplay over Bluetooth LE or serial (#809)
- threadnet: say that a board can't lead on build()'s dataset
- Add threadnet to the desktop PyScript filesystem
- stack: threadnet and the openthread firmware module
- threadnet: form or join Thread networks from a picker, as thread.net

## v0.8.1.dev8 (2026-11-23)

- displaydev: RemoteDisplay's fast loops freeze into any firmware (#807)

## v0.8.1.dev7 (2026-11-23)

- Library: applibs 0.1.3.dev6 (#805)
- castdisplay Mirror: a quick click from the browser reaches LVGL (#804)
- RemoteDisplay: a password, JPEG for large changes, a palette, and a cast picker entry (#803)
- esp32-s3-touch-lcd-7: TF card on hardware SPI at 20 MHz (#802)
- displaydev: RemoteDisplay and mirror show a display in a browser (#801)

## v0.8.1.dev6 (2026-11-23)

- Library: audioinstruments 0.5.3.dev5 (#798)
- ethnet: move a board's traffic onto Ethernet from a picker, Wi-Fi left up (#795)
- audiodev: pump health() reports starved audio, the slowest block and cedes (#793)
- stack: usb-host-endpoints installs by mip (#797)

## v0.8.1.dev5 (2026-11-23)

- Library index: applibs is one package holding every library in apps' lib/ (#794)
- audiodev: a board's audio_out plays on the chosen USB or Bluetooth speaker (#791)
- bledev.midi: a port raises a receive error instead of waiting forever (#790)
- bledev on Linux: notifications on their own socket, alias put back (#787)
- midiports.endpoints: a merged input reads with read(), SysEx whole (#786)
- stack: chatclient, one OpenAI-compatible chat client for every app (#784)
- hmilink.ble: a listener keeps advertising after a failed connection (#783)
- bledev: a Bluetooth LE central on Android, through bleak (#781)
- bledev: a Windows or Linux laptop can be a BLE peripheral (#780)
- midiports: whole SysEx on every port, and ble.connect_ports for BLE-MIDI controllers (#779)
- uwin32: ffi on CircuitPython for Windows, as on MicroPython (#777)
- midiports: BLE MIDI works on every desktop interpreter (#775)
- hmilink: Bluetooth links run on CircuitPython without an event loop (#774)
- hmilink: a reloaded page gets the document over a Bluetooth link left open (#773)
- stack: hmilink over Bluetooth LE and a web page's ports (#771)
- hmilink: Bluetooth LE, and a web page's WebSerial and Web Bluetooth ports (#770)
- espnowpeers: boards find each other as endpointkit peers over ESP-NOW (#768)
- wifinet: join a board's Wi-Fi networks from a picker (#767)
- icons: 20 more icons for playback, casting, sound and input (#766)
- stack: Backline, the footswitch drum app (#765)
- endpointkit: pair, for endpoints that need a password, a PIN or a yes (#764)
- endpointkit: kinds carry a title and an icon, and an assistant kind (#763)
- audiodev: SDL lists its devices before any output has opened (#762)
- Library: pygraphics 0.2.1.dev0, audioinstruments 0.5.3.dev4 and apps 0.1.3.dev4 (#761)
- examples: icons, endpointkit and USB host devices as endpoints (#760)
- docs: icons and endpointkit install with mip and pip (#759)
- usb-host-endpoints: what's plugged into the host port, as endpointkit endpoints (#758)

## v0.8.1.dev4 (2026-11-22)

- icons: the scratch check runs on CircuitPython too (#756)
- icons: Material Symbols at any size, from a font that stays in flash (#755)
- usb.host.msc: a drive stays usable after a read fails part way (#753)
- ttfio for CPython: TrueType glyphs over FreeType, as boards draw them (#754)
- stack page: list every place each row runs, add hostnet (#751)
- android.py: start on native Windows (#750)
- docs: build the audiodev and displaydev endpoint pages again (#752)
- endpointkit: a computer's audio, MIDI, Rokus, input and network as endpoints (#749)
- docs: endpointkit on the stack page
- endpointkit: one list of what a device connects to, one choice per kind (#748)
- usb.host.audio: say when a hub has no bus time left for a stream (#747)
- usb.core: the ESP32-P4 needs no full_speed=True behind a high-speed hub (#746)
- usb.core: a read that times out keeps its transfer, so no packet is lost (#745)
- ESP32-S31-Touch-LCD-4.3C: smoke-tested with USB host; full-speed devices work behind a hub (#744)
- usb.host.video: a camera started again streams frames, not empty packets (#743)
- usb.core: keyboards and MIDI behind a high-speed hub on the ESP32-S31 need no full_speed (#740)
- usb.host.cdc: a read that times out keeps its transfer, so no packet is lost (#741)
- USB docs: the ESP32-S31 as a USB host (#739)
- usb.host.audio, usb.host.video: stream into _usbhost.Ring (#738)
- ESP32-S31-Zero: the edge pads' ADC reads single-ended, 0 to 2 V (#737)
- Waveshare ESP32-S31-Zero board package; microSD tested on the S31 Touch LCD 4.3C (#736)

## v0.8.1.dev3 (2026-11-20)

- audiodev: a paused board output pauses I2SOut, so starved() doesn't count the pause (#734)
- Stack page: list offheap (#733)
- FBDisplay: framebuffers() hands back the same tuple for each paint order (#728)

## v0.8.1.dev2 (2026-11-20)

- ESP32-S31-Touch-LCD-4.3C: the microphones record while the speaker plays (#730)
- win_audio: device= opens the endpoint with that name (#731)
- Stack page: audiofm (#726)
- ESP32-S31-Touch-LCD-4.3C: default volume 85 (#727)
- Stack page: Bluetooth Receiver
- Add the Waveshare ESP32-S31-Touch-LCD-4.3C board config, with ES8389, PCF85063 and BQ27220 drivers (#724)
- gt911: a CircuitPython driver, and CircuitPython configs install CircuitPython driver copies (#722)
- T-Embed: i2c() is the Qwiic socket on GPIO 43/44 (#723)
- Board configs: mipidsi.Bus(minimum_frequency=) in the ten DSI configs (#709)
- usb.host.net: a CDC-ECM adapter on a Linux gadget sends after a bus suspend (#720)
- Board configs: nine ESP32 SPI panels use the bus's swap_bytes (#714)
- Library: audioinstruments 0.5.3.dev3 (#718)
- Library: apps 0.1.3.dev1 and pygraphics 0.2.0 (#717)
- GIGA Display Shield: the firmware's ROMFS carries usb.core and the host packages (#715)

## v0.8.1.dev1 (2026-11-18)

- BusDisplay: pixel() sends its colour with send_color() when the bus has it (#713)
- medialink: an Intercom reads its microphone again after a late pass (#712)
- Wi-Fi guide: power saving also stalls long TCP streams (#711)
- Android display: Piano's white keys no longer go missing at launch (#710)
- lib-lock: audioinstruments v0.5.3.dev2, a SoundFont preset worked out when selected (#708)
- lib-lock: audioinstruments v0.5.3.dev1 keeps a re-struck kit pad sounding (#707)
- lib-lock: audioinstruments v0.5.2, audioeffects v0.5.2 (#706)
- Install lines are plain pip install from PyPI (#701)

## v0.8.0 (2026-11-17)

- Publishing: package releases go to PyPI alone, on publishing-v31 (#702)
- FAQ: macOS has native wheels for audiodsp and airwindows (#700)
- Install lines name PyPI, with pip install --pre (#698)

## v0.8.0.dev25 (2026-11-17)

- lib-lock: audioinstruments v0.5.2.dev6, audioeffects v0.5.2.dev4 (#695)
- Publishing: every release also goes to PyPI (#694)
- T-Embed: the microSD card runs on the SDMMC host, so sound keeps playing (#684)
- stack: Workbench is listed as PyDevices Workbench (#693)
- Stack: pydevices.com, and the camera app on the desktop (#692)
- Tested boards: Waveshare RP2040-Plus with the 2.8 inch shield, XIAO nRF52840 with the Round Display (#691)
- Docs say build.py for the firmware build (#689)
- pdwidgets: shown as a Python-only demonstration, not a recommended toolkit (#686)
- Docs: tested boards, CircuitPython's APIs, run the tests, and questions (#687)
- Stack page: the camera app runs on the desktop (#685)
- Release interpreters: built with omnipython-builds' omnipythonBridge rename and its fixes (#683)
- Release interpreters: dev and rc releases get the CI-built interpreters too (#682)
- audiodev: every fallback off the pump says why in pump_refused (#679)

## v0.8.0.dev24 (2026-11-17)

- omnipython-desktop: midiports' type stubs and py.typed ship in the pip wheel (#680)
- midiports: type stubs for every port module, so pip users see the port contract's types (#678)
- midiports: BLE MIDI port, the board as an instrument a controller plays (#677)

## v0.8.0.dev23 (2026-11-16)

- Boards: Waveshare Pico-OLED-2.23 and Pico-Audio on a Pico (#463)
- medialink: what the detector calls speech must be 10 dB over the room's level floor (#668)
- Stack page: audioroute's guide is audiodsp's change-without-a-click page (#671)
- Docs: Bluetooth LE guide split in two, one board page, one USB support page (#670)
- Packages read boarddev.name() themselves; _boardname goes (#669)
- audiodev: capture opens at the wire's channel count and remixes to the one asked for (#665)
- Docs: live demos use the omnipython-live-demo class the theme styles (#667)
- Docs: the stack page links the omnipython and omnipython-builds repositories (#666)
- usb.host.audio: the audio pump plays to a USB speaker itself (#660)
- Docs and examples: mpftp is now mcuctl (#661)

## v0.8.0.dev22 (2026-11-16)

- OmniPython: the library takes its new names (#656)
- Stack: the portal and the old mip mirror at omnipython.org (#655)
- Links: library, gallery and Workbench links to their new addresses (#489)
- pdwidgets: font writer links to the pdwidgets docs, not two pages that never existed (#654)
- Docs: shared theme docs-v0.3.1, which links to docs.omnipython.org (#653)

## v0.8.0.dev21 (2026-11-16)

- Docs: links point at docs.omnipython.org (#651)
- Check these pages in the documentation site (#650)
- Stack page: Huey, the chameleon you hold and talk to (#649)
- Docs: the new PyDevices docs theme (#648)
- Stack page: _boardname (#647)
- Stack: svgio for CPython also draws in a Pyodide page (#646)
- svgio: draws under Pyodide, on the browser's canvas (#645)
- svgio for CPython: Buffer, close() and decode(colors=) (#644)
- svgio for CPython: reads a drawing in the compact form, and expand() (#642)
- svgio for CPython: decode(rows=) draws a band, SvgDecoder(memory=) is accepted (#641)
- Stack page: Huey's Perch (#643)
- Library: apps 0.1.2.dev12 (#640)

## v0.8.0.dev20 (2026-11-15)

- usb-host-net: a CDC-ECM adapter comes up as a network interface beside RNDIS (#508)
- audiodev: on micropython.exe, the pump plays to the speaker itself (#637)
- castdisplay and hmilink say plainly when older firmware has no boarddev.name() (#636)
- midiports linux: 5-pin DIN MIDI on a serial port (#633)
- mp4mux: fragmented MP4 as an option, and files past 4 GB (#631)
- vtterm: boxes drawn as lines, and mouse and touch reports (#632)
- usb-host-hid: a gamepad report that fills a packet is whole, so the next one isn't lost (#629)
- usb_hid, midiports: older firmware says to update it, not a bare AttributeError (#628)
- Stack: the MIDI Controller app (#634)
- midiports webmidi: page_out, MIDI out from MicroPython in a browser (#624)
- iconkit: instant_mix in both sets, drawn from its Material Symbol (#623)
- Stack: the Gamepad app (#627)
- boarddev: one name for the board, used by Wi-Fi, Bluetooth and mDNS (#615)
- pdwidgets: type stubs for the package, its 49 widgets and 79 icons (#621)
- display_driver: a lifted finger leaves nothing hovered (#612)
- pdwidgets Console: readinto reads from the reader you gave it (#622)
- Type stubs for palettes, iconkit and the desktop utils, checked in the same Stubs workflow (#620)
- Release publishing: use publishing-v25, whose wheel builder ships the type stubs (#619)
- boarddev stub: env_int returns int (#618)
- midiports: LOOPBACK and python -m midiports.loopback for trying MIDI with no hardware (#616)
- pydevices: type stubs for all 76 public modules in lib/ (#614)
- AudioOut: starts by itself once the browser unlocks audio (#611)
- audiodev: ALSA playback and capture on Linux, with no SDL2 or pygame (#613)
- vtterm: scrollback and the alternate screen (#609)
- usb-host-hid: a gamepad or joystick comes back as button, axis and hat events (#507)
- Roadmap: one secret bullet, and progressive JPEG left to the medialink guide (#610)
- Library: apps 0.1.2.dev11 and pygraphics 0.1.6 (#607)

## v0.8.0.dev19 (2026-11-15)

- omip: trust Android's CA certificates on CPython, so installs work in an Android app (#605)
- USB guide: the P4X-EYE's sound card keeps playing through a flash write (#604)
- Install docs: point at lib.omnipython.org (#603)
- Browser displays: a finger move gives Motion(touch=True) (#602)
- Wi-Fi guides: one recipe per interpreter for reaching a board, wifi_manager as the extra (#601)
- wifi_manager: connect() takes wait, ntp and a secrets module (#600)
- wifi_manager: a CircuitPython join starts on the channel it used last and skips a missing network's second round (#599)
- omip: skip a package that stands in for a module the firmware has built in (#598)
- omip and wifi_manager: an Arduino GIGA's /flash for app needs and saved networks (#597)

## v0.8.0.dev18 (2026-11-15)

- lib-lock: a pinned package can name its micropython-lib and Adafruit dependencies (#595)
- omip: a target that isn't a lib folder holds the app's folder (#591)
- displaydev: can_rotate says whether rotation turns what you draw (#592)
- iconkit: a release reaches the mip index without a manual dispatch (#593)
- omip: downloads time out and land whole; CircuitPython configs install their drivers (#589)
- GIGA Display Shield: omip by mip into /flash/lib, and the ROMFS recipe keeps the firmware's modules (#588)
- wifi_manager: join a single known network without scanning first (#585)

## v0.8.0.dev17 (2026-11-14)

- Index: touchkit requires deskkit (#582)
- usb_host_audio_main: start the app when no sound card is plugged in (#578)
- Stack: Camera for the ESP32-P4, installed with omip (#579)
- omip: a frozen package stays out of /lib when two needs share it (#577)

## v0.8.0.dev16 (2026-11-14)

- castdisplay: cast an app to a TV, a laptop or VLC; installs with mip (#574)
- Stack page: vtterm, deskkit and programkit install with mip (#575)

## v0.8.0.dev15 (2026-11-14)

- Library index: applibs 0.1.2.dev3 with deskkit and programkit; each requires what it imports (#572)
- omip: a package can name its own folder, so an app installs to /apps/<name> (#569)
- vtterm: a VT100 terminal with ANSI colors on a display, installed by mip (#563)
- palettes: an ANSI palette, 16 or 256 colors, with nearest() (#552)
- bledev.repl: connect logs in to a password board from MicroPython (#565)
- multimer: a Ctrl-C kept from a callback is dropped once the REPL is back (#564)
- Seeed Round Display on QT Py: text no longer draws mirrored (#566)
- boarddev: replace_role swaps a board role for every caller (#559)
- usb.host.audio: audio_out keeps 80 ms queued; latency="buffered" keeps 300 (#557, #558)
- usb.host.audio: an endpoint too big for the host's FIFO names its size, and an unplugged speaker says so, keeping the errno (#560, #562)
- docs: make a USB sound card the board's audio, and replacing a role at run time (#561)
- Stack page: the REPL app, Bit World, and each app installed with omip from its folder (#567, #568, #570)

## v0.8.0.dev14 (2026-11-13)

- multimer: a slow timer runs back to back at a board's idle REPL (#549)
- Library: pygraphics v0.1.5, blit_rect hands a driver the whole rectangle (#555)
- Stack page: svgio, on firmware and on CPython (#551)

## v0.8.0.dev13 (2026-11-13)

- svgio for CPython: SVG decode over resvg-py and Pillow, the same API as the firmware module (#548)
- multimer: the first timer on CPython no longer imports asyncio (#547)
- multimer: a slow timer runs back to back while the program waits (#546)

## v0.8.0.dev12 (2026-11-13)

- Library: pygraphics v0.1.4, with the row-copy FrameBuffer.blit (#543)
- docs: timer callbacks, audio servicing and browser unlock, touch, env guard, rotation (#542)

## v0.8.0.dev11 (2026-11-13)

- Library: applibs v0.1.2.dev2 (#539)

## v0.8.0.dev10 (2026-11-13)

- lib-lock: pygraphics pinned at v0.1.3.dev1, with FrameBuffer.blit_alpha (#537)
- pico-lcd-1.8: the whole screen in landscape, in the right colours (#534)

## v0.8.0.dev9 (2026-11-12)

- iconkit: Material icons for LVGL and pygraphics, as its own package (#531)
- usb-host-video tests: start() resets the interface before it claims the stream (#532)
- usb-host-video: Camera.start() lets go of a stream an interrupted program left open (#528)
- IMX219: digital gain, pedestal, nine test patterns, RAW8, 15 and 53 fps (#529)
- Examples: a simpletest for every bledev service and USB device package (#527)
- camera_sensors: a simpletest that opens the fitted camera and reads a frame (#526)

## v0.8.0.dev8 (2026-11-11)

- usb-device-net: a network link to the computer over the USB cable (#524)
- bledev internals: what BLE costs Wi-Fi on the ESP32-S3, measured (#523)
- ESP32-P4-WIFI6 Pico: microSD in 1-bit mode, so writes work (#522)
- Roadmap: the NCM and USBTMC bullets come off (#521)
- usb-host-cdc: CH34x, CP210x, FTDI and PL2303 USB-serial adapters behind the same Serial (#520)
- bledev private address example: bond, so a paired phone keeps the board (#519)
- Touch-LCD-4B: the camera opens upright (#517)
- usb-host-video: MJPEG at 720p and 1080p on a high-speed host, and Camera.hold_frame_rate (#515)

## v0.8.0.dev7 (2026-11-11)

- Stack: usb-device-audio is a speaker, microphone or headset; usb-hid adds gamepad and pointer (#514)
- usb-host-dfu: read a microcontroller's flash through its DFU bootloader (#516)
- usb-host-cdc: a CDC-ECM or NCM network device is no longer taken for a serial port (#503)
- usb-hid: a gamepad and an absolute pointer, in CircuitPython's custom Device shape (#513)
- usb-device-audio: a USB microphone, and a headset that plays and records at once (#512)
- bledev: private addresses with config(addr_mode=) (#511)
- bledev: Heart Rate, Cycling Speed and Cadence, Cycling Power, Running Speed and Cadence, Environmental Sensing (#510)
- bledev: Battery and Device Information as services of their own (#505)
- USB and Bluetooth LE support tables; the GIGA in the USB guide; _uac.py says it reads UAC 2.0 (#504)
- Board config: ESP32-P4-WIFI6 with a Pico-LCD-1.8 and a Pico-Audio (#502)
- display_driver: run on LVGL 9.6's renamed draw functions (#496)
- QT Py Audio BFF: Boot button role, and a config with an SH1106 OLED (#498)
- midiports: the mip install line names the package's folder (#497)
- Library: audioinstruments v0.5.2.dev4 and audioeffects v0.5.2.dev2 (#495)
- omip on CircuitPython brings Adafruit's libraries (#494)
- omnipython-desktop: no portable mip; omip installs on every host (#492)

## v0.8.0.dev6 (2026-11-10)

- Library: audioinstruments v0.5.2.dev3 and applibs v0.1.2.dev1 (#493)
- omip: installs in a browser, and takes url_base= and name@version (#490)
- Stack page: libraries the apps use get their own section (#488)
- release interpreters: read micropython-pydevices' DEPENDENCIES.lock (#487)
- Library: audioeffects v0.5.2.dev1, where AirSpace and ShimmerHall load on MicroPython (#486)
- backends: a third-party display gets rotation (#485)
- omip: skip packages the firmware has frozen in (#483)
- midiports: SysEx both ways on Windows (#484)
- Roadmap: hmilink.appkit under hmilink, OSC out (#482)
- usb.device.msc: a failed block read or write fails its command (#481)
- bledev: Windows pairs before the link comes up, so the passkey is asked for (#480)
- Stack page: mp4mux installs with mip (#479)
- Tests: displaydev reports the array byteswap when numpy is installed (#478)

## v0.8.0.dev5 (2026-11-09)

- Library: audioeffects v0.5.2.dev0, which loads each effect on first use (#476)
- esp32-p4x-eye README: which firmware to build, and the check lines as checks (#475)
- esp32-p4x-eye: the display's SPI at 80 MHz, as the factory firmware runs it (#474)
- esp32-p4x-eye: the knob counts up clockwise, two counts a click, and says so (#473)
- audiodev: Prefetch.service() hands the tick back when the source is slow (#472)
- Stack page: mp4mux is a clone until its release
- ESP32-P4X-EYE: board config, QMA6100P and orientation, and an MP4 writer (#466)
- ESP32 Audio Kit: the bt role is a btclassic AudioSink (#469)
- Examples: play the MP3 files on a microSD card, and record the microphone to a WAV file (#468)
- audiodev: a pump recorder fills an array("h") in order, counting bytes, not items (#467)
- audiodev: PaceOutput.write returns once the device is full, so space() falls (#465)
- Stack: btaudio is now btclassic (#462)
- ESP32 Audio Kit: pcm_in records the microphones or line in, beside the output (#461)
- Board config: Ai-Thinker ESP32-Audio-Kit V2.2 with a 2.8in ILI9341 IPS touch module (#459)

## v0.8.0.dev4 (2026-11-08)

- display_driver: one-finger swipes take 50 px on a touch panel, not 255 (#458)
- display_driver: quitting from inside LVGL no longer crashes on exit (#457)
- medialink: Intercom ends a hands-free turn when voice is set to None (#452)
- Stack: midiports comes with omnipython-desktop (#456)
- midiports: pip install omnipython-desktop brings midiports and adafruit_midi (#453)
- audiodev: a stall no longer cuts the lookahead back to max_catchup_chunks (#450)
- Publishing: medialink, sayso and midiports reach the mip index (#455)
- medialink: MicroWakeWord reports the model's latest probability (#454)
- omnipython-desktop: install Pillow, which jpegio and pngio need on a desktop (#451)
- display_driver: no timer callback runs while LVGL is inside a callback (#449)
- GIGA Display Shield: audioeffects and audioinstruments in the ROMFS recipe (#447)

## v0.8.0.dev3 (2026-11-07)

- AutoDisplay: with no desktop, SDL keeps the screen's mode (#443)
- GIGA Display Shield: sdcard is the USB flash drive in the hub, mountable at /sd (#442)
- Raspberry Pi + PiTFT Plus 2.8" capacitive: a board config for CPython (#441)
- display_driver: touches with no desktop reach LVGL (#440)
- Arduino GIGA R1 + Display Shield: a ble role, and aioble in the ROMFS recipe (#439)
- Arduino GIGA R1 + Display Shield: USB host on the USB-A port, and its packages in the ROMFS recipe (#438)
- usb.host.hid: a read that finds nothing keeps the transfer armed (#437)
- Arduino GIGA R1: pcm_in records the Display Shield's microphone, or the jack's (#436)
- Arduino GIGA R1 + Display Shield: I2C4 at 400 kHz, not near 1 MHz (#430)
- Giga board page: the DAC's ring, flash writes during audio, USB MIDI (#434)
- Giga: the DAC's ring follows latency and queue_ms (#433)
- Giga: usb_device and usb_midi roles for its USB-C port (#432)
- Arduino GIGA R1: LVGL shows the Display Shield in landscape, at 800x480 (#431)
- Arduino GIGA R1 + Display Shield: IMU, LED and BOOT0 button roles (#429)
- Arduino GIGA R1: the jack's left is PA5 and its right is PA4 (#428)
- Arduino GIGA R1: audio_out and pcm_out play through the headphone jack (#427)
- Stack page: btaudio (#426)
- Board docs: what an empty I2C scan means on the GIGA Display Shield (#425)
- Board configs: Arduino GIGA R1 WiFi with the GIGA Display Shield (#424)
- QT Py RP2040 round display: touch x reads mirrored, reverse it (#423)
- Board configs: 3.5" FeatherWing on a Feather ESP32 V2, EyeSPI on a QT Py ESP32 Pico (#422)
- Touch: STMPE610 on a shared SPI bus, 3.5" wing calibration, round display x (#421)
- Board configs: five display boards draw correctly (#420)

## v0.8.0.dev2 (2026-11-05)

- multimer: a timer fire reaches the stack guard with two fewer calls (#418)
- multimer: RP2040 timers wait for stack room instead of overflowing (#417)
- T-HMI board config: touch takes cs, so board_config imports (#415)

## v0.8.0.dev1 (2026-11-05)

- Stack page: omip links its guide (#413)
- Install guides: omip is the way in (#407)
- omip: search the indexes (#411)
- omip: name the URL when a download fails, and leave no partial file (#409)

## v0.8.0.dev0 (2026-11-04)

- omip: install a package in one line, with what it needs upstream
- Stack: deskkit, Clock and Weather (#405)
- Style check: fail a pull request on the mechanical style rules (#403)
- T-RGB: st7701 and xl9535 drivers under MIT (#402)
- LICENSE: copyright Brad Barnett, as the file headers say (#401)
- Docstrings: Google sections and cross-references; licence headers on every file (#400)
- medialink, hmilink: say they're for networks you trust, and plan for others (#399)
- Docs: don't send readers to the .github repository (#398)
- Ecosystem map: regenerate from the site database (#397)
- Docs: the stack, a page listing everything you can import or run (#396)
- midiports.webmidi: an input for MicroPython's WebAssembly port (#395)
- Interpreters: don't publish CircuitPython with coverage instrumentation (#393)
- Interpreters: build on Ubuntu 24.04, so the Linux binaries start there (#392)

## v0.7.9 (2026-11-03)

- Interpreters: pin micropython-pydevices and omnipython-lvgl at their tips (#389)
- Troubleshooting: slow starts and audio dropouts on MicroPython (#387)
- Library: audioinstruments 0.5.1, audioeffects 0.5.1 and applibs 0.1.1 (#388)
- audiodev.pump: import struct once, so a status read doesn't search the path (#386)
- midiports.windows: a display's message pump no longer swallows MIDI input (#385)
- Library: audioinstruments v0.5.1.dev4 and audioeffects v0.5.1.dev0 (#384)
- sayso moves to the apps repository: the index takes it from applibs v0.1.1.dev0 (#382)
- Tests: the USB shims' clock moves, so the unit tests stop hanging (#383)
- Browser URLs: Pyodide pages install the base libraries themselves
- audiodev: the install hint and docs name omnipython-audiodsp, the current wheel
- Browser pages install the audio packages under their current wheel names

## v0.7.9.dev2 (2026-11-02)

- Library: applibs at v0.1.0; browser pages install controlkit from omnipython-applibs
- Library: a pinned repository can publish several packages; applibs from the apps repository

## v0.7.9.dev0 (2026-11-01)

- Library: audioinstruments v0.5.1.dev0, which carries audioinstruments.panel (#374)
- synthstation: pick an instrument and play it from a MIDI keyboard (#372)
- controlpanel: EXIT has no LED (#373)
- controlpanel: the encoders past the adapter's macros stay dark (#371)
- controlpanel: a hardware-style LVGL panel for instruments and effects (#368)
- Ecosystem map: audioinstruments and audioeffects replace audiocomponents (#370)
- audioinstruments and audioeffects come from their own repositories
- docs: a paired phone as a presence key over BLE HID (#367)
- ROADMAP: ALSA audio for audiodev, serial DIN MIDI in midiports
- medialink: voice activity passes over a starting microphone's digital silence (#366)
- medialink: hands-free listening ignores the microphone's opening click (#364)
- Roadmap: the backend registry exists; what's planned is leaving experimental (#363)
- ROADMAP: a backend registry, under consideration (#362)
- display_driver: present DIRECT frames without waiting inside the flush (#353)
- sayso: MicroPython is validated on an ESP32-P4 board (#361)
- audiodev: PaceOutput.try_write takes only what fits; write() counts what it drops (#360)
- medialink: a listener catches up after a late burst instead of staying late (#358)
- Ecosystem map: the four archived LVGL repos move under 'Moved into other repositories'; omnipython-lvgl's blurb matches the portal (#357)
- docs: link file mentions in package READMEs, AGENTS and CONTRIBUTING (#356)
- measure_fps counts blit_rect flushes too (#355)
- Build LVGL from omnipython-lvgl (#354)
- Roadmap: audiodev plays through the C WASAPI speaker on Windows (#352)
- usb-host-mtp: photos and files off a phone or a camera over MTP/PTP (#340)
- Document Wi-Fi power saving: slow replies, misleading pings, how to turn it off (#351)
- bledev.repl: give the passkey its own 30 s before hanging up (#350)
- bledev.repl: take a free dupterm slot, and wait its turn beside WebREPL (#347) (#349)
- midiports: a phone synth plays a board's usb_device ports (#348)
- hmilink: panels keep the device's order (#344)
- bledev.repl: ask a host to pair as soon as it connects (#346)
- Roadmap: SysEx in midiports on Windows (#345)
- hmilink: an OSC transport, so phone and desktop OSC apps drive a device (#338)
- displaydev on CircuitPython: a driver takes the console off the screen (#342)
- midiports docs: an Android phone as the USB MIDI keyboard (#341)
- medialink guide: a board config already takes the console off the screen (#339)
- medialink: a talker waits for its microphone instead of spinning (#337)
- P4 boards: open the board's I2C bus before the camera (#336)
- medialink guide: watch a camera on a TV through the gallery's cast example (#335)
- medialink: a wake word opens the hands-free floor (#332)
- medialink: hands-free by voice activity, a baby monitor and a doorbell (#328)
- medialink.Hotspot: a board on a fixed address can join (#331)
- medialink: a board answers after it has listened; hotspot errors on MicroPython (#329)
- es7210: turn the clock doubler on for MCLK at 256 fs (#334)
- medialink: pictures, and the camera, doorbell and videophone examples (#326)
- medialink: BLE, so a board nearby is found by Bluetooth LE and reached over IP (#325)
- medialink: Hotspot, so two boards talk over an access point one of them starts (#324)
- medialink: a board whose speaker and microphone share a port can answer back (#323)
- medialink: live audio between boards and computers, with a walkie-talkie
- test_mip_split: a folder lib-lock.json publishes needs no mip-split line (#321)
- appkit: install straight from GitHub with mip (#320)
- sayso: custom_transport searches for artists, since GET /markets is gone in Dev Mode (#319)
- sayso examples: add Tested on lines for the examples that ran (#318)
- AGENTS.md: say how examples are written (#317)
- lib-lock: pygraphics to v0.1.2 (#315)

## v0.7.8 (2026-10-29)

- sayso: examples in the house style (docstrings and comments only) (#313)

## v0.7.8rc1 (2026-10-29)

- pdwidgets png_test: find the gallery beside the pydevices clone (#311)
- Point at PyDevices/gallery (#309)
- Examples: touch calibration, palettes and pdwidgets examples, from pydevices-examples (#307)
- bledev on CircuitPython: a peripheral run twice serves one copy of its service (#306)
- Examples: two-board pairs for Bluetooth LE, Wi-Fi and hmilink (#305)
- Shorten AGENTS.md to tips; move the library rules into CONTRIBUTING (#304)
- Add a simpletest for each core library; fix a bledev scan race (#302)
- Docs: link the repo paths sayso's docs name (#301)
- sayso CI: run on ubuntu-24.04, which still has Python 3.9 (#300)
- Docs: link the repo paths the prose names (#297)
- docs workflow: install libSDL2, which autodoc's imports of the SDL backends load
- Release interpreters: freeze pydevices in the CircuitPython build, and import the frozen packages in the smoke step (#296)
- pdwidgets docs: pydevices links open its docs on GitHub
- Docs: the Docs link opens docs/ on GitHub, and the index reads there
- Docs: LVGL font link follows lvgl-bindings' docs to reference/fonts.md
- Docs: BLE, memory and USB figures re-measured on MicroPython 1.30 preview
- pdwidgets docs: restructure to the launch template (README, Get started, Guides, Reference, How it works, CONTRIBUTING)
- palettes docs: name the micropython-pydevices freeze option
- palettes docs: restructure to the launch template (README, Get started, Guides, Reference, How it works, CONTRIBUTING)
- Docs: the multimer migration page is named for the release it upgrades from
- Docs: display boards page no longer ends on a rule
- Docs: every page checked against the code
- Docs: restructure to Get started, Guides, Reference, How it works and Changelog, built with Sphinx for Read the Docs
- Roadmaps: appkit apps and the launcher may expose a model; hmilink.appkit serves them (#292)
- README: interpreters and hosts, not six environments (#291)
- interpreters.json: the library row is the release, not modules.lock's omnipython-lib pin

## v0.7.7 (2026-10-22)


## v0.7.7rc1 (2026-10-21)

- Experimental: `backends`, a small registry that `AutoDisplay` and `audiodev.auto` now look their backend up in. `backends.register("display", name, "module:Class", probe=...)` adds one and `backends.require(kind, name)` asks for it from a `board_config.py`. The search order is the `PYDEVICES_DISPLAY` / `PYDEVICES_AUDIO` environment variable, then what the config required, then the built-in host backends in the order they were tried before; a backend you register is never picked unless it was required or named. `AutoDisplay` passes extra keyword arguments to the backend that wins. What `auto` picks on each host is unchanged. See [docs/displaydev.md](https://github.com/PyDevices/pydevices/blob/main/docs/guides/displays.md#experimental-your-own-backend)
- Every board config and every driver is a package of the library index, named by its folder or module. A board's `manifest.py` requires the driver packages it uses, and mip installs them as `deps` from the same index, so a driver fixed once reaches every board. Drivers are listed in `drivers/drivers.toml`. Boards with a `tested.json` (written by `tools/mark_tested.py` after the smoke test passes) publish to the main index with their drivers; the rest are in the index's `untested/` folder. [CONTRIBUTING.md](https://github.com/PyDevices/pydevices/blob/main/CONTRIBUTING.md) says how to add one
- Each board's `package.json` (its GitHub installer) is now written from its `manifest.py` by `python tools/libbuild.py installers`; `tools/libbuild.py check` is the shape check CI runs on a board or driver change
- **Breaking change:** `drivers/storage/sdcard.py` and `drivers/imu/bmi270.py` are gone; boards require micropython-lib's `sdcard` and `bmi270` packages instead (`mip.install("sdcard")` first on stock MicroPython). The nRF52 keeps its fix as `sdcard_nrf`. `drivers/display/ssd1306.py` is now `ssd1306_bus.py` (`from ssd1306_bus import SSD1306`), so it can't shadow micropython-lib's `ssd1306`
- `omnipython-desktop` from the index no longer carries the desktop board config; the `desktop` board package does, and depends on it. Before, a desktop board package for another host (`pgdisplay`, `windisplay`) could end up with the generic `board_config`
- The M5Stack Tab5 display init tables (`tab5_ili9881c_init.py`, `tab5_st7123_init.py`) parse again: their bytes had lost their quotes
- palettes, pdwidgets and appkit live here now, each in its own folder with its own version, tests and docs. palettes and pdwidgets keep their PyPI names (`omnipython-palettes`, `omnipython-pdwidgets`) and version numbers, and release from this repository with tags named `palettes-vX.Y.Z` and `pdwidgets-vX.Y.Z`
- sayso, a lightweight Spotify Web API client for CPython, MicroPython and CircuitPython with a touch-screen remote app, lives here now, in `sayso/` with its own version (0.1.0), tests and examples. It has no PyPI or mip release yet. See [sayso/README.md](https://github.com/PyDevices/pydevices/blob/main/sayso/README.md)
- **Breaking change** (pydevices is under 1.0, so it lands without waiting for 2.0): `usb.host.hid` returns key presses, mouse buttons and movement as events named the way `adafruit_hid` names them, and no longer returns raw reports. In 0.7.6, `Device.read()` returned the report's bytes (a keyboard's modifier byte, a reserved byte, then the keys held); it now returns `None` or a tuple: `(KEY_DOWN, keycode, modifiers)`, `(KEY_UP, ...)`, `(CONSUMER_DOWN, code, 0)`, `(CONSUMER_UP, ...)`, or `(MOUSE_EVENT, buttons, dx, dy, wheel)`. Code that unpacked report bytes has to change; there is no switch to get the bytes back. `Device(dev, KEYBOARD)` and `Device.match()` work as before. See [docs/usb.md](https://github.com/PyDevices/pydevices/blob/main/docs/guides/usb.md).
- usb-host-hid: new `usb.host.hid_codes` with `Keycode`, `ConsumerControlCode` and `Mouse`'s button names, at `adafruit_hid`'s values, so nothing needs `adafruit_hid` installed
- usb-host-hid: `Device(..., boot=False)` reads the report descriptor, so media keys, 12 and 16-bit mouse movement and report IDs decode; `interface=` picks a particular HID interface

- The S3 LCD-4.3 board config runs the panel at a 14 MHz pixel clock, not 16, as the LCD-7's does. At 16 MHz the panel's scanout starved Wi-Fi: a 300 KB download ran at a median of 39 KB/s and sometimes stalled for seconds or timed out. The refresh drops from about 39 Hz to 34 Hz (#281)
- audiodev pump: `BusioDriver(volume=85)` holds. When the pump took the codec live, the transport wrote its own volume over the driver's, so a driver built for 85% played at 100% (the ES8311's REG32 read 0xBF, not 0xB0). The driver's volume now becomes the transport's, and a driver built with no `volume=` takes the one its transport is holding
- es8311: `enable_output(False)` also powers the DAC down (REG12), so the DEV-KIT's jack no longer pops when a stream starts. A DAC left powered with no MCLK sat at a third output level, and the clock starting was a 30-40 mV step; powered down, it joins the clocked level without one. The first start after a reset that interrupted playback still pops once
- bledev declares no dependency on aioble; releases also ask the library index to rebuild (#261)
- Tested: the P4 panel and the S3 LCD-4.3 pass their smoke tests (#260)
- Tested: the LILYGO T-Watch S3 passes its smoke test
- The board smoke test never calls a role that would put the board to sleep or reset it (`sleep`, `reset`, and the like); it only checks the role is there. On the T-Watch S3 a `sleep` check used to leave the board in light sleep
- Tested: the ESP32-P4 WIFI6 DEV-KIT with the KeDei 5-inch display passes its smoke test (#259)
- backends: a registry AutoDisplay and audiodev.auto look their backend up in (experimental) (#258)
- Tested: the S3 LCD-7 and the desktop board config pass their smoke tests (#257)
- Board configs and drivers become packages of the library index (#255)

## v0.7.7.dev1 (2026-10-20)

- midiports.usb_host: an empty poll neither raises nor waits, and keeps its transfer
- ROADMAP: host-side keyboards and mice through usb-host-hid
- bledev.hid: reports from different functions come out in the order they were sent

## v0.7.6 (2026-10-19)

- Workflows: publishing-v14, whose publisher publishes top-level packages (midiports, usb-*) to MIP
- device-matrix: the P4 4B and the T-Embed list audio_in_power
- Boards: audio_in_power brings the ES7210 up for audioi2sin.I2SIn on the P4 panel and the T-Embed
- mip-split.toml: midiports and the usb-* packages publish to the MIP index by name (#226)
- test_hostloop: the crashed-script test watches whether the loop is entered, not a 5 ms timer (#227)
- The ecosystem map says where usbif, audioif, cameraif and displayif went

## v0.7.6.dev1 (2026-10-19)

- midiports: usb_device needs usb-device-midi 0.1.1 or later
- The HID and MIDI gate scripts over USB: hid_script typed through usb_hid, and an adafruit_midi echo
- The USB packages move in beside midiports, from usbif (e900c94)
- midiports: usb_host.all_ports() hears every MIDI device at once, merged a whole message at a time, and writes to all
- P4 board packages ship camera_sensors.py and imx219.py, which their camera() imports
- docs/audio: capability.wire's live example is audiodsp's pump
- midiports: usbif_shim goes; usb_host is the hosted-MIDI port, and the tests that leaned on the shim use it
- camera_sensors: board camera() finds Python-described sensors too
- drivers/camera/imx219.py: the Raspberry Pi Camera v2 as data for cameraif
- midiports.usb_host: a MIDI device on the board's USB host port, over usb.core
- pydevices-desktop.toml: regenerated for bledev.hid_gamepad
- bledev.hid on CircuitPython: each report goes out once
- bledev.hid: a paired computer lists the board under its HID name
- bledev.hid: a send's timestamp works on CircuitPython; the keyboard rig differs only in its port line
- Docs: bledev's MIDI and HID on adafruit_midi and adafruit_hid; no BLE on the CircuitPython P4
- HID rig: 30 ms between steps, and the LED report checked through get_last_received_report
- bledev.midi: reads hand out whole messages; the gate rig goes through adafruit_midi
- bledev.hid: devices in usb_hid's shape, for adafruit_hid; a mouse; the old sugar goes
- bledev.midi: Port presents the midiports contract, not usbif's MidiPort
- midiports.windows: available() skips a device that leaves while it lists
- midiports: real-time bytes inside a SysEx come out as their own messages over USB and usbif
- midiports: an arrival time for every incoming message, on every input port
- midiports: Web MIDI ports for Pyodide, on the page and relayed to a worker
- uwin32: MIDI port names decode on MicroPython too
- midiports: any() on input ports, for a poll loop beside audio
- midiports: MIDI ports for adafruit_midi over USB device, UART, Windows and Linux

## v0.7.5 (2026-10-16)


## v0.7.5.dev4 (2026-10-15)

- win_audio: write_now() writes one block straight to the WASAPI device (#218)
- WinDisplay: open maximised, the panel exactly the window's client area (#217)
- WinDisplay: measure and draw in real pixels on a scaled display (#216)

## v0.7.5.dev3 (2026-10-15)

- web input: Caps Lock reaches LVGL text fields (#214)

## v0.7.5.dev2 (2026-10-15)

- display_driver: let LVGL hover with a mouse (#212)

## v0.7.5.dev1 (2026-10-15)

- displaydev: one-call canvas blits, and WorkerDisplay for Python in a Web Worker (#207)
- audiodev.worklet_audio: AudioWorklet output for Python in a Pyodide Web Worker (#209)
- web_audio: convert each write's PCM16 to float in one JS call, not sample by sample in Python (#206)
- T-Watch S3: switch off unused power rails, power the radio, amplifier and haptic driver only while used, and wake on USB (#202)
- Roadmap: MIDI follows adafruit_midi's API over any transport; bledev's MIDI and HID ends meet Adafruit's (#205)
- mdns moves to omnipython-desktop: CircuitPython's mdns API over python-zeroconf (#204)
- audiodev: play a VorbisDecoder through the pump's prefetcher, as an MP3 (#203)
- multimer: Ctrl-C after a long timer callback ends the program; no stray tracebacks (#201)
- sys.exit() or Ctrl-C from a timer callback now ends the program every time (#200)
- Fix an intermittent multimer test failure when the machine is short of CPU (#199)
- test_multimer: count the pending source's post-stall burst against the elapsed grid (#198)
- appdev: App.on_quit() adds a callback to run at quit, without replacing before_quit or another one (#197)

## v0.7.4 (2026-10-12)

- appdev: revert switchable apps (App.scope, AppScope, appdev.launcher); they're likely to return as a package built on appdev rather than inside it (#194)
- test_audiodev: drive the I2S byte-clock with a fake clock (#193)
- docs: link the repo files the prose names (#192)
- mdns: find services on the network, with CircuitPython's mdns API (#191)

## v0.7.3 (2026-10-11)

- Roadmap: BLE MIDI through Windows MIDI Services' Bluetooth transport (#189)
- multimer: recover a timer fire whose callback a full schedule queue dropped (#188)

## v0.7.2 (2026-10-11)

- wifi_manager installs with the pydevices package: fix the install lines (#186)
- wifi_manager joins pydevices: tests and a doc for apps that need the network, work without it, or use it only for maintenance (#185)
- multimer: Ctrl-C inside a timer delivery no longer stops every timer (#183)
- display_driver: a Ctrl-C in an LVGL pass can't stop LVGL (#182)

## v0.7.1 (2026-10-10)

- board-bringup: copy wifi.py only when the firmware doesn't freeze pydevices (#180)
- board-bringup: select a board config's version with version=; drop the github:PyDevices/pydevices install that has no package.json (#179)
- bledev docs: on CircuitPython, copy the files by hand (closes #92) (#178)
- CI: run multimer's nrf interrupt probe on MicroPython in the pump job (#177)
- multimer: on nrf, keep timer deliveries out of the interrupt (#176)
- appdev.launcher on an ESP32: restart from a callback, cap the heap probe, fewer collections (#175)
- multimer: on nrf, put off a timer delivery that lands deep in the stack (#174)
- DEV-KIT: document which H3 position gives the USB hub (the end labelled DEVICE) (#172)
- Seeed Round Display: correct the CHSC6X's x scale (#171)
- appdev.launcher: switch apps by name in-process, restart into the next app when the heap runs low (#170)
- appdev: App.scope() and AppScope, so an app can be closed and its memory given back (#169)
- T-Watch S3: touch mapping, charger, step counter and gestures, RTC alarm, NEC IR, SX1262 LoRa, PDM microphone and sleep (#168)
- LILYGO T-Watch S3 board configs (MicroPython and CircuitPython), and drivers for its AXP2101, BMA423 and DRV2605 (#167)
- Seeed Round Display on the XIAO nRF52840: MicroPython and CircuitPython board configs (#163)
- bledev: a CircuitPython nRF52840 central reaches a MicroPython ESP32 peripheral (#91) (#162)
- multimer: run on the nrf port's machine.Timer (#159)
- test_contract_proof: the Touch-LCD-4B now lists boot_button (#165)
- BOOT is always boot_button: the P4 panel and DEV-KIT display configs stop putting it in keypad (#164)
- Board peripherals contract: CircuitPython configs may have board_peripherals.py; CircuitPython's audio_out/audio_in; audio_power and boot_button; DEV-KIT's lan role is now ethernet (#161)
- display_driver: a flush always ends, so Ctrl-C or soft_reset can't wedge the board (#158)
- AndroidSDLDisplay: let the Activity finish turning before creating the window (#157)
- OLEDs: page drivers for SH1106, SH1107, SSD1305 and 4-bit drivers for SSD1322, SSD1325, SSD1327 (#155)
- DEV-KIT on CircuitPython: a camera() role on the board I2C (#154)
- P4 boards record while they play: pcm_in reads the audio pump's RX half (#153)
- ESP32-P4 DEV-KIT on CircuitPython: board peripherals, and the KeDei display (#152)
- DEV-KIT KeDei config: the BOOT button is a key (#151)
- DEV-KIT board peripherals: the headphone jack is differential (#150)
- ES8311: 100% volume is 0 dB; the DEV-KIT's board peripherals (#149)
- CircuitPython board config for the Waveshare ESP32-S3-Touch-LCD-7; FBDisplay leaves a composited framebuffer to its display (#148)
- Board packages ship the drivers their configs import (#147)
- audiodev: pending PCM in chunks, so a long write never needs a megabyte block (#145)
- CircuitPython board_peripherals for a QT Py ESP32 Pico + Audio BFF; docs list the headless configs (#146)
- SSD1306: a one-bit page driver that runs on CircuitPython, MicroPython and CPython (#143)
- ROADMAP: long report descriptors for bledev.hid (#142)
- 2.4" TFT FeatherWing (CircuitPython): touch CS on D6, no display reset (#141)

## v0.7.0 (2026-10-08)

**Breaking:** the environment helpers live in `boarddev` now. Change `from displaydev import env_get` (and `env_int`, `env_float`, `env_bool`, `env_set`) to `from boarddev import ...`; `displaydev` no longer has them, so the old import raises ImportError (#131).

- docs/lvgl.md: Using LVGL with PyDevices moves here from lvgl-bindings (#132)
- The env helpers move from displaydev to boarddev (a hard break) (#131)
- Board config: Adafruit 3.5" TFT FeatherWing (HX8357D) (#139)
- Roadmap: MIDI moves to mididev (#136)
- audiodev.pump: CPython takes the ServiceDriver path too, now that the CPython wheel has audiopump (#135)
- Comments: reword notes for users (#134)
- Add ROADMAP.md for planned work, and make public text stand on its own (#133)
- displaydev: frames per second and PYDEVICES_REFRESH_MS; display_driver moves here (#129)
- WinDisplay refits its scale after a rotation (#130)
- Windows: examples stay up on micropython.exe, and the numpad types (#128)
- wifi: CircuitPython's wifi.radio API on network.WLAN (#127)
- Release PRs from publishing-v13: the description says what the PR changes and what merging does

## v0.6.7rc1 (2026-10-07)

- pngio.py: MicroPython's pngio, on CPython over Pillow (#125)

## v0.6.6 (2026-10-06)

- Board config: the P4 DEV-KIT with a KeDei 5" DSI display; ft6x36 no longer reads an idle 0xFF status as 15 touches (#123)
- wt32sc01-plus: pins from the datasheet, freq=, and a 10 MHz bus (#122)
- board-bringup: images built with build_mp.py, and why a mip-installed pydevices doesn't run on an all image (#120)
- board_configs/desktop gets a freeze manifest; manifest-desktop.py goes (#121)
- manifest.py is a micropython-lib package manifest: freeze it or require() it (#119)
- wifi: connected means a link, not just an address (#117)

## v0.6.5 (2026-09-27)

- multimer: the machine source never re-inits its timer while it could be firing (drum machine panic on the P4) (#115)

## v0.6.4 (2026-09-27)

- FunHouse board package works on stock MicroPython; board_peripherals import order on seven boards; MADCTL rotation on RGB panels (#112)
- android.py: accept a device adb lists as "(no serial number)" (#113)
- docs: the Android launcher and drum machine visual pass, run on the S21 (#111)

## v0.6.3 (2026-09-26)

- ci: every reusable call moves from publishing-v11 to publishing-v12 (#108)
- P4 panel: refuse the second direction on I2S(0) instead of losing the first (#109)

## v0.6.2 (2026-09-26)

- multimer: python -c is a batch entry; the timing ledger's follow-ups (#106)

## v0.6.1 (2026-09-26)

- mip-split: list the new multimer host-only modules; test every listed name exists (#104)

## v0.6.0 (2026-09-26)

- multimer: one Timer, one dispatcher, one wake source per host (the timing redesign) (#101)
- board-bringup: keep secrets.py outside any repository

## v0.5.5 (2026-09-26)

- audiodev: wait for the pump's first block without starving it (#98)
- bledev.hidreport: mice produce events; one keyboard table in keys.py (#97)
- LCD-7: declare EXIO5 low in the CH422G constructor, so board_config leaves native USB connected (#77)
- LCD-7: 14 MHz pixel clock and 10-row bounce buffers, so Wi-Fi and USB survive the panel (#96)

## v0.5.4 (2026-09-25)

- docs: cpble measurements, the file service's conditions, the 2 s GATT wait
- cpble: discover one service when asked, 30 ms interval by default, slow-setup hint, sticky scan names, order across characteristics; board scripts and docs
- cpfiles gate: plant in the read path, unpair on failure; docs: cpble, the CircuitPython PacketBuffer draft
- bledev: run the contract and codec checks on CircuitPython's own interpreter; nus_client runs on CircuitPython
- bledev.cpble: the CircuitPython backend over _bleio
- tests/bledev_board: UART rigs for the P4 HID gate, connect counts and a typed passkey
- bledev.mpble: a board as central types in the passkey even when the stack never asks
- docs: the board-to-board pairing gate, T-Embed to LCD-7
- bledev.repl: the GAP name is the advertised name
- docs: pairing counts from the run log
- docs: pairing and bonding, how it gets there, and what it measured
- bledev.security: draw and clear the passkey in both buffers of a double-buffered panel
- bledev pairing: python -m bledev.bleak pair NAME; honest stale-bond message; tighter gate
- bledev pairing: fixes from the LCD-7 and Windows
- bledev: pairing and bonding for the REPL and file services
- docs/bledev-internals: count every P4-host run
- docs/bledev-internals: the HID gate's numbers, board to board and from the laptop
- bledev.hid board gate: pacing, connection interval and security logging; notification burst scripts (pydevices#87)
- docs: bledev.filetransfer, how it gets there, and what it measured
- pydevices-desktop.toml: ship bledev.filetransfer
- bledev.filetransfer: CircuitPython's BLE file-transfer protocol, board and client
- bledev.midi: the board-to-board gate and latency rig, and what they measured
- bledev.midi: BLE-MIDI as a usbif-style MIDI port, with a portable codec
- docs/bledev-internals: the fast-reconnect failure and what fixed it
- bledev: retry a connection that drops during setup
- bledev: the laptop checks a board's HID side under a vendor UUID; bless probed; two mpble MTU fixes
- bledev.repl: long output arrives intact, and no longer panics the board
- bledev.hid: board gate scripts, the bless probe, and the docs
- bledev.hid: HID over GATT both ways, and a portable report-descriptor parser
- docs/bledev-internals: correct the stall counts and the Windows row
- webble: discovery timeout floor, browser gate test, docs and measurements
- bledev: board configs hand out a bledev adapter; the laptop and coexistence runs
- webble: filter the chooser by service, retry failed connects; gate reports stalls
- bledev: the bleak backend, the BLE REPL and Improv Wi-Fi setup
- bledev.webble: the Web Bluetooth backend, with a browser gate for three runtimes
- docs/bledev: add the final-code gate run to the measurements
- docs: bledev.md for apps, bledev-internals.md for backend authors
- mip-split.toml: bledev publishes to MIP on its own, requiring aioble
- bledev: board-to-board checks, and three mpble fixes they found
- bledev.mpble: the MicroPython backend, over aioble
- bledev: the contract, the fake loopback, nus and auto
- ecosystem.md: regenerated after the site audit (PyDevices.github.io#6)
- docs/android.md: Runner 0.2.2 carries the audio libraries, so the drum machine needs no --deps (#74)
- Freeze manifests an app can include for a standalone build (#75) (#76)
- docs/android.md: download android.py from GitHub instead of cloning pydevices (#73)

## v0.5.3 (2026-09-24)

- android.py: --deps fetches a missing package from the MIP index, or fails before staging (#71)
- psdisplay: a mouse click lands where you click when the page shrinks the canvas (#69)
- android.py: stage multi-file examples and pure-Python deps; --install-apk stops after installing (#68)
- android.py: -c works with Windows adb from WSL (#67)

## v0.5.2 (2026-09-24)

- Android: stop the SDLDisplay flicker; android.py fixes from the phone session (#65)

## v0.5.1 (2026-09-24)

- appdev: micropython.exe can read its own command line (no utf-16-le codec there) (#63)
- Four I2S boards hand audiodev the wire and a power hook, so the pump takes them (#62)
- Board contract: hand a driver the bus, not its pins (#61)
- docs: add pydevices newcomer guide (#60)
- spibus: drop @micropython.native from send(), which delivered nothing on 1.29; cut the per-transfer overhead
- board-bringup: usbif's Python half is frozen with its C half, not installed
- docs: ecosystem map regenerated without cmods
- The stamper and the installer no longer live in cmods
- pydevices#52: a pump that finished before the player looked keeps its audio
- ci: every reusable call moves from publishing-v10 to publishing-v11 (#59)

## v0.5.0 (2026-09-22)

- **The DSP repository is `audiodsp` now** (renamed 2026-09-21), and everything
  here that named it follows. One thing you can notice: on CPython,
  `audiodev.accel` looks for the core's extension under its new name,
  `_audiodsp`, which arrives with the core's first release under its new name. With an older core
  installed the C remix is not found and `audiodev` falls back to the Python
  one — slower, same bytes. `_audioif` in `audiodev/pump.py` is a different
  module, the pump's platform driver, and keeps its name.

`audiodev` plays through the audio pump, and on a board it goes through
`audiobusio.I2SOut`.

**Nothing changes for you.** `audio_out(...)` still hands back an `AudioOut`,
`play(sample)` still plays it, `pcm_out(...)` still hands back a `PCMOutput`
you `write()` to. On a firmware without the pump every byte is the one the
old path produced.

- **`AudioOut` hands the graph to the pump where the firmware carries one.**
  A C thread the interpreter is not on pulls every block — a pinned FreeRTOS
  task on esp32, a `pthread` on a desktop — so your tick stops being what
  keeps the sound alive. Nothing asks for it and no board config opts in. A
  RawSample, a RawSample through an Overdrive, a Synthesizer and a WaveFile
  give the same digest on the old path, on the pump, and on a build with no
  `audiopump` at all: `e0c42e66584d6178`, `26e5bd8c0e8fc086`,
  `50ed7cc0ffce8279`, `aac53cd39e17dbdd`.
- **`lib/audiodev/pump.py` is new** — one module-level `Pump` reached through
  `pump.owner()`, three drivers (`BusioDriver` on esp32, `RingDriver` on unix,
  `ServiceDriver` where there are no threads), `Prefetch` for file-backed
  samples, and `attach_stream()` for raw PCM beside whatever is sounding. One
  client is the pump's tail directly; a second gets a root `audiomixer.Mixer`,
  a voice each at level 1.0, and a retarget. The mixer **sums**, so two loud
  clients clip. `loop` belongs to the client and travels with every swap.
- **On a board there is one way this firmware plays a sample:**
  `AudioOut → Pump → BusioDriver → audiobusio.I2SOut`. `audiodev`'s ESP32
  backend opens no channel, names no DMA size and never touches
  `machine.I2S`. That closes a defect by deletion: it used to open with
  `dma_frame=128` **fixed at every rate**, 16 ms of descriptor at 8 kHz
  against 2.7 ms at 48 kHz, and `I2SOut` sizes it `rate / 200`. What stays
  here is the policy — codec rails and volume, the root mixer, `Prefetch`,
  and the fault sentence.
- **A scheduled tick cannot land in the middle of a rearrangement.** On esp32
  a service tick arrives through `micropython.schedule`, between the
  interpreter's own bytecodes; landing one inside `stop()` finds a player
  that reads like a healthy old-path player and opens `machine.I2S` on the
  port the pump has just released — the drum machine's kit change falling off
  the audio clock with "Peripheral in use". Two guards, both live: a
  per-player `_pumping` flag across `play()` and `stop()`, and a pump-level
  latch around the global rearrangement. Proved by injecting a service tick at
  **every one of the 427 lines of a `play()`**, and at every line of `stop`,
  `close`, `pause` and `attach_stream`.
- **The desktop pump gives the interpreter its time back.** The engine's
  output ring makes the pump wait instead of dropping a block, so the driver
  has stopped parking it. On the **desktop unix build**, with an app doing
  3.5 ms of work a tick: **52 ms per 10 s on audio against 862 ms on the old
  path**, where the parked pump cost 923. With no app work the two are level
  (758 against 713). A live event lands **32.0 ms** later as a ceiling —
  exactly the ring depth — where the parked pump averaged 26.7 ms and spread
  to 69. A WAV plays back byte-identically 10 times out of 10 with all eight
  cores busy, overflow 0 by construction; with the drop planted back, 0 of 10.
  A parked pump used to spin 94 % of a core and now sleeps at 1 %.
- **A fault is a sentence**, not a traceback: `audiodev: the audio pump would
  not start — …`, and playback continues on the old path. A board whose
  config predates `wire=` used to fall back to `machine.I2S` in silence, which
  looks exactly like a working board; it says so once now.
- **`board_peripherals.py` for the Waveshare ESP32-P4 and the LilyGO T-Embed
  S3 publish `wire=` and `audio_power=`** on their PCM devices, so the pump
  can bring the analog path up without opening a stream. On a firmware
  without the pump both are inert. The T-Embed has no codec — `audio_power`
  there raises LilyGO's peripheral rail and, deliberately, lowers nothing,
  because GPIO46 also carries the display and the SD card. Every other I2S
  board keeps the old path and says so once.
- **Tests, where there were none.** `pump.py` had no test in this repository
  at all — CI's only contact with it was a layering rule and a line in a
  manifest. 35 now: 32 in `tests/test_pump.py` against stand-ins and 3 in
  `tests/test_pump_interpreter.py` that drive a real MicroPython build, which
  skip loudly where there is no interpreter (`PYDEVICES_REQUIRE_PUMP=1` turns
  the skip into a failure). Sixteen planted faults, all caught.
- **`.github/workflows/tests.yml` gains a `pump` job** that builds a unix
  MicroPython with `PyDevices/audiodsp` as a user C module and runs the
  interpreter tests against it. It needs audiodsp and nothing else: the
  platform driver is a separate repository and is optional, and without one
  the same loop runs on the interpreter's own thread.
- `lib/audiodev/pump.py` was missing from the generated
  `pydevices-desktop.toml`, which failed the unit suite and the whole
  `validate-pyscript-filesystem-toml` workflow at once — a PyScript desktop
  install fetched every `audiodev` module except the pump. Regenerated with
  the org generator, not hand-edited.

**What has not run on a board.** `audiodev` on `audiobusio` is a desktop
build, a link map, and the sink path it replaced; two ESP32 images are staged
and unflashed. `MP3Decoder` has never been through the pump. Nothing has
measured what a retarget costs. `Pump._retarget()`'s live branch has no test
of its own, and `AudioOut.play`'s latch and `Pump.play`'s `try`/`finally`
survived their planted faults, so they are argued rather than proved.

The **previous** ESP32 backend did run, on the Waveshare ESP32-P4 panel:
`play()` in 8 ms, 100 of 100 stop/play cycles, and `service()` at 95 µs mean
against the old path's 234 µs.

- ci: every reusable call moves from publishing-v6 to publishing-v10 (#57)
- What the pump hands a transport when the app stops draining, measured and pinned
- A transport's priming threshold is part of the interface, and a queue that stops moving is not full
- An interpreter with no provenance stamp says so when the renders disagree
- board-bringup: the five corrections from the P4 sittings
- The golden probe's virtual clock cannot pace a pump on a real thread
- pump.health(): one dict, with the counter nothing read beside the one that is bad news
- Both re-entrancy guards, re-planted where each one is the only thing holding
- The pump does not fail to start; it finishes first, and the guard said the wrong thing
- A probe that opens a real sound device, because every desktop claim so far has been a digest of a file
- Ignore the interpreter provenance stamps beside the binaries
- A fault the pump has been torn down for stops turning players away (#49)
- Declare which lib/ modules cannot run on a microcontroller
- S3 touch boards: CAN is GPIO20/19 and RS485 is GPIO16/15, and RS485 was holding the console pins
- Regenerate the ecosystem map: the pygraphics and palettes descriptions
- Regenerate the ecosystem map: lvgl-python no longer claims macOS wheels
- tests: the pump job checks out audiodsp at v0.5.1, not its default branch (#48)
- The core's distribution is omnipython-audiodsp (#47)
- audioif is audiodsp: links, names and the CPython extension follow the core's rename (#46)
- t-embed: publish wire= and audio_power= so the pump owns I2S(1) (#41) (#44)
- board-bringup: reset after installing, and bring the display up before Wi-Fi (#43)
- audiodev plays through the audio pump, and on a board it goes through audiobusio.I2SOut (#35)
- A board bring-up guide, out of the notes that were written for us
- tests.yml: run the suite when a board's board_config/board_peripherals changes
- t-embed board_peripherals: guard the import-time rail power for host binding
- sdl2_audio: make service() re-entrancy-safe against a scheduled pump
- t-embed: power the peripheral rail from board_peripherals, not only board_config
- Regenerate pydevices-desktop.toml

## v0.4.0 (2026-09-16)

Breaking: the audio roles are renamed, and `audio_in` is removed.

- Audio roles are `pcm_out` (-> `PCMOutput`), `pcm_in` (-> `PCMInput`) and
  `audio_out` (-> `AudioOut`). One name, one return type, on boards and hosts
  alike. Previously `audiodev.auto.audio_out` returned a raw transport while
  `board_peripherals.audio_out` returned a sample player, so callers could not
  know what they held and wrote `getattr(pcm, "transport", pcm)`.
- There is no `audio_in`. Output has a player layer above raw PCM; capture does
  not, so a name implying one was misleading. Use `pcm_in`.
- `audiodev.auto` renames follow: `audio_out` -> `pcm_out`,
  `sample_audio_out` -> `audio_out`. `AutoAudio` is gone. Backend modules
  rename `audio_out`/`audio_in` to `pcm_out`/`pcm_in`; `pwm_tone` exposes
  `tone_out`, because it returns a `ToneOutput`.
- Boards declare an `AudioCapability` and `audiodev.negotiate()` decides,
  replacing each board's hand-written format validation. `channels` (what the
  wire opens) is separate from `native_channels` (what reaches a transducer):
  a mono speaker fed by a two-slot wire needs no mixdown.
- `I2SWire` publishes port and pin numbers on the capability, so a consumer
  that drives the peripheral itself stops reaching into board-private names.
- `adapt_channels`/`ChannelAdapter` convert 1<->2 channels with an injectable
  implementation; `audiodev.accel.best_remix()` supplies the C one where
  audiodsp is present. `audiodev/__init__.py` and every transport import no
  audiodsp, and a test asserts it.
- The portable remix indexes bytes directly instead of calling `struct` per
  sample: 2.9x faster with no allocation. Measured on an ESP32 at 240 MHz, a
  10 ms chunk of 44.1 kHz stereo went from 50.5 ms to 17.3 ms.
- `boarddev.pcm_out`/`pcm_in`/`audio_out` resolve host-vs-board, importing
  `board_peripherals` and never `board_config`.
- `PaceOutput`/`pace_output` and `PCMOutput.try_write` land from the P4 work:
  `machine.I2S` is armed non-blocking, so a raw sink must be paced or
  `write()` raises once DMA fills.
- Every board converted: five I2S boards, five host shims, and the PWM buzzer
  boards (`kind="tone"`, which take no format).
- New `board_configs/nodisplay/` for boards that are only peripherals; first
  occupant is the QT Py ESP32 Pico with an Adafruit Audio BFF.
- ESP32-P4: `audio_power` brings the codec up without opening an I2S stream,
  for a consumer (usbif's C pump) that opens the peripheral itself.

## v0.3.8 (2026-08-29)

- docs: link pass over docs/ and README
- Regenerate the ecosystem map (workbench, micropython-vst3, overlay fixes)
- Adopt publishing-v6 (MIP second-publication race fix)
- sdldisplay: ignore synthetic WINDOWEVENT_CLOSE under headless drivers
- requirements: drop pydevices-usdl2/-uwin32 - registered names with no releases
- Golden probe: prime the output before starting the mixer voice
- Producer script and hardening for interpreter release assets
- Record exec mode on fetch_interpreters.sh and wasm.py
- Regenerate the ecosystem map (audiodsp blurb, micropython-pydevices)
- Distribute interpreter binaries as release assets, not git content
