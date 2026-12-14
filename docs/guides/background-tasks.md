# Run things in the background

Run this at a MicroPython or CPython prompt. The prompt comes back while
the task waits, so you can enter another command between messages.

```python
import multimer

async def count():
    for number in range(1, 4):
        await multimer.asleep_ms(1000)
        print("count", number)

task = multimer.background(count())
```

```text
count 1
count 2
count 3
```

Use a [timer](timers.md) for a short periodic callback. Use an asyncio task
for work that waits, such as reading from a socket or sleeping between
updates. Each `await` that suspends the task gives the loop a chance to run
other tasks. A blocking C call such as MicroPython's `WLAN.scan()` holds the
thread for the duration, so both the prompt and the other tasks wait.

A server answers while you type. Wait for it inside your coroutine and close it
in a `finally`, so cancelling the task closes the server too:

```python
import asyncio

async def echo(reader, writer):
    writer.write(await reader.read(64))
    await writer.drain()
    writer.close()

async def serve():
    server = await asyncio.start_server(echo, "0.0.0.0", 9000)
    try:
        await server.wait_closed()
    finally:
        server.close()

task = multimer.background(serve())
```

Call `task.cancel()` to request cancellation. A task can release resources in
a `finally` block. Call `multimer.stop_background()` from the prompt to cancel
background tasks and disarm their timer before resetting the board. It cancels
the tasks you passed to `background()`. Tasks those started with
`asyncio.create_task()` stop running until the next background task.
`multimer.stop_all()` also stops your other timers. If a task needs to await
during cleanup, cancel it and give the loop time to finish before resetting.

On MicroPython, your own `asyncio.run()` carries the background tasks along on
the shared loop. Ctrl-C ends that program and the tasks it started, and the
background tasks carry on. If it lands while a background task's own code is
running, that task ends as well. Check `task.done()`, and start it again if you
still want it.

If your first background task starts from a timer or Pin callback, it can wait
for something an earlier program left behind. That happens when you interrupted
the program, when it left a server or another stream open, or when a task it
left is still asleep. From a callback, a program that is blocked in its loop
looks the same, so the timer leaves the queue alone. Call `asyncio.run()`
again, or let multimer wait a moment as `multimer.sleep_ms(50)` does, and the
task starts. To avoid the wait, start the first one at the prompt or in your
program.

Calling `asyncio.new_event_loop()` cancels the old background tasks before
replacing the queue. If a task is still cleaning up, let it finish before
retrying.

If a loop was already running when you started your first background task, it
runs your tasks, and the timer takes them over about 60 ms after that loop ends.

On CPython, a running asyncio loop, including Pyodide's, owns the tasks you
start inside it. At a plain CPython prompt, multimer's input hook services a
separate loop while the prompt waits for input. MicroPython WebAssembly uses
the browser's asyncio scheduler. On CircuitPython, install Adafruit asyncio
and start the task inside `asyncio.run()`.

[How background tasks are delivered](../how-it-works/multimer-internals.md#background-tasks).
