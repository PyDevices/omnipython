# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Check multimer background tasks on asyncio and at real prompts."""

import os
import select
import signal
import socket
import subprocess
import sys
import time
import unittest

import _mprun


def environment():
    env = dict(os.environ, PYTHONPATH=str(_mprun.LIB), MICROPYPATH=f"{_mprun.LIB}:.frozen")
    env.pop("MULTIMER_SOURCE", None)
    env.pop("MULTIMER_INPUTHOOK", None)
    return env


class BackgroundTasks(unittest.TestCase):
    def test_micropython_scheduler(self):
        interpreter = _mprun.need_micropython(self)
        run = subprocess.run(
            [interpreter, str(_mprun.TESTS / "multimer_background_probe.py")],
            env=environment(), capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        # Newer MicroPython reports an unhandled task exception on stdout.
        out = run.stdout + run.stderr
        self.assertEqual(out.count("ValueError: unique background failure"), 1, out)
        self.assertEqual(run.stdout.count("PASS "), 17, run.stdout)

    def test_cpython_running_loop(self):
        code = """
import sys
import multimer
assert "asyncio" not in sys.modules
import asyncio

async def work():
    try:
        await asyncio.sleep(60)
    finally:
        print("cancelled")

async def main():
    task = multimer.background(work())
    assert type(task) is asyncio.Task
    assert task.get_loop() is asyncio.get_running_loop()
    assert multimer.timers() == ()
    await asyncio.sleep(0)
    multimer.stop_background()
    try:
        await task
    except asyncio.CancelledError:
        pass

asyncio.run(main())
"""
        run = subprocess.run(
            [sys.executable, "-c", code], env=environment(),
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(run.stdout.strip(), "cancelled")
        self.assertEqual(run.stderr, "")

    @unittest.skipUnless(os.name == "posix", "requires a Unix pty")
    def test_micropython_prompt(self):
        self.check_prompt([_mprun.need_micropython(self)], "time.sleep_ms(10)", interrupt=True)

    @unittest.skipUnless(os.name == "posix", "requires a Unix pty")
    def test_cpython_prompt(self):
        self.check_prompt([sys.executable, "-q", "-i"], "time.sleep(.01)")

    def check_prompt(self, cmd, sleep, interrupt=False):
        import pty

        master, slave = pty.openpty()
        try:
            proc = subprocess.Popen(cmd, env=environment(), stdin=slave, stdout=slave, stderr=slave)
        finally:
            os.close(slave)
        buffer = b""

        def expect(marker):
            nonlocal buffer
            deadline = time.monotonic() + 4
            while marker not in buffer:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not select.select([master], [], [], remaining)[0]:
                    self.fail(f"prompt did not print {marker!r}: {buffer!r}")
                buffer += os.read(master, 4096)
            buffer = buffer.split(marker, 1)[1]

        def send(line):
            os.write(master, line.encode() + b"\r")

        def press_ctrl_c():
            """Interrupt the program and wait for the prompt.

            Unix MicroPython raises Ctrl-C wherever the signal lands. In the
            timer's own callback it is kept for the program's next idle point,
            which a busy loop never reaches, so press it again, as you would.
            """
            nonlocal buffer
            proc.send_signal(signal.SIGINT)
            expect(b"KeyboardInterrupt")
            deadline = time.monotonic() + 1
            while b">>> " not in buffer and time.monotonic() < deadline:
                if select.select([master], [], [], .1)[0]:
                    buffer += os.read(master, 4096)
            if b">>> " in buffer:
                return expect(b">>> ")
            proc.send_signal(signal.SIGINT)
            expect(b">>> ")
            send("multimer.sleep_ms(1)")  # raises the one that was kept
            expect(b">>> ")

        try:
            expect(b">>> ")
            send("import multimer, time; marks = []")
            expect(b">>> ")
            send('exec("async def tick():\\n while True:\\n  marks.append(1)\\n  await multimer.asleep_ms(10)")')
            expect(b">>> ")
            send("task = multimer.background(tick()); print('ARMED', type(task).__name__)")
            expect(b"ARMED Task")
            expect(b">>> ")
            time.sleep(.2)
            send("print('ALIVE', len(marks) > 2)")
            expect(b"ALIVE True")
            expect(b">>> ")
            if interrupt:
                send('import asyncio; exec("async def busy():\\n print(\'BUSY\', 17)\\n while True: pass")')
                expect(b">>> ")
                send("asyncio.run(busy())")
                expect(b"BUSY 17")
                press_ctrl_c()
                send("before = len(marks)")
                expect(b">>> ")
                time.sleep(.15)
                send("print('RECOVERED', len(marks) > before)")
                expect(b"RECOVERED True")
                expect(b">>> ")
                # Ctrl-C usually lands while the program waits.
                send('steps = []; exec("async def program():\\n print(\'WAITING\', 17)\\n while True:\\n  steps.append(1)\\n  await asyncio.sleep_ms(20)")')
                expect(b">>> ")
                send("asyncio.run(program())")
                expect(b"WAITING 17")
                time.sleep(.1)
                press_ctrl_c()
                send("before = len(steps)")
                expect(b">>> ")
                time.sleep(.15)
                send("print('ENDED', len(steps) == before)")
                expect(b"ENDED True")
                expect(b">>> ")
                send('go = []; exec("async def busy_step():\\n while not go: await asyncio.sleep_ms(5)\\n print(\'STEPPING\', 17)\\n while True: pass")')
                expect(b">>> ")
                send("interrupted = multimer.background(busy_step())")
                expect(b">>> ")
                send("go.append(1); multimer.sleep_ms(2000)")
                expect(b"STEPPING 17")
                press_ctrl_c()
                time.sleep(.1)
                send("print('STEP_ENDED', interrupted.done(), not task.done())")
                expect(b"STEP_ENDED True True")
                expect(b">>> ")
            # start_server() returns at once and leaves the server on the loop.
            send('import asyncio; exec("async def echo(r, w):\\n w.write(await r.read(9))\\n await w.drain()\\n w.close()")')
            expect(b">>> ")
            # A timer signal can interrupt bind() and listen() under WSL.
            send('exec("async def serve(port):\\n while True:\\n  try: return await asyncio.start_server(echo, \'127.0.0.1\', port)\\n  except OSError as e:\\n   if e.errno != 4: raise")')
            expect(b">>> ")
            with socket.socket() as free:
                free.bind(("127.0.0.1", 0))
                port = free.getsockname()[1]
            send(f"task.cancel(); server = multimer.background(serve({port}))")
            expect(b">>> ")
            time.sleep(.3)
            with socket.create_connection(("127.0.0.1", port), 3) as client:
                client.settimeout(3)
                client.sendall(b"hello")
                self.assertEqual(client.recv(9), b"hello")
            send(f"multimer.stop_background(); {sleep}; print('STOPPED', not multimer.timers(), task.done())")
            expect(b"STOPPED True True")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
            os.close(master)


if __name__ == "__main__":
    unittest.main()
