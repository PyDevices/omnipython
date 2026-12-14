# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""Start background tasks on the host loop or at CPython's input hook."""

import sys

from . import _dispatch
from ._asyncio_loader import load_asyncio, loop_running

_aio = load_asyncio()
_native = sys.implementation.name != "cpython"
_tasks = set()
_prompt_loop = None
_timer = None
_inputhook = None


def _done(task):
    _tasks.discard(task)
    if not task.cancelled():
        exc = task.exception()
        if exc is not None:
            task.get_loop().call_exception_handler({
                "message": "Background task failed",
                "exception": exc,
                "task": task,
            })


def _turn():
    _prompt_loop.call_soon(_prompt_loop.stop)
    _prompt_loop.run_forever()


def _step(timer):
    if _inputhook.delivering:
        # Stays armed until stop(): a finished task can leave a server or a
        # reader on the loop, and no public call says whether one is there.
        _turn()


async def _native_task(coro):
    try:
        return await coro
    finally:
        _tasks.discard(_aio.current_task())


def start(coro):
    global _prompt_loop, _timer, _inputhook
    if sys.implementation.name == "circuitpython" and not loop_running():
        raise RuntimeError("Install Adafruit asyncio on CircuitPython and start tasks inside asyncio.run()")
    if _aio is None:
        raise RuntimeError("background tasks need asyncio")
    if _native:
        for task in tuple(_tasks):
            if task.done():
                _tasks.discard(task)
        task = _aio.create_task(_native_task(coro))
        _tasks.add(task)
        return task
    try:
        loop = _aio.get_running_loop()
    except RuntimeError:
        from . import _hostloop

        if sys.platform == "emscripten" or not _hostloop.interactive():
            raise RuntimeError("background tasks need a running asyncio loop or a CPython prompt")
        try:
            from . import _inputhook

            available = _inputhook.install()
        except (ImportError, AttributeError, OSError, ValueError):
            available = False
        if not available:
            raise RuntimeError("CPython prompt has no multimer input hook. Use asyncio.run()")
        if _prompt_loop is None:
            _prompt_loop = _aio.new_event_loop()
        loop = _prompt_loop
    task = loop.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_done)
    if loop is _prompt_loop:
        if _timer is None:
            _timer = _dispatch.Timer(-1, name="background")
        if not _timer.running:
            _timer.init(period=10, callback=_step)
    return task


def stop():
    if not _tasks and _timer is None:
        return
    with _dispatch.hold():
        if _timer is not None:
            _timer.deinit()
        current_task = _aio.current_task
        try:
            current = current_task()
        except RuntimeError:
            current = None
        for task in tuple(_tasks):
            if task is not current:
                task.cancel()
        if _prompt_loop is not None and current is None and not _prompt_loop.is_running():
            _turn()
            _turn()  # deliver done callbacks as well as cancellations
