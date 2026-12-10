# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Serve three services on one port for test_webserver.py, on any interpreter.

Usage: micropython webserver_server.py PORT SECONDS

``/echo`` answers with what it was asked (its subpath, query and form), and
``/echo/ws`` echoes WebSocket messages back in upper case. ``/also`` gives
the list a second entry. ``/quiet`` has no title, so the list at ``/`` leaves
it out. Prints ``ready`` once it listens.
"""

import sys
import time

from omnipython import webserver

try:
    from time import ticks_diff, ticks_ms
except ImportError:  # CPython
    from multimer import ticks_diff, ticks_ms

sockets = []


def say(text):
    print(text)
    flush = getattr(sys.stdout, "flush", None)
    if flush is not None:
        flush()


def echo(req):
    if req.subpath == "/ws":
        ws = req.websocket()
        if ws is None:
            req.reply(b"", 400, None)
            return
        ws.flush()
        sockets.append(ws)
        return
    if req.subpath == "/boom":
        raise ValueError("a service's bug")
    args = req.args()
    form = req.form() if req.method == "POST" else {}
    req.reply(
        "%s %s %s %s" % (req.method, req.subpath, ",".join("%s=%s" % (k, args[k]) for k in sorted(args)), ",".join("%s=%s" % (k, form[k]) for k in sorted(form))),
        type="text/plain",
    )


def quiet(req):
    req.reply("shh", type="text/plain")


def main():
    port = int(sys.argv[1])
    secs = int(sys.argv[2])
    webserver.start(port)
    webserver.route("/echo", echo, title="Echo <one>")
    webserver.route("/also", quiet, title="Also")
    webserver.route("/quiet", quiet)
    say("ready")
    t0 = ticks_ms()
    while ticks_diff(ticks_ms(), t0) < secs * 1000:
        for ws in list(sockets):
            msg = ws.recv()
            if msg is not None:
                ws.send(msg[1].decode().upper())
            ws.flush()
            if ws.closed:
                sockets.remove(ws)
                say("ws closed")
        time.sleep(0.005)
    webserver.server().close()


main()
