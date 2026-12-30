# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Serve a greeting at /hello/ for ten seconds.

Open the printed address in a browser on the same network.
The page says "Hello from OmniPython!" until the route is removed.

Needs: MicroPython or CPython with httpserver and a network connection.

Run it:

    python httpserver_simpletest.py

Tested on: Unix MicroPython 1.29.0 and CPython 3.12.3.
"""

import multimer
import httpserver

# Change these to match your setup.
PORT = 8080


def hello(request):
    request.reply("Hello from OmniPython!")


# Start on a port an ordinary user can open.
server = httpserver.start(port=PORT)
route = server.add("/hello", hello)
try:
    print(route.url)
    multimer.sleep_ms(10000)
finally:
    route.remove()
