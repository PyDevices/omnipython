# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Give MicroPython's shared asyncio queue short turns between REPL commands."""

from time import ticks_add, ticks_diff, ticks_ms

from micropython import schedule

from . import _dispatch
from ._asyncio_loader import load_asyncio

_aio = load_asyncio()
_core = getattr(_aio, "core", _aio)
_run = getattr(_core, "run_until_complete", None)
_new_loop = getattr(_core, "new_event_loop", None)
_create = getattr(_core, "create_task", None)
_tasks = []
# The run the program entered, and the tasks it and its own tasks created.
_main = None
_started = []
_prune_at = 16
_timer = None
_running = False
_unobserved = False
# When a run we can't see must look at the queue again, None if we can't tell,
# then a task it would take and the timer periods that has waited.
_due = None
_probe = None
_waited = 0
_waited_at = 0
_installed = False


def _queued():
    """The tasks in the run queue, which has no other way to list them."""
    queue = _core._task_queue
    tasks = []
    while queue.peek() is not None:
        tasks.append(queue.pop())
    for task in tasks:
        _push(task, task.ph_key)
    return tasks


def _push(task, *key):
    """Queue a task, keeping the cancellation or exception data holds."""
    data = task.data
    _core._task_queue.push(task, *key)
    task.data = data


def _recover():
    """Requeue a task that Ctrl-C caught between the queue and its coroutine."""
    task = _core.cur_task
    if task is None or task.done():
        return
    # A task waiting elsewhere, for a lock, a stream or another task, holds
    # what it waits for in data.
    if isinstance(task.data, _core.Task) or hasattr(task.data, "remove"):
        return
    if task not in _queued():
        _push(task)


async def _raise(exc):
    raise exc


def hand_over(exc):
    """Let the loop raise exc in place of the background task it landed in."""
    current = _core.cur_task
    if not _running or current is None or current is _main or current in _started:
        return False
    _core._task_queue.push(_core.Task(_raise(exc), _core.__dict__))
    return True


def _end_run(main_task):
    """Cancel an interrupted run's tasks, which the timer would carry on with."""
    _core.cur_task = None
    if main_task is not None:
        main_task.cancel()
    for task in _started:
        task.cancel()
    # Their cleanup runs before the prompt comes back, as in CPython.
    _run(_create(_turn()))


def _foreground(main_task=None, create=False, step=False):
    global _running, _unobserved, _main
    if _running:
        raise RuntimeError("asyncio loop is already running")
    try:
        _running = True
        _core.cur_task = None
        if create:
            main_task = _create(_interruptible(main_task))
        elif main_task is not None and main_task.done():
            # A saved reference to the original asyncio.run can enqueue its
            # main task before reaching our guard. It may already have run.
            main_task.state = False
            result = main_task.data
            if isinstance(result, StopIteration):
                return result.value
            raise result
        if not step:
            _main = main_task
        try:
            return _run(main_task)
        except (_core.CancelledError, Exception):
            raise
        except BaseException:
            _recover()
            if not step:
                _end_run(main_task)
            raise
    finally:
        if not step:
            _main = None
            del _started[:]
        _running = False
        _unobserved = False


def _run_coro(coro):
    return _foreground(coro, True)


def _run_awaitable(aw):
    return _foreground(aw, not isinstance(aw, _core.Task))


def _create_task(coro):
    global _prune_at
    task = _create(_interruptible(coro))
    current = _core.cur_task
    if _main is not None and (current is _main or current in _started):
        if len(_started) >= _prune_at:
            _prune(_started)
            _prune_at = 2 * len(_started) + 16
        _started.append(task)
    return task


def _busy():
    global _unobserved
    if _running:
        return True
    if _unobserved:
        # First use can be inside a run that entered before we installed the
        # guard.
        idle = _dispatch._repl_idle_ms
        if (idle is None or idle() < 0) and _live():
            return True
        _unobserved = False
    return False


def _next_look():
    """The latest a run underneath us looks at the queue again, None if unknown.

    It sleeps until the first task that was asleep when it last looked. One
    that the same callback woke, created or cancelled is in the queue too, but
    due already, and the run doesn't know.
    """
    now = ticks_ms()
    cancelled = False
    waits = []
    for task in _queued():
        wait = ticks_diff(task.ph_key, now)
        if wait > 0:
            waits.append(wait)
        elif task.data is not None:
            cancelled = True  # it may have been the one the run sleeps for
    if waits:
        return ticks_add(now, min(waits))
    return None if cancelled or _core._io_queue.map else now


def _alone():
    """Whether several timer periods show that no run is underneath us.

    cur_task is empty with no run at all, in one that hasn't resumed a task
    yet, and in one whose tasks all wait for something outside the queue. The
    last looks at the queue every 3 ms.
    """
    global _due, _probe, _waited, _waited_at
    now = ticks_ms()
    if _core.cur_task is not None:
        _due = now
        _probe = None
    elif _due is None or ticks_diff(now, _due) < 0:
        pass
    elif _probe is None or _probe.done():
        _probe = _create(_pass())
        _waited = 0
        _waited_at = now
    elif ticks_diff(now, _waited_at) >= 5:  # else two late callbacks in a row
        _waited += 1
        _waited_at = now
        return _waited >= 5
    return False


def _reset_loop():
    if _tasks:
        if _busy():
            raise RuntimeError("stop background tasks before resetting the asyncio loop")
        stop()
        if _tasks:
            _arm()
            raise RuntimeError("wait for background tasks to finish cancelling before resetting the asyncio loop")
    return _new_loop()


def _executing(task):
    """Whether task's coroutine is on the call stack."""
    try:
        coro = task.coro
        coro.pend_throw(coro.pend_throw(None))
    except ValueError:
        return True  # "generator already executing"
    except AttributeError:
        return True  # nothing to ask: assume its loop is live
    return False


def _in_callback():
    """Whether a scheduled callback called us: another can't run until it ends."""
    ran = []
    for _ in range(50):
        try:
            schedule(ran.append, True)
            break
        except RuntimeError:  # the queue is full, until the next loop runs it
            pass
    for _ in range(50):
        if ran:
            return False
    return True


def _live():
    """Whether a run that entered before `_install` may be underneath us.

    One that Ctrl-C ended leaves cur_task set, as one that is polling does.
    Only a callback can interrupt a poll.
    """
    current = _core.cur_task
    return (current is not None and _executing(current)) or _in_callback()


def _discard_interrupted():
    """Cancel what a run that Ctrl-C ended before `_install` left behind."""
    _recover()
    seen = []
    while True:
        _core.cur_task = None
        waiting = _queued()
        io = _core._io_queue
        if io:
            for entry in io.map.values():
                waiting.extend([task for task in entry[:2] if task is not None])
        waiting = [task for task in waiting if task not in seen]
        if not waiting:
            return
        for task in waiting:
            task.cancel()
        seen.extend(waiting)
        # One may release a lock or finish, and wake a task found only then.
        _run(_create(_turn()))


def _install():
    global _installed, _unobserved, _due
    if _run is None or _new_loop is None:
        raise RuntimeError("background tasks need MicroPython's asyncio scheduler")
    current = _core.cur_task
    _unobserved = _live()
    if current is not None and not _unobserved:
        # A run that finishes clears cur_task. One that Ctrl-C ended doesn't.
        _discard_interrupted()
    _due = _next_look()
    _core.run_until_complete = _foreground
    _core.run = _run_coro
    _core.Loop.run_until_complete = _run_awaitable
    _core.new_event_loop = _reset_loop
    _core.create_task = _create_task
    _aio.run_until_complete = _foreground
    _aio.run = _run_coro
    _aio.new_event_loop = _reset_loop
    _aio.create_task = _create_task
    _installed = True


async def _interruptible(coro):
    try:
        return await coro
    except (_core.CancelledError, Exception, GeneratorExit):
        raise
    except BaseException:
        # asyncio lets KeyboardInterrupt and SystemExit escape without
        # completing the popped task. Requeue the unwound coroutine so the next
        # turn finishes the Task and wakes its awaiters, then let it escape.
        _core._task_queue.push(_core.cur_task)
        raise


async def _pass():
    pass


async def _turn():
    await _core.sleep_ms(0)


def _prune(tasks):
    for i in range(len(tasks) - 1, -1, -1):
        if tasks[i].done():
            del tasks[i]


def _drained():
    io = _core._io_queue
    return _core._task_queue.peek() is None and not (io and io.map)


def _step(timer):
    global _unobserved
    if _unobserved and not _running and _alone():
        _unobserved = False
    if _busy():
        return
    had_tasks = bool(_tasks)
    # A ready sentinel bounds the poll to zero even with only I/O waiters.
    _foreground(_create(_turn()), step=True)
    _prune(_tasks)
    # An extra turn lets asyncio report failures from detached tasks whose
    # completion it noticed before it reached their exception handler. A task
    # these started, such as start_server()'s, may outlive them in the queue.
    if not had_tasks and not _tasks and timer is not None and _drained():
        timer.deinit()


def _arm():
    global _timer
    if _timer is None:
        _timer = _dispatch.Timer(-1, name="background")
    if not _timer.running:
        _timer.init(period=10, callback=_step)


def start(coro):
    with _dispatch.hold():
        if not _dispatch._ensure_source().wakes_blocking:
            raise RuntimeError("background tasks need a multimer wake source on this host. Use asyncio.run()")
        if not _installed:
            _install()
        task = _create(_interruptible(coro))
        _tasks.append(task)
        _arm()
    return task


def stop():
    if _timer is None and not _tasks:
        return
    with _dispatch.hold():
        if _timer is not None:
            _timer.deinit()
        busy = _busy()
        current = _core.cur_task if busy else None
        if not busy:
            _core.cur_task = None
        for task in _tasks:
            if task is not current:
                task.cancel()
        # Let immediate cancellation handlers run before returning at a
        # prompt. Inside a coroutine the enclosing loop handles cancellation.
        if _tasks and not busy:
            _step(None)
        else:
            _prune(_tasks)
