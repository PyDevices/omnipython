# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""``lib/canio.py`` against a fake ``machine.CAN`` on a fake clock.

The fake takes its return shapes from ``extmod/machine_can.c``: ``recv()``
gives ``[id, memoryview, flags, errors]`` and ``send()`` a buffer index or None.
Its filter ignores the remote flag, as the ESP32's does, so the tests that
match a remote frame by id prove the software matching.
"""

import importlib
import sys
import types
import unittest
from unittest import mock

import _env  # noqa: F401
from fake_can import FakeCAN, clock, sleep_ms, ticks_diff, ticks_ms


def _load():
    machine = types.ModuleType("machine")
    machine.CAN = FakeCAN
    fake_time = types.ModuleType("time")
    fake_time.sleep_ms = sleep_ms
    fake_time.ticks_ms = ticks_ms
    fake_time.ticks_diff = ticks_diff
    real_time = sys.modules["time"]
    sys.modules["machine"] = machine
    sys.modules["time"] = fake_time
    try:
        sys.modules.pop("canio", None)
        return importlib.import_module("canio")
    finally:
        sys.modules["time"] = real_time


class CanioCase(unittest.TestCase):
    def setUp(self):
        clock[0] = 0
        FakeCAN.instances = []
        FakeCAN.controllers = {}
        FakeCAN.unsupported_modes = ()
        self.canio = _load()
        patcher = mock.patch.object(sys, "platform", "esp32")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(lambda: [sys.modules.pop(name, None) for name in ("canio", "machine")])

    def open(self, **kwargs):
        kwargs.setdefault("loopback", True)
        can = self.canio.CAN(20, 19, **kwargs)
        self.addCleanup(can.deinit)
        return can, FakeCAN.instances[-1]


class MessageTests(CanioCase):
    def test_a_message_keeps_its_id_data_and_format(self):
        message = self.canio.Message(0x123, b"abc")
        self.assertEqual((message.id, message.data, message.extended), (0x123, b"abc", False))
        self.assertTrue(self.canio.Message(0x1ABCDEF, b"", extended=True).extended)

    def test_data_is_copied_from_any_buffer(self):
        buffer = bytearray(b"ab")
        message = self.canio.Message(1, buffer)
        buffer[0] = 0
        self.assertEqual(message.data, b"ab")
        self.assertEqual(self.canio.Message(1, memoryview(b"xyz")).data, b"xyz")

    def test_more_than_eight_bytes_is_refused(self):
        with self.assertRaises(ValueError):
            self.canio.Message(1, bytes(9))
        message = self.canio.Message(1, bytes(8))
        with self.assertRaises(ValueError):
            message.data = bytes(9)
        message.data = b"hi"
        self.assertEqual(message.data, b"hi")

    def test_data_that_is_not_a_buffer_is_refused(self):
        with self.assertRaises(TypeError):
            self.canio.Message(1, 5)

    def test_a_remote_request_holds_a_length_up_to_eight(self):
        rtr = self.canio.RemoteTransmissionRequest(0x10, 8, extended=True)
        self.assertEqual((rtr.id, rtr.length, rtr.extended), (0x10, 8, True))
        for length in (-1, 9):
            with self.assertRaises(ValueError):
                self.canio.RemoteTransmissionRequest(0x10, length)
        with self.assertRaises(ValueError):
            rtr.length = 9


class MatchTests(CanioCase):
    def test_the_mask_defaults_to_every_bit_of_the_id(self):
        self.assertEqual(self.canio.Match(0x123).mask, 0x7FF)
        self.assertEqual(self.canio.Match(0x123, extended=True).mask, 0x1FFFFFFF)

    def test_an_id_or_mask_past_its_format_is_refused(self):
        with self.assertRaises(ValueError):
            self.canio.Match(0x800)
        with self.assertRaises(ValueError):
            self.canio.Match(0x100, mask=0x800)
        self.assertEqual(self.canio.Match(0x800, extended=True).id, 0x800)

    def test_a_match_cannot_be_changed(self):
        match = self.canio.Match(0x100, 0x700)
        for name in ("id", "mask", "extended"):
            with self.assertRaises(AttributeError):
                setattr(match, name, 1)


class ConstructionTests(CanioCase):
    def test_esp32_hands_the_pins_to_the_controller(self):
        _, fake = self.open(baudrate=500_000)
        self.assertEqual(fake.can_id, 1)
        self.assertEqual(fake.kwargs, {"bitrate": 500_000, "mode": FakeCAN.MODE_LOOPBACK, "tx": 20, "rx": 19})

    def test_the_controller_number_can_be_chosen(self):
        _, fake = self.open(controller=2)
        self.assertEqual(fake.can_id, 2)

    def test_esp32_needs_both_pins_as_numbers(self):
        for tx, rx in ((None, None), (20, None), ("20", 19)):
            with self.subTest(tx=tx, rx=rx), self.assertRaises(ValueError):
                self.canio.CAN(tx, rx)
        self.assertEqual(FakeCAN.instances, [])

    def test_a_port_with_fixed_pins_takes_none_and_passes_none_on(self):
        with mock.patch.object(sys, "platform", "stm32"):
            can = self.canio.CAN(None, None, baudrate=125_000)
            self.addCleanup(can.deinit)
            self.assertEqual(FakeCAN.instances[-1].kwargs, {"bitrate": 125_000, "mode": FakeCAN.MODE_NORMAL})
            with self.assertRaises(ValueError):
                self.canio.CAN(4, None)

    def test_the_modes(self):
        for loopback, silent, mode in (
            (False, False, FakeCAN.MODE_NORMAL),
            (True, False, FakeCAN.MODE_LOOPBACK),
            (False, True, FakeCAN.MODE_SILENT),
            (True, True, FakeCAN.MODE_SILENT_LOOPBACK),
        ):
            with self.subTest(loopback=loopback, silent=silent):
                can, fake = self.open(loopback=loopback, silent=silent)
                self.assertEqual(fake.kwargs["mode"], mode)
                self.assertEqual((can.loopback, can.silent), (loopback, silent))
                can.deinit()

    def test_a_mode_the_controller_lacks_fails_loudly(self):
        FakeCAN.unsupported_modes = (FakeCAN.MODE_SILENT_LOOPBACK,)
        with self.assertRaises(ValueError):
            self.canio.CAN(20, 19, loopback=True, silent=True)

    def test_the_defaults_are_circuitpythons(self):
        can = self.canio.CAN(20, 19)
        self.addCleanup(can.deinit)
        self.assertEqual((can.baudrate, can.loopback, can.silent, can.auto_restart), (250000, False, False, False))

    def test_nothing_is_received_before_a_listener_asks(self):
        _, fake = self.open()
        self.assertEqual(fake.filters, [])


class SendTests(CanioCase):
    def test_a_message_goes_out_with_its_id_data_and_extended_flag(self):
        can, fake = self.open()
        can.send(self.canio.Message(0x123, b"\x01\x02"))
        can.send(self.canio.Message(0x1ABCDEF, b"", extended=True))
        self.assertEqual(fake.sent, [(0x123, b"\x01\x02", 0), (0x1ABCDEF, b"", FakeCAN.FLAG_EXT_ID)])

    def test_a_remote_request_goes_out_as_an_rtr_of_that_length(self):
        can, fake = self.open()
        can.send(self.canio.RemoteTransmissionRequest(0x55, 3))
        self.assertEqual(fake.sent, [(0x55, bytes(3), FakeCAN.FLAG_RTR)])

    def test_anything_else_is_refused(self):
        can, _ = self.open()
        with self.assertRaises(TypeError):
            can.send(b"abc")

    def test_an_id_too_big_for_its_kind_is_refused_not_cut_short(self):
        can, fake = self.open()
        for message in (
            self.canio.Message(0x800, b""),
            self.canio.Message(-1, b""),
            self.canio.Message(0x20000000, b"", extended=True),
            self.canio.RemoteTransmissionRequest(0x800, 1),
        ):
            with self.assertRaises(ValueError):
                can.send(message)
        self.assertEqual(fake.sent, [])
        can.send(self.canio.Message(0x800, b"", extended=True))

    def test_a_full_queue_is_a_runtime_error(self):
        can, fake = self.open()
        fake.queue_full = True
        with self.assertRaises(RuntimeError):
            can.send(self.canio.Message(1, b""))

    def test_a_bus_off_controller_is_a_runtime_error(self):
        can, fake = self.open()
        fake.bus_state = FakeCAN.STATE_BUS_OFF
        with self.assertRaises(RuntimeError):
            can.send(self.canio.Message(1, b""))
        self.assertEqual(fake.restarts, 0)

    def test_auto_restart_brings_the_bus_back_before_sending(self):
        can, fake = self.open(auto_restart=True)
        fake.bus_state = FakeCAN.STATE_BUS_OFF
        can.send(self.canio.Message(1, b"x"))
        self.assertEqual((fake.restarts, len(fake.sent)), (1, 1))

    def test_an_id_the_controller_refuses_raises_its_error(self):
        can, fake = self.open()
        with mock.patch.object(fake, "send", side_effect=ValueError("invalid id")):
            with self.assertRaises(ValueError):
                can.send(self.canio.Message(0x800, b""))


class ListenerTests(CanioCase):
    def test_what_is_sent_in_loopback_comes_back(self):
        can, _ = self.open()
        with can.listen(timeout=1) as listener:
            can.send(self.canio.Message(0x123, b"hello"))
            message = listener.receive()
        self.assertIsInstance(message, self.canio.Message)
        self.assertEqual((message.id, message.data, message.extended), (0x123, b"hello", False))

    def test_an_extended_frame_arrives_extended(self):
        can, _ = self.open()
        listener = can.listen(timeout=1)
        can.send(self.canio.Message(0x1ABCDEF, b"z", extended=True))
        message = listener.receive()
        self.assertEqual((message.id, message.extended), (0x1ABCDEF, True))

    def test_a_remote_request_arrives_as_one_with_its_length(self):
        can, _ = self.open()
        listener = can.listen(timeout=1)
        can.send(self.canio.RemoteTransmissionRequest(0x40, 5))
        message = listener.receive()
        self.assertIsInstance(message, self.canio.RemoteTransmissionRequest)
        self.assertEqual((message.id, message.length), (0x40, 5))

    def test_receive_returns_none_after_the_timeout(self):
        can, _ = self.open()
        listener = can.listen(timeout=0.5)
        self.assertIsNone(listener.receive())
        self.assertGreaterEqual(clock[0], 500)
        self.assertLess(clock[0], 520)

    def test_the_timeout_rounds_up_to_a_millisecond_and_can_change(self):
        can, _ = self.open()
        listener = can.listen(timeout=0.0004)
        self.assertEqual(listener.timeout, 0.001)
        listener.timeout = 2
        self.assertEqual(listener.timeout, 2)

    def test_the_default_timeout_is_ten_seconds(self):
        can, _ = self.open()
        self.assertEqual(can.listen().timeout, 10)

    def test_a_frame_that_arrives_while_waiting_is_returned(self):
        can, fake = self.open()
        listener = can.listen(timeout=1)
        real_sleep = sleep_ms

        def sleep_then_arrive(ms):
            real_sleep(ms)
            if clock[0] == 5:
                fake.inject(0x77, b"late")

        with mock.patch.object(self.canio, "sleep_ms", sleep_then_arrive):
            message = listener.receive()
        self.assertEqual((message.id, message.data), (0x77, b"late"))

    def test_in_waiting_is_zero_or_one_and_receive_still_returns_the_frame(self):
        can, fake = self.open()
        listener = can.listen(timeout=1)
        self.assertEqual(listener.in_waiting(), 0)
        fake.inject(1, b"a")
        fake.inject(2, b"b")
        self.assertEqual(listener.in_waiting(), 1)
        self.assertEqual(listener.receive().id, 1)
        self.assertEqual(listener.receive().id, 2)

    def test_iterating_yields_frames_until_the_timeout(self):
        can, fake = self.open()
        listener = can.listen(timeout=0.1)
        for can_id in (1, 2, 3):
            fake.inject(can_id, b"")
        self.assertEqual([message.id for message in listener], [1, 2, 3])

    def test_matches_pick_standard_from_extended_with_the_same_id(self):
        can, fake = self.open()
        listener = can.listen([self.canio.Match(0x123)], timeout=0.05)
        # The fake controller's filter is a superset here; the listener has the last say.
        fake.filters = None
        fake.inject(0x123, b"s")
        fake.inject(0x123, b"e", FakeCAN.FLAG_EXT_ID)
        self.assertEqual([m.data for m in listener], [b"s"])

    def test_a_mask_matches_a_range_of_ids(self):
        can, fake = self.open()
        listener = can.listen([self.canio.Match(0x300, 0x700)], timeout=0.05)
        for can_id in (0x2FF, 0x300, 0x3FF, 0x400):
            fake.inject(can_id, b"")
        self.assertEqual([m.id for m in listener], [0x300, 0x3FF])

    def test_any_one_of_several_matches_will_do(self):
        can, fake = self.open()
        listener = can.listen(
            [self.canio.Match(0x10), self.canio.Match(0x20), self.canio.Match(0x1000, extended=True)], timeout=0.05
        )
        for can_id, flags in ((0x10, 0), (0x15, 0), (0x20, 0), (0x1000, FakeCAN.FLAG_EXT_ID), (0x1000, 0)):
            fake.inject(can_id, b"", flags)
        self.assertEqual([(m.id, m.extended) for m in listener], [(0x10, False), (0x20, False), (0x1000, True)])

    def test_a_remote_request_is_matched_by_id_though_the_filter_ignores_the_flag(self):
        can, fake = self.open()
        listener = can.listen([self.canio.Match(0x40)], timeout=0.05)
        fake.inject(0x40, bytes(2), FakeCAN.FLAG_RTR)
        fake.inject(0x41, bytes(2), FakeCAN.FLAG_RTR)
        frames = list(listener)
        self.assertEqual([(m.id, type(m).__name__) for m in frames], [(0x40, "RemoteTransmissionRequest")])

    def test_a_short_list_is_also_given_to_the_controller(self):
        can, fake = self.open()
        can.listen([self.canio.Match(0x100, 0x700), self.canio.Match(0x1234, extended=True)])
        self.assertEqual(fake.filters, [(0x100, 0x700, 0), (0x1234, 0x1FFFFFFF, FakeCAN.FLAG_EXT_ID)])

    def test_a_list_longer_than_the_controller_takes_is_matched_in_software(self):
        can, fake = self.open()
        matches = [self.canio.Match(0x100 + n) for n in range(FakeCAN.FILTERS_MAX + 2)]
        listener = can.listen(matches, timeout=0.05)
        self.assertIsNone(fake.filters)
        for can_id in (0x100, 0x105, 0x106, 0x200):
            fake.inject(can_id, b"")
        self.assertEqual([m.id for m in listener], [0x100, 0x105])

    def test_no_matches_accepts_every_frame(self):
        can, fake = self.open()
        for matches in (None, []):
            listener = can.listen(matches, timeout=0.05)
            self.assertIsNone(fake.filters)
            fake.inject(0x7FF, b"")
            fake.inject(0x1FFFFFFF, b"", FakeCAN.FLAG_EXT_ID)
            self.assertEqual(len(list(listener)), 2)
            listener.deinit()

    def test_a_match_list_must_hold_matches(self):
        can, _ = self.open()
        with self.assertRaises(TypeError):
            can.listen([0x123])
        self.assertIsInstance(can.listen(), self.canio.Listener)

    def test_one_listener_at_a_time(self):
        can, fake = self.open()
        first = can.listen()
        with self.assertRaises(ValueError):
            can.listen()
        first.deinit()
        self.assertEqual(fake.filters, [])
        can.listen().deinit()

    def test_closing_a_listener_on_a_bus_off_controller_succeeds(self):
        can, fake = self.open()
        listener = can.listen([self.canio.Match(0x10)])
        fake.bus_state = FakeCAN.STATE_BUS_OFF
        listener.deinit()
        fake.bus_state = FakeCAN.STATE_ACTIVE
        self.assertEqual(fake.filters, [(0x10, 0x7FF, 0)])
        fake.bus_state = FakeCAN.STATE_BUS_OFF
        can.restart()
        self.assertEqual(fake.filters, [])

    def test_a_restart_keeps_the_filters_of_a_listener_opened_after_a_bus_off_close(self):
        can, fake = self.open()
        first = can.listen([self.canio.Match(0x10)])
        fake.bus_state = FakeCAN.STATE_BUS_OFF
        first.deinit()
        fake.bus_state = FakeCAN.STATE_ACTIVE
        can.listen([self.canio.Match(0x20)])
        fake.bus_state = FakeCAN.STATE_BUS_OFF
        can.restart()
        self.assertEqual(fake.filters, [(0x20, 0x7FF, 0)])

    def test_the_context_managers_close_on_a_bus_off_controller_and_keep_the_error(self):
        with self.assertRaises(RuntimeError):
            with self.open()[0] as can:
                with can.listen() as listener:
                    can._controller.bus_state = FakeCAN.STATE_BUS_OFF
                    raise RuntimeError("the real failure")
        self.assertTrue(FakeCAN.instances[-1].deinited)

    def test_the_context_managers_close_a_stopped_controller_and_keep_the_error(self):
        for listens in (False, True):
            with self.subTest(listens=listens):
                with self.assertRaisesRegex(RuntimeError, "the real failure"):
                    with self.open()[0] as can:
                        listener = can.listen()
                        can._controller.bus_state = FakeCAN.STATE_STOPPED
                        if listens:
                            with listener:
                                raise RuntimeError("the real failure")
                        raise RuntimeError("the real failure")
                self.assertTrue(FakeCAN.instances[-1].deinited)

    def test_a_filter_error_on_a_live_controller_still_raises(self):
        can, fake = self.open()
        listener = can.listen()
        fake.set_filters = lambda filters: (_ for _ in ()).throw(OSError(5, "EIO"))
        with self.assertRaises(OSError):
            listener.deinit()

    def test_a_deinitialised_listener_cannot_be_used(self):
        can, _ = self.open()
        listener = can.listen()
        listener.deinit()
        listener.deinit()
        for call in (listener.receive, listener.in_waiting, listener.__enter__):
            with self.assertRaises(ValueError):
                call()

    def test_the_listener_stops_with_its_can(self):
        can, fake = self.open()
        listener = can.listen()
        can.deinit()
        with self.assertRaises(ValueError):
            listener.receive()
        self.assertTrue(fake.deinited)


class CanTests(CanioCase):
    def test_a_controller_that_is_open_cannot_be_opened_again(self):
        first, fake = self.open(baudrate=500000)
        with self.assertRaises(ValueError):
            self.canio.CAN(6, 6, baudrate=125000)
        self.assertEqual(fake.kwargs["bitrate"], 500000)
        first.send(self.canio.Message(0x10, b"a"))
        self.canio.CAN(6, 6, controller=2).deinit()
        first.deinit()
        second, _ = self.open(baudrate=125000)
        first.deinit()
        with self.assertRaises(ValueError):
            self.canio.CAN(6, 6)
        second.send(self.canio.Message(0x10, b"a"))

    def test_a_failed_open_frees_the_controller(self):
        FakeCAN.unsupported_modes = (FakeCAN.MODE_LOOPBACK,)
        with self.assertRaises(ValueError):
            self.open()
        FakeCAN.unsupported_modes = ()
        with mock.patch.object(FakeCAN, "set_filters", side_effect=OSError(5, "EIO")):
            with self.assertRaises(OSError):
                self.open()
        self.assertTrue(FakeCAN.instances[-1].deinited)
        self.open()

    def test_the_state_names_the_buses_state(self):
        can, fake = self.open()
        for number, name in (
            (FakeCAN.STATE_ACTIVE, "ERROR_ACTIVE"),
            (FakeCAN.STATE_WARNING, "ERROR_WARNING"),
            (FakeCAN.STATE_PASSIVE, "ERROR_PASSIVE"),
            (FakeCAN.STATE_BUS_OFF, "BUS_OFF"),
        ):
            fake.bus_state = number
            self.assertIs(can.state, getattr(self.canio.BusState, name))
        self.assertEqual(repr(self.canio.BusState.BUS_OFF), "BusState.BUS_OFF")

    def test_a_stopped_controller_has_no_bus_state(self):
        can, fake = self.open()
        fake.bus_state = FakeCAN.STATE_STOPPED
        with self.assertRaises(RuntimeError):
            can.state

    def test_the_error_counts_are_the_first_two_counters(self):
        can, fake = self.open()
        fake.counters = [7, 9, 0, 0, 0, 0, 0, 0]
        self.assertEqual((can.transmit_error_count, can.receive_error_count), (7, 9))

    def test_a_controller_without_counters_says_so(self):
        can, fake = self.open()
        fake.counters = [None] * 8
        with self.assertRaises(NotImplementedError):
            can.transmit_error_count

    def test_restart_acts_only_when_the_bus_is_off(self):
        can, fake = self.open()
        can.restart()
        self.assertEqual(fake.restarts, 0)
        fake.bus_state = FakeCAN.STATE_BUS_OFF
        can.restart()
        self.assertEqual(fake.restarts, 1)

    def test_turning_auto_restart_on_restarts_a_bus_that_is_off(self):
        can, fake = self.open()
        fake.bus_state = FakeCAN.STATE_BUS_OFF
        can.auto_restart = True
        self.assertEqual((can.auto_restart, fake.restarts), (True, 1))

    def test_a_deinitialised_can_cannot_be_used(self):
        can, fake = self.open()
        with can:
            pass
        self.assertTrue(fake.deinited)
        can.deinit()
        for call in (
            lambda: can.baudrate,
            lambda: can.state,
            lambda: can.send(self.canio.Message(1, b"")),
            can.listen,
            can.restart,
        ):
            with self.assertRaises(ValueError):
                call()


class CircuitPythonTests(unittest.TestCase):
    def test_the_file_refuses_to_shadow_the_native_module(self):
        machine = types.ModuleType("machine")
        machine.CAN = FakeCAN
        sys.modules["machine"] = machine
        sys.modules.pop("canio", None)
        try:
            with mock.patch.object(sys, "implementation", types.SimpleNamespace(name="circuitpython", cache_tag=None)):
                with self.assertRaises(ImportError):
                    importlib.import_module("canio")
        finally:
            sys.modules.pop("machine", None)
            sys.modules.pop("canio", None)


if __name__ == "__main__":
    unittest.main()
