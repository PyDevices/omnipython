# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""``wifi_manager``: which networks it tries and in what order, setup mode's
way out, and a setup screen that an app switch has deleted.

The radio, the clock and the screen are fakes, so nothing here touches a
network. On a weak link a scan misses a known network about half the time
and a join fails once and then works, so the join order and the two rounds
are what keep a board on its network.
"""

import builtins
import contextlib
import importlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from ipaddress import IPv4Address
from pathlib import Path
from unittest import mock

import _env  # noqa: F401
import _mprun
import wifi_manager as wm
from fake_wlan import FakeWLAN
from fake_wlan import clock as _fake_clock
from fake_wlan import sleep_ms as _fake_sleep_ms
from fake_wlan import ticks_diff as _fake_ticks_diff
from fake_wlan import ticks_ms as _fake_ticks_ms

_clock = [0]


def _toml(**values):
    """Stand in for settings.toml: what ``boarddev.env_get`` answers."""
    return mock.patch.object(wm.boarddev, "_env_raw", lambda name: values.get(name))


def _bare_drive():
    """A board drive with no secrets.py on it, whatever the host has at ``/``."""
    return mock.patch.object(wm.boarddev, "_drive", lambda platform=None: "/no-such-board-drive")


class CredentialsTest(unittest.TestCase):
    """The network comes from settings.toml, through ``boarddev.env_get``."""

    def setUp(self):
        wm._secrets_warned = False
        self.addCleanup(setattr, wm, "_secrets_warned", False)
        drive = _bare_drive()
        drive.start()
        self.addCleanup(drive.stop)

    def test_the_network_comes_from_settings_toml(self):
        with _toml(CIRCUITPY_WIFI_SSID="sample", CIRCUITPY_WIFI_PASSWORD="fake-pass"):
            self.assertEqual(wm._from_settings(), [{"ssid": "sample", "password": "fake-pass"}])

    def test_an_open_network_needs_no_password(self):
        with _toml(CIRCUITPY_WIFI_SSID="open"):
            self.assertEqual(wm._from_settings(), [{"ssid": "open", "password": ""}])

    def test_a_number_is_a_password_too(self):
        with _toml(CIRCUITPY_WIFI_SSID="sample", CIRCUITPY_WIFI_PASSWORD=12345678):
            self.assertEqual(wm._from_settings(), [{"ssid": "sample", "password": "12345678"}])

    def test_no_ssid_means_no_network(self):
        with _toml(CIRCUITPY_WIFI_PASSWORD="fake-pass"):
            self.assertEqual(wm._from_settings(), [])

    def test_settings_toml_beats_a_remembered_password(self):
        stored = [{"ssid": "sample", "password": "old-pass"}, {"ssid": "kept", "password": "pw2"}]
        with _toml(CIRCUITPY_WIFI_SSID="sample", CIRCUITPY_WIFI_PASSWORD="fake-pass"), mock.patch.object(wm, "_load", lambda: list(stored)):
            self.assertEqual(
                wm._known(),
                [{"ssid": "sample", "password": "fake-pass"}, {"ssid": "kept", "password": "pw2"}],
            )

    def test_the_module_argument_is_gone(self):
        with self.assertRaises(TypeError):
            wm.connect(module="secrets")


class SavingLeavesSettingsAloneTest(unittest.TestCase):
    """"Save them on this board?" remembers the network and never writes settings.toml."""

    def test_saving_at_the_repl_remembers_and_leaves_the_file_alone(self):
        for cp in (False, True):
            with self.subTest(circuitpython=cp), tempfile.TemporaryDirectory() as tmp:
                toml = Path(tmp, "settings.toml")
                original = b'# my board\nCIRCUITPY_WIFI_SSID = "other"\nCIRCUITPY_WIFI_PASSWORD = "fake-pass"\n'
                toml.write_bytes(original)
                remembered = []
                answers = iter(["sample", "fake-pass2", "y"])
                radio = mock.Mock()
                radio.ip.return_value = None
                radio.join.side_effect = lambda ssid, password, timeout: None if ssid == "sample" else "not in range"
                supervisor = types.SimpleNamespace(runtime=types.SimpleNamespace(serial_connected=True))
                before = os.getcwd()
                os.chdir(tmp)  # so a stray write of settings.toml or secrets.py would show up here
                try:
                    with (
                        mock.patch.object(wm, "_radio", return_value=radio),
                        mock.patch.object(wm, "_CP", cp),
                        mock.patch.dict(sys.modules, {"supervisor": supervisor}),
                        mock.patch.object(wm, "_remember", lambda ssid, password, hidden=False: remembered.append((ssid, password))),
                        mock.patch("builtins.input", lambda prompt="": next(answers)),
                        _toml(CIRCUITPY_WIFI_SSID="other", CIRCUITPY_WIFI_PASSWORD="fake-pass"),
                        _bare_drive(),
                        contextlib.redirect_stdout(io.StringIO()),
                    ):
                        self.assertTrue(wm.connect_repl())
                finally:
                    os.chdir(before)
                self.assertEqual(remembered, [("sample", "fake-pass2")])
                self.assertEqual(toml.read_bytes(), original)
                self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["settings.toml"])

    def test_a_remembered_network_is_joined_the_next_time_without_asking(self):
        stored = []
        answers = iter(["sample", "fake-pass2", "y"])
        radio = mock.Mock()
        radio.ip.return_value = None
        radio.join.return_value = None

        def ask(prompt=""):
            try:
                return next(answers)
            except StopIteration:
                raise AssertionError("asked again: " + prompt)

        def remember(ssid, password, hidden=False):
            stored.append({"ssid": ssid, "password": password})

        with (
            mock.patch.object(wm, "_radio", return_value=radio),
            mock.patch.object(wm, "_CP", False),
            mock.patch.object(wm, "_remember", remember),
            mock.patch.object(wm, "_load", lambda: list(stored)),
            mock.patch("builtins.input", ask),
            _toml(),
            _bare_drive(),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertTrue(wm.connect_repl())
            self.assertEqual(stored, [{"ssid": "sample", "password": "fake-pass2"}])
            radio.join.reset_mock()
            self.assertTrue(wm.connect_repl(), "offline again: joins the remembered network")
            radio.join.assert_called_once_with("sample", "fake-pass2", wm.JOIN_TIMEOUT_S)


class FakeRadio:
    """``scan()`` returns *seen*; ``join()`` takes its result for each SSID
    from *script* (``None`` joins, a string is the reason it didn't), and
    fails with "network not found" once a script runs out."""

    def __init__(self, seen=None, script=None):
        self.seen = seen
        self.script = {k: list(v) for k, v in (script or {}).items()}
        self.joins = []
        self.scans = 0
        self.address = None
        self.ap = None

    def scan(self):
        self.scans += 1
        if self.seen is None:
            raise OSError("scan failed")
        return dict(self.seen)

    def join(self, ssid, password, timeout):
        self.joins.append(ssid)
        results = self.script.get(ssid) or ["network not found"]
        err = results.pop(0)
        if err is None:
            self.address = "10.0.0.5"
        return err

    def ip(self):
        return self.address

    def mac(self):
        return b"\x00\x11\x22\x33\x44\x55"

    def start_ap(self, ssid, password):
        self.ap = ssid
        return "192.168.4.1"

    def ap_on(self):
        return self.ap is not None

    def stop_ap(self):
        self.ap = None


class FakeUI:
    def __init__(self):
        self.shown = None
        self.statuses = []
        self.closed = False

    def show(self, ap_name, ap_pass, url):
        self.shown = (ap_name, url)

    def status(self, text, ok=False, error=False):
        self.statuses.append(text)

    def close(self):
        self.closed = True


def _net(ssid, hidden=False):
    return {"ssid": ssid, "password": "pw-" + ssid, "hidden": hidden}


class _Patched(unittest.TestCase):
    """Fakes in place of the stores, the clock and the sleep."""

    def setUp(self):
        self._saved = {
            name: getattr(wm, name)
            for name in ("_known", "_load", "_remember", "_sleep_ms", "_ticks_ms", "_ticks_diff", "_make_ui")
        }
        self.known = []
        self.stored = []  # what a join has worked with before
        self.remembered = []
        _clock[0] = 0
        self.sleeps = 0
        self.on_sleep = None
        wm._known = lambda: list(self.known)
        wm._load = lambda: list(self.stored)
        wm._remember = lambda ssid, password, hidden=False: self.remembered.append(ssid)
        wm._ticks_ms = lambda: _clock[0]
        wm._ticks_diff = lambda a, b: a - b
        wm._sleep_ms = self._sleep
        wm._cancelled = False

    def tearDown(self):
        for name, value in self._saved.items():
            setattr(wm, name, value)
        wm._cancelled = False

    def _sleep(self, ms):
        _clock[0] += ms
        self.sleeps += 1
        if self.on_sleep is not None:
            self.on_sleep(self.sleeps)


class FakeSta:
    """An esp32 station: ``status()`` follows *timeline*, a list of
    ``(ms from connect, status)``, and it is connected from *up_at* on."""

    def __init__(self, timeline, up_at=None, on_before=False, lingers_ms=0):
        self.timeline = timeline
        self.up_at = up_at
        self.t0 = None
        # On a network already, whose link still reads as up for
        # *lingers_ms* after disconnect(), as the esp32 port's does.
        self.linked_until = 0 if on_before else None
        self.lingers_ms = lingers_ms

    def disconnect(self):
        if self.linked_until is not None:
            self.linked_until = _clock[0] + self.lingers_ms
        self.t0 = None

    def connect(self, ssid, password):
        self.t0 = _clock[0]

    def isconnected(self):
        if self.linked_until is not None and _clock[0] < self.linked_until:
            return True
        return self.up_at is not None and self.t0 is not None and _clock[0] - self.t0 >= self.up_at

    def ifconfig(self):
        return ("10.0.0.7", "255.255.255.0", "10.0.0.1", "10.0.0.1")

    def status(self):
        now = _clock[0] - self.t0
        return [st for at, st in self.timeline if at <= now][-1]


class FakeNet:
    STAT_WRONG_PASSWORD = 202
    STAT_NO_AP_FOUND = 201


class MPRadioJoinTest(_Patched):
    def _radio(self, sta):
        radio = wm._MPRadio.__new__(wm._MPRadio)
        radio._net = FakeNet
        radio.sta = sta
        return radio

    def test_a_join_that_reports_wrong_password_and_then_connects_is_not_given_up(self):
        # What the DEV-KIT does on its first join after a boot.
        sta = FakeSta([(0, 1001), (7400, 202)], up_at=11300)
        self.assertIsNone(self._radio(sta).join("home", "pw", 20))

    def test_a_wrong_password_that_holds_is_reported(self):
        sta = FakeSta([(0, 1001), (4000, 202)])
        self.assertEqual(self._radio(sta).join("home", "pw", 20), "wrong password")
        self.assertLess(_clock[0], 20000)

    def test_a_wrong_password_seen_late_is_still_wrong_at_the_timeout(self):
        sta = FakeSta([(0, 1001), (15000, 202)])
        self.assertEqual(self._radio(sta).join("home", "pw", 20), "wrong password")

    def test_no_access_point_is_reported(self):
        sta = FakeSta([(0, 1001), (3000, 201)])
        self.assertEqual(self._radio(sta).join("home", "pw", 20), "network not found")

    def test_the_old_link_lingering_after_disconnect_is_not_taken_for_the_new_one(self):
        # Moving from one network to another: the old link still reads as
        # up for a moment, and a wrong password must not pass for a join.
        sta = FakeSta([(0, 1001), (4000, 202)], on_before=True, lingers_ms=300)
        self.assertEqual(self._radio(sta).join("cafe", "wrong", 20), "wrong password")

    def test_a_link_that_never_drops_is_not_waited_on_for_ever(self):
        sta = FakeSta([(0, 1001)], up_at=2000, on_before=True, lingers_ms=10**9)
        self.assertEqual(self._radio(sta).join("cafe", "pw", 20), "previous connection did not disconnect")
        self.assertEqual(_clock[0], wm._LEAVE_MS)
        self.assertIsNone(sta.t0)

    def test_leaving_the_old_link_counts_against_the_join_timeout(self):
        sta = FakeSta([(0, 1001)], on_before=True, lingers_ms=300)
        self.assertEqual(self._radio(sta).join("cafe", "pw", 1), "timed out after 1s")
        self.assertEqual(_clock[0], 1000)

    def test_a_refusal_of_saved_credentials_ends_at_the_timeout(self):
        self.known = self.stored = [_net("home")]
        sta = FakeSta([(0, 1001), (4000, 202)])
        radio = self._radio(sta)
        with mock.patch.object(wm, "_radio", return_value=radio):
            with self.assertRaisesRegex(OSError, "previously worked.*wrong password"):
                wm.join("home", timeout=7)
            self.assertIsNone(wm.ip())
        self.assertEqual(_clock[0], 7000)
        self.assertIsNone(sta.t0)
        self.assertEqual(self.remembered, [])


class ScanSta:
    """An esp32 station that can't scan while it is joining: its scan()
    returns an empty list then, as the port's does."""

    RECORDS = [(b"home", b"", 6, -50, 3, False), (b"cafe", b"", 1, -70, 0, False)]

    def __init__(self, joining=False, linked=False, status_lags=False):
        self.joining = joining
        self.linked = linked
        self.status_lags = status_lags
        self.disconnects = 0

    def status(self):
        return 1010 if self.linked else 1001 if self.joining and not self.status_lags else 1000

    def connect(self, ssid, password):
        self.joining = True

    def isconnected(self):
        return self.linked

    def ifconfig(self):
        return ("10.0.0.7" if self.linked else "0.0.0.0", "255.255.255.0", "10.0.0.1", "10.0.0.1")

    def disconnect(self):
        self.disconnects += 1
        self.joining = self.linked = False

    def scan(self):
        return [] if self.joining else list(self.RECORDS)


class ScanNet(FakeNet):
    STAT_CONNECTING = 1001


class MPRadioScanTest(unittest.TestCase):
    def _radio(self, sta):
        radio = wm._MPRadio.__new__(wm._MPRadio)
        radio._net = ScanNet
        radio.sta = sta
        return radio

    def test_a_join_in_the_background_does_not_hide_the_networks(self):
        sta = ScanSta(joining=True)
        with mock.patch.object(wm, "_radio", return_value=self._radio(sta)):
            self.assertEqual(wm.scan(), {"home": -50, "cafe": -70})
        self.assertEqual(sta.disconnects, 1)

    def test_a_new_background_join_is_stopped_even_before_status_changes(self):
        sta = ScanSta(status_lags=True)
        with mock.patch.object(wm._MPRadio, "_background_join", False, create=True):
            self._radio(sta).start("home", "pw")
            with mock.patch.object(wm, "_radio", return_value=self._radio(sta)):
                self.assertEqual(wm.scan(), {"home": -50, "cafe": -70})
        self.assertEqual(sta.disconnects, 2)

    def test_setup_modes_list_sees_past_a_background_join_too(self):
        sta = ScanSta(joining=True)
        self.assertEqual(self._radio(sta).survey(), {"home": (-50, True), "cafe": (-70, False)})

    def test_a_board_on_a_network_stays_on_it(self):
        sta = ScanSta(linked=True)
        self.assertEqual(len(self._radio(sta).scan()), 2)
        self.assertEqual(sta.disconnects, 0)

    def test_an_idle_station_is_not_disconnected(self):
        sta = ScanSta()
        self.assertEqual(len(self._radio(sta).scan()), 2)
        self.assertEqual(sta.disconnects, 0)


class PublicRadioTest(_Patched):
    def test_an_empty_scan_is_distinct_from_a_refused_scan(self):
        with mock.patch.object(wm, "_radio", return_value=FakeRadio(seen={})):
            self.assertEqual(wm.scan(), {})
        with mock.patch.object(wm, "_radio", return_value=FakeRadio()):
            self.assertIsNone(wm.scan())

    def test_join_uses_the_requested_saved_network_without_a_scan(self):
        strong = _net("strong")
        hidden = _net("hidden", hidden=True)
        self.known = [strong, hidden]
        radio = FakeRadio(seen={"strong": -40}, script={"hidden": [None]})
        with (
            mock.patch.object(wm, "_radio", return_value=radio),
            mock.patch.object(radio, "join", wraps=radio.join) as attempt,
            mock.patch.object(wm, "_remember") as remember,
        ):
            self.assertIsNone(wm.ip())
            self.assertEqual(wm.join("hidden", timeout=3), "10.0.0.5")
            self.assertEqual(wm.ip(), "10.0.0.5")
        attempt.assert_called_once_with("hidden", hidden["password"], 3)
        remember.assert_called_once_with("hidden", hidden["password"], True)
        self.assertEqual(radio.scans, 0)

    def test_a_different_password_never_overwrites_a_saved_network_on_failure(self):
        self.known = self.stored = [_net("home")]
        radio = FakeRadio(script={"home": ["wrong password"]})
        with mock.patch.object(wm, "_radio", return_value=radio):
            with self.assertRaisesRegex(OSError, "^wrong password$"):
                wm.join("home", "new-password")
        self.assertEqual(radio.joins, ["home"])
        self.assertEqual(self.remembered, [])


class JoinKnownTest(_Patched):
    def test_in_range_first_strongest_first_then_the_rest(self):
        self.known = [_net("away"), _net("weak"), _net("strong")]
        radio = FakeRadio(seen={"weak": -78, "strong": -50, "other": -40})
        self.assertIsNone(wm._join_known(radio, 5))
        self.assertEqual(radio.joins, ["strong", "weak", "away"] * 2)

    def test_a_join_that_fails_once_works_in_the_second_round(self):
        self.known = [_net("home")]
        radio = FakeRadio(seen={"home": -78}, script={"home": ["wrong password", None]})
        self.assertEqual(wm._join_known(radio, 5), "10.0.0.5")
        self.assertEqual(radio.joins, ["home", "home"])
        self.assertEqual(self.remembered, ["home"])

    def test_a_network_the_scan_missed_is_still_tried(self):
        self.known = [_net("home")]
        radio = FakeRadio(seen={"neighbour": -60}, script={"home": [None]})
        self.assertEqual(wm._join_known(radio, 5), "10.0.0.5")
        self.assertEqual(radio.joins, ["home"])

    def test_a_failed_scan_tries_every_known_network(self):
        self.known = [_net("a"), _net("b")]
        radio = FakeRadio(seen=None, script={"b": [None]})
        self.assertEqual(wm._join_known(radio, 5), "10.0.0.5")
        self.assertEqual(radio.joins, ["a", "b"])

    def test_one_known_network_is_joined_without_a_scan(self):
        self.known = [_net("home")]
        radio = FakeRadio(seen={"home": -50}, script={"home": [None]})
        self.assertEqual(wm._join_known(radio, 5), "10.0.0.5")
        self.assertEqual(radio.scans, 0)
        self.assertEqual(radio.joins, ["home"])

    def test_one_known_network_out_of_range_is_tried_twice_without_a_scan(self):
        self.known = [_net("home")]
        radio = FakeRadio(seen={})
        self.assertIsNone(wm._join_known(radio, 5))
        self.assertEqual(radio.scans, 0)
        self.assertEqual(radio.joins, ["home", "home"])

    def test_several_known_networks_are_scanned_for(self):
        self.known = [_net("a"), _net("b")]
        radio = FakeRadio(seen={"b": -50}, script={"b": [None]})
        self.assertEqual(wm._join_known(radio, 5), "10.0.0.5")
        self.assertEqual(radio.scans, 1)
        self.assertEqual(radio.joins, ["b"])

    def test_nothing_known_tries_nothing(self):
        radio = FakeRadio(seen={"home": -50})
        self.assertIsNone(wm._join_known(radio, 5))
        self.assertEqual(radio.joins, [])


class RefusedTest(_Patched):
    """An access point that turns away a password it has taken before: after
    a reset that sent no deauthentication it can, for minutes."""

    def test_a_password_that_worked_before_is_tried_again_after_a_wait(self):
        self.known = self.stored = [_net("home")]
        radio = FakeRadio(seen={}, script={"home": ["wrong password"] * 3 + [None]})
        self.assertEqual(wm._join_known(radio, 5), "10.0.0.5")
        self.assertEqual(radio.joins, ["home"] * 4)
        self.assertGreaterEqual(_clock[0], wm._RETRY_FIRST_S * 1000)

    def test_the_other_known_networks_are_tried_in_each_retry(self):
        self.known = self.stored = [_net("extender"), _net("router")]
        radio = FakeRadio(
            seen={"extender": -40, "router": -60},
            script={"extender": ["wrong password"] * 3, "router": ["wrong password"] * 2 + [None]},
        )
        self.assertEqual(wm._join_known(radio, 5), "10.0.0.5")
        self.assertEqual(radio.joins, ["extender", "router"] * 3)
        self.assertEqual(self.remembered, ["router"])

    def test_it_gives_up_after_the_retry_time_and_says_so(self):
        self.known = self.stored = [_net("home")]
        radio = FakeRadio(seen={}, script={"home": ["wrong password"] * 50})
        with mock.patch("builtins.print") as out:
            self.assertIsNone(wm._join_known(radio, 5))
        self.assertLessEqual(_clock[0], wm.REFUSED_RETRY_S * 1000)
        self.assertGreater(len(radio.joins), 2)
        said = " ".join(str(a) for c in out.call_args_list for a in c.args)
        self.assertIn("still turned this board away", said)

    def test_a_password_that_never_worked_is_not_retried(self):
        self.known = [_net("home")]
        self.stored = [{"ssid": "home", "password": "old"}]
        radio = FakeRadio(seen={}, script={"home": ["wrong password"] * 5})
        self.assertIsNone(wm._join_known(radio, 5))
        self.assertEqual(radio.joins, ["home", "home"])
        self.assertEqual(_clock[0], 0)

    def test_a_network_that_isnt_there_is_not_waited_for(self):
        self.known = self.stored = [_net("home")]
        radio = FakeRadio(seen={})
        self.assertIsNone(wm._join_known(radio, 5))
        self.assertEqual(radio.joins, ["home", "home"])
        self.assertEqual(_clock[0], 0)

    def test_setup_modes_rescan_does_not_wait(self):
        self.known = self.stored = [_net("home")]
        radio = FakeRadio(seen={}, script={"home": ["wrong password"] * 5})
        self.assertIsNone(wm._join_known(radio, 5, retry_s=0))
        self.assertEqual(radio.joins, ["home", "home"])


class SlowRadio(FakeRadio):
    """Every join takes its whole timeout, as a refused one does on esp32,
    and ``start`` records a join left running in the background."""

    def __init__(self, *args, **kwargs):
        FakeRadio.__init__(self, *args, **kwargs)
        self.timeouts = []
        self.started = []

    def join(self, ssid, password, timeout):
        self.timeouts.append(timeout)
        _clock[0] += timeout * 1000
        return FakeRadio.join(self, ssid, password, timeout)

    def start(self, ssid, password):
        self.started.append(ssid)


class DeadlineTest(_Patched):
    """``deadline_s`` bounds the whole join, so ``boot.py`` reaches ``main.py``
    while an access point refuses the board."""

    def test_a_refusing_network_is_given_up_at_the_deadline(self):
        self.known = self.stored = [_net("extender"), _net("router")]
        radio = SlowRadio(seen={"extender": -40, "router": -60}, script={"extender": ["wrong password"] * 50, "router": ["wrong password"] * 50})
        self.assertIsNone(wm._join_known(radio, 20, deadline_s=30))
        self.assertLessEqual(_clock[0], 30000)
        self.assertEqual(radio.joins, ["extender", "router"])
        self.assertEqual(radio.timeouts, [15, 15])

    def test_a_network_the_deadline_left_untried_joins_in_the_background(self):
        # A refused join can take longer than it was given, as it does on a Pico W.
        self.known = self.stored = [_net("extender"), _net("router")]
        radio = SlowRadio(seen={"extender": -40, "router": -75}, script={"extender": ["wrong password"] * 50})
        join = radio.join

        def overrunning_join(ssid, password, timeout):
            err = join(ssid, password, timeout)
            _clock[0] += 20000
            return err

        radio.join = overrunning_join
        self.assertIsNone(wm._join_known(radio, 20, deadline_s=30, carry_on=True))
        self.assertEqual(radio.joins, ["extender"])
        self.assertEqual(radio.started, ["router"])

    def test_without_a_deadline_it_still_retries_for_minutes(self):
        self.known = self.stored = [_net("home")]
        radio = SlowRadio(seen={}, script={"home": ["wrong password"] * 50})
        self.assertIsNone(wm._join_known(radio, 20))
        self.assertGreater(_clock[0], wm.REFUSED_RETRY_S * 1000)
        self.assertEqual(radio.started, [])

    def test_the_strongest_goes_on_joining_in_the_background(self):
        self.known = self.stored = [_net("weak"), _net("strong")]
        radio = SlowRadio(seen={"weak": -80, "strong": -45}, script={"strong": ["wrong password"] * 50})
        self.assertIsNone(wm._join_known(radio, 20, deadline_s=25, carry_on=True))
        self.assertEqual(radio.started, ["strong"])

    def test_nothing_is_left_joining_without_carry_on(self):
        self.known = self.stored = [_net("home")]
        radio = SlowRadio(seen={}, script={"home": ["wrong password"] * 50})
        self.assertIsNone(wm._join_known(radio, 20, deadline_s=25))
        self.assertEqual(radio.started, [])

    def test_a_join_inside_the_deadline_is_kept(self):
        self.known = self.stored = [_net("home")]
        radio = SlowRadio(seen={}, script={"home": ["wrong password", None]})
        self.assertEqual(wm._join_known(radio, 5, deadline_s=30, carry_on=True), "10.0.0.5")
        self.assertEqual(radio.started, [])

    def test_retries_stop_at_the_deadline(self):
        self.known = self.stored = [_net("home")]
        radio = SlowRadio(seen={}, script={"home": ["wrong password"] * 50})
        self.assertIsNone(wm._join_known(radio, 5, deadline_s=40, carry_on=True))
        self.assertLessEqual(_clock[0], 40000)
        self.assertGreater(len(radio.joins), 2)
        self.assertEqual(radio.started, ["home"])

    def test_connect_passes_them_through(self):
        calls = []
        saved = wm._join_known, wm._radio, wm._apply_power_save, wm._set_hostname
        radio = FakeRadio()
        wm._radio = lambda: radio
        wm._apply_power_save = lambda: None
        wm._set_hostname = lambda radio, name: None
        wm._join_known = lambda *a, **k: calls.append((a, k))
        try:
            wm.connect(setup=False, retry_s=0, deadline_s=30)
        finally:
            wm._join_known, wm._radio, wm._apply_power_save, wm._set_hostname = saved
        args, kwargs = calls[0]
        self.assertEqual(args[2:], (0, 30))
        self.assertEqual(kwargs, {"carry_on": True})


class CircuitPythonJoinTest(_Patched):
    """CircuitPython's radio searches every channel for a network it can't see."""

    def _radio(self, outcomes):
        class Radio:
            def __init__(self):
                self.calls = []
                self.ipv4_address = None
                self.ap_info = types.SimpleNamespace(ssid=None, channel=6)

            def stop_station(self):
                self.ipv4_address = None

            def connect(self, ssid, password, channel=0, timeout=None):
                self.calls.append((ssid, channel))
                if self.ipv4_address and self.ap_info.ssid == ssid:
                    return
                outcome = outcomes.pop(0)
                if outcome is not None:
                    raise ConnectionError(outcome)
                self.ipv4_address = "10.0.0.5"
                self.ap_info.ssid = ssid

        radio = wm._CPRadio.__new__(wm._CPRadio)
        radio.r = Radio()
        return radio

    def setUp(self):
        super().setUp()
        wm._channels.clear()

    def test_a_network_that_isnt_there_is_not_searched_for_twice(self):
        self.known = [_net("home")]
        radio = self._radio(["No network with that ssid", "No network with that ssid"])
        self.assertIsNone(wm._join_known(radio, 5))
        self.assertEqual(len(radio.r.calls), 1)

    def test_another_failure_still_gets_the_second_round(self):
        self.known = [_net("home")]
        radio = self._radio(["Authentication failure", None])
        self.assertEqual(wm._join_known(radio, 5), "10.0.0.5")
        self.assertEqual(len(radio.r.calls), 2)

    def test_a_join_checks_new_credentials_even_on_the_current_network(self):
        radio = self._radio([None, "Authentication failure"])
        with mock.patch.object(wm, "_radio", return_value=radio):
            self.assertEqual(wm.join("home", "first-password"), "10.0.0.5")
            with self.assertRaisesRegex(OSError, "^Authentication failure$"):
                wm.join("home", "different-password", timeout=3)
        self.assertIsNone(radio.ip())
        self.assertEqual(self.remembered, ["home"])

    def test_the_next_join_starts_on_the_channel_that_worked(self):
        self.known = [_net("home")]
        radio = self._radio([None])
        self.assertEqual(wm._join_known(radio, 5), "10.0.0.5")
        self.assertEqual(radio.r.calls, [("home", 0)])
        again = self._radio([None])
        again.join("home", "pw", 5)
        self.assertEqual(again.r.calls, [("home", 6)])


_RADIO_AND_POWER = ("bluetooth", "btclassic", "_bleio", "board_peripherals")


class ConnectLinkTest(unittest.TestCase):
    """``connect()`` on an esp32-shaped station: an address without a link is
    not a connection, so a static address joins at boot and rejoins after a
    drop, and a join that is still waiting for ``isconnected()`` is waited out."""

    def setUp(self):
        self._saved = {
            name: getattr(wm, name)
            for name in ("_load", "_save", "_settings", "_write_record", "_sleep_ms", "_ticks_ms", "_ticks_diff")
        }
        _fake_clock[0] = 0
        self.stored = []
        self.settings = {}
        wm._load = lambda: list(self.stored)
        wm._save = lambda nets: self.stored.__init__(nets) or True
        wm._settings = lambda: dict(self.settings)

        def write_record(nets, settings):
            self.settings.clear()
            self.settings.update(settings)
            return True

        wm._write_record = write_record
        wm._sleep_ms = _fake_sleep_ms
        wm._ticks_ms = _fake_ticks_ms
        wm._ticks_diff = _fake_ticks_diff
        self.ntp_calls = 0

        def settime():
            self.ntp_calls += 1

        # settings.toml holds the network "bench".
        toml = _toml(CIRCUITPY_WIFI_SSID="bench", CIRCUITPY_WIFI_PASSWORD="pw")
        toml.start()
        self.addCleanup(toml.stop)
        drive = _bare_drive()
        drive.start()
        self.addCleanup(drive.stop)
        ntp = types.ModuleType("ntptime")
        ntp.settime = settime
        self._modules = {"ntptime": ntp}
        self._before = {
            name: sys.modules.get(name)
            for name in ("network", "wifi", *_RADIO_AND_POWER, *self._modules)
        }
        # Other tests leave fakes of these behind; here each test brings its
        # own, and None makes the rest fail to import, as on a bare board.
        for name in _RADIO_AND_POWER:
            sys.modules[name] = None
        sys.modules.update(self._modules)

    def tearDown(self):
        for name, value in self._saved.items():
            setattr(wm, name, value)
        for name, value in self._before.items():
            if value is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = value

    def _connect(self, wlan, **kwargs):
        net = types.ModuleType("network")
        net.STA_IF = 0
        net.AP_IF = 1
        net.WLAN = lambda _if: wlan
        net.PM_NONE, net.PM_PERFORMANCE, net.PM_POWERSAVE = 0, 1, 2
        net.hostname = lambda name=None: None
        sys.modules["network"] = net
        # The MicroPython wifi shim binds the station it finds at import, and
        # wants MicroPython's time functions.
        sys.modules.pop("wifi", None)
        real_time = sys.modules["time"]
        fake_time = types.ModuleType("time")
        fake_time.sleep_ms = _fake_sleep_ms
        fake_time.ticks_ms = _fake_ticks_ms
        fake_time.ticks_diff = _fake_ticks_diff
        sys.modules["time"] = fake_time
        try:
            importlib.import_module("wifi")
        finally:
            sys.modules["time"] = real_time
        kwargs.setdefault("setup", False)
        return wm.connect(**kwargs)

    def test_static_address_without_link_connects(self):
        wlan = FakeWLAN()
        wlan.ifconfig(("10.0.0.42", "255.255.255.0", "10.0.0.1", "10.0.0.1"))
        self.assertEqual(self._connect(wlan), "10.0.0.42")
        self.assertEqual(wlan.connects, ["bench"])
        self.assertTrue(wlan.linked)

    def test_static_address_rejoins_after_drop(self):
        wlan = FakeWLAN()
        wlan.ifconfig(("10.0.0.42", "255.255.255.0", "10.0.0.1", "10.0.0.1"))
        self.assertEqual(self._connect(wlan), "10.0.0.42")
        wlan.drop()
        self.assertEqual(wlan.ifconfig()[0], "10.0.0.42")
        self.assertEqual(self._connect(wlan), "10.0.0.42")
        self.assertEqual(len(wlan.connects), 2)
        self.assertTrue(wlan.linked)

    def test_dhcp_connect_waits_out_isconnected_lag(self):
        wlan = FakeWLAN()
        wlan.lag_ms = 800
        self.assertEqual(self._connect(wlan), "10.0.0.77")
        self.assertEqual(wlan.connects, ["bench"])

    def test_dhcp_rejoins_after_drop(self):
        wlan = FakeWLAN()
        self.assertEqual(self._connect(wlan), "10.0.0.77")
        wlan.drop()
        self.assertEqual(self._connect(wlan), "10.0.0.77")
        self.assertEqual(len(wlan.connects), 2)

    def test_port_without_isconnected_falls_back_to_address(self):
        wlan = FakeWLAN(ip="10.0.0.77", linked=True, has_isconnected=False)
        self.assertEqual(self._connect(wlan), "10.0.0.77")
        self.assertEqual(wlan.connects, [])

    def test_a_live_link_is_left_alone_and_the_clock_too(self):
        wlan = FakeWLAN(ip="10.0.0.77", linked=True)
        self.assertEqual(self._connect(wlan, ntp=True), "10.0.0.77")
        self.assertEqual(wlan.connects, [])
        self.assertEqual(self.ntp_calls, 0)

    def test_no_link_ever_returns_none(self):
        wlan = FakeWLAN()
        wlan.ifconfig(("10.0.0.42", "255.255.255.0", "10.0.0.1", "10.0.0.1"))
        wlan.assoc_ms = 10**9
        self.assertIsNone(self._connect(wlan, ntp=True))
        self.assertEqual(wlan.connects, ["bench", "bench"])
        self.assertEqual(self.ntp_calls, 0)

    def test_the_clock_is_set_after_a_join_when_asked(self):
        self.assertEqual(self._connect(FakeWLAN(), ntp=True), "10.0.0.77")
        self.assertEqual(self.ntp_calls, 1)

    def _battery(self, voltage):
        bp = types.ModuleType("board_peripherals")
        bp.PERIPHERALS = frozenset({"battery"})
        bp.battery = lambda: types.SimpleNamespace(voltage=voltage)
        sys.modules["board_peripherals"] = bp

    def test_a_board_without_a_battery_keeps_its_radio_awake(self):
        wlan = FakeWLAN()
        self.assertEqual(self._connect(wlan), "10.0.0.77")
        self.assertEqual(wlan.pm, 0)

    def test_a_board_already_joined_is_kept_awake_too(self):
        wlan = FakeWLAN(ip="10.0.0.77", linked=True)
        self.assertEqual(self._connect(wlan), "10.0.0.77")
        self.assertEqual(wlan.pm, 0)

    def test_power_saving_is_set_only_when_it_changes(self):
        wlan = FakeWLAN(ip="10.0.0.77", linked=True)
        wlan.pm = 0
        self._connect(wlan)
        self.assertEqual(wlan.pm_sets, 0)

    def test_a_board_with_a_battery_saves_power(self):
        self._battery(3.9)
        wlan = FakeWLAN()
        wlan.pm = 0
        self._connect(wlan)
        self.assertEqual(wlan.pm, 1)

    def test_a_battery_role_with_no_battery_fitted_keeps_it_awake(self):
        self._battery(None)
        wlan = FakeWLAN()
        self._connect(wlan)
        self.assertEqual(wlan.pm, 0)

    def test_bluetooth_on_still_keeps_it_awake(self):
        # A board on a cable with Bluetooth running: an ESP32 Bluetooth
        # speaker serving a page. Coexistence shares the radio either way.
        ble = types.ModuleType("bluetooth")
        ble.BLE = lambda: types.SimpleNamespace(active=lambda: True)
        sys.modules["bluetooth"] = ble
        classic = types.ModuleType("btclassic")
        classic.Bluetooth = lambda: types.SimpleNamespace(active=lambda: True)
        sys.modules["btclassic"] = classic
        wlan = FakeWLAN()
        self.assertEqual(self._connect(wlan), "10.0.0.77")
        self.assertEqual(wlan.pm, 0)

    def test_the_choice_is_remembered_and_beats_the_default(self):
        wlan = FakeWLAN()
        self._connect(wlan)  # the station the wifi shim binds
        wm.set_power_save(True)
        self.assertEqual(wlan.pm, 1)
        self.assertEqual(self.settings, {"power_save": True})
        self._connect(wlan)
        self.assertEqual(wlan.pm, 1)
        self._battery(3.9)
        wm.set_power_save(False)
        self._connect(wlan)
        self.assertEqual(wlan.pm, 0)
        wm.set_power_save(None)
        self.assertEqual(self.settings, {})
        self.assertTrue(wm.power_save())

    def test_the_clock_is_left_alone_by_default(self):
        self.assertEqual(self._connect(FakeWLAN()), "10.0.0.77")
        self.assertEqual(self.ntp_calls, 0)

    def test_a_failed_clock_set_still_returns_the_address(self):
        def refuse():
            raise OSError(113, "EHOSTUNREACH")

        sys.modules["ntptime"].settime = refuse
        self.assertEqual(self._connect(FakeWLAN(), ntp=True), "10.0.0.77")

    def test_wait_false_starts_the_join_and_returns_at_once(self):
        wlan = FakeWLAN()
        self.assertIsNone(self._connect(wlan, wait=False))
        self.assertEqual(wlan.connects, ["bench"])
        self.assertFalse(wlan.linked)
        self.assertEqual(_fake_clock[0], 0)
        # the link comes up on its own, and the next call sees it
        _fake_sleep_ms(2000)
        self.assertEqual(self._connect(wlan, wait=False), "10.0.0.77")
        self.assertEqual(wlan.connects, ["bench"])

    def test_wait_false_with_a_static_address_and_no_link_rejoins(self):
        wlan = FakeWLAN()
        wlan.ifconfig(("10.0.0.42", "255.255.255.0", "10.0.0.1", "10.0.0.1"))
        self.assertIsNone(self._connect(wlan, wait=False))
        self.assertEqual(wlan.connects, ["bench"])

    def test_wait_false_with_nothing_known_starts_nothing(self):
        wlan = FakeWLAN()
        with _toml():
            self.assertIsNone(self._connect(wlan, wait=False))
        self.assertEqual(wlan.connects, [])

    def test_a_remembered_network_is_tried_when_the_settings_one_is_out_of_range(self):
        wlan = FakeWLAN()
        self.stored = [{"ssid": "kept", "password": "pw2"}]
        joined = []
        real_connect = wlan.connect

        def connect(ssid, password):
            joined.append(ssid)
            if ssid == "kept":
                real_connect(ssid, password)

        wlan.connect = connect
        self.assertEqual(self._connect(wlan), "10.0.0.77")
        self.assertEqual(joined, ["bench", "kept"])


class BoardNameTest(unittest.TestCase):
    """The board's name is its hostname and its setup access point's name."""

    def setUp(self):
        # The board's name itself is test_board_name's; here, what wifi_manager does with it.
        named = mock.patch.object(wm.boarddev, "name", return_value="kitchen")
        named.start()
        self.addCleanup(named.stop)
        self.hostnames = []
        self._before = sys.modules.get("network")
        net = types.ModuleType("network")
        net.STA_IF = 0
        net.AP_IF = 1
        net.hostname = self.hostnames.append

        class Wlan:
            def active(self, *a):
                return True

            def isconnected(self):
                return True

            def ifconfig(self):
                return ("10.0.0.9", "255.255.255.0", "10.0.0.1", "10.0.0.1")

        net.WLAN = lambda _if: Wlan()
        sys.modules["network"] = net

    def tearDown(self):
        if self._before is None:
            sys.modules.pop("network", None)
        else:
            sys.modules["network"] = self._before

    def test_connect_makes_the_board_name_the_hostname(self):
        self.assertEqual(wm.connect(setup=False), "10.0.0.9")
        self.assertEqual(self.hostnames, ["kitchen"])

    def test_a_hostname_given_wins(self):
        wm.connect(setup=False, hostname="panel")
        self.assertEqual(self.hostnames, ["panel"])

    def test_run_makes_the_board_name_the_hostname(self):
        saved = wm._Setup
        wm._Setup = lambda *a, **k: types.SimpleNamespace(run=lambda: None)
        try:
            wm.run(display_drv=object())
        finally:
            wm._Setup = saved
        self.assertEqual(self.hostnames, ["kitchen"])

    def test_the_access_point_is_named_after_the_board(self):
        radio = FakeRadio(seen={})
        ui = FakeUI()
        saved = wm._make_ui, wm._sleep_ms
        wm._make_ui = lambda display_drv: ui
        wm._sleep_ms = lambda ms: wm.cancel()
        s = wm._Setup(radio, None, 5, rescan=False)
        s._open_sockets = lambda *a: "http://192.168.4.1/setup/"
        s._close_sockets = s._serve_dns = lambda *a: None
        try:
            s.run()
        finally:
            wm._make_ui, wm._sleep_ms = saved
            wm._cancelled = False
        self.assertEqual(ui.shown[0], "kitchen")


class SetupModeTest(_Patched):
    def test_circuitpython_setup_url_and_log_use_the_fallback_port(self):
        import httpserver
        import netsockets

        web = mock.Mock(port=8080, routes=[])
        pool = mock.Mock()
        pool.getaddrinfo.return_value = [(None, None, None, None, ("0.0.0.0", 53))]
        setup = wm._Setup(None, None, 5, rescan=False)
        with (
            mock.patch.object(wm, "_CP", True),
            mock.patch.object(httpserver, "server", return_value=web),
            mock.patch.object(netsockets, "pool", return_value=pool),
            mock.patch.object(wm.boarddev, "log") as log,
        ):
            try:
                self.assertEqual(setup._open_sockets("192.0.2.1"), "http://192.0.2.1:8080/setup/")
                log.assert_called_once_with("wifi_manager", "Setup portal listening on port 8080.")
            finally:
                setup._close_sockets()

    def _setup(self, radio, rescan):
        ui = FakeUI()
        wm._make_ui = lambda display_drv: ui
        s = wm._Setup(radio, None, 5, rescan=rescan)
        s._open_sockets = lambda *a: "http://192.168.4.1/setup/"
        s._close_sockets = s._serve_dns = lambda *a: None
        return s, ui

    def test_cancel_ends_setup_without_a_network(self):
        radio = FakeRadio(seen={})
        s, ui = self._setup(radio, rescan=True)
        self.on_sleep = lambda n: n == 3 and wm.cancel()
        self.assertIsNone(s.run())
        self.assertTrue(ui.closed)
        self.assertIsNone(radio.ap)

    def test_portal_takes_over_an_active_ap(self):
        radio = FakeRadio(seen={})
        radio.start_ap("Workshop", "letmein123")
        setup, ui = self._setup(radio, rescan=False)

        def cancel_setup(n):
            self.assertEqual(radio.ap, ui.shown[0])
            self.assertNotEqual(radio.ap, "Workshop")
            wm.cancel()

        self.on_sleep = cancel_setup
        with mock.patch.object(wm, "AP_NAME", "Setup"):
            self.assertIsNone(setup.run())
        self.assertFalse(radio.ap_on())

    def test_portal_runs_again_after_an_ap_stop_fails(self):
        radio = FakeRadio(seen={})
        setup, ui = self._setup(radio, rescan=False)
        self.on_sleep = lambda n: wm.cancel()
        with mock.patch.object(radio, "stop_ap", side_effect=OSError("ap stuck")):
            self.assertIsNone(setup.run())
        self.assertTrue(radio.ap_on())
        self.assertIsNone(setup.run())
        self.assertFalse(radio.ap_on())
        self.assertTrue(ui.closed)

    def test_portal_releases_a_running_captive_hotspot_before_taking_over(self):
        import httpserver
        import multimer
        import netsockets

        radio = FakeRadio(seen={})
        setup, ui = self._setup(radio, rescan=False)
        web = mock.Mock(port=80, routes=[types.SimpleNamespace(path="/setup")])
        pool = mock.Mock()
        pool.getaddrinfo.return_value = [(None, None, None, None, ("0.0.0.0", 53))]
        with (
            mock.patch.object(wm, "_radio", return_value=radio),
            mock.patch.object(wm, "hotspot", return_value={"name": "Workshop", "password": "letmein123"}),
            mock.patch.object(httpserver, "server", return_value=web),
            mock.patch.object(netsockets, "pool", return_value=pool),
            mock.patch.object(multimer, "every") as every,
        ):
            wm.start_hotspot(captive=True)
            try:
                self.on_sleep = lambda n: wm.cancel()
                self.assertIsNone(setup.run())
                every.return_value.deinit.assert_called_once_with()
                pool.socket.return_value.close.assert_called_once_with()
                web._temporary_captive.return_value.assert_called_once_with()
                self.assertTrue(ui.closed)
            finally:
                wm.stop_hotspot()

    def test_a_cancel_from_before_does_not_end_the_next_setup(self):
        wm.cancel()
        radio = FakeRadio(seen={})
        s, ui = self._setup(radio, rescan=True)

        def submit(n):
            if n == 2:
                s.pending = ("home", "pw", False)

        self.on_sleep = submit
        radio.script = {"home": [None]}
        self.assertEqual(s.run(), "10.0.0.5")

    def test_run_waits_for_a_new_network_instead_of_rejoining_a_known_one(self):
        self.known = [_net("home")]
        radio = FakeRadio(seen={"home": -50}, script={"home": [None]})
        s, ui = self._setup(radio, rescan=False)

        def tick(n):
            _clock[0] += (wm.RESCAN_S + 1) * 1000  # a rescan is due every loop
            if n == 5:
                wm.cancel()

        self.on_sleep = tick
        self.assertIsNone(s.run())
        self.assertEqual(radio.joins, [])

    def test_setup_from_connect_rejoins_a_known_network_that_comes_back(self):
        self.known = [_net("home")]
        radio = FakeRadio(seen={}, script={"home": [None]})
        s, ui = self._setup(radio, rescan=True)
        self.on_sleep = lambda n: _clock.__setitem__(0, _clock[0] + (wm.RESCAN_S + 1) * 1000)
        self.assertEqual(s.run(), "10.0.0.5")
        self.assertEqual(radio.joins, ["home"])

    def test_a_network_from_the_page_is_joined_and_remembered(self):
        radio = FakeRadio(seen={"home": -60}, script={"home": [None]})
        s, ui = self._setup(radio, rescan=True)
        s.pending = ("home", "pw", False)
        self.assertEqual(s.run(), "10.0.0.5")
        self.assertEqual(self.remembered, ["home"])
        self.assertTrue(ui.closed)

    def test_escaped_wifi_payload(self):
        self.assertEqual(
            wm._parse_wifi_qr(br'WIFI:T:WPA;S:caf\;e\:x;P:p\\q\,\"\;;H:true;;'),
            ('caf;e:x', 'p\\q,";', True),
        )
        self.assertEqual(wm._parse_wifi_qr(b'WIFI:S:Open;T:nopass;;'), ('Open', '', False))

    def test_invalid_payloads_are_ignored(self):
        for payload in (b'hello', b'WIFI:S:;T:nopass;;', b'WIFI:S:x;T:WPA;;',
                        b'WIFI:S:x;T:WEP;P:pw;;', b'WIFI:S:x;S:y;;',
                        b'WIFI:S:x;H:maybe;;', b'WIFI:S:x;', b'WIFI:S:x;;junk',
                        b'WIFI:S:x;P:bad\\q;;', b'WIFI:S:\xff;;',
                        b'WIFI:S:x\x00y;;',
                        b'WIFI:S:' + "é".encode() * 17 + b';;',
                        b'WIFI:S:x;T:WPA;P:' + b'p' * 65 + b';;'):
            with self.subTest(payload=payload):
                self.assertIsNone(wm._parse_wifi_qr(payload))

    def test_scanned_credentials_join_and_are_remembered(self):
        radio = FakeRadio(seen={'Cafe;one': -50}, script={'Cafe;one': [None]})
        setup, ui = self._setup(radio, rescan=True)
        camera = mock.Mock()
        camera.frame.return_value = b'frame'
        decoder = mock.Mock()
        decoder.decode.return_value = [types.SimpleNamespace(payload=br'WIFI:T:WPA;S:Cafe\;one;P:pass\:word;H:true;;')]
        factory = mock.Mock(return_value=decoder)
        setup.camera_qr = (camera, 320, 240, 'policy')
        self.on_sleep = lambda n: n == 10 and wm.cancel()
        with mock.patch.dict(sys.modules, {'qrio': types.SimpleNamespace(QRDecoder=factory)}), \
             mock.patch.object(wm, '_remember') as remember, \
             mock.patch.object(radio, 'join', wraps=radio.join) as join:
            self.assertEqual(setup.run(), '10.0.0.5')
        factory.assert_called_once_with(320, 240)
        decoder.decode.assert_called_once_with(b'frame', 'policy')
        join.assert_called_once_with('Cafe;one', 'pass:word', 5)
        remember.assert_called_once_with('Cafe;one', 'pass:word', True)
        camera.deinit.assert_not_called()
        decoder.deinit.assert_called_once()
        self.assertTrue(ui.closed)

    def test_failed_visible_qr_does_not_block_known_network_rescans(self):
        radio = FakeRadio(seen={})
        setup, ui = self._setup(radio, rescan=True)
        setup.timeout = 20
        camera = mock.Mock()
        camera.frame.return_value = b"unchanged frame"
        decoder = mock.Mock()
        decoder.decode.return_value = [types.SimpleNamespace(payload=b"WIFI:S:bad;T:WPA;P:wrong;;")]
        setup.camera_qr = (camera, 1, 1, "policy")
        starts = []

        def fail_join(ssid, password, timeout):
            starts.append(_clock[0])
            _clock[0] += timeout * 1000
            return "failed"

        radio.join = fail_join
        self.on_sleep = lambda n: _clock[0] >= 80080 and wm.cancel()
        with mock.patch.dict(sys.modules, {"qrio": types.SimpleNamespace(QRDecoder=lambda *args: decoder)}):
            self.assertIsNone(setup.run())
        self.assertEqual(starts, [0])
        self.assertGreaterEqual(radio.scans, 2)
        self.assertIn("Looking for a known network...", ui.statuses)
        decoder.deinit.assert_called_once()

    def test_two_failed_visible_qr_codes_do_not_block_known_network_rescans(self):
        radio = FakeRadio(seen={})
        setup, ui = self._setup(radio, rescan=True)
        setup.timeout = 20
        camera = mock.Mock()
        camera.frame.return_value = b"unchanged frame"
        decoder = mock.Mock()
        decoder.decode.return_value = [
            types.SimpleNamespace(payload=b"WIFI:S:bad-a;;"),
            types.SimpleNamespace(payload=b"WIFI:S:bad-b;;"),
        ]
        setup.camera_qr = (camera, 1, 1, "policy")
        starts = []
        scan_times = []
        scan = radio.scan

        def record_scan():
            scan_times.append(_clock[0])
            return scan()

        radio.scan = record_scan

        def fail_join(ssid, password, timeout):
            starts.append((ssid, _clock[0]))
            _clock[0] += timeout * 1000
            return "failed"

        radio.join = fail_join
        self.on_sleep = lambda n: _clock[0] >= 80080 and wm.cancel()
        with mock.patch.dict(sys.modules, {"qrio": types.SimpleNamespace(QRDecoder=lambda *args: decoder)}):
            self.assertIsNone(setup.run())
        self.assertEqual(scan_times, [0, 60060])
        self.assertIn("Looking for a known network...", ui.statuses)
        self.assertEqual(starts[:3], [("bad-a", 0), ("bad-b", 20020), ("bad-a", 40040)])
        decoder.deinit.assert_called_once()

    def test_new_qr_after_failed_code_joins_and_is_remembered(self):
        radio = FakeRadio(seen={}, script={"good": [None]})
        setup, _ = self._setup(radio, rescan=False)
        camera = mock.Mock()
        camera.frame.return_value = b"frame"
        decoder = mock.Mock()
        decoder.decode.side_effect = [
            [types.SimpleNamespace(payload=b"WIFI:S:bad;;")],
            [types.SimpleNamespace(payload=b"WIFI:S:good;;")],
        ]
        setup.camera_qr = (camera, 1, 1, "policy")
        self.on_sleep = lambda n: _clock.__setitem__(0, _clock[0] + 2000)
        with mock.patch.dict(sys.modules, {"qrio": types.SimpleNamespace(QRDecoder=lambda *args: decoder)}):
            self.assertEqual(setup.run(), "10.0.0.5")
        self.assertEqual(radio.joins, ["bad", "good"])
        self.assertEqual(self.remembered, ["good"])

    def test_page_can_retry_failed_visible_qr(self):
        radio = FakeRadio(seen={}, script={"home": ["failed", None]})
        setup, _ = self._setup(radio, rescan=False)
        camera = mock.Mock()
        camera.frame.return_value = b"frame"
        decoder = mock.Mock()
        decoder.decode.return_value = [types.SimpleNamespace(payload=b"WIFI:S:home;;")]
        setup.camera_qr = (camera, 1, 1, "policy")
        self.on_sleep = lambda n: setattr(setup, "pending", ("home", "", True)) if n == 1 else None
        with mock.patch.dict(sys.modules, {"qrio": types.SimpleNamespace(QRDecoder=lambda *args: decoder)}):
            self.assertEqual(setup.run(), "10.0.0.5")
        self.assertEqual(radio.joins, ["home", "home"])
        self.assertEqual(self.remembered, ["home"])

    def test_preview_uses_decoded_frames_and_stops_without_closing_camera(self):
        radio = FakeRadio(seen={})
        setup, ui = self._setup(radio, rescan=False)
        camera = mock.Mock()
        frames = [bytearray(b"first"), bytearray(b"second")]
        camera.frame.side_effect = frames
        decoder = mock.Mock()
        decoder.decode.return_value = []
        drawn = []
        ui.camera_preview = lambda *args: drawn.append
        setup.camera_qr = (camera, 2, 2, "policy")
        self.on_sleep = lambda n: n == 2 and wm.cancel()
        with mock.patch.dict(sys.modules, {"qrio": types.SimpleNamespace(QRDecoder=lambda *args: decoder)}):
            self.assertIsNone(setup.run())
        self.assertEqual(drawn, frames)
        self.assertIs(decoder.decode.call_args.args[0], drawn[0])
        self.assertEqual(decoder.decode.call_count, 1)
        camera.deinit.assert_not_called()
        decoder.deinit.assert_called_once()
        self.assertTrue(ui.closed)

    def test_preview_failure_does_not_stop_decoding(self):
        radio = FakeRadio(seen={})
        setup, ui = self._setup(radio, rescan=False)
        camera = mock.Mock()
        camera.frame.return_value = b"frame"
        decoder = mock.Mock()
        decoder.decode.return_value = []
        draw = mock.Mock(side_effect=OSError("display"))
        ui.camera_preview = lambda *args: draw
        setup.camera_qr = (camera, 2, 2, "policy")
        self.on_sleep = lambda n: n == 1 and wm.cancel()
        with mock.patch.dict(sys.modules, {"qrio": types.SimpleNamespace(QRDecoder=lambda *args: decoder)}):
            self.assertIsNone(setup.run())
        draw.assert_called_once_with(b"frame")
        decoder.decode.assert_called_once_with(b"frame", "policy")
        decoder.deinit.assert_called_once()

    def test_no_decoder_preserves_page_setup(self):
        radio = FakeRadio(seen={}, script={'page': [None]})
        setup, _ = self._setup(radio, rescan=False)
        setup.camera_qr = (mock.Mock(), 1, 1, 'policy')
        setup.pending = ('page', 'pw', True)
        with mock.patch.dict(sys.modules, {'qrio': None}):
            self.assertEqual(setup.run(), '10.0.0.5')
        self.assertEqual(radio.joins, ['page'])

    def test_decoder_allocation_failure_preserves_page_setup(self):
        radio = FakeRadio(seen={}, script={"page": [None]})
        setup, _ = self._setup(radio, rescan=False)
        setup.camera_qr = (mock.Mock(), 320, 240, "policy")
        setup.pending = ("page", "pw", True)
        decoder = mock.Mock(side_effect=MemoryError)
        with mock.patch.dict(sys.modules, {"qrio": types.SimpleNamespace(QRDecoder=decoder)}):
            self.assertEqual(setup.run(), "10.0.0.5")
        self.assertEqual(radio.joins, ["page"])

    def test_connect_and_run_forward_camera_to_setup(self):
        radio = FakeRadio(seen={})
        camera_qr = (mock.Mock(), 320, 240, "policy")
        setup = mock.Mock()
        setup.run.return_value = "10.0.0.5"
        with mock.patch.object(wm, "_radio", return_value=radio), \
             mock.patch.object(wm, "_apply_power_save"), \
             mock.patch.object(wm, "_set_hostname"), \
             mock.patch.object(wm, "_join_known", return_value=None), \
             mock.patch.object(wm, "_Setup", return_value=setup) as factory:
            self.assertEqual(wm.connect(display_drv=object(), camera_qr=camera_qr), "10.0.0.5")
            self.assertIs(factory.call_args.kwargs["camera_qr"], camera_qr)
            self.assertEqual(wm.run(display_drv=object(), camera_qr=camera_qr), "10.0.0.5")
            self.assertIs(factory.call_args.kwargs["camera_qr"], camera_qr)

    def test_page_submission_wins_over_camera(self):
        radio = FakeRadio(seen={}, script={"page": [None]})
        setup, _ = self._setup(radio, rescan=False)
        camera = mock.Mock()
        decoder = mock.Mock()
        setup.camera_qr = (camera, 1, 1, "policy")
        setup.pending = ("page", "pw", True)
        with mock.patch.dict(sys.modules, {"qrio": types.SimpleNamespace(QRDecoder=lambda *args: decoder)}):
            self.assertEqual(setup.run(), "10.0.0.5")
        camera.frame.assert_not_called()
        self.assertEqual(radio.joins, ["page"])

    def test_connected_network_does_not_open_camera_or_decoder(self):
        radio = FakeRadio()
        radio.address = '10.0.0.7'
        camera = mock.Mock()
        with mock.patch.object(wm, '_radio', return_value=radio), \
             mock.patch.object(wm, '_apply_power_save'), \
             mock.patch.object(wm, '_set_hostname'):
            self.assertEqual(wm.connect(display_drv=object(), camera_qr=(camera, 1, 1, None)), '10.0.0.7')
        camera.frame.assert_not_called()


class CameraPreviewTest(unittest.TestCase):
    def test_controls_and_preview_use_the_sensor_frame(self):
        ui = wm._LvUI.__new__(wm._LvUI)
        ui.W, ui.H = 1280, 800
        ui.scr = mock.Mock()
        ui.setup_qr = mock.Mock()
        qr = ui.setup_qr
        ui._refresh = mock.Mock()
        ui._font = mock.Mock(return_value=None)
        ui._label = mock.Mock(return_value=mock.Mock())
        buttons = []
        def button(parent):
            result = mock.Mock()
            buttons.append(result)
            return result
        slider = mock.Mock()
        slider.get_value.return_value = 75
        labels = []
        def label(parent):
            result = mock.Mock()
            labels.append(result)
            return result
        ui.lv = types.SimpleNamespace(button=button, label=label,
                                      slider=lambda parent: slider,
                                      EVENT=types.SimpleNamespace(CLICKED=1, VALUE_CHANGED=2))
        camera = mock.Mock()
        camera.flip.return_value = False
        camera.mirror.return_value = True
        camera.exposure.return_value = 50
        display = mock.Mock(width=1280, height=800)
        display.framebuffers.return_value = (bytearray(1280 * 800 * 2), None, 1280 * 800 * 2, 2560)
        pixelops = types.SimpleNamespace(srm=mock.Mock())
        qrio = types.SimpleNamespace(PixelPolicy=types.SimpleNamespace(RGB565=3))
        with mock.patch.dict(sys.modules, {"pixelops": pixelops}):
            draw = ui.camera_preview(display, camera, 800, 1280, 3, qrio)
            frame = bytearray(800 * 1280 * 2)
            draw(frame)
        qr.delete.assert_called_once()
        labels[0].set_text.assert_called_with("Flip: Off")
        labels[1].set_text.assert_called_with("Mirror: On")
        self.assertIs(pixelops.srm.call_args.args[0], frame)
        display.flush_rect.assert_called_once()
        buttons[0].add_event_cb.call_args.args[0](None)
        buttons[1].add_event_cb.call_args.args[0](None)
        slider.set_value.assert_called_once_with(50, 0)
        slider.add_event_cb.call_args.args[0](None)
        labels[0].set_text.assert_called_with("Flip: On")
        labels[1].set_text.assert_called_with("Mirror: Off")
        camera.flip.assert_called_with(True)
        camera.mirror.assert_called_with(False)
        camera.exposure.assert_called_with(75)

    def test_preview_tracks_framebuffer_and_presents_when_flush_needs_it(self):
        ui = wm._LvUI.__new__(wm._LvUI)
        ui.W, ui.H = 1280, 800
        ui.scr = mock.Mock()
        ui._refresh = mock.Mock()
        ui.lv = types.SimpleNamespace()
        camera = object()
        first = bytearray(1280 * 800 * 2)
        second = bytearray(1280 * 800 * 2)
        display = mock.Mock(width=1280, height=800)
        display.framebuffers.side_effect = [(first, second, len(first), 2560),
                                            (second, first, len(second), 2560)]
        display.flush_rect.return_value = False
        pixelops = types.SimpleNamespace(srm=mock.Mock())
        qrio = types.SimpleNamespace(PixelPolicy=types.SimpleNamespace(RGB565=3))
        with mock.patch.dict(sys.modules, {"pixelops": pixelops}):
            draw = ui.camera_preview(display, camera, 800, 1280, 3, qrio)
            draw(b"frame")
        self.assertTrue(pixelops.srm.call_args.args[3].obj is second)
        display.show.assert_called_once_with()

    def test_other_pixel_policies_leave_the_setup_page_alone(self):
        ui = wm._LvUI.__new__(wm._LvUI)
        display = mock.Mock()
        qrio = types.SimpleNamespace(PixelPolicy=types.SimpleNamespace(RGB565=3))
        self.assertIsNone(ui.camera_preview(display, object(), 2, 2, 4, qrio))
        display.framebuffers.assert_not_called()


class _Deleted(Exception):
    pass


class FakeLv:
    def __init__(self, active, deleted=False):
        self.active = active
        self.deleted = deleted
        self.loaded = []

    def screen_active(self):
        if self.deleted:
            raise _Deleted("Referenced object was deleted!")
        return self.active

    def screen_load(self, scr):
        self.loaded.append(scr)

    def color_hex(self, c):
        return c


class FakeObj:
    def __init__(self, deleted=False):
        self.deleted = deleted
        self.deletes = 0
        self.text = None

    def delete(self):
        if self.deleted:
            raise _Deleted("Referenced object was deleted!")
        self.deletes += 1

    def set_style_text_color(self, color, part):
        if self.deleted:
            raise _Deleted("Referenced object was deleted!")

    def set_text(self, text):
        self.text = text


def _lv_ui(lv, scr, prev):
    ui = object.__new__(wm._LvUI)
    ui.lv, ui.scr, ui.prev, ui.status_lbl = lv, scr, prev, FakeObj()
    return ui


class LvglScreenTest(_Patched):
    def test_close_gives_the_screen_back_when_it_is_still_showing(self):
        scr, prev = FakeObj(), FakeObj()
        lv = FakeLv(active=scr)
        ui = _lv_ui(lv, scr, prev)
        ui.close()
        self.assertEqual(lv.loaded, [prev])
        self.assertEqual(scr.deletes, 1)
        self.assertIsNone(ui.scr)

    def test_close_leaves_another_apps_screen_alone(self):
        scr, prev, other = FakeObj(), FakeObj(), FakeObj()
        lv = FakeLv(active=other)
        ui = _lv_ui(lv, scr, prev)
        ui.close()
        self.assertEqual(lv.loaded, [])
        self.assertIsNone(ui.scr)

    def test_close_survives_screens_an_app_switch_deleted(self):
        scr, prev = FakeObj(deleted=True), FakeObj(deleted=True)
        ui = _lv_ui(FakeLv(active=None, deleted=True), scr, prev)
        ui.close()
        self.assertIsNone(ui.scr)

    def test_status_on_a_deleted_label_still_reaches_the_repl(self):
        ui = _lv_ui(FakeLv(active=None), FakeObj(), FakeObj())
        ui.status_lbl = FakeObj(deleted=True)
        ui.status("Joining home...")
        self.assertIsNone(ui.status_lbl)



class OldSecretsFileTest(_Patched):
    """An old secrets.py is the last resort: found by name, warned about once,
    imported only when settings.toml and the remembered networks haven't joined."""

    GOOD = "WIFI_SSID = 'sec'\nWIFI_PASSWORD = 'fake-pass'\n"

    def setUp(self):
        super().setUp()
        wm._secrets_warned = False
        wm._secrets_faulted = False
        self.addCleanup(setattr, wm, "_secrets_warned", False)
        self.addCleanup(setattr, wm, "_secrets_faulted", False)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        self.entries = []
        previous = wm.boarddev.set_log(lambda source, message, exc: self.entries.append((source, message, exc)))
        self.addCleanup(wm.boarddev.set_log, previous)
        # The board's own drive is the temporary folder, and it is on sys.path
        # as "/" is on a board. A desktop interpreter's own secrets module
        # must not count, so it is out of the way, and put back after.
        for patch in (
            mock.patch.object(wm.boarddev, "_drive", lambda platform=None: str(self.root)),
            mock.patch.object(sys, "path", [self.dir.name] + sys.path),
            mock.patch.dict(sys.modules),
            _toml(),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        sys.modules.pop("secrets", None)
        if hasattr(builtins, "_wm_imported"):
            del builtins._wm_imported
        self.addCleanup(lambda: hasattr(builtins, "_wm_imported") and delattr(builtins, "_wm_imported"))

    TRIPWIRE = "import builtins\nbuiltins._wm_imported = True\n"

    def _file(self, text, where="secrets.py"):
        path = self.root / where
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)
        return path

    def _join(self, radio):
        return wm._join_known(radio, 5, retry_s=0)

    def _warnings(self):
        return [e for e in self.entries if "last resort" in e[1]]

    def test_only_secrets_py_joins_and_warns_once(self):
        self._file(self.GOOD)
        radio = FakeRadio(script={"sec": [None]})
        self.assertEqual(self._join(radio), "10.0.0.5")
        self.assertEqual(radio.joins, ["sec"])
        self.assertEqual(self.remembered, ["sec"])
        wm._from_settings()
        wm._from_secrets()
        warnings = self._warnings()
        self.assertEqual(len(warnings), 1, self.entries)
        self.assertIn("`mcuctl convert-secrets secrets.py`", warnings[0][1])
        self.assertIn("connect-over-wifi.md#move-your-old-secrets-file", warnings[0][1])
        self.assertIn("later release stops reading it", warnings[0][1])
        self.assertNotIn("fake-pass", " ".join(e[1] for e in self.entries))

    def test_it_is_found_in_lib_and_as_mpy_by_name(self):
        for where in ("lib/secrets.py", "secrets.mpy", "lib/secrets.mpy"):
            with self.subTest(where=where):
                self.assertIsNone(wm._secrets_path())
                path = self._file("x", where)
                self.assertEqual(wm._secrets_path(), str(path))
                path.unlink()

    def test_settings_toml_wins_and_it_is_not_imported(self):
        self._file(self.TRIPWIRE)
        self.known = [{"ssid": "home", "password": "pw"}]
        radio = FakeRadio(script={"home": [None]})
        self.assertEqual(self._join(radio), "10.0.0.5")
        self.assertEqual(radio.joins, ["home"])
        self.assertFalse(hasattr(builtins, "_wm_imported"))
        self.assertEqual(len(self._warnings()), 0, "no warning until something looks")
        with _toml(CIRCUITPY_WIFI_SSID="home", CIRCUITPY_WIFI_PASSWORD="pw"):
            wm._from_settings()
        self.assertEqual(len(self._warnings()), 1, "the file is found by name, never imported")
        self.assertFalse(hasattr(builtins, "_wm_imported"))

    def test_a_remembered_network_wins_and_it_is_not_imported(self):
        self._file(self.TRIPWIRE)
        wm._known = self._saved["_known"]
        self.stored = [{"ssid": "kept", "password": "pw2"}]
        radio = FakeRadio(script={"kept": [None]})
        self.assertEqual(self._join(radio), "10.0.0.5")
        self.assertEqual(radio.joins, ["kept"])
        self.assertFalse(hasattr(builtins, "_wm_imported"))

    def test_a_remembered_network_that_cannot_join_falls_through(self):
        self._file(self.GOOD)
        self.known = [{"ssid": "kept", "password": "pw2"}]
        radio = FakeRadio(script={"kept": ["network not found"] * 4, "sec": [None]})
        self.assertEqual(self._join(radio), "10.0.0.5")
        self.assertEqual(radio.joins[-1], "sec")
        self.assertIn("kept", radio.joins)

    def test_each_shape_of_the_file_is_read(self):
        for text in (
            "WIFI_SSID = 'sec'\nWIFI_PASSWORD = 'fake-pass'\n",
            "ssid = 'sec'\npassword = 'fake-pass'\n",
            "secrets = {'ssid': 'sec', 'password': 'fake-pass'}\n",
        ):
            with self.subTest(text=text):
                self._file(text)
                sys.modules.pop("secrets", None)
                self.assertEqual(wm._from_secrets(), [{"ssid": "sec", "password": "fake-pass"}])

    def test_the_upper_case_names_win_over_the_lower_case_and_the_table(self):
        self._file(
            "WIFI_SSID = 'upper'\nWIFI_PASSWORD = 'upper-pass'\nssid = 'lower'\npassword = 'lower-pass'\n"
            "secrets = {'ssid': 'table', 'password': 'table-pass'}\n"
        )
        self.assertEqual(wm._from_secrets(), [{"ssid": "upper", "password": "upper-pass"}])
        self._file("ssid = 'lower'\npassword = 'lower-pass'\nsecrets = {'ssid': 'table', 'password': 'table-pass'}\n")
        sys.modules.pop("secrets", None)
        self.assertEqual(wm._from_secrets(), [{"ssid": "lower", "password": "lower-pass"}])

    def test_a_file_that_fails_never_has_its_password_in_the_log(self):
        secret = "TopSecretWiFiPass99"
        for line, kind in (
            ("WIFI_PASSWORD = %s" % secret, "NameError"),
            ("WIFI_PASSWORD = int('%s')" % secret, "ValueError"),
            ("WIFI_PASSWORD = '%s" % secret, "SyntaxError"),
        ):
            with self.subTest(kind=kind):
                wm._secrets_faulted = False
                self.entries.clear()
                self._file("WIFI_SSID = 'home'\n%s\n" % line)
                sys.modules.pop("secrets", None)
                self.assertEqual(wm._from_secrets(), [])
                self.assertEqual(self.entries[-1][1], "%s failed to import: %s at secrets.py, line 2" % (self.root / "secrets.py", kind))
                self.assertIsNone(self.entries[-1][2])
                self.assertNotIn(secret, repr(self.entries))

    def test_micropython_reports_a_broken_file_without_the_password(self):
        interpreter = _mprun.need_micropython(self)
        secret = "TopSecretWiFiPass99"
        for line, kind in (
            ("WIFI_PASSWORD = %s" % secret, "NameError"),
            ("WIFI_PASSWORD = int('%s')" % secret, "ValueError"),
            ("WIFI_PASSWORD = '%s" % secret, "SyntaxError"),
        ):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                Path(tmp, "secrets.py").write_text("WIFI_SSID = 'home'\n%s\n" % line)
                code = (
                    "import sys; sys.path[:0] = [%r, %r]; import boarddev, wifi_manager; "
                    "boarddev._drive = lambda platform=None: %r; "
                    "boarddev.set_log(lambda *entry: print(entry)); wifi_manager._from_secrets()" % (tmp, str(_mprun.LIB), tmp)
                )
                result = _mprun.run([interpreter, "-c", code], timeout=60)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("failed to import: %s at secrets.py, line 2" % kind, result.stdout)
                self.assertNotIn(secret, result.stdout + result.stderr)

    def test_a_fault_in_the_file_is_logged_once_per_boot(self):
        self._file("raise RuntimeError('x')\n")
        wm._from_secrets()
        wm._from_secrets()
        self.assertEqual(len([e for e in self.entries if "failed to import" in e[1]]), 1)
        wm._secrets_faulted = False
        self._file("x = 1\n")
        sys.modules.pop("secrets", None)
        wm._from_secrets()
        wm._from_secrets()
        self.assertEqual(len([e for e in self.entries if "no WIFI_SSID" in e[1]]), 1)

    def test_the_log_names_the_file_it_found(self):
        path = str(self.root / "secrets.mpy")
        with mock.patch.object(wm, "_secrets_path", lambda: path), mock.patch.object(wm, "_from_secrets", lambda: [_net("sec")]):
            self._join(FakeRadio(script={"sec": [None]}))
        self.assertIn("trying the network in %s" % path, [e[1] for e in self.entries])

    def test_a_deadline_still_leaves_time_for_it(self):
        # The remembered password is out of date, so its join takes everything it is given.
        self._file(self.GOOD)
        self.known = self.stored = [_net("home")]
        radio = SlowRadio(script={"home": ["wrong password"] * 50, "sec": [None]})
        self.assertEqual(wm._join_known(radio, 20, deadline_s=30, carry_on=True), "10.0.0.5")
        self.assertEqual(radio.joins[-1], "sec")
        self.assertLessEqual(_clock[0], 30000)
        self.assertEqual(radio.started, [])

    def test_without_the_file_the_known_networks_keep_the_whole_deadline(self):
        self.known = self.stored = [_net("home")]
        radio = SlowRadio(script={"home": ["wrong password"] * 50})
        self.assertIsNone(wm._join_known(radio, 20, deadline_s=30, carry_on=True))
        self.assertEqual(radio.timeouts[0], 20)
        self.assertEqual(radio.started, ["home"])

    def test_an_unusable_file_never_costs_the_background_join(self):
        for text in ("raise RuntimeError('x')\n", "x = 1\n"):
            with self.subTest(text=text):
                wm._secrets_faulted = False
                sys.modules.pop("secrets", None)
                self._file(text)
                _clock[0] = 0
                self.known = self.stored = [_net("strong"), _net("weak")]
                radio = SlowRadio(seen={"strong": -40, "weak": -70}, script={"strong": ["wrong password"] * 50})
                join = radio.join

                def overrunning_join(ssid, password, timeout, join=join):
                    err = join(ssid, password, timeout)
                    _clock[0] += 20000  # a refused join can take longer than it was given
                    return err

                radio.join = overrunning_join
                self.assertIsNone(wm._join_known(radio, 20, deadline_s=30, carry_on=True))
                self.assertEqual(radio.joins, ["strong"])
                self.assertEqual(radio.started, ["weak"], "the one the deadline left untried, as without the file")

    def test_an_unusable_file_found_in_time_still_leaves_the_background_join(self):
        self._file("raise RuntimeError('x')\n")
        self.known = self.stored = [_net("strong"), _net("weak")]
        radio = SlowRadio(seen={"strong": -40, "weak": -70}, script={"strong": ["wrong password"] * 50, "weak": ["wrong password"] * 50})
        self.assertIsNone(wm._join_known(radio, 20, deadline_s=30, carry_on=True))
        self.assertTrue([e for e in self.entries if "failed to import" in e[1]], "it was tried and logged")
        self.assertEqual(radio.started, ["strong"], "every one failed, so the first, as without the file")
        self.assertLessEqual(_clock[0], 30000)

    def test_a_file_that_fails_to_join_leaves_the_known_network_joining(self):
        self._file(self.GOOD)
        self.known = self.stored = [_net("home")]
        radio = SlowRadio(script={"home": ["wrong password"] * 50, "sec": ["network not found"] * 50})
        self.assertIsNone(wm._join_known(radio, 20, deadline_s=30, carry_on=True))
        self.assertIn("sec", radio.joins)
        self.assertEqual(radio.started, ["home"])
        self.assertLessEqual(_clock[0], 30000)

    def test_only_the_file_gets_the_whole_deadline(self):
        self._file(self.GOOD)
        radio = SlowRadio(script={"sec": [None]})
        self.assertEqual(wm._join_known(radio, 20, deadline_s=30, carry_on=True), "10.0.0.5")
        self.assertEqual(radio.timeouts, [20])

    def test_without_a_deadline_the_last_resort_follows_the_first_step(self):
        self._file(self.GOOD)
        self.known = self.stored = [_net("home")]
        radio = FakeRadio(script={"home": ["network not found"] * 4, "sec": [None]})
        self.assertEqual(wm._join_known(radio, 5, retry_s=0, carry_on=True), "10.0.0.5")
        self.assertEqual(radio.joins[-1], "sec")

    def test_the_background_join_takes_it_when_nothing_is_known(self):
        self._file(self.GOOD)
        radio = mock.Mock()
        wm._start_join(radio)
        radio.start.assert_called_once_with("sec", "fake-pass")

    def test_a_known_network_means_the_background_join_never_reads_the_file(self):
        self._file(self.TRIPWIRE)
        wm._known = self._saved["_known"]
        radio = mock.Mock()
        with _toml(CIRCUITPY_WIFI_SSID="home", CIRCUITPY_WIFI_PASSWORD="pw"):
            wm._start_join(radio)
        radio.start.assert_called_once_with("home", "pw")
        self.assertFalse(hasattr(builtins, "_wm_imported"))
        radio = mock.Mock()
        self.stored = [{"ssid": "kept", "password": "pw2"}]
        wm._start_join(radio)
        radio.start.assert_called_once_with("kept", "pw2")
        self.assertFalse(hasattr(builtins, "_wm_imported"))

    def test_connect_repl_tries_settings_then_remembered_then_the_old_file(self):
        self._file(self.GOOD)
        wm._known = self._saved["_known"]
        self.stored = [{"ssid": "kept", "password": "pw2"}]
        radio = mock.Mock()
        radio.ip.return_value = None
        joined = []

        def join(ssid, password, timeout):
            joined.append(ssid)
            return None if ssid == "sec" else "not in range"

        radio.join.side_effect = join
        with (
            mock.patch.object(wm, "_radio", return_value=radio),
            mock.patch.object(wm, "_remember", lambda ssid, password, hidden=False: None),
            _toml(CIRCUITPY_WIFI_SSID="home", CIRCUITPY_WIFI_PASSWORD="pw"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertTrue(wm.connect_repl(prompt=False))
        self.assertEqual(joined, ["home", "kept", "sec"])

    def test_the_picker_lists_settings_and_remembered_networks_not_the_old_file(self):
        self._file(self.GOOD)
        wm._known = self._saved["_known"]
        self.stored = [{"ssid": "kept", "password": "pw2"}]
        packages = str(Path(__file__).resolve().parents[1] / "packages" / "endpointkit")
        station = types.SimpleNamespace(
            survey=lambda: {"home": (-40, True), "kept": (-50, True), "sec": (-60, True)},
            ssid=lambda: None,
            ip=lambda: None,
        )
        with mock.patch.object(sys, "path", [packages] + sys.path), _toml(CIRCUITPY_WIFI_SSID="home", CIRCUITPY_WIFI_PASSWORD="pw"):
            import endpointkit
            from endpointkit.providers import wifi as wifinet

            # Another test may have imported the provider with its own copy of wifi_manager.
            with mock.patch.object(wifinet, "wifi_manager", wm):
                picker = wifinet.WifiNet(radio=station, background=False)
                picker._seen = station.survey()
                states = {ep.local_id: ep.state for ep in picker._list()}
        self.assertEqual(states["home"], endpointkit.AVAILABLE)
        self.assertEqual(states["kept"], endpointkit.AVAILABLE)
        self.assertEqual(states["sec"], endpointkit.NEEDS_PAIRING, "a network only the old file knows still asks for its password")

    def test_a_file_that_raises_is_logged_without_its_values_and_setup_opens(self):
        self._file("WIFI_SSID = 'sec'\nWIFI_PASSWORD = int('TopSecretWiFiPass99')\n")
        opened = []
        radio = FakeRadio()
        fake = mock.Mock()
        fake.run.side_effect = lambda: opened.append(True) or "10.0.0.9"
        with (
            mock.patch.object(wm, "_radio", return_value=radio),
            mock.patch.object(wm, "_apply_power_save"),
            mock.patch.object(wm, "_set_hostname"),
            mock.patch.object(wm, "_board_display", return_value=None),
            mock.patch.object(wm, "_Setup", return_value=fake),
        ):
            self.assertEqual(wm.connect(), "10.0.0.9")
        self.assertEqual(opened, [True])
        messages = [e[1] for e in self.entries]
        self.assertTrue(any("failed to import: ValueError at secrets.py, line 2" in m for m in messages), messages)
        self.assertNotIn("TopSecretWiFiPass99", " ".join(messages))
        self.assertTrue(all(e[2] is None for e in self.entries if "failed to import" in e[1]))

    def test_a_file_without_a_network_is_logged_and_setup_still_opens(self):
        self._file("WIFI_PASSWORD = 'fake-pass'\n")
        fake = mock.Mock()
        fake.run.return_value = "10.0.0.9"
        with (
            mock.patch.object(wm, "_radio", return_value=FakeRadio()),
            mock.patch.object(wm, "_apply_power_save"),
            mock.patch.object(wm, "_set_hostname"),
            mock.patch.object(wm, "_board_display", return_value=None),
            mock.patch.object(wm, "_Setup", return_value=fake),
        ):
            self.assertEqual(wm.connect(), "10.0.0.9")
        self.assertTrue(any("has no WIFI_SSID" in e[1] for e in self.entries), self.entries)
        self.assertNotIn("fake-pass", " ".join(e[1] for e in self.entries))

    def test_the_standard_library_secrets_is_never_used(self):
        # No file by that name: whatever "secrets" is importable stays alone.
        sys.modules["secrets"] = types.SimpleNamespace(WIFI_SSID="from-the-stdlib", WIFI_PASSWORD="x")
        radio = FakeRadio(script={"from-the-stdlib": [None]})
        self.assertIsNone(self._join(radio))
        self.assertEqual(radio.joins, [])
        self.assertEqual(wm._from_secrets(), [])
        self.assertEqual(self._warnings(), [])

    def test_a_cached_stdlib_secrets_hides_the_file_and_is_never_taken_for_credentials(self):
        # The real stdlib module has no WIFI_SSID, so when it is already in
        # sys.modules it answers instead of the file: that is logged, not joined.
        import secrets as stdlib_secrets  # noqa: F401  (cached in sys.modules)

        self._file(self.GOOD)
        sys.modules["secrets"] = stdlib_secrets
        self.assertEqual(wm._from_secrets(), [])
        self.assertTrue(any("has no WIFI_SSID" in e[1] for e in self.entries), self.entries)

    def test_micropython_reads_settings_toml_itself_and_imports_secrets_last(self):
        interpreter = _mprun.need_micropython(self)
        self._file("raise RuntimeError('imported')\n")
        toml = self.root / "settings.toml"
        toml.write_text('CIRCUITPY_WIFI_SSID = "sample"\nCIRCUITPY_WIFI_PASSWORD = "fake-pass"\n')
        # A board's os has no getenv, so boarddev reads the file; the stand-in
        # has what wifi_manager and boarddev need and nothing else.
        code = (
            "import sys; sys.path[:0] = [%r, %r]\n"
            "import os as real\n"
            "class Board:\n"
            "    stat = staticmethod(real.stat)\n"
            "sys.modules['os'] = Board\n"
            "import boarddev, wifi_manager\n"
            "print('FROM', boarddev.__file__, wifi_manager.__file__)\n"
            "boarddev._drive = lambda platform=None: %r\n"
            "boarddev.set_log(lambda *entry: print('LOG', entry[1]))\n"
            "print('NETWORKS', wifi_manager._from_settings())\n"
            "print('IMPORTED', 'secrets' in sys.modules)\n"
            "print('LAST', wifi_manager._from_secrets())\n"
            "print('IMPORTED', 'secrets' in sys.modules)\n"
        ) % (self.dir.name, str(_mprun.LIB), str(self.root))
        result = _mprun.run([interpreter, "-c", code], timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("NETWORKS [{'ssid': 'sample', 'password': 'fake-pass'}]", result.stdout)
        # The first IMPORTED line comes before the last resort looks; the file
        # raises, so it is not left in sys.modules after the second either.
        self.assertEqual(result.stdout.count("IMPORTED False"), 2, result.stdout)
        self.assertLess(result.stdout.index("IMPORTED"), result.stdout.index("failed to import"))
        self.assertIn("RuntimeError at secrets.py, line 1", result.stdout)
        self.assertEqual(result.stdout.count("last resort"), 1)
        self.assertIn(str(_mprun.LIB), result.stdout, "the worktree's modules ran")


class CacheFileTest(unittest.TestCase):
    """Where ports without esp32.NVS remember networks: a writable drive."""

    def test_an_stm32_board_keeps_networks_on_flash(self):
        # On an Arduino GIGA, / only holds the mounts and refuses writes.
        self.assertEqual(wm._cache_file("pyboard"), "/flash/wifi_networks.json")

    def test_other_ports_keep_networks_at_the_root(self):
        self.assertEqual(wm._cache_file("rp2"), "/wifi_networks.json")
        self.assertEqual(wm._cache_file("linux"), "/wifi_networks.json")


if __name__ == "__main__":
    unittest.main()


class SettingsStoreTest(unittest.TestCase):
    """The power saving choice rides in the networks' own store, in an entry
    with no ``ssid`` that versions before it pass over."""

    def setUp(self):
        import tempfile

        self._dir = tempfile.TemporaryDirectory()
        self._saved = wm.CACHE_FILE
        wm.CACHE_FILE = self._dir.name + "/wifi_networks.json"

    def tearDown(self):
        wm.CACHE_FILE = self._saved
        self._dir.cleanup()

    def test_networks_and_the_choice_are_kept_together(self):
        wm._save([{"ssid": "bench", "password": "pw"}])
        with mock.patch.object(wm, "_apply_power_save"):
            wm.set_power_save(False)
        wm._save([{"ssid": "attic", "password": "x"}, {"ssid": "bench", "password": "pw"}])
        self.assertEqual(wm.networks(), ["attic", "bench"])
        self.assertIs(wm.power_save(), False)
        with open(wm.CACHE_FILE) as f:
            entries = json.load(f)
        old_reader = [n for n in entries if isinstance(n, dict) and n.get("ssid")]
        self.assertEqual([n["ssid"] for n in old_reader], ["attic", "bench"])

    def test_a_network_joined_elsewhere_is_remembered_first(self):
        wm._save([{"ssid": "bench", "password": "pw"}])
        self.assertTrue(wm.remember("attic", "x"))
        self.assertEqual(wm.networks(), ["attic", "bench"])
        wm.remember("bench", "new")
        self.assertEqual(wm.networks(), ["bench", "attic"])
        self.assertEqual(wm._load()[0]["password"], "new")

    def test_forgetting_the_networks_keeps_the_choice(self):
        with mock.patch.object(wm, "_apply_power_save"):
            wm.set_power_save(True)
        wm.forget()
        self.assertEqual(wm.networks(), [])
        self.assertIs(wm.power_save(), True)

    def test_no_choice_saved_means_the_default(self):
        with mock.patch.object(wm, "_has_battery", return_value=False):
            self.assertIs(wm.power_save(), False)
        with mock.patch.object(wm, "_has_battery", return_value=True):
            self.assertIs(wm.power_save(), True)


class FakeAP:
    """An esp32-shaped access point interface."""

    def __init__(self):
        self.on = False
        self.essid = None
        self.password = None
        self.stations = []
        self.addresses = ("192.168.4.1", "255.255.255.0", "192.168.4.1", "0.0.0.0")

    def active(self, on=None):
        if on is not None:
            self.on = bool(on)
        return self.on

    def config(self, **kw):
        self.essid = kw.get("essid", self.essid)
        self.password = kw.get("password", self.password)

    def ifconfig(self, addresses=None):
        if addresses is not None:
            self.addresses = addresses
        return self.addresses

    def status(self, what):
        return list(self.stations)


class HotspotTest(unittest.TestCase):
    """The hotspot's name and password ride in the networks' store, and it
    starts and stops on the access point interface, leaving the station."""

    def setUp(self):
        import tempfile

        self._dir = tempfile.TemporaryDirectory()
        self._saved = wm.CACHE_FILE, wm._radio
        wm.CACHE_FILE = self._dir.name + "/wifi_networks.json"
        self.ap = FakeAP()
        self.sta = ScanSta(linked=True)
        radio = wm._MPRadio.__new__(wm._MPRadio)
        radio._net = types.SimpleNamespace(AUTH_WPA2_PSK=3)
        radio.sta = self.sta
        radio.ap = self.ap
        radio.ssid = lambda: "bench" if self.sta.linked else None
        wm._radio = lambda: radio

    def tearDown(self):
        wm.CACHE_FILE, wm._radio = self._saved
        self._dir.cleanup()

    def test_setup_uses_its_own_subnet_until_it_closes(self):
        radio = wm._radio()
        original = self.ap.ifconfig()
        captive = ("192.0.2.1", "255.255.255.0", "192.0.2.1", "192.0.2.1")
        ui = FakeUI()
        setup = wm._Setup(radio, None, 5, rescan=False)
        setup._open_sockets = mock.Mock(return_value="http://192.0.2.1/setup/")
        setup._close_sockets = mock.Mock()
        radio.scan = lambda: {}

        def serve_dns(ip):
            self.assertEqual(self.ap.ifconfig(), captive)
            self.assertEqual(ip, captive[0])
            wm.cancel()

        setup._serve_dns = serve_dns
        with (
            mock.patch.object(wm.sys, "platform", "esp32"),
            mock.patch.object(wm, "AP_NAME", "Setup"),
            mock.patch.object(wm, "_make_ui", return_value=ui),
            mock.patch.object(wm, "_cancelled", False),
        ):
            self.assertIsNone(setup.run())
        setup._open_sockets.assert_called_once_with(captive[0])
        self.assertEqual(self.ap.ifconfig(), original)
        self.assertFalse(self.ap.on)
        self.assertTrue(ui.closed)

    def test_circuitpython_setup_restores_the_ap_subnet(self):
        original = tuple(map(IPv4Address, ("192.168.4.1", "255.255.255.0", "192.168.4.1")))
        captive = IPv4Address("192.0.2.1")
        hw = types.SimpleNamespace(ipv4_address_ap=original[0], ipv4_subnet_ap=original[1],
                                   ipv4_gateway_ap=original[2], start_ap=mock.Mock(), stop_ap=mock.Mock(), ap_active=False, ipv4_address=None)

        def set_address(*, ipv4, netmask, gateway):
            hw.ipv4_address_ap, hw.ipv4_subnet_ap, hw.ipv4_gateway_ap = ipv4, netmask, gateway

        hw.set_ipv4_address_ap = mock.Mock(side_effect=set_address)
        radio = wm._CPRadio.__new__(wm._CPRadio)
        radio.r = hw
        radio.scan = lambda: {}
        ui = FakeUI()
        setup = wm._Setup(radio, None, 5, rescan=False)
        setup._open_sockets = mock.Mock(return_value="http://192.0.2.1/setup/")
        setup._close_sockets = mock.Mock()

        def serve_dns(ip):
            self.assertEqual(hw.ipv4_address_ap, captive)
            self.assertEqual(ip, str(captive))
            wm.cancel()

        setup._serve_dns = serve_dns
        with (
            mock.patch.object(wm, "_CP", True),
            mock.patch.object(wm.sys, "platform", "Espressif"),
            mock.patch.object(wm, "AP_NAME", "Setup"),
            mock.patch.object(wm, "_make_ui", return_value=ui),
            mock.patch.object(wm, "_cancelled", False),
        ):
            self.assertIsNone(setup.run())
        setup._open_sockets.assert_called_once_with(str(captive))
        self.assertEqual(hw.set_ipv4_address_ap.call_args_list, [
            mock.call(ipv4=captive, netmask=original[1], gateway=captive),
            mock.call(ipv4=original[0], netmask=original[1], gateway=original[2]),
        ])
        hw.stop_ap.assert_called_once()
        self.assertTrue(ui.closed)

    def test_a_password_is_made_once_and_kept(self):
        first = wm.hotspot()
        self.assertEqual(first["name"], wm.boarddev.name())
        self.assertGreaterEqual(len(first["password"]), wm.HOTSPOT_PASSWORD_MIN)
        self.assertEqual(wm.hotspot(), first)

    def test_a_name_and_password_of_your_own_are_kept_beside_the_networks(self):
        wm._save([{"ssid": "bench", "password": "pw"}])
        wm.set_hotspot(name="Workshop", password="letmein123")
        self.assertEqual(wm.hotspot(), {"name": "Workshop", "password": "letmein123"})
        self.assertEqual(wm.networks(), ["bench"])
        wm.set_hotspot(name="")
        self.assertEqual(wm.hotspot(), {"name": wm.boarddev.name(), "password": "letmein123"})

    def test_a_password_too_short_or_a_name_too_long_is_refused(self):
        with self.assertRaises(ValueError):
            wm.set_hotspot(password="short")
        with self.assertRaises(ValueError):
            wm.set_hotspot(name="x" * 33)

    def test_a_circuitpython_hotspot_drops_the_station_first(self):
        calls = []
        hw = types.SimpleNamespace(
            ipv4_address="10.0.0.5",
            ipv4_address_ap="192.168.4.1",
            stop_station=lambda: calls.append("stop_station"),
            start_ap=lambda ssid, password: calls.append(("start_ap", ssid, password)),
        )
        radio = wm._CPRadio.__new__(wm._CPRadio)
        radio.r = hw
        self.assertEqual(radio.start_ap("garage", "secret123"), "192.168.4.1")
        self.assertEqual(calls, ["stop_station", ("start_ap", "garage", "secret123")])
        calls.clear()
        hw.ipv4_address = None
        radio.start_ap("garage", "secret123")
        self.assertEqual(calls, [("start_ap", "garage", "secret123")])

    def test_forgetting_the_networks_keeps_the_hotspot(self):
        wm.set_hotspot(password="letmein123")
        wm.forget()
        self.assertEqual(wm.hotspot()["password"], "letmein123")

    def test_captive_requires_an_exact_setup_route(self):
        import httpserver

        with mock.patch.object(httpserver, "server", return_value=None):
            with self.assertRaisesRegex(ValueError, "registered /setup"):
                wm.start_hotspot(captive=True)
        self.assertFalse(self.ap.on)

    def test_captive_refuses_an_active_ap(self):
        wm.start_hotspot()
        try:
            with mock.patch.object(self.ap, "config", side_effect=AssertionError("active AP reconfigured")):
                with self.assertRaisesRegex(RuntimeError, "already active"):
                    wm.start_hotspot(captive=True)
            self.assertTrue(self.ap.on)
        finally:
            wm.stop_hotspot()

    def test_captive_start_failure_rolls_back_the_subnet_and_socket(self):
        import httpserver
        import multimer
        import netsockets

        wm.set_hotspot(name="Setup", password="letmein123")
        original = self.ap.ifconfig()
        web = mock.Mock(port=80, routes=[types.SimpleNamespace(path="/setup")])
        release = web._temporary_captive.return_value
        pool = mock.Mock()
        pool.getaddrinfo.return_value = [(None, None, None, None, ("0.0.0.0", 53))]
        with (
            mock.patch.object(wm.sys, "platform", "esp32"),
            mock.patch.object(httpserver, "server", return_value=web),
            mock.patch.object(netsockets, "pool", return_value=pool),
            mock.patch.object(multimer, "every", side_effect=OSError("timer failed")),
        ):
            with self.assertRaisesRegex(OSError, "timer failed"):
                wm.start_hotspot(captive=True)
        release.assert_called_once_with()
        pool.socket.return_value.close.assert_called_once_with()
        web.add.assert_not_called()
        self.assertFalse(self.ap.on)
        self.assertEqual(self.ap.ifconfig(), original)

    def test_on_and_off_leave_the_station_on_its_network(self):
        wm.set_hotspot(name="Workshop", password="letmein123")
        with mock.patch.object(wm.sys, "platform", "esp32"):
            self.assertEqual(wm.start_hotspot(), "192.168.4.1")
        self.assertEqual((self.ap.essid, self.ap.password), ("Workshop", "letmein123"))
        self.ap.stations = [(b"\x01\x02\x03\x04\x05\x06",)]
        self.assertEqual(wm.hotspot_status(), {"on": True, "address": "192.168.4.1", "joined": 1, "station": "bench"})
        wm.stop_hotspot()
        self.assertFalse(self.ap.on)
        self.assertEqual(wm.hotspot_status()["on"], False)
        self.assertTrue(self.sta.linked)


class LogTest(_Patched):
    """Library messages and diagnostic failures go through ``boarddev.log``
    without ever carrying a password."""

    SECRET = "TopSecretWiFiPass99"

    def setUp(self):
        super().setUp()
        self._prev_hook = wm.boarddev.set_log(None)

    def tearDown(self):
        wm.boarddev.set_log(self._prev_hook)
        super().tearDown()

    def _run_connect(self, radio, **kwargs):
        with (
            mock.patch.object(wm, "_radio", return_value=radio),
            mock.patch.object(wm, "_apply_power_save"),
            mock.patch.object(wm, "_set_hostname"),
        ):
            return wm.connect(setup=False, **kwargs)

    def test_hook_receives_join_failure_with_wifi_manager_source(self):
        entries = []
        wm.boarddev.set_log(lambda source, message, exc: entries.append((source, message, exc)))
        self.known = [{"ssid": "home", "password": self.SECRET}]
        radio = FakeRadio(seen={"home": -62}, script={"home": ["wrong password", "wrong password"]})
        with mock.patch("builtins.print") as out:
            self.assertIsNone(self._run_connect(radio, timeout=5))
        out.assert_not_called()
        self.assertTrue(entries)
        self.assertTrue(all(source == "wifi_manager" for source, _, _ in entries))
        messages = [msg for _, msg, _ in entries]
        self.assertIn("home - wrong password", messages)
        self.assertIn("couldn't join a known network", messages)

    def test_default_output_still_prints(self):
        import contextlib
        import io

        self.known = [{"ssid": "home", "password": self.SECRET}]
        radio = SlowRadio(seen={}, script={"home": ["wrong password", "wrong password"]})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertIsNone(self._run_connect(radio, timeout=5))
            self.assertIsNone(self._run_connect(radio, wait=False))
        printed = buf.getvalue()
        self.assertIn("wifi_manager: joining home", printed)
        self.assertIn("wifi_manager: home - wrong password", printed)
        self.assertIn("wifi_manager: couldn't join a known network", printed)
        self.assertIn("wifi_manager: joining home in the background", printed)
        self.assertNotIn(self.SECRET, printed)

    def test_quiet_failure_reaches_hook_without_printing_by_default(self):
        import contextlib
        import io

        radio = FakeRadio(seen={})
        ap_err = OSError("ap stuck")

        def broken_stop():
            raise ap_err

        radio.stop_ap = broken_stop
        ui = FakeUI()
        wm._make_ui = lambda display_drv: ui
        s = wm._Setup(radio, None, 5, rescan=False)
        s._open_sockets = lambda *a: "http://192.168.4.1/setup/"
        s._close_sockets = s._serve_dns = lambda *a: None
        self.on_sleep = lambda n: wm.cancel()

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertIsNone(s.run())
        self.assertNotIn("stopping the setup access point failed", buf.getvalue())

        entries = []
        wm.boarddev.set_log(lambda source, message, exc: entries.append((source, message, exc)))
        self.assertIsNone(s.run())
        self.assertIn(("wifi_manager", "stopping the setup access point failed.", ap_err), entries)

    def test_no_message_or_exception_carries_the_password(self):
        entries = []
        wm.boarddev.set_log(lambda source, message, exc: entries.append((source, message, exc)))

        # Refused proven network, retries, background join, and successful join.
        net = {"ssid": "home", "password": self.SECRET}
        self.known = self.stored = [net]
        radio = SlowRadio(
            seen={"home": -55},
            script={"home": ["wrong password", "wrong password", None]},
        )
        self.assertEqual(self._run_connect(radio, timeout=5), "10.0.0.5")
        self._run_connect(radio, wait=False)

        # Corrupted saved-networks store containing a stored password (bad UTF-8 and bad JSON).
        real_record = wm._record
        for bad_raw in (
            ('[{"ssid": "home", "password": "%s"' % self.SECRET).encode(),
            ('[{"ssid": "home", "password": "%s"}]' % self.SECRET).encode() + b"\xff",
        ):
            with mock.patch.object(wm, "_store_read", return_value=bad_raw):
                self.assertEqual(real_record(), [])

        # A setup form whose password isn't valid UTF-8.
        setup = wm._Setup(None, None, 5, False)
        from httpserver import Request

        server = mock.Mock()
        body = ("ssid=home&password=%s%%FF" % self.SECRET).encode()
        req = Request(server, None, "POST", "/join", {}, body, ("192.168.4.2", 80))
        setup.ap_prefix = "192.168.4."
        setup._respond(req)
        self.assertIn(b"400 Bad Request", server._send_and_close.call_args.args[1])
        self.assertEqual(entries[-1], ("wifi_manager", "page error: the request isn't valid UTF-8", None))

        self.assertTrue(entries)
        for source, message, exc in entries:
            self.assertNotIn(self.SECRET, message, (source, message, exc))
            if exc is not None:
                self.assertNotIn(self.SECRET, repr(exc), (source, message, exc))
                self.assertNotIn(self.SECRET, str(exc), (source, message, exc))


class NvmReserveTest(unittest.TestCase):
    def test_nvm_storage_reserves_second_half(self):
        memory = bytearray(128)
        with (
            mock.patch.object(wm, "_store_kind", return_value="nvm"),
            mock.patch.dict(sys.modules, {"microcontroller": types.SimpleNamespace(nvm=memory)}),
        ):
            self.assertEqual(wm._store_limit(), 58)
            wm._store_write(bytes(58))
            with self.assertRaises(ValueError):
                wm._store_write(bytes(59))
            self.assertEqual(memory[64:], bytes(64))

    def test_write_record_logs_when_networks_are_dropped_for_space(self):
        entries = []
        nets = [{"ssid": "net-%d" % i, "password": "secret-password-%d" % i} for i in range(6)]
        with (
            mock.patch.object(wm, "_store_limit", return_value=80),
            mock.patch.object(wm, "_store_write"),
            mock.patch.object(wm.boarddev, "log", side_effect=lambda *a, **kw: entries.append(a)),
        ):
            self.assertTrue(wm._write_record(nets, {}))
        self.assertTrue(any("dropped" in msg for _, msg in entries), entries)
