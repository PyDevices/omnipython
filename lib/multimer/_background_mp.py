# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Give MicroPython's shared asyncio queue short turns between REPL commands."""

from . import _dispatch
from ._asyncio_loader import load_asyncio

_aio = load_asyncio()
_core = getattr(_aio, "core", _aio)
_run = getattr(_core, "run_until_complete", None)
_new_loop = getattr(_core, "new_event_loop", None)
_tasks = []
_timer = None
_running = False
_unobserved = False
_installed = False


def _foreground(main_task=None, create=False):
    global _running, _unobserved
    if _running:
        raise RuntimeError("asyncio loop is already running")
    try:
        _running = True
        _core.cur_task = None
        if create:
            main_task = _core.create_task(main_task)
        elif main_task is not None and main_task.done():
            # A saved reference to the original asyncio.run can enqueue its
            # main task before reaching our guard. It may already have run.
            main_task.state = False
            result = main_task.data
            if isinstance(result, StopIteration):
                return result.value
            raise result
        return _run(main_task)
    finally:
        _running = False
        _unobserved = False


def _run_coro(coro):
    return _foreground(coro, True)


def _run_awaitable(aw):
    return _foreground(aw, not isinstance(aw, _core.Task))


def _busy():
    global _unobserved
    if _running:
        return True
    if _unobserved:
        # First use can be inside a run that entered before we installed the
        # guard. cur_task can also be None while that loop is polling.
        idle = _dispatch._repl_idle_ms
        if idle is None or idle() < 0:
            return True
        _unobserved = False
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


def _install():
    global _installed, _unobserved
    if _run is None or _new_loop is None:
        raise RuntimeError("background tasks need MicroPython's asyncio scheduler")
    _unobserved = _core.cur_task is not None or _dispatch._in_deliver
    _core.run_until_complete = _foreground
    _core.run = _run_coro
    _core.Loop.run_until_complete = _run_awaitable
    _core.new_event_loop = _reset_loop
    _aio.run_until_complete = _foreground
    _aio.run = _run_coro
    _aio.new_event_loop = _reset_loop
    _installed = True


async def _interruptible(coro):
    try:
        return await coro
    except KeyboardInterrupt:
        # asyncio lets Ctrl-C escape without completing the popped task.
        # Requeue the unwound coroutine so the next turn finishes the Task
        # and wakes its awaiters, then let multimer deliver the interrupt.
        _core._task_queue.push(_core.cur_task)
        raise


async def _turn():
    await _core.sleep_ms(0)


def _prune():
    for i in range(len(_tasks) - 1, -1, -1):
        if _tasks[i].done():
            del _tasks[i]


def _drained():
    io = _core._io_queue
    return _core._task_queue.peek() is None and not (io and io.map)


def _step(timer):
    if _busy():
        return
    had_tasks = bool(_tasks)
    # A ready sentinel bounds the poll to zero even with only I/O waiters.
    _foreground(_turn(), True)
    _prune()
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
        task = _core.create_task(_interruptible(coro))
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
            _prune()
