# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Read a greeting with the same helpers on every interpreter.

Send two lines through a stream and read them back one at a time.
The stream works even on builds that cannot open a network socket.

Needs: MicroPython, CircuitPython or CPython with omnipython-core.

Run it:

    python sockets_simpletest.py

Tested on: Unix MicroPython 1.30.0-preview.395, Unix CircuitPython 11.0.0
and CPython 3.12.3.
"""

from io import BytesIO

from omnipython import sockets

# Open and release a TCP socket where the firmware provides one.
try:
    pool = sockets.pool()
except ImportError:
    print("No network sockets. Using an in-memory stream.")
else:
    sock = pool.socket(pool.AF_INET, pool.SOCK_STREAM)
    sock.close()
    print("Opened and closed a TCP socket.")

# A writable stream works like a MicroPython socket.
stream = BytesIO()
sockets.sendall(stream, b"Hello\r\nGoodbye\r\n")
stream.seek(0)

# Read complete lines even when both arrived together.
reader = sockets.reader(stream)
print(reader.readline())
print(reader.readline())
reader.close()
