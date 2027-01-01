# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""``lib/appdev/lvgl.py``, the LVGL coordinator, without LVGL.

Importing the module needs ``lvgl`` and a live ``appdev.App``, so these tests
extract one class from the real source and execute it against stand-ins, the
way they did in the LVGL bindings before the file moved here. Four things are held:

* **Pacing.** ``event_loop`` runs ``lv.timer_handler()`` from one ``multimer``
  ONE_SHOT timer and re-arms it to what LVGL asked for. After a pass longer
  than the tick it holds off for ``min(pass, max_yield_ms)``, so a slow frame
  lowers the frame rate instead of taking the application's thread. Measured
  on an ESP32-P4: without the hold LVGL took ~87 % of the thread
  (lvgl-bindings#15); an uncapped hold doubled every UI stall on an ESP32-S3
  (lvgl-bindings#19).
* **The nesting gate.** On MicroPython and CircuitPython the binding exports
  ``lv._nesting`` and ``task_handler`` gates re-entrant passes on it. CPython
  exports nothing (a C ContextVar guards re-entrancy), and the gate must stand
  down rather than raise. omnipython-lvgl keeps the other half of this contract:
  its tests fail if the generated C stops exporting ``_nesting``.
* **Direct panels.** On a DIRECT panel LVGL calls the flush once per dirty
  area; the frame's last area is one present, by ``show()`` when
  ``flush_rect`` could not sync the area or ``frame_done()`` when it could.
* **The frame period.** LVGL's refresh timer runs at the display's
  ``refresh_period_ms``, which ``OMNIPYTHON_REFRESH_MS`` overrides.
* **Hover.** The pointer follows the mouse with its button up too, so LVGL
  can hover (``HOVER_OVER``, ``HOVER_LEAVE``, the ``HOVERED`` state); only a
  press makes it PRESSED.
"""

import ast
import os
import sys
import types
import unittest
from unittest import mock

import _env
from _support import quiet

import boarddev
from displaydev import DisplayDriver

DISPLAY_DRIVER = _env.ROOT / "lib" / "appdev" / "lvgl.py"


def _class_source(name, kind=ast.ClassDef):
    source = DISPLAY_DRIVER.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(DISPLAY_DRIVER))
    node = next(n for n in tree.body if isinstance(n, kind) and n.name == name)
    text = ast.get_source_segment(source, node)
    assert text, "could not extract %s" % name
    return text


def _exec_class(name, namespace):
    exec(compile(_class_source(name), str(DISPLAY_DRIVER), "exec"), namespace)
    return namespace[name]


# -- pacing -------------------------------------------------------------------


class _Clock:
    """A virtual ``ticks_ms`` the test advances by hand."""

    def __init__(self):
        self.now = 0

    def ticks_ms(self):
        return self.now

    @staticmethod
    def ticks_diff(a, b):
        return a - b


class _FakeTimer:
    """The slice of ``multimer.Timer`` the loop uses, on the virtual clock."""

    ONE_SHOT = 0
    PERIODIC = 1

    def __init__(self, clock):
        self._clock = clock
        self.name = None
        self.running = False
        self.due = None
        self.callback = None

    def init(self, *, mode=PERIODIC, freq=-1, period=-1, callback=None, hard=False):
        self.running = True
        self.callback = callback
        self.due = self._clock.now + period

    def deinit(self):
        self.running = False
        self.due = None

    def reschedule(self, delay_ms):
        self.due = self._clock.now + max(0, int(delay_ms))
        self.rescheduled = True

    def fire(self):
        """Deliver as multimer does: a ONE_SHOT whose callback did not
        reschedule it retires, whether the callback returned or raised."""
        self.rescheduled = False
        try:
            self.callback(self)
        finally:
            if not self.rescheduled:
                self.deinit()


def _fake_multimer(clock):
    mod = types.SimpleNamespace()
    mod.Timer = lambda _id=-1: _FakeTimer(clock)
    mod.Timer.ONE_SHOT = 0
    mod.Timer.PERIODIC = 1
    return mod


def _event_loop_class(lv_module, clock, nesting=None):
    return _exec_class(
        "event_loop",
        {
            "lv": lv_module,
            "sys": sys,
            "multimer": _fake_multimer(clock),
            "ticks_ms": clock.ticks_ms,
            "ticks_diff": clock.ticks_diff,
            "LVGL_PERIOD_MS": 10,
            "LVGL_REFR_PERIOD_MS": 33,
            # The module resolves this once at import: the binding's counter
            # on MicroPython / CircuitPython, None on CPython.
            "_LV_NESTING": nesting,
            "_lv_deinit_pending": False,
            "_lv_pass_depth": 0,
            "_retire_released_direct": lambda: True,
        },
    )


def _mock_lv(clock, work_ms, wanted=0):
    """An ``lv`` whose ``timer_handler`` costs ``work_ms`` and says a timer is
    due again in ``wanted`` ms (0: at once, the animating case)."""
    lv = types.SimpleNamespace()
    calls = {"timer_handler": 0}

    def timer_handler():
        calls["timer_handler"] += 1
        clock.now += work_ms
        return wanted

    lv.timer_handler = timer_handler
    lv.tick_inc = lambda ms: None
    lv.is_initialized = lambda: True
    lv.init = lambda: None
    return lv, calls


def _run(period_ms, work_ms, horizon_ms, **kwargs):
    """Drive the real loop over ``horizon_ms`` of virtual wall time.

    The timer's callback is delivered on the application's thread the instant
    it is due; every millisecond it is not due is one the application got.
    """
    clock = _Clock()
    lv, calls = _mock_lv(clock, work_ms)
    loop = _event_loop_class(lv, clock)(period_ms=period_ms, **kwargs)
    loop.enable()  # clear the constructor's initial pause: arms the timer
    timer = loop.timer
    app_ms = 0
    while clock.now < horizon_ms:
        if timer.running and clock.now >= timer.due:
            loop._on_timer(timer)
        else:
            clock.now += 1
            app_ms += 1
    return app_ms, calls["timer_handler"], clock.now


def _hold_after_one_pass(work_ms, **kwargs):
    """How long the loop stays off after one overrunning pass."""
    clock = _Clock()
    lv, _calls = _mock_lv(clock, work_ms)
    loop = _event_loop_class(lv, clock)(period_ms=10, **kwargs)
    loop.enable()
    timer = loop.timer
    clock.now = timer.due
    loop._on_timer(timer)  # this pass overruns by work_ms
    return timer.due - clock.now


class TestPacing(unittest.TestCase):
    def test_gamepads_are_pumped_before_lvgl_reads_its_pointer(self):
        clock = _Clock()
        lv, _ = _mock_lv(clock, 0)
        order = []
        lv.timer_handler = lambda: order.append("pointer")
        loop = _event_loop_class(lv, clock)()
        loop._input_pump = lambda: order.append("gamepad")
        loop.enable()
        loop.task_handler()
        self.assertEqual(order, ["gamepad", "pointer"])

    def test_slow_pass_leaves_the_application_a_share_of_the_thread(self):
        app_ms, passes, elapsed = _run(10, 60, 1000)
        self.assertGreater(passes, 0, "the loop never let LVGL run at all")
        self.assertGreaterEqual(app_ms / elapsed, 0.4)

    def test_the_model_reproduces_the_board_without_the_hold(self):
        """Calibration: with the yield removed LVGL takes ~87 % of the thread,
        the figure lvgl-bindings#15 measured. A model that cannot fail proves
        nothing."""
        app_ms, _passes, elapsed = _run(10, 68, 1000, max_yield_ms=0)
        self.assertLess(app_ms / elapsed, 0.2)

    def test_fast_passes_keep_the_full_tick_cadence(self):
        """The control: a fix that just throttled LVGL would pass the first test."""
        app_ms, passes, elapsed = _run(10, 1, 1000)
        self.assertGreaterEqual(passes, 0.9 * (1000 // 10))
        self.assertGreaterEqual(app_ms / elapsed, 0.8)

    def test_the_loop_runs_when_lvgl_asks_not_on_a_poll(self):
        """LVGL saying "nothing for 33 ms" means one pass per 33 ms, not per 10."""
        clock = _Clock()
        lv, calls = _mock_lv(clock, 1, wanted=33)
        loop = _event_loop_class(lv, clock)(period_ms=100)
        loop.enable()
        timer = loop.timer
        while clock.now < 1000:
            if timer.running and clock.now >= timer.due:
                loop._on_timer(timer)
            else:
                clock.now += 1
        self.assertTrue(27 <= calls["timer_handler"] <= 31, calls)

    def test_long_pass_holds_no_longer_than_max_yield(self):
        self.assertEqual(60, _hold_after_one_pass(60))  # lvgl-bindings#15's case
        self.assertEqual(100, _hold_after_one_pass(500))
        self.assertEqual(30, _hold_after_one_pass(500, max_yield_ms=30))
        self.assertEqual(10, _hold_after_one_pass(500, max_yield_ms=0))  # never under a period


# -- an interrupted pass -------------------------------------------------------


class TestInterruptedPass(unittest.TestCase):
    """A Ctrl-C that lands in an LVGL pass must not leave LVGL without its
    next pass. The timer is ONE_SHOT and ``task_handler`` keeps only an
    ``Exception`` inside, so a ``KeyboardInterrupt`` used to skip the
    reschedule and the screen froze for good."""

    def _loop(self, lv, clock):
        loop = _event_loop_class(lv, clock)(period_ms=10)
        loop.enable()
        clock.now = loop.timer.due
        return loop

    def test_keyboard_interrupt_in_timer_handler_keeps_lvgl_armed(self):
        clock = _Clock()
        lv, _calls = _mock_lv(clock, 1)

        def interrupted():
            clock.now += 3
            raise KeyboardInterrupt

        lv.timer_handler = interrupted
        loop = self._loop(lv, clock)
        with self.assertRaises(KeyboardInterrupt):  # still reaches the program
            loop.timer.fire()
        self.assertTrue(loop.timer.running, "LVGL's timer retired: the screen is frozen")
        self.assertEqual(clock.now + 10, loop.timer.due)

    def test_lvgl_runs_again_after_the_interrupt(self):
        clock = _Clock()
        lv, calls = _mock_lv(clock, 1, wanted=10)
        real = lv.timer_handler
        state = {"first": True}

        def once_interrupted():
            if state["first"]:
                state["first"] = False
                raise KeyboardInterrupt
            return real()

        lv.timer_handler = once_interrupted
        loop = self._loop(lv, clock)
        with self.assertRaises(KeyboardInterrupt):
            loop.timer.fire()
        while clock.now < 200:
            if loop.timer.running and clock.now >= loop.timer.due:
                loop.timer.fire()
            else:
                clock.now += 1
        self.assertGreaterEqual(calls["timer_handler"], 15)

    def test_exception_outside_task_handler_keeps_lvgl_armed(self):
        clock = _Clock()
        lv, _calls = _mock_lv(clock, 1)
        loop = self._loop(lv, clock)

        def broken(_ms):
            raise RuntimeError("tick_inc")

        lv.tick_inc = broken
        loop._last_tick_ms = 0  # a pass has run before, so the clock advances
        with self.assertRaises(RuntimeError):
            loop.timer.fire()
        self.assertTrue(loop.timer.running)

    def test_paused_loop_keeps_its_timer(self):
        clock = _Clock()
        lv, calls = _mock_lv(clock, 1)
        loop = self._loop(lv, clock)
        loop.disable()
        loop.timer.fire()
        self.assertTrue(loop.timer.running)
        self.assertEqual(clock.now + 10, loop.timer.due)
        self.assertEqual(0, calls["timer_handler"])

    def test_deinit_during_a_pass_is_not_undone(self):
        clock = _Clock()
        lv, _calls = _mock_lv(clock, 1)
        loop = self._loop(lv, clock)
        lv.timer_handler = lambda: loop.deinit()
        loop.timer.fire()
        self.assertFalse(loop.timer.running)


# -- the nesting gate ---------------------------------------------------------


class _NestingCounter:
    """The shape of the binding's ``lv._nesting`` blob wrapper."""

    def __init__(self, value=0):
        self.value = value


class TestNestingGate(unittest.TestCase):
    def _task_handler(self, nesting):
        clock = _Clock()
        lv, calls = _mock_lv(clock, 1, wanted=10)
        loop = _event_loop_class(lv, clock, nesting=nesting)(period_ms=10)
        loop._pause = 0  # task_handler called directly: no App enable()
        errors = []
        loop.exception_sink = errors.append
        loop.task_handler()
        return calls["timer_handler"], errors

    def test_runs_with_the_counter_at_rest(self):
        passes, errors = self._task_handler(_NestingCounter(0))
        self.assertEqual([], errors)
        self.assertEqual(1, passes)

    def test_stands_down_while_a_callback_is_running(self):
        passes, errors = self._task_handler(_NestingCounter(1))
        self.assertEqual([], errors)
        self.assertEqual(0, passes)

    def test_runs_when_the_counter_is_absent_cpython_shape(self):
        passes, errors = self._task_handler(None)
        self.assertEqual([], errors)
        self.assertEqual(1, passes)


# -- quitting inside a pass -----------------------------------------------------


class TestQuitInsidePass(unittest.TestCase):
    """A quit from an LVGL timer, event or input read (a window closing) runs
    inside ``lv.timer_handler()``: ``lv.deinit()`` waits until the pass ends."""

    def test_deinit_from_the_fallback_timer(self):
        import multimer

        lv = mock.Mock()
        lv.is_initialized.return_value = True
        ns = {
            "lv": lv,
            "multimer": multimer,
            "_LV_NESTING": None,
            "_lv_pass_depth": 1,
            "_lv_deinit_pending": False,
        }
        exec(compile(_class_source("_deinit_lvgl", ast.FunctionDef), str(DISPLAY_DRIVER), "exec"), ns)
        # Let the timer come due without the loop's own end-of-pass cleanup.
        with multimer.hold():
            ns["_deinit_lvgl"]()
            multimer.sleep_ms(10)
            self.assertTrue(ns["_lv_deinit_pending"])
            lv.deinit.assert_not_called()
            ns["_lv_pass_depth"] = 0
        self.assertFalse(ns["_lv_deinit_pending"])
        lv.deinit.assert_called_once_with()

    def test_deinit_waits_for_the_pass(self):
        clock = _Clock()
        lv, _calls = _mock_lv(clock, 1, wanted=10)
        nesting = _NestingCounter(0)
        state = {"initialized": True, "deinit": 0, "during": None}
        lv.is_initialized = lambda: state["initialized"]

        def deinit():
            state["deinit"] += 1
            state["initialized"] = False

        lv.deinit = deinit
        Loop = _event_loop_class(lv, clock, nesting=nesting)
        ns = Loop.__init__.__globals__
        deferred = []
        ns["multimer"].after = lambda ms, cb: deferred.append(cb)
        exec(compile(_class_source("_deinit_lvgl", ast.FunctionDef), str(DISPLAY_DRIVER), "exec"), ns)
        loop = Loop(period_ms=10)
        loop._pause = 0

        def timer_handler():
            nesting.value = 1  # inside an LVGL callback
            ns["_deinit_lvgl"]()  # the program quits from it
            state["during"] = state["deinit"]
            nesting.value = 0
            return 10

        lv.timer_handler = timer_handler
        loop.task_handler()
        self.assertEqual(0, state["during"])
        self.assertEqual(1, state["deinit"])
        # The fallback timer finds it done.
        for cb in deferred:
            cb(None)
        self.assertEqual(1, state["deinit"])

    def test_deinit_waits_for_the_pass_without_the_counter_cpython_shape(self):
        # CPython's binding exports no nesting count. A window close or a
        # SIGTERM (SDL turns it into a quit) read from LVGL's input timer
        # freed LVGL under the pass and segfaulted on the way out of it.
        clock = _Clock()
        lv, _calls = _mock_lv(clock, 1, wanted=10)
        state = {"initialized": True, "deinit": 0, "during": None}
        lv.is_initialized = lambda: state["initialized"]

        def deinit():
            state["deinit"] += 1
            state["initialized"] = False

        lv.deinit = deinit
        Loop = _event_loop_class(lv, clock, nesting=None)
        ns = Loop.__init__.__globals__
        deferred = []
        ns["multimer"].after = lambda ms, cb: deferred.append(cb)
        exec(compile(_class_source("_deinit_lvgl", ast.FunctionDef), str(DISPLAY_DRIVER), "exec"), ns)
        loop = Loop(period_ms=10)
        loop._pause = 0

        def timer_handler():
            ns["_deinit_lvgl"]()  # the program quits from an input read
            state["during"] = state["deinit"]
            return 10

        lv.timer_handler = timer_handler
        loop.task_handler()
        self.assertEqual(0, state["during"])
        self.assertEqual(1, state["deinit"])
        self.assertEqual(0, ns["_lv_pass_depth"])
        # A new session can start before the fallback timer fires.
        state["initialized"] = True
        for cb in deferred:
            cb(None)
        self.assertEqual(1, state["deinit"])

    def test_deinit_outside_a_pass_runs_at_once_cpython_shape(self):
        clock = _Clock()
        lv, _calls = _mock_lv(clock, 1, wanted=10)
        state = {"deinit": 0}
        lv.is_initialized = lambda: True
        lv.deinit = lambda: state.__setitem__("deinit", state["deinit"] + 1)
        Loop = _event_loop_class(lv, clock, nesting=None)
        ns = Loop.__init__.__globals__
        exec(compile(_class_source("_deinit_lvgl", ast.FunctionDef), str(DISPLAY_DRIVER), "exec"), ns)
        ns["_deinit_lvgl"]()
        self.assertEqual(1, state["deinit"])


class TestQuitWhileWiring(unittest.TestCase):
    """``main()`` wires LVGL at import. A window closed meanwhile is read
    from a timer: the quit waits until the wiring and the shutdown it
    installs are in place, and a quit read before it leaves nothing to wire."""

    def _main(self, quit_requested=False):
        import multimer

        app = types.SimpleNamespace(quit_requested=quit_requested)
        ns = {"app": app, "multimer": multimer}
        exec(compile(_class_source("main", ast.FunctionDef), str(DISPLAY_DRIVER), "exec"), ns)
        return app, ns

    def test_a_quit_read_while_wiring_waits_for_it(self):
        import multimer

        app, ns = self._main()
        seen = {"wired": None}
        state = {"wired": False}
        timer = multimer.Timer(-1)

        def quit_now(_t):
            seen["wired"] = state["wired"]
            app.quit_requested = True

        def wire():
            timer.init(mode=multimer.Timer.ONE_SHOT, period=1, callback=quit_now)
            multimer.sleep_ms(10)  # delivers what's due, except under a hold
            state["wired"] = True

        ns["_wire"] = wire
        try:
            ns["main"]()
        finally:
            timer.deinit()
        self.assertTrue(app.quit_requested, "the quit never came")
        self.assertTrue(seen["wired"], "the quit ran in the middle of the wiring")

    def test_nothing_is_wired_after_a_quit(self):
        app, ns = self._main(quit_requested=True)
        wired = []
        ns["_wire"] = lambda: wired.append(1)
        ns["main"]()
        self.assertEqual([], wired)


# -- direct panels ------------------------------------------------------------


def _display_driver_class():
    lv = types.SimpleNamespace(COLOR_FORMAT=types.SimpleNamespace(RGB565=0))
    ns = {"lv": lv, "sys": sys, "LVGL_REFR_PERIOD_MS": 33}
    exec(compile(_class_source("_released", ast.FunctionDef), str(DISPLAY_DRIVER), "exec"), ns)
    exec(compile(_class_source("_driver_released", ast.FunctionDef), str(DISPLAY_DRIVER), "exec"), ns)
    return _exec_class("DisplayDriver", ns)


class _LvDisplay:
    """The slice of ``lv.display`` the direct flush and the frame period use."""

    def __init__(self):
        self.last = False
        self.ready = 0
        self.refr_timer = _RefrTimer()

    def flush_is_last(self):
        return self.last

    def flush_ready(self):
        self.ready += 1

    def get_refr_timer(self):
        return self.refr_timer


class _RefrTimer:
    period = None

    def set_period(self, ms):
        self.period = ms


class _Area:
    def __init__(self, x1, y1, x2, y2):
        self.x1, self.y1, self.x2, self.y2 = x1, y1, x2, y2


class _Panel:
    def __init__(self, synced, has_frame_done=True):
        self.synced = synced
        self.flushes = 0
        self.shows = 0
        self.frames_done = 0
        if not has_frame_done:
            self.frame_done = None

    def flush_rect(self, x, y, w, h):
        self.flushes += 1
        return self.synced

    def show(self):
        self.shows += 1

    def frame_done(self):
        self.frames_done += 1


def _drive(panel, frames=3, areas=4):
    cls = _display_driver_class()
    drv = cls.__new__(cls)
    drv.display_drv = panel
    drv.lv_display = _LvDisplay()
    drv._blocking = True
    drv.presents = 0
    for _ in range(frames):
        for i in range(areas):
            drv.lv_display.last = i == areas - 1
            drv._flush_cb_direct(None, _Area(0, i * 10, 99, i * 10 + 9), None)
    return drv


class TestDirectPanel(unittest.TestCase):
    def test_a_synced_panel_reports_each_frame_once(self):
        panel = _Panel(synced=True)
        drv = _drive(panel)
        self.assertEqual(12, panel.flushes)
        self.assertEqual(0, panel.shows)
        self.assertEqual(3, panel.frames_done)
        self.assertEqual(3, drv.presents)
        self.assertEqual(12, drv.lv_display.ready)

    def test_an_unsynced_panel_is_shown_once_a_frame(self):
        panel = _Panel(synced=False)
        drv = _drive(panel)
        self.assertEqual(12, panel.flushes)
        self.assertEqual(3, panel.shows)
        self.assertEqual(0, panel.frames_done)
        self.assertEqual(3, drv.presents)

    def test_a_panel_without_frame_done_still_presents(self):
        """An older displaydev has no frame_done: nothing breaks."""
        panel = _Panel(synced=True, has_frame_done=False)
        drv = _drive(panel)
        self.assertEqual(0, panel.shows)
        self.assertEqual(3, drv.presents)


class _AsyncPanel(_Panel):
    """A panel whose present can be split: show_nowait() then wait_shown()."""

    def __init__(self, pending=True):
        super().__init__(synced=False)
        self.pending = pending
        self.started = 0
        self.waits = 0
        self.log = []

    def show_nowait(self):
        self.started += 1
        self.log.append("present")
        return self.pending

    def wait_shown(self):
        self.waits += 1
        self.log.append("wait")


class TestAsyncPresent(unittest.TestCase):
    """The last area starts the present; LVGL's flush_wait_cb finishes it."""

    def _drive(self, panel, frames=3, areas=4):
        cls = _display_driver_class()
        drv = cls.__new__(cls)
        drv.display_drv = panel
        drv.lv_display = _LvDisplay()
        drv._blocking = True
        drv._async_present = True
        drv.presents = 0
        for _ in range(frames):
            # What LVGL's wait_for_flushing does before it paints again.
            drv._flush_wait_cb(None)
            for i in range(areas):
                drv.lv_display.last = i == areas - 1
                drv._flush_cb_direct(None, _Area(0, i * 10, 99, i * 10 + 9), None)
        return drv

    def test_the_last_area_is_left_pending_until_lvgl_paints_again(self):
        panel = _AsyncPanel()
        drv = self._drive(panel)
        self.assertEqual(3, panel.started)
        self.assertEqual(0, panel.shows)
        self.assertEqual(3, drv.presents)
        # Three areas a frame report ready at once; the fourth waits.
        self.assertEqual(9, drv.lv_display.ready)
        # Each present is waited for before the next frame paints.
        self.assertEqual(["present", "wait"] * 2 + ["present"], panel.log)
        self.assertTrue(drv._present_pending)

    def test_a_present_that_finished_at_once_reports_ready(self):
        """A panel without a split present: show_nowait() showed it."""
        panel = _AsyncPanel(pending=False)
        drv = self._drive(panel)
        self.assertEqual(12, drv.lv_display.ready)
        self.assertEqual(0, panel.waits)

    def test_a_failed_present_still_reports_ready(self):
        panel = _AsyncPanel()

        def boom():
            raise SystemExit()

        panel.show_nowait = boom
        cls = _display_driver_class()
        drv = cls.__new__(cls)
        drv.display_drv = panel
        drv.lv_display = _LvDisplay()
        drv.lv_display.last = True
        drv._blocking = True
        drv._async_present = True
        drv.presents = 0
        with self.assertRaises(SystemExit):
            drv._flush_cb_direct(None, _Area(0, 0, 9, 9), None)
        self.assertEqual(1, drv.lv_display.ready)


class _Raises:
    """A panel whose present raises what a stray soft reset or Ctrl-C raises."""

    def __init__(self, exc):
        self.exc = exc

    def flush_rect(self, x, y, w, h):
        return False

    def show(self):
        raise self.exc

    def blit_rect(self, data, x, y, w, h):
        raise self.exc


class _ColorP:
    def __dereference__(self, n):
        return bytes(n)


class TestFlushAlwaysEnds(unittest.TestCase):
    """LVGL spins until the flush is ready (omnipython-builds#48).

    machine.soft_reset() raises SystemExit, and Ctrl-C KeyboardInterrupt;
    neither is an Exception, so either one raised from show() or blit_rect()
    used to skip flush_ready(). LVGL then waited forever inside the timer
    callback, and the board's REPL and USB went silent until a hard reset.
    """

    def _driver(self, panel, blocking=True):
        cls = _display_driver_class()
        drv = cls.__new__(cls)
        drv.display_drv = panel
        drv.lv_display = _LvDisplay()
        drv.lv_display.last = True
        drv._blocking = blocking
        drv._needs_swap = False
        drv._color_size = 2
        drv.presents = 0
        return drv

    def test_direct_flush_ends_when_show_raises_system_exit(self):
        for blocking in (True, False):
            drv = self._driver(_Raises(SystemExit()), blocking)
            with self.assertRaises(SystemExit):
                drv._flush_cb_direct(None, _Area(0, 0, 9, 9), None)
            self.assertEqual(1, drv.lv_display.ready)

    def test_partial_flush_ends_when_blit_raises_keyboard_interrupt(self):
        for blocking in (True, False):
            drv = self._driver(_Raises(KeyboardInterrupt()), blocking)
            with self.assertRaises(KeyboardInterrupt):
                drv._flush_cb(None, _Area(0, 0, 9, 9), _ColorP())
            self.assertEqual(1, drv.lv_display.ready)

    def test_a_started_transfer_is_left_to_the_bus(self):
        """Without blocking, the bus's callback reports a transfer it ran."""
        panel = _Panel(synced=False)
        panel.blit_rect = lambda *a: None
        drv = self._driver(panel, blocking=False)
        drv._flush_cb(None, _Area(0, 0, 9, 9), _ColorP())
        self.assertEqual(0, drv.lv_display.ready)
        drv._flush_cb_direct(None, _Area(0, 0, 9, 9), None)
        self.assertEqual(0, drv.lv_display.ready)


# -- the frame period ---------------------------------------------------------


class _Display(DisplayDriver):
    def __init__(self):
        self._width = 8
        self._height = 4
        self._rotation = 0
        self._requires_byteswap = False
        super().__init__(quiet=True)

    def init(self):
        pass

    def fill_rect(self, x, y, w, h, c):
        pass

    def blit_rect(self, buf, x, y, w, h):
        pass

    def show(self, _timer=None):
        pass


class _Recording(_Display):
    """A real display that counts what reaches it."""

    def __init__(self):
        self.blits = 0
        self.shows = 0
        super().__init__()

    def blit_rect(self, buf, x, y, w, h):
        self.blits += 1

    def flush_rect(self, x, y, w, h):
        return False

    def show(self, _timer=None):
        self.shows += 1


class TestReleasedPanel(unittest.TestCase):
    """A quit asked for from inside an LVGL pass (an LVGL timer, a button)
    releases the display while LVGL still has areas of that pass to flush.
    The flushes are dropped, and LVGL is told each one is done
    (omnipython#913: WinDisplay raised TypeError on every one)."""

    def _driver(self, blocking=True):
        with quiet():
            panel = _Recording()
        cls = _display_driver_class()
        drv = cls.__new__(cls)
        drv.display_drv = panel
        drv.lv_display = _LvDisplay()
        drv.lv_display.last = True
        drv._blocking = blocking
        drv._needs_swap = False
        drv._color_size = 2
        drv._rotation = 0
        drv._dirty = False
        drv._async_present = False
        drv.presents = 0
        return drv, panel

    def test_a_live_panel_is_drawn_to(self):
        drv, panel = self._driver()
        drv._flush_cb(None, _Area(0, 0, 9, 9), _ColorP())
        self.assertEqual((1, 1), (panel.blits, drv.lv_display.ready))
        drv._present()
        self.assertEqual(1, panel.shows)

    def test_a_partial_flush_after_release_is_dropped_and_reported_done(self):
        for blocking in (True, False):
            drv, panel = self._driver(blocking)
            panel.deinit()
            for i in range(10):
                drv._flush_cb(None, _Area(0, i * 10, 99, i * 10 + 9), _ColorP())
            self.assertEqual(0, panel.blits)
            self.assertEqual(10, drv.lv_display.ready)
            self.assertFalse(drv._dirty)

    def test_a_direct_flush_after_release_presents_nothing(self):
        drv, panel = self._driver()
        panel.deinit()
        drv._flush_cb_direct(None, _Area(0, 0, 9, 9), None)
        self.assertEqual((0, 1), (panel.shows, drv.lv_display.ready))

    def test_a_frame_flushed_before_release_is_not_shown_after(self):
        drv, panel = self._driver()
        drv._flush_cb(None, _Area(0, 0, 9, 9), _ColorP())
        panel.deinit()
        drv._present()
        self.assertEqual(0, panel.shows)


class TestReleasedDirectFramebuffer(unittest.TestCase):
    """In DIRECT mode LVGL paints straight into the panel's scanout buffers
    inside ``lv.timer_handler()``, before any flush callback runs. Once the
    panel or its native framebuffer is released (or replaced by a new
    ``mipidsi.Bus()`` / ``DotClockFramebuffer()``), the next timer tick must
    never enter ``lv.timer_handler()`` and write into freed memory."""

    def _build_env(self):
        clock = _Clock()
        writes = []
        state = {"initialized": True, "deinit": 0, "timer_handler": 0}

        lv = types.SimpleNamespace(
            COLOR_FORMAT=types.SimpleNamespace(RGB565=0),
            tick_inc=lambda _ms: None,
            is_initialized=lambda: state["initialized"],
            init=lambda: state.__setitem__("initialized", True),
        )

        def deinit():
            state["deinit"] += 1
            state["initialized"] = False

        lv.deinit = deinit

        ns = {
            "lv": lv,
            "sys": sys,
            "multimer": _fake_multimer(clock),
            "ticks_ms": clock.ticks_ms,
            "ticks_diff": clock.ticks_diff,
            "LVGL_PERIOD_MS": 10,
            "LVGL_REFR_PERIOD_MS": 33,
            "_LV_NESTING": None,
            "_lv_deinit_pending": False,
            "_lv_pass_depth": 0,
            "_drivers": [],
            "_driver_ref": None,
            "_host_pump_timer": None,
            "_refresh_claim": None,
            "_polling_claim": None,
        }
        source = DISPLAY_DRIVER.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(DISPLAY_DRIVER))
        defs = {
            n.name: n
            for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.ClassDef))
        }
        for name in (
            "_released",
            "_driver_released",
            "_deinit_lvgl",
            "_shutdown_lvgl",
            "_retire_released_direct",
            "event_loop",
            "DisplayDriver",
        ):
            if name in defs:
                seg = ast.get_source_segment(source, defs[name])
                exec(compile(seg, str(DISPLAY_DRIVER), "exec"), ns)

        def timer_handler():
            state["timer_handler"] += 1
            # Model LVGL's DIRECT-mode sync/draw writing directly into raw
            # framebuffer pointers captured before deinit/replacement.
            for drv in list(ns["_drivers"]):
                if getattr(drv, "_share_fb", False):
                    writes.append(drv)
            return 10

        lv.timer_handler = timer_handler
        return clock, lv, ns, state, writes

    def _make_direct_driver(self, ns, fb0, fb1, panel=None):
        if panel is None:
            with quiet():
                panel = _Recording()
        cls = ns["DisplayDriver"]
        drv = cls.__new__(cls)
        drv.display_drv = panel
        drv.lv_display = _LvDisplay()
        drv.lv_display.deleted = 0
        drv.lv_display.delete = lambda: setattr(
            drv.lv_display, "deleted", drv.lv_display.deleted + 1
        )
        drv._blocking = True
        drv._needs_swap = False
        drv._color_size = 2
        drv._rotation = 0
        drv._dirty = False
        drv._share_fb = True
        drv._fb_share = (fb0, fb1)
        drv._frame_clock = None
        drv._async_present = True
        drv._present_pending = False
        drv._started_present = False
        drv.presents = 0
        return drv, panel

    def test_deinited_direct_panel_stops_lvgl_before_timer_handler_runs(self):
        clock, _lv, ns, state, writes = self._build_env()
        fb0, fb1 = bytearray(64), bytearray(64)
        drv, panel = self._make_direct_driver(ns, fb0, fb1)
        ns["_drivers"].append(drv)
        ns["_driver_ref"] = drv
        loop = ns["event_loop"](period_ms=10)
        loop.enable()
        clock.now = loop.timer.due

        panel.deinit()
        loop.timer.fire()

        self.assertEqual(0, state["timer_handler"])
        self.assertEqual([], writes)
        self.assertFalse(loop.timer.running)
        self.assertEqual(1, state["deinit"])

    def test_invalidated_native_fb_view_stops_lvgl_before_timer_handler_runs(self):
        # Simulates mipidsi.Bus() / DotClockFramebuffer() replacing the live
        # native display underneath an FBDisplay whose _deinitialized is False:
        # displayif zeroes the borrowed bytearray views before freeing the FBs.
        clock, _lv, ns, state, writes = self._build_env()
        fb0, fb1 = bytearray(64), bytearray(64)
        drv, panel = self._make_direct_driver(ns, fb0, fb1)
        ns["_drivers"].append(drv)
        ns["_driver_ref"] = drv
        loop = ns["event_loop"](period_ms=10)
        loop.enable()
        clock.now = loop.timer.due

        fb0.clear()
        fb1.clear()
        self.assertFalse(panel._deinitialized)
        loop.timer.fire()

        self.assertEqual(0, state["timer_handler"])
        self.assertEqual([], writes)
        self.assertFalse(loop.timer.running)
        self.assertEqual(1, state["deinit"])

    def test_multi_display_deletes_only_the_released_direct_display(self):
        clock, _lv, ns, state, writes = self._build_env()
        fb0, fb1 = bytearray(64), bytearray(64)
        stale_drv, _ = self._make_direct_driver(ns, fb0, fb1)
        live_fb0, live_fb1 = bytearray(64), bytearray(64)
        live_drv, _ = self._make_direct_driver(ns, live_fb0, live_fb1)
        ns["_drivers"].extend([stale_drv, live_drv])
        ns["_driver_ref"] = stale_drv
        loop = ns["event_loop"](period_ms=10)
        loop.enable()
        clock.now = loop.timer.due

        fb0.clear()
        fb1.clear()
        loop.timer.fire()

        self.assertEqual(1, stale_drv.lv_display.deleted)
        self.assertEqual(0, live_drv.lv_display.deleted)
        self.assertEqual([live_drv], ns["_drivers"])
        self.assertEqual([live_drv], writes)
        self.assertEqual(1, state["timer_handler"])
        self.assertTrue(loop.timer.running)
        self.assertEqual(0, state["deinit"])

    def test_runtime_error_from_deinited_native_panel_retires_display(self):
        # Fallback for firmware without view invalidation: wait_shown() or
        # show_nowait() raising RuntimeError marks the DIRECT display lost so
        # the next pass retires LVGL instead of looping forever. A transient
        # OSError (e.g. ETIMEDOUT) must not retire a live panel.
        clock, _lv, ns, state, writes = self._build_env()
        fb0, fb1 = bytearray(64), bytearray(64)
        panel = _AsyncPanel()
        drv, _ = self._make_direct_driver(ns, fb0, fb1, panel=panel)
        ns["_drivers"].append(drv)
        loop = ns["event_loop"](period_ms=10)
        loop.enable()
        clock.now = loop.timer.due

        def timeout_wait():
            raise OSError("ETIMEDOUT")

        panel.wait_shown = timeout_wait
        drv._present_pending = True
        drv._flush_wait_cb(None)
        loop.timer.fire()
        self.assertEqual(1, state["timer_handler"])
        self.assertTrue(loop.timer.running)

        def deinited_wait():
            raise RuntimeError("MIPI DSI display is deinited")

        panel.wait_shown = deinited_wait
        drv._present_pending = True
        drv._flush_wait_cb(None)
        clock.now = loop.timer.due
        loop.timer.fire()

        self.assertEqual(1, state["timer_handler"])
        self.assertEqual(1, len(writes))
        self.assertFalse(loop.timer.running)
        self.assertEqual(1, state["deinit"])

    def test_live_direct_panel_continues_running_timer_handler(self):
        clock, _lv, ns, state, writes = self._build_env()
        fb0, fb1 = bytearray(64), bytearray(64)
        drv, _ = self._make_direct_driver(ns, fb0, fb1)
        ns["_drivers"].append(drv)
        loop = ns["event_loop"](period_ms=10)
        loop.enable()
        clock.now = loop.timer.due

        loop.timer.fire()

        self.assertEqual(1, state["timer_handler"])
        self.assertEqual([drv], writes)
        self.assertTrue(loop.timer.running)
        self.assertEqual(0, state["deinit"])


class TestFramePeriod(unittest.TestCase):
    def _lvgl_period(self, **env):
        boarddev._overrides.pop("OMNIPYTHON_REFRESH_MS", None)
        clean = {k: v for k, v in os.environ.items() if not k.startswith("OMNIPYTHON_")}
        clean.update(env)
        with mock.patch.dict(os.environ, clean, clear=True), quiet():
            panel = _Display()
        cls = _display_driver_class()
        drv = cls.__new__(cls)
        drv.display_drv = panel
        drv.lv_display = _LvDisplay()
        drv._match_refresh_period()
        return drv.frame_period_ms, drv.lv_display.refr_timer.period

    def test_lvgl_refreshes_at_the_display_period(self):
        self.assertEqual((33, 33), self._lvgl_period())

    def test_omnipython_refresh_ms_reaches_lvgl(self):
        self.assertEqual((16, 16), self._lvgl_period(OMNIPYTHON_REFRESH_MS="16"))
        self.assertEqual((50, 50), self._lvgl_period(OMNIPYTHON_REFRESH_MS="50"))

    def test_a_display_without_a_period_uses_the_fallback(self):
        cls = _display_driver_class()
        drv = cls.__new__(cls)
        drv.display_drv = types.SimpleNamespace()
        self.assertEqual(33, drv.frame_period_ms)


# -- the pointer: hover ----------------------------------------------------------


def _function_source(name):
    source = DISPLAY_DRIVER.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(DISPLAY_DRIVER))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    return ast.get_source_segment(source, node)


class _Point(dict):
    def __init__(self, d):
        super().__init__(d)
        self.x, self.y = d["x"], d["y"]


class PointerHoverTest(unittest.TestCase):
    """The pointer callback, run on stand-ins for ``lv`` and the events."""

    def setUp(self):
        import inputevents

        lv = types.SimpleNamespace(point_t=_Point,
                                   INDEV_STATE=types.SimpleNamespace(PRESSED="pressed", RELEASED="released"))
        ns = {"lv": lv, "inputevents": inputevents, "_PARKED": (-1, -1), "_gesture_slots": {}}
        for name in ("_touch_state_for", "_make_touch_cb"):
            exec(compile(_function_source(name), str(DISPLAY_DRIVER), "exec"), ns)
        self.events = inputevents
        self.ns = ns
        self.data = types.SimpleNamespace()
        self.dev = types.SimpleNamespace(_down={}, _state=None, _inject_q=[])
        self.cb = ns["_make_touch_cb"](self.dev)

    def read(self, event):
        # LVGL hands the callback the same data it left: an idle read may leave it be.
        data = self.data
        self.cb(event, None, data)
        return (data.point.x, data.point.y), data.state

    def motion(self, pos, buttons=(0, 0, 0)):
        return self.events.Motion(self.events.MOUSEMOTION, pos, (0, 0), buttons, False, None)

    def test_a_released_mouse_moves_the_pointer(self):
        self.assertEqual(self.read(self.motion((40, 30))), ((40, 30), "released"))
        self.assertEqual(self.read(self.motion((41, 32))), ((41, 32), "released"))

    def test_the_router_hands_released_motion_to_the_pointer(self):
        import inputevents

        import appdev

        ns = {"inputevents": inputevents, "lv": types.SimpleNamespace(), "_wheel_navigate_cb": lambda e: None,
              "HOST": appdev.HOST, "POINTER": appdev.POINTER, "ENCODER": appdev.ENCODER,
              "KEYPAD": appdev.KEYPAD, "JOYSTICK": appdev.JOYSTICK}
        cls = _exec_class("VirtualDevices", ns)
        vd = cls.__new__(cls)
        vd._window_id = None
        vd._vd_pointer = cls.VirtualDevice(vd, "pointer")
        moved = self.motion((50, 60))
        vd._route(moved)
        self.assertIn(moved, vd._vd_pointer._fifo)

    def _router(self, window_id):
        import inputevents

        import appdev

        ns = {"inputevents": inputevents, "lv": types.SimpleNamespace(), "_wheel_navigate_cb": lambda e: None,
              "HOST": appdev.HOST, "POINTER": appdev.POINTER, "ENCODER": appdev.ENCODER,
              "KEYPAD": appdev.KEYPAD, "JOYSTICK": appdev.JOYSTICK}
        cls = _exec_class("VirtualDevices", ns)
        vd = cls.__new__(cls)
        vd._window_id = window_id
        vd._vd_pointer = cls.VirtualDevice(vd, "pointer")
        return vd

    def test_a_touch_with_no_window_presses_the_pointer(self):
        # SDL with no desktop (KMS/DRM) gives touches window 0, "no window".
        e = self.events
        vd = self._router(window_id=1)
        vd._route(e.Finger(e.FINGERDOWN, (660, 429), 85, 0))
        presses = [ev for ev in vd._vd_pointer._fifo if ev.type == e.MOUSEBUTTONDOWN]
        self.assertEqual([p.pos for p in presses], [(660, 429)])

    def test_a_touch_on_another_window_is_ignored(self):
        e = self.events
        vd = self._router(window_id=1)
        vd._route(e.Finger(e.FINGERDOWN, (10, 10), 3, 2))
        self.assertEqual(list(vd._vd_pointer._fifo), [])

    def test_a_press_and_drag_still_press(self):
        e = self.events
        self.read(e.Button(e.MOUSEBUTTONDOWN, (10, 10), 1, False, None))
        self.assertEqual(self.read(self.motion((15, 12), (1, 0, 0))), ((15, 12), "pressed"))
        self.assertEqual(self.read(e.Button(e.MOUSEBUTTONUP, (16, 12), 1, False, None)), ((16, 12), "released"))
    def touch_lift(self, touch=True):
        e = self.events
        self.read(e.Button(e.MOUSEBUTTONDOWN, (10, 10), 1, touch, None))
        return self.read(e.Button(e.MOUSEBUTTONUP, (10, 10), 1, touch, None))

    def test_a_lifted_finger_leaves_the_pointer_off_every_widget(self):
        # The lift itself still reports the touched point, so the click lands.
        # Then the pointer steps one pixel (so LVGL notes what it hovers) and
        # is parked, which ends the hover.
        self.assertEqual(self.touch_lift(), ((10, 10), "released"))
        self.assertEqual(self.read(None), ((10, 10), "released"))
        self.assertEqual(self.read(None), ((11, 10), "released"))
        self.assertEqual(self.read(None), ((-1, -1), "released"))
        self.assertEqual(self.read(None), ((-1, -1), "released"))

    def test_a_touch_screen_with_no_flag_is_parked_too(self):
        # A pointer that has never moved with the button up is a touch screen.
        self.touch_lift(touch=False)
        for _ in range(2):
            self.read(None)
        self.assertEqual(self.read(None), ((-1, -1), "released"))

    def test_a_mouse_stays_where_it_clicked(self):
        e = self.events
        self.read(self.motion((10, 10)))
        self.read(e.Button(e.MOUSEBUTTONDOWN, (10, 10), 1, False, None))
        self.read(e.Button(e.MOUSEBUTTONUP, (10, 10), 1, False, None))
        self.read(None)
        self.assertEqual(self.read(None), ((10, 10), "released"))

    def test_a_new_press_cancels_the_park(self):
        e = self.events
        self.touch_lift()
        self.read(e.Button(e.MOUSEBUTTONDOWN, (50, 60), 1, True, None))
        self.assertEqual(self.read(None), ((50, 60), "pressed"))


    def test_an_idle_read_leaves_the_data_alone(self):
        data = types.SimpleNamespace()
        self.cb(None, None, data)
        self.assertFalse(hasattr(data, "point"))

    def test_an_idle_read_still_runs_when_a_finger_is_in_flight(self):
        for busy in ({"_down": {0: (1, 1)}}, {"_state": (1, 1)}, {"_inject_q": [(1, 1)]}):
            dev = types.SimpleNamespace(_down={}, _state=None, _inject_q=[])
            vars(dev).update(busy)
            data = types.SimpleNamespace()
            self.ns["_make_touch_cb"](dev)(None, None, data)
            self.assertTrue(hasattr(data, "point"), busy)

    def test_an_idle_read_still_runs_while_a_gesture_slot_is_open(self):
        self.ns["_gesture_slots"][id(self.dev)] = {0: (5, 5, 0)}
        self.assertEqual(self.read(None), ((0, 0), "released"))

    def test_the_first_read_after_idle_registers_a_press(self):
        e = self.events
        self.cb(None, None, self.data)
        self.assertEqual(self.read(e.Button(e.MOUSEBUTTONDOWN, (30, 40), 1, True, None)), ((30, 40), "pressed"))


class GestureFeedIdleTest(unittest.TestCase):
    """``_gesture_feed`` returns at once with no finger down and no open slot."""

    def setUp(self):
        self.calls = []
        lv = types.SimpleNamespace(point_t=_Point, INDEV_STATE=types.SimpleNamespace(PRESSED=1, RELEASED=0))
        self.ns = {
            "lv": lv, "_GESTURE_UPDATE": True, "_gesture_touches": None, "_gesture_slots": {},
            "_MAX_GESTURE_TOUCHES": 2, "_gesture_tick_ms": lambda: 0,
            "_gesture_track_slots": lambda key, pts, now: self.calls.append("track") or ({}, {}),
            "_gesture_recognizers_update": lambda *a: self.calls.append("update"),
            "_gesture_recognizers_set_data": lambda *a: self.calls.append("set"),
        }
        for name in ("_touch_state_for", "_gesture_feed"):
            exec(compile(_function_source(name), str(DISPLAY_DRIVER), "exec"), self.ns)
        self.lv_touch = types.SimpleNamespace(points=())
        lv.indev_touch_data_t = lambda n: [types.SimpleNamespace() for _ in range(n)]

    def test_idle_returns_without_feeding_lvgl(self):
        self.ns["_gesture_feed"](None, types.SimpleNamespace(), self.lv_touch)
        self.assertEqual(self.calls, [])

    def test_a_finger_lifted_mid_swipe_still_ends_the_gesture(self):
        dev = self.lv_touch
        self.ns["_touch_state_for"](dev)["pressed"] = False
        self.ns["_gesture_slots"][id(dev)] = {0: (90, 10, 0)}
        self.ns["_gesture_feed"](None, types.SimpleNamespace(), dev)
        self.assertEqual(self.calls, ["track", "update", "set"])
        self.assertEqual(self.ns["_gesture_slots"][id(dev)], {})

    def test_a_press_after_idle_feeds_on_the_first_read(self):
        dev = self.lv_touch
        self.ns["_touch_state_for"](dev).update(pressed=True, x=3, y=4)
        self.ns["_gesture_feed"](None, types.SimpleNamespace(), dev)
        self.assertEqual(self.calls[0], "track")


class KeyTakersTest(unittest.TestCase):
    """``take_keys``: a terminal gets the display's own keys, and LVGL doesn't."""

    def setUp(self):
        import inputevents

        import appdev

        self.events = inputevents
        ns = {"inputevents": inputevents, "lv": types.SimpleNamespace(), "_wheel_navigate_cb": lambda e: None,
              "HOST": appdev.HOST, "POINTER": appdev.POINTER, "ENCODER": appdev.ENCODER,
              "KEYPAD": appdev.KEYPAD, "JOYSTICK": appdev.JOYSTICK,
              "_virtual_peers": {}, "_key_takers": []}
        cls = _exec_class("VirtualDevices", ns)
        for name in ("take_keys", "give_back_keys"):
            exec(compile(_function_source(name), str(DISPLAY_DRIVER), "exec"), ns)
        self.ns = ns
        vd = cls.__new__(cls)
        vd._window_id = None
        vd._vd_keypad = cls.VirtualDevice(vd, appdev.KEYPAD)
        self.vd = vd

    def key(self, down=True):
        e = self.events
        return e.Key(e.KEYDOWN if down else e.KEYUP, "a", ord("a"), 0, 0, None)

    def test_keys_go_to_lvgl_when_nobody_takes_them(self):
        self.vd._route(self.key())
        self.assertEqual(len(self.vd._vd_keypad._fifo), 1)

    def test_a_taker_gets_the_keys_and_lvgl_none(self):
        self.ns["_virtual_peers"][1] = [self.vd]
        got = []
        self.assertTrue(self.ns["take_keys"](got.append))
        self.vd._route(self.key())
        self.vd._route(self.key(down=False))
        self.assertEqual([k.type for k in got], [self.events.KEYDOWN, self.events.KEYUP])
        self.assertEqual(self.vd._vd_keypad._fifo, [])

    def test_given_back_keys_reach_lvgl_again(self):
        self.ns["_virtual_peers"][1] = [self.vd]
        got = []
        take = got.append
        self.ns["take_keys"](take)
        self.ns["give_back_keys"](take)
        self.vd._route(self.key())
        self.assertEqual(got, [])
        self.assertEqual(len(self.vd._vd_keypad._fifo), 1)

    def test_a_display_without_host_input_has_no_keys_to_take(self):
        self.assertFalse(self.ns["take_keys"](lambda e: None))
        self.assertEqual(self.ns["_key_takers"], [])



class KeyChordsTest(unittest.TestCase):
    """``on_key``: a listener hears each key down as a chord, and LVGL still gets it."""

    def setUp(self):
        import inputevents
        import keycodes

        self.events, self.keys = inputevents, keycodes

        class Key:
            def __getattr__(self, name):
                return {"ENTER": 10, "BACKSPACE": 8, "ESC": 27, "DEL": 127, "NEXT": 9, "PREV": 11,
                        "LEFT": 20, "RIGHT": 19, "UP": 17, "DOWN": 18, "HOME": 2, "END": 3}[name]

        lv = types.SimpleNamespace(
            KEY=Key(), INDEV_STATE=types.SimpleNamespace(PRESSED=1, RELEASED=0))
        ns = {"inputevents": inputevents, "keycodes": keycodes, "lv": lv, "_key_listeners": []}
        source = DISPLAY_DRIVER.read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in tree.body:
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "_SHIFT_MAP":
                exec(compile(ast.get_source_segment(source, node), str(DISPLAY_DRIVER), "exec"), ns)
        for name in ("_modifier_bit", "_apply_mods", "_lv_key_from_event", "_make_keypad_cb",
                     "_chord_of", "on_key", "off_key"):
            exec(compile(_function_source(name), str(DISPLAY_DRIVER), "exec"), ns)
        self.ns = ns
        self.heard = []
        ns["on_key"](lambda chord, event: self.heard.append(chord))
        self.cb = ns["_make_keypad_cb"](types.SimpleNamespace())
        self.data = types.SimpleNamespace(state=0, key=0)

    def press(self, key, mod=0, name="", up=False):
        e = self.events
        self.cb(e.Key(e.KEYUP if up else e.KEYDOWN, name, key, mod, 0, None), None, self.data)

    def test_ctrl_m_and_ctrl_h_keep_their_names_though_lvgl_sees_the_plain_letter(self):
        k = self.keys
        self.press(k.K_LCTRL, k.KMOD_LCTRL, "Left Ctrl")
        self.press(k.K_m, k.KMOD_LCTRL, "M")
        self.press(k.K_h, 0, "H")          # a host that sends no flags: the held Ctrl counts
        self.assertEqual(self.heard, ["ctrl+m", "ctrl+h"])
        self.assertEqual(self.data.key, ord("h"))

    def test_a_ctrl_m_with_no_ctrl_events_comes_from_the_flags(self):
        self.press(self.keys.K_m, self.keys.KMOD_CTRL, "M")
        self.assertEqual(self.heard, ["ctrl+m"])

    def test_f9_is_heard_though_lvgl_has_no_key_for_it(self):
        self.press(self.keys.K_F9, 0, "F9")
        self.assertEqual(self.heard, ["f9"])
        self.assertEqual(self.data.state, 0)

    def test_plain_keys_and_shifted_characters(self):
        k = self.keys
        self.press(k.K_RETURN, 0, "Return")
        self.press(k.K_ESCAPE, 0, "Escape")
        self.press(k.K_EQUALS, k.KMOD_LSHIFT, "=")
        self.press(ord("7"), 0, "7")
        self.assertEqual(self.heard, ["enter", "escape", "+", "7"])

    def test_lvgl_still_gets_the_key(self):
        self.press(self.keys.K_RETURN, 0, "Return")
        self.assertEqual((self.data.state, self.data.key), (1, 10))

    def test_releases_and_a_bare_modifier_are_not_heard(self):
        k = self.keys
        self.press(k.K_LCTRL, k.KMOD_LCTRL, "Left Ctrl")
        self.press(k.K_m, k.KMOD_LCTRL, "M", up=True)
        self.assertEqual(self.heard, [])

    def test_off_key_stops_it(self):
        listener = self.ns["_key_listeners"][0]
        self.ns["off_key"](listener)
        self.press(self.keys.K_F9, 0, "F9")
        self.assertEqual(self.heard, [])


class _Obj:
    """The slice of an LVGL object the wheel's scroll looks at."""

    def __init__(self, over=0, children=(), label=False, hidden=False):
        self.over = over
        self.children = list(children)
        self.label = label
        self.hidden = hidden
        self.scrolled = []

    def has_flag(self, flag):
        return {"hidden": self.hidden, "scrollable": True}[flag]

    def get_scroll_dir(self):
        return 12

    def check_type(self, cls):
        return self.label

    def get_scroll_top(self):
        return 0

    def get_scroll_bottom(self):
        return self.over

    def get_child_count(self):
        return len(self.children)

    def get_child(self, i):
        return self.children[i]

    def scroll_by_bounded(self, dx, dy, anim):
        self.scrolled.append(dy)


class _Group:
    def __init__(self, count):
        self.count = count

    def get_obj_count(self):
        return self.count


class _Indev:
    def __init__(self, count):
        self.group = _Group(count)

    def get_group(self):
        return self.group


class EncoderTest(unittest.TestCase):
    """A board's knob and a computer's wheel reach LVGL as one encoder."""

    def setUp(self):
        import inputevents

        self.events = inputevents
        self.page = _Obj(over=500)
        self.screen = _Obj(children=[_Obj(over=0, label=True), self.page])
        lv = types.SimpleNamespace(
            INDEV_STATE=types.SimpleNamespace(PRESSED="pressed", RELEASED="released"),
            obj=types.SimpleNamespace(FLAG=types.SimpleNamespace(HIDDEN="hidden", SCROLLABLE="scrollable")),
            DIR=types.SimpleNamespace(VER=12), label_class=None,
            screen_active=lambda: self.screen)
        ns = {"inputevents": inputevents, "lv": lv, "_wheel_adjust_accum": 0.0, "_wheel_adjust_axis": "v",
              "_wheel_adjust_sign": 1, "_wheel_navigate_sign": 1, "_wheel_navigates": False,
              "_WHEEL_EPSILON": 1e-3, "WHEEL_SCROLL_PX": 40, "_encoder_pressed": {}}
        for name in ("_wheel_axes", "_wheel_split", "_encoder_cb", "_host_encoder_cb", "_encoder_reader",
                     "_nothing_to_focus", "_scroll_target", "_scroll_screen"):
            exec(compile(_function_source(name), str(DISPLAY_DRIVER), "exec"), ns)
        self.ns = ns

    def read(self, event, indev, host=False):
        data = types.SimpleNamespace(enc_diff=0, state=None)
        (self.ns["_host_encoder_cb"] if host else self.ns["_encoder_cb"])(event, indev, data)
        return data

    def turn(self, steps):
        e = self.events
        return e.Wheel(e.MOUSEWHEEL, False, 0, steps, 0, steps, False, None)

    def test_a_knob_press_is_the_encoder_button_whatever_its_number(self):
        e = self.events
        knob = _Indev(3)
        self.assertEqual(self.read(e.Button(e.MOUSEBUTTONDOWN, (0, 0), 2, False, None), knob).state, "pressed")
        self.assertEqual(self.read(None, knob).state, "pressed", "held between reads")
        self.assertEqual(self.read(e.Button(e.MOUSEBUTTONUP, (0, 0), 2, False, None), knob).state, "released")
        self.assertEqual(self.read(None, knob).state, "released")

    def test_a_held_knob_stays_held_though_each_read_has_a_new_input(self):
        # The LVGL binding wraps the same input afresh for every read.
        e = self.events
        knob = object()
        for host in (False, True):
            cb = self.ns["_encoder_reader"](knob, host)

            def read(event):
                data = types.SimpleNamespace(enc_diff=0, state=None)
                cb(event, _Indev(3), data)
                return data.state

            self.assertEqual(read(e.Button(e.MOUSEBUTTONDOWN, (0, 0), 2, False, None)), "pressed")
            self.assertEqual(read(None), "pressed", "held between reads")
            self.assertEqual(read(None), "pressed", "and on")
            self.assertEqual(read(e.Button(e.MOUSEBUTTONUP, (0, 0), 2, False, None)), "released")
            self.assertEqual(read(None), "released")

    def test_a_turn_moves_focus_when_there_is_something_to_focus(self):
        data = self.read(self.turn(1), _Indev(3))
        self.assertEqual(data.enc_diff, 1)
        self.assertEqual(self.page.scrolled, [])

    def test_with_nothing_to_focus_a_knob_scrolls_on_down_the_page(self):
        data = self.read(self.turn(2), _Indev(0))
        self.assertEqual(data.enc_diff, 0)
        self.assertEqual(self.page.scrolled, [-80])

    def test_with_nothing_to_focus_a_wheel_scrolls_as_wheels_do(self):
        e = self.events
        down = e.Wheel(e.MOUSEWHEEL, False, 0, -1, 0.0, -1.0, False, None)
        self.read(down, _Indev(0), host=True)
        self.assertEqual(self.page.scrolled, [-40], "a notch toward you shows what's below")

    def test_with_nothing_to_scroll_a_turn_is_left_alone(self):
        self.page.over = 0
        data = self.read(self.turn(1), _Indev(0))
        self.assertEqual(data.enc_diff, 1)

    def test_the_wheel_click_goes_to_the_encoder(self):
        import appdev

        e = self.events
        ns = {"inputevents": e, "lv": types.SimpleNamespace(), "_wheel_navigate_cb": lambda ev: None,
              "HOST": appdev.HOST, "POINTER": appdev.POINTER, "ENCODER": appdev.ENCODER,
              "KEYPAD": appdev.KEYPAD, "JOYSTICK": appdev.JOYSTICK}
        cls = _exec_class("VirtualDevices", ns)
        vd = cls.__new__(cls)
        vd._window_id = None
        vd._vd_pointer = cls.VirtualDevice(vd, "pointer")
        vd._vd_encoder = cls.VirtualDevice(vd, "encoder")
        middle = e.Button(e.MOUSEBUTTONDOWN, (5, 5), 2, False, None)
        left = e.Button(e.MOUSEBUTTONDOWN, (5, 5), 1, False, None)
        vd._route(middle)
        vd._route(left)
        self.assertEqual(vd._vd_encoder._fifo, [middle])

if __name__ == "__main__":
    unittest.main()
