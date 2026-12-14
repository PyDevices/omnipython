# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Exercise the shared asyncio scheduler under stock MicroPython."""

import io
import sys
import time

import multimer

assert "asyncio" not in sys.modules
import asyncio
from asyncio import core

original_run = asyncio.run
original_until = core.run_until_complete
original_create = core.create_task


def wait(check, label):
    deadline = time.ticks_add(time.ticks_ms(), 800)
    while not check() and time.ticks_diff(deadline, time.ticks_ms()) > 0:
        multimer.sleep_ms(5)
    assert check(), label


def quiet():
    return not multimer.timers()


hits = []


async def tally():
    while True:
        hits.append(time.ticks_ms())
        await asyncio.sleep_ms(5)


async def interrupt():
    raise KeyboardInterrupt


def interrupted_before():
    """A run that Ctrl-C ended before the first background task."""
    left = []
    lock = asyncio.Lock()

    async def program():
        async with lock:
            while True:
                left.append(True)
                await asyncio.sleep_ms(5)

    async def main():
        asyncio.create_task(program())
        asyncio.create_task(program())  # waits for the lock
        await asyncio.sleep_ms(20)
        raise KeyboardInterrupt

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    assert core.cur_task is not None, "the stale-task condition was not reached"
    task = multimer.background(child())
    count = len(left)
    wait(quiet, "background stalled after an earlier Ctrl-C")
    assert task.done() and len(left) == count, "an interrupted run came back"
    forget()


def forget():
    """Put the stock entry points back, for the next check's first use."""
    del sys.modules["multimer._background_mp"]
    multimer._background = None
    core.run_until_complete = original_until
    core.create_task = asyncio.create_task = original_create
    asyncio.run = core.run = original_run


def callback_first():
    """The first background task starts in a callback, over a polling run."""
    from micropython import schedule

    io = core._io_queue
    poll = io.wait_io_event
    started = []

    def start(_):
        started.append(multimer.background(child()))

    def polling(dt):
        if steps:
            io.wait_io_event = poll
            schedule(start, None)
            for _ in range(50):
                pass
        poll(dt)

    steps = []

    async def main():
        for _ in range(10):
            steps.append(True)
            await asyncio.sleep_ms(5)
        return "finished"

    io.wait_io_event = polling
    assert asyncio.run(main()) == "finished", "the live program was cancelled"
    assert started, "the callback did not run"
    asyncio.run(multimer.asleep_ms(0))
    wait(quiet, "the callback's task stalled")
    assert started[0].done()
    forget()


def callback_only():
    """The first background task starts in a callback, with no run to wait for."""
    from micropython import schedule

    started = []
    schedule(lambda _: started.append(multimer.background(child())), None)
    for _ in range(80):
        time.sleep(0.01)
    assert started[0].done(), "the callback's task waited for a run that isn't there"
    wait(quiet, "the callback's task left its timer armed")
    forget()

    # The same, after a program that finished and left a task asleep.
    async def nap():
        await asyncio.sleep_ms(100)

    async def program():
        asyncio.create_task(nap())
        await asyncio.sleep_ms(0)

    asyncio.run(program())
    schedule(lambda _: started.append(multimer.background(child())), None)
    for _ in range(80):
        time.sleep(0.01)
    assert started[1].done(), "a finished program's sleeping task held the timer back"
    wait(quiet, "the callback's task left its timer armed")
    forget()


def callback_in_event_wait():
    """The first background task starts while a program waits for an Event."""
    core = getattr(asyncio, "core", asyncio)
    count = []

    async def ticking():
        while True:
            count.append(1)
            await asyncio.sleep_ms(5)

    async def main():
        event = asyncio.Event()
        timer = multimer.after(50, lambda _: (multimer.background(ticking()), event.set()))
        await event.wait()
        me = asyncio.current_task()
        for _ in range(5):
            before = len(count)
            time.sleep_ms(60)
            assert len(count) == before, "the timer stepped a running loop"
            assert core.cur_task is me, "the timer replaced the running task"
            await asyncio.sleep_ms(10)
        # Wait again with nothing in the queue that could wake us.
        multimer.stop_background()
        again = asyncio.Event()
        done = []

        async def quick():
            done.append(True)

        multimer.after(20, lambda _: multimer.background(quick()))
        timer = multimer.after(250, lambda _: again.set())
        await again.wait()
        assert done and asyncio.current_task() is me
        timer.deinit()
        return "finished"

    assert asyncio.run(main()) == "finished"
    later = multimer.background(child())
    wait(later.done, "a task started after the program didn't run")
    wait(quiet, "the program left its timer armed")
    forget()


def callback_in_run_forever():
    """The first background task starts while run_forever() sleeps."""
    # Nothing first, then work the sleeping loop doesn't know is there.
    for first in ("nothing", "set", "create", "cancel"):
        _in_run_forever(first)


def _in_run_forever(first):
    loop = asyncio.get_event_loop()
    event = asyncio.Event()
    count = []
    woke = []
    naps = []

    async def sleeper():
        await asyncio.sleep_ms(300)
        woke.append(len(count))
        time.sleep_ms(60)
        woke.append(len(count))
        await asyncio.sleep_ms(60)
        loop.stop()

    async def nap():
        await asyncio.sleep_ms(250)

    async def nothing():
        pass

    async def ticking():
        while True:
            count.append(1)
            await asyncio.sleep_ms(5)

    async def main():
        asyncio.create_task(sleeper())
        asyncio.create_task(event.wait())
        if first == "cancel":
            naps.append(asyncio.create_task(nap()))
        await asyncio.sleep_ms(0)

    def start(_):
        if first == "set":
            event.set()
        elif first == "create":
            asyncio.create_task(nothing())
        elif first == "cancel":
            naps[0].cancel()
        multimer.background(ticking())

    asyncio.run(main())
    timer = multimer.after(30, start)
    loop.run_forever()
    timer.deinit()
    # The loop may run ticking() a few times before sleeper().
    assert woke[0] == woke[1] < (20 if first == "cancel" else 2), "the timer stepped a running loop"
    assert len(count) > 5
    event.set()
    multimer.stop_background()
    wait(quiet, "run_forever() left a timer armed")
    forget()


class Never(io.IOBase):
    """A stream with nothing to read until ready is set."""

    ready = False

    def ioctl(self, request, arg):
        if request != 3:  # only polling; -1 says it has no file number
            return -1
        return arg & 1 if self.ready else 0

    def read(self, n):
        return b"A"


def callback_in_io_wait():
    """The first background task starts while a loop has only I/O to wait for."""
    loop = asyncio.get_event_loop()
    event = asyncio.Event()
    stream = Never()
    count = []
    woke = []

    async def reader():
        await asyncio.StreamReader(stream).read(1)
        woke.append(len(count))
        time.sleep_ms(60)
        woke.append(len(count))
        loop.stop()

    async def ticking():
        while True:
            count.append(1)
            await asyncio.sleep_ms(5)

    async def main():
        asyncio.create_task(reader())
        asyncio.create_task(event.wait())
        await asyncio.sleep_ms(0)

    asyncio.run(main())
    timer = multimer.after(30, lambda _: (event.set(), multimer.background(ticking())))
    ready = multimer.after(250, lambda _: setattr(stream, "ready", True))
    loop.run_forever()
    timer.deinit()
    ready.deinit()
    assert woke[0] == woke[1] < 2, "the timer stepped a running loop"
    multimer.stop_background()
    wait(quiet, "the reading loop left a timer armed")
    forget()


def callback_after_io():
    """A finished program's open stream looks the same as a loop waiting for it."""
    from micropython import schedule

    stream = Never()
    started = []

    async def main():
        asyncio.create_task(asyncio.StreamReader(stream).read(1))
        await asyncio.sleep_ms(0)

    asyncio.run(main())
    schedule(lambda _: started.append(multimer.background(child())), None)
    for _ in range(20):
        time.sleep(0.01)
    assert not started[0].done(), "the timer took over a loop that may be reading"
    asyncio.run(asyncio.sleep(0))
    wait(started[0].done, "asyncio.run() didn't let the timer take over")
    stream.ready = True
    wait(quiet, "the stream's task left its timer armed")
    forget()


def cancelled_then_interrupted():
    """A program cancels a background task as Ctrl-C ends it."""
    cleaned = []

    async def ticking():
        try:
            while True:
                await asyncio.sleep_ms(5)
        finally:
            cleaned.append(True)

    async def main():
        try:
            await asyncio.sleep_ms(20)
            raise KeyboardInterrupt
        finally:
            task.cancel()

    task = multimer.background(ticking())
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    wait(task.done, "the cancellation was lost")
    assert cleaned, "the cancelled task's cleanup did not run"
    wait(quiet, "the cancelled task left its timer armed")


def handed_over():
    """Ctrl-C lands in a background task while it delivers timers."""
    marks = []
    pump = multimer.pump

    async def ticking():
        while True:
            marks.append(True)
            await multimer.asleep_ms(5)

    async def main():
        while True:
            await asyncio.sleep_ms(50)

    def ctrl_c():
        multimer.pump = pump
        raise KeyboardInterrupt

    task = multimer.background(ticking())
    wait(lambda: marks, "the background task did not start")
    multimer.pump = ctrl_c
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    else:
        assert False, "the interrupt was lost"
    finally:
        multimer.pump = pump
    count = len(marks)
    wait(lambda: len(marks) > count, "the background task died with the program")
    # Ctrl-C between the loop taking a task off the queue and running it.
    scheduler = sys.modules["multimer._background_mp"]
    with multimer.hold():
        while core._task_queue.peek() is not task:
            core._task_queue.pop()
        core.cur_task = core._task_queue.pop()
        scheduler._recover()
        assert task in scheduler._queued(), "the task was lost"
        scheduler._recover()
        assert len(scheduler._queued()) == 1, "the task was queued twice"
    multimer.stop_background()
    assert task.done()


def interrupted_asleep():
    """Ctrl-C arrives while the program's tasks sleep, not in one of them."""
    steps = []
    cleaned = []
    served = []

    async def server():
        while True:
            served.append(True)
            await asyncio.sleep_ms(5)

    async def parent():
        asyncio.create_task(server())

    async def worker():
        while True:
            steps.append(True)
            await asyncio.sleep_ms(5)

    async def main():
        asyncio.create_task(worker())
        try:
            while True:
                steps.append(True)
                await asyncio.sleep_ms(20)
        finally:
            cleaned.append(True)

    io = core._io_queue
    poll = io.wait_io_event
    deadline = time.ticks_add(time.ticks_ms(), 80)

    def ctrl_c(dt):
        # Raise where the poll does, with every task in a queue.
        if steps and time.ticks_diff(deadline, time.ticks_ms()) <= 0:
            io.wait_io_event = poll
            raise KeyboardInterrupt
        poll(dt)

    multimer.background(tally())
    multimer.background(parent())
    multimer.sleep_ms(30)
    io.wait_io_event = ctrl_c
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    else:
        assert False, "the interrupt was lost"
    assert cleaned == [True], "main's cleanup did not run before the prompt"
    count = len(steps), len(served), len(hits)
    multimer.sleep_ms(100)
    assert len(steps) == count[0], "the interrupted program kept running"
    assert len(served) > count[1], "a background task's child stopped with the program"
    assert len(hits) > count[2], "the background task stopped with the program"
    asyncio.new_event_loop()


def exits():
    async def leave():
        sys.exit(3)

    task = multimer.background(leave())
    try:
        multimer.sleep_ms(200)
    except SystemExit:
        pass
    else:
        assert False, "SystemExit was lost"
    wait(quiet, "SystemExit left a timer armed")
    assert task.done()
    asyncio.new_event_loop()


def late_attach():
    async def first_use():
        task = multimer.background(child())
        time.sleep_ms(30)
        assert not task.done(), "re-entered the foreground loop during first use"
        return task

    task = asyncio.run(first_use())
    asyncio.run(multimer.asleep_ms(0))
    wait(quiet, "late attachment did not start stepping when the foreground returned")
    assert task.done()


def foreground():
    task = multimer.background(tally())
    wait(lambda: len(hits) > 1, "initial background work stalled")
    wakes = []
    tick = multimer.every(5, lambda _: wakes.append(core.cur_task))

    async def busy():
        owner = asyncio.current_task()
        count = len(hits)
        time.sleep_ms(60)
        assert owner in wakes, "no timer callback ran inside time.sleep_ms"
        wakes.clear()
        deadline = time.ticks_add(time.ticks_ms(), 60)
        while time.ticks_diff(deadline, time.ticks_ms()) > 0:
            pass
        assert owner in wakes, "no timer callback ran inside the live loop"
        assert len(hits) == count, "re-entered the live loop"
        await asyncio.sleep_ms(30)
        assert len(hits) > count, "foreground loop did not carry the task"

    try:
        asyncio.run(busy())
        try:
            asyncio.run(interrupt())
        except KeyboardInterrupt:
            pass
        else:
            assert False, "foreground interrupt was lost"
        count = len(hits)
        wait(lambda: len(hits) > count, "background stalled after foreground Ctrl-C")
        tick.deinit()
        assert task.cancel()
        wait(quiet, "last task cancellation left a timer armed")
    finally:
        tick.deinit()
        multimer.stop_background()


def foreground_entry():
    scheduler = sys.modules["multimer._background_mp"]
    create_task = scheduler._create
    calls = []
    multimer.background(tally())

    async def main():
        calls.append("main")
        return 42

    def delayed_create(coro):
        task = create_task(coro)
        time.sleep_ms(40)
        calls.append("queued")
        return task

    try:
        scheduler._create = delayed_create
        assert asyncio.run(main()) == 42
        # The timer's next turn may add a "queued" of its own.
        assert calls[:2] == ["queued", "main"], calls
        calls.clear()
        # A reference saved before the guard was installed may reach it
        # after its main task has already run. It must still return.
        scheduler._create = create_task
        with multimer.hold():
            task = create_task(main())
        wait(task.done, "scheduled main did not finish")
        assert asyncio.get_event_loop().run_until_complete(task) == 42
        assert original_run(main()) == 42
    finally:
        scheduler._create = create_task
        multimer.stop_background()


async def fail():
    raise ValueError("unique background failure")


async def child():
    await asyncio.sleep_ms(10)
    return 42


def tasks():
    output = []

    async def parent():
        output.append(await multimer.background(child()))

    broken = multimer.background(fail())
    nesting = multimer.background(parent())
    wait(quiet, "finished tasks left a timer armed")
    assert broken.done() and nesting.done() and output == [42]


def step_interrupt():
    task = multimer.background(tally())
    broken = multimer.background(interrupt())
    deadline = time.ticks_add(time.ticks_ms(), 800)
    while time.ticks_diff(deadline, time.ticks_ms()) > 0:
        try:
            multimer.sleep_ms(10)
        except KeyboardInterrupt:
            break
    else:
        assert False, "step interrupt was lost"
    count = len(hits)
    wait(lambda: broken.done() and len(hits) > count, "background stalled after step Ctrl-C")
    multimer.stop_background()
    assert task.done() and quiet()


def reset():
    cleaned = []

    async def waiting():
        try:
            await asyncio.sleep_ms(60_000)
        finally:
            cleaned.append(True)

    task = multimer.background(waiting())
    multimer.sleep_ms(40)
    old_queue = core._task_queue
    asyncio.new_event_loop()
    assert task.done() and cleaned == [True] and quiet()
    assert core._task_queue is not old_queue
    t = multimer.background(child())
    wait(quiet, "new asyncio queue did not run")
    assert t.done()

    async def slow_cleanup():
        try:
            await asyncio.sleep_ms(60_000)
        finally:
            await asyncio.sleep_ms(25)

    task = multimer.background(slow_cleanup())
    multimer.sleep_ms(40)
    try:
        asyncio.new_event_loop()
    except RuntimeError:
        pass
    else:
        assert False, "reset discarded a task that was still cleaning up"
    wait(quiet, "reset did not let cancellation finish")
    assert task.done()
    asyncio.new_event_loop()

    task = multimer.background(waiting())
    multimer.sleep_ms(40)
    multimer.stop_all()
    assert task.done() and cleaned == [True, True] and quiet()


def socket_io():
    import socket

    data = []
    reading = []
    server = socket.socket()
    peer = None

    async def read(port):
        stream, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            reading.append(True)
            data.append(await stream.read(2))
        finally:
            writer.close()
            await writer.wait_closed()

    try:
        for port in range(38452, 38472):
            address = socket.getaddrinfo("127.0.0.1", port)[0][-1]
            try:
                server.bind(address)
                break
            except OSError:
                pass
        else:
            raise RuntimeError("no free loopback port")
        server.listen(1)
        server.setblocking(False)
        task = multimer.background(read(port))
        # A task waiting on the poller must leave the REPL thread free.
        wait(lambda: reading and core._io_queue.map, "socket never entered the I/O queue")
        peer, _ = server.accept()
        assert not task.done()
        multimer.sleep_ms(40)
        assert not task.done()
        peer.send(b"ok")
        wait(quiet, "socket task did not finish")
        assert data == [b"ok"]
    finally:
        multimer.stop_background()
        if peer is not None:
            peer.close()
        server.close()


def outliving_child():
    ran = []

    async def child_loop():
        for _ in range(8):
            ran.append(True)
            await asyncio.sleep_ms(10)

    async def parent():
        asyncio.create_task(child_loop())

    task = multimer.background(parent())
    wait(task.done, "parent did not finish")
    # As start_server() leaves its server running after it returns.
    wait(lambda: len(ran) == 8, "a child task stopped when its parent finished")
    wait(quiet, "the last child left a timer armed")


checks = (interrupted_before, callback_only, callback_in_event_wait, callback_in_run_forever, callback_in_io_wait, callback_after_io, callback_first, cancelled_then_interrupted, handed_over, late_attach, foreground, foreground_entry, interrupted_asleep, exits, tasks, step_interrupt, reset, outliving_child, socket_io)
for check in checks:
    check()
    print("PASS", check.__name__)
