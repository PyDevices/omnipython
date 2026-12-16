# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Serve a greeting at /hello/ for ten seconds.

Open the printed address in a browser on the same network.
The page says "Hello from OmniPython!" until the route is removed.

Needs: MicroPython or CPython with omnipython-web and a network connection.

Run it:

    python webserver_simpletest.py

Tested on: Unix MicroPython 1.30.0-preview.395 and CPython 3.12.3.
"""

import multimer
from omnipython import webserver

# Change these to match your setup.
PORT = 8080


def hello(request):
    request.reply("Hello from OmniPython!")


# Start on a port an ordinary user can open.
server = webserver.start(port=PORT)
route = server.add("/hello", hello)
try:
    print(route.url)
    multimer.sleep_ms(10000)
finally:
    route.remove()
