import contextlib
import copy
import io
import json
import subprocess
import tempfile
import unittest

from pathlib import Path
from typing import Any, Dict, List
from unittest import mock

import main

from lib.client import Client, ClientError, Unreachable
from lib.fake import Fake
from lib.iperf import Iperf, IperfError
from lib.nm import NetworkManager
from lib.pinger import PingDuring, PingError, Pinger
from lib.remote import Remote
from lib.report import Report
from lib.utils import Utils, Say
from lib.tester import Tester


def response(body: object, status: int = 200) -> mock.Mock:
    res = mock.Mock(status_code=status)
    res.json.return_value = body
    return res


def quiet(test: unittest.TestCase) -> io.StringIO:
    """Swallow what the code under test prints."""
    out = io.StringIO()
    redirect = contextlib.redirect_stdout(out)
    redirect.__enter__()
    test.addCleanup(redirect.__exit__, None, None, None)
    return out


def visit(
    up: float = 100,
    down: float = 100,
    loss: float = 0,
    jitter: float = 0.5,
    latency: float = 3,
) -> Dict[str, Any]:
    """One clean visit to a channel, in the shape Tester saves."""
    return {
        "ping_idle": Fake.ping(2),
        "tcp_up": Fake.tcp([up] * 4),
        "tcp_down": Fake.tcp([down] * 4, reverse=True),
        "udp_up": Fake.udp(loss, jitter),
        "udp_down": Fake.udp(loss, jitter),
        "ping_udp_up": Fake.ping(latency),
        "ping_udp_down": Fake.ping(latency),
        "errors": {},
    }


class TestIperf(unittest.TestCase):
    def run_with(self, *outputs: Any) -> Any:
        results = [
            o if isinstance(o, BaseException) else mock.Mock(stdout=json.dumps(o)) for o in outputs
        ]
        with mock.patch("lib.iperf.subprocess.run", side_effect=results) as run:
            with mock.patch("lib.iperf.time.sleep"):
                try:
                    return Iperf("example.com").run(10), run
                finally:
                    self.calls = run.call_count

    def test_args(self) -> None:
        i = Iperf("example.com")
        tcp = i.args(20, omit=2)
        self.assertEqual(["-O", "2"], tcp[-2:])
        self.assertNotIn("-u", tcp)
        self.assertNotIn("-R", tcp)
        self.assertEqual(["-t", "20"], tcp[tcp.index("-t") :][:2])

        udp = i.args(10, udp=True, reverse=True, rate="20M")
        self.assertEqual(["-u", "-b", "20M", "-l", "1200", "-R"], udp[-6:])
        self.assertNotIn("-O", udp)

    def test_returns_result(self) -> None:
        res, _ = self.run_with({"end": {"ok": 1}})
        self.assertEqual({"end": {"ok": 1}}, res)

    def test_retries_while_server_is_busy(self) -> None:
        busy = {"error": "error - the server is busy running a test. try again later"}
        res, _ = self.run_with(busy, busy, {"end": {}})
        self.assertEqual(3, self.calls)

        with self.assertRaisesRegex(IperfError, "busy"):
            self.run_with(*[busy] * 10)
        self.assertEqual(5, self.calls)

    def test_error_from_iperf(self) -> None:
        with self.assertRaisesRegex(IperfError, "Connection refused$"):
            self.run_with({"error": "unable to connect to server: Connection refused: "})
        self.assertEqual(1, self.calls)

    def test_no_usable_output(self) -> None:
        with mock.patch("lib.iperf.subprocess.run", return_value=mock.Mock(stdout="oops")):
            with self.assertRaisesRegex(IperfError, "no result"):
                Iperf("example.com").run(1)
        with self.assertRaisesRegex(IperfError, "no result"):
            self.run_with({"start": {}})

    def test_timeout_and_missing_binary(self) -> None:
        with self.assertRaisesRegex(IperfError, "in time"):
            self.run_with(subprocess.TimeoutExpired("iperf3", 1))
        with self.assertRaisesRegex(IperfError, "not installed"):
            self.run_with(FileNotFoundError())

    def test_ctrl_c_is_not_swallowed(self) -> None:
        with self.assertRaises(KeyboardInterrupt):
            self.run_with(KeyboardInterrupt())


class TestPing(unittest.TestCase):
    def test_stats(self) -> None:
        s = Pinger.stats([10, 12, 10, 14], 5)
        self.assertEqual((5, 4, 20.0), (s["sent"], s["received"], s["loss"]))
        self.assertEqual((10, 11.5, 14, 14), (s["min"], s["avg"], s["p95"], s["max"]))
        self.assertAlmostEqual((2 + 2 + 4) / 3, s["jitter"])

    def test_p95_ignores_the_slowest_few(self) -> None:
        self.assertEqual(95, Pinger.stats(list(range(1, 101)), 100)["p95"])

    def test_stats_with_no_replies(self) -> None:
        s = Pinger.stats([], 3)
        self.assertEqual(100.0, s["loss"])
        self.assertNotIn("avg", s)

    def test_measure(self) -> None:
        reply = mock.Mock(rtts=[1.0, 3.0], packets_sent=4)
        with mock.patch("lib.pinger.ping", return_value=reply) as ping:
            s = Pinger.measure("example.com", 5)
        self.assertEqual(50, ping.call_args[1]["count"])
        self.assertEqual((50.0, 2.0), (s["loss"], s["avg"]))

        with mock.patch("lib.pinger.ping", side_effect=OSError("not allowed")):
            with self.assertRaisesRegex(PingError, "not allowed"):
                Pinger.measure("example.com", 5)

    def test_ping_during(self) -> None:
        with mock.patch("lib.pinger.Pinger.measure", return_value={"avg": 7}) as measure:
            with PingDuring("example.com", 3) as p:
                pass
        self.assertEqual({"avg": 7}, p.result())
        measure.assert_called_once_with("example.com", 3)

        with mock.patch("lib.pinger.Pinger.measure", side_effect=PingError("no route")):
            with PingDuring("example.com", 3) as p:
                pass
        with self.assertRaisesRegex(PingError, "no route"):
            p.result()


class TestTester(unittest.TestCase):
    def setUp(self) -> None:
        quiet(self)
        patch = mock.patch("lib.pinger.Pinger.measure", return_value=Fake.ping(3))
        patch.start()
        self.addCleanup(patch.stop)

    def make(self, wired: bool = False, fail_on: int = -1) -> Tester:
        t = Tester("example.com", 20, wired=wired, link_info=lambda: {"signal": -50.0})
        self.calls: List[Any] = []

        def run(seconds: int, udp: bool = False, reverse: bool = False, **kw: Any) -> Any:
            self.calls.append((udp, reverse, seconds))
            if len(self.calls) - 1 == fail_on:
                raise IperfError("it broke")
            return Fake.udp() if udp else Fake.tcp([100.0] * seconds, reverse=reverse)

        t.iperf.run = run  # type: ignore
        return t

    def test_runs_every_step(self) -> None:
        t = self.make()
        t.run(36)
        # upload first, and reverse mode is the download
        self.assertEqual(
            [(False, False, 20), (False, True, 20), (True, False, 10), (True, True, 10)], self.calls
        )
        run = t.get_results()[36]["runs"][0]
        expected = ["errors", "link", "ping_idle", "ping_udp_down", "ping_udp_up"]
        expected += ["tcp_down", "tcp_up", "udp_down", "udp_up"]
        self.assertEqual(expected, sorted(run))
        self.assertEqual({}, run["errors"])

    def test_wired_side_swaps_directions(self) -> None:
        t = self.make(wired=True)
        t.run(36)
        self.assertEqual([True, False, True, False], [reverse for _, reverse, _ in self.calls])
        run = t.get_results()[36]["runs"][0]
        self.assertEqual(1, run["tcp_up"]["start"]["test_start"]["reverse"])

    def test_failed_step_does_not_stop_the_rest(self) -> None:
        t = self.make(fail_on=1)
        t.run(36)
        run = t.get_results()[36]["runs"][0]
        self.assertEqual({"tcp_down": "it broke"}, run["errors"])
        self.assertNotIn("tcp_down", run)
        self.assertIn("udp_down", run)
        self.assertEqual(4, len(self.calls))

    def test_failed_udp_keeps_no_ping(self) -> None:
        t = self.make(fail_on=2)
        t.run(36)
        run = t.get_results()[36]["runs"][0]
        self.assertNotIn("ping_udp_up", run)
        self.assertIn("ping_udp_down", run)

    def test_ctrl_c_is_not_swallowed(self) -> None:
        t = self.make()
        t.iperf.run = mock.Mock(side_effect=KeyboardInterrupt)  # type: ignore
        with self.assertRaises(KeyboardInterrupt):
            t.run(36)

    def test_visits_add_up(self) -> None:
        t = self.make()
        t.run(36)
        t.fail(36, "no ping")
        t.note(36, "radio", {"busy": 5.0})
        t.note(40, "radio", {"busy": 5.0})
        runs = t.get_results()[36]["runs"]
        self.assertEqual(2, len(runs))
        self.assertEqual({"error": "no ping", "radio": {"busy": 5.0}}, runs[1])
        self.assertNotIn(40, t.get_results())

    def test_debug_makes_up_a_whole_visit(self) -> None:
        t = Tester("example.com", 20, debug=True)
        t.run(36)
        t.run(36, 1)
        self.assertEqual("", t.preflight())
        measured = [Report.measure(r) for r in t.get_results()[36]["runs"]]
        self.assertNotIn("error", measured[0])
        self.assertEqual(20, len(measured[0]["sec"]))
        self.assertNotEqual(measured[0]["speed"], measured[1]["speed"])

    def test_preflight(self) -> None:
        self.assertEqual("", self.make().preflight())
        self.assertEqual([(False, False, 1), (True, False, 1)], self.calls)
        self.assertEqual("it broke", self.make(fail_on=1).preflight())


class TestWaiting(unittest.TestCase):
    def setUp(self) -> None:
        out = contextlib.redirect_stdout(io.StringIO())
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)

    def test_chan_1_does_not_match_11(self) -> None:
        outs = ["channel 11 (2462 MHz)", "channel 1 (2412 MHz)"]
        with mock.patch("lib.nm.time.sleep"):
            with mock.patch("lib.nm.subprocess.check_output", side_effect=outs) as iw:
                self.assertTrue(NetworkManager("uuid").wait_for_chan(1))
        self.assertEqual(2, iw.call_count)

    def test_ping_failure_is_reported(self) -> None:
        with mock.patch("lib.pinger.time.sleep"), mock.patch(
            "lib.pinger.ping", side_effect=OSError
        ):
            self.assertFalse(Pinger.wait_for_ping("example.com"))

    def test_remote_debug_does_not_ssh(self) -> None:
        with mock.patch("lib.remote.paramiko") as ssh:
            self.assertTrue(Remote("example.com", "wlan0", debug=True).wait_for_chan(1))
        ssh.client.SSHClient.assert_not_called()


class TestMain(unittest.TestCase):
    preflight = ""
    options: Dict[str, Any] = {}

    def run_main(self, change_chan: mock.Mock, **run: object) -> None:
        with mock.patch.multiple(
            "main", Client=mock.DEFAULT, Tester=mock.DEFAULT, dump_data=mock.DEFAULT
        ) as m, contextlib.redirect_stdout(io.StringIO()), mock.patch("main.time.sleep"):
            m["Client"].return_value.get_chan.return_value = "auto"
            m["Client"].return_value.change_chan = change_chan
            m["Tester"].return_value.get_results.return_value = {}
            m["Tester"].return_value.preflight.return_value = self.preflight
            m["Tester"].return_value.run.configure_mock(**run)
            self.tester = m["Tester"].return_value
            main.test(main.Mode.WIRED, "ap", "unifi", "iperf", "5", "", 1, True, **self.options)

    def test_nothing_is_changed_if_the_tests_cannot_run(self) -> None:
        self.preflight = "connection refused"
        change = mock.Mock()
        with self.assertRaises(SystemExit):
            self.run_main(change)
        change.assert_not_called()

    def test_bad_channel_list(self) -> None:
        self.options = {"channels": "36,7"}
        change = mock.Mock()
        with self.assertRaises(SystemExit):
            self.run_main(change)
        change.assert_not_called()

    def test_rounds_go_there_and_back(self) -> None:
        self.options = {"channels": "36,40,44", "rounds": 2}
        self.run_main(mock.Mock())
        visits = [c[0] for c in self.tester.run.call_args_list]
        self.assertEqual([(36, 0), (40, 0), (44, 0), (44, 1), (40, 1), (36, 1)], visits)

    def test_estimate(self) -> None:
        # 5s settle, 5s idle ping, two 22s speed tests, two 10s loss tests, 10s to switch
        self.assertAlmostEqual(2 * 84 / 60, main.estimate([36], 2, 20, 2, 10))
        self.assertGreater(main.estimate([52], 1, 20, 2, 10), main.estimate([36], 1, 20, 2, 10))

    def test_restores_channel(self) -> None:
        change = mock.Mock()
        self.run_main(change)
        self.assertEqual(mock.call("na", "auto"), change.call_args)

    def test_restores_channel_on_ctrl_c(self) -> None:
        change = mock.Mock()
        with self.assertRaises(KeyboardInterrupt):
            self.run_main(change, side_effect=KeyboardInterrupt)
        self.assertEqual([mock.call("na", 36), mock.call("na", "auto")], change.call_args_list)

    def change(self, outcome: object) -> "tuple[str, mock.Mock, mock.Mock]":
        client, nm, clock = mock.Mock(), mock.Mock(), [0.0]
        client.change_chan.side_effect = outcome
        with mock.patch("main.time") as t:
            t.time.side_effect = lambda: clock[0]
            t.sleep.side_effect = lambda s: clock.__setitem__(0, clock[0] + s)
            error = main.change_chan(client, nm, main.Mode.WIRELESS, "na", 149)
        return error, client, nm

    def test_change_chan_waits_out_dfs_without_touching_wifi(self) -> None:
        error, _, nm = self.change([Unreachable("down")] * 25 + [None])  # 75s
        self.assertEqual("", error)
        nm.try_reconnect.assert_not_called()

    def test_change_chan_reconnects_then_gives_up(self) -> None:
        error, _, nm = self.change(Unreachable("down"))
        self.assertEqual("down", error)
        self.assertEqual(3, nm.try_reconnect.call_count)

    def test_change_chan_does_not_retry_rejection(self) -> None:
        error, client, _ = self.change(ClientError("no"))
        self.assertEqual("no", error)
        client.change_chan.assert_called_once()

    def test_second_ctrl_c_reports_original_channel(self) -> None:
        out = io.StringIO()
        change = mock.Mock(side_effect=KeyboardInterrupt)
        with mock.patch("main.Client") as c, contextlib.redirect_stdout(out):
            c.return_value.get_chan.return_value = 149
            c.return_value.change_chan = change
            with self.assertRaises(KeyboardInterrupt):
                main.test(main.Mode.WIRED, "ap", "unifi", "iperf", "5", "", 1, True)
        self.assertEqual(2, change.call_count)
        self.assertIn("set the channel to 149 by hand", out.getvalue())


class TestReport(unittest.TestCase):
    def test_measure(self) -> None:
        run = visit(up=100, down=200)
        run["udp_up"], run["udp_down"] = Fake.udp(0.2, 2), Fake.udp(0.4, 4)
        run["ping_udp_up"], run["ping_udp_down"] = Fake.ping(10), Fake.ping(20)
        run["link"] = {"signal": -50.0, "tx_rate": 866.6}
        m = Report.measure(run)
        self.assertEqual((150, 100, 200), (m["speed"], m["up"], m["down"]))
        self.assertAlmostEqual(0.3, m["loss"])
        self.assertAlmostEqual(3, m["jitter"])
        self.assertAlmostEqual(15, m["latency"])
        self.assertEqual(2, m["idle"])
        self.assertEqual((-50.0, 866.6), (m["signal"], m["linkRate"]))
        self.assertEqual([200.0] * 4, m["sec"])
        self.assertEqual(([100.0] * 4, [200.0] * 4), (m["secUp"], m["secDown"]))
        self.assertEqual(0, m["pingLoss"])
        expected = {"loss": "udp", "latency": "ping under load", "jitter": "udp"}
        self.assertEqual(expected, m["sources"])

    def test_warm_up_seconds_are_left_out(self) -> None:
        run = visit()
        run["tcp_down"]["intervals"][0]["sum"]["omitted"] = True
        self.assertEqual(3, len(Report.measure(run)["sec"]))

    def test_marks(self) -> None:
        def marks(**kw: float) -> Dict[str, float]:
            return Report.marks(Report.measure(visit(**kw)), 100)

        self.assertEqual(
            {"loss": 100, "latency": 100, "speed": 100, "jitter": 100, "steady": 100}, marks()
        )
        self.assertAlmostEqual(50, marks(loss=0.5)["loss"])
        self.assertEqual(0, marks(loss=2)["loss"])
        self.assertAlmostEqual(50, marks(latency=27.5)["latency"])
        self.assertEqual(0, marks(latency=80)["latency"])
        self.assertAlmostEqual(50, marks(jitter=10.5)["jitter"])
        self.assertEqual(0, marks(jitter=25)["jitter"])
        self.assertEqual(50, marks(up=50, down=50)["speed"])

    def test_steadiness(self) -> None:
        run = visit()
        self.assertEqual(0, Report.measure(run)["stalled"])

        # One second in eight below half the usual speed
        run["tcp_down"] = Fake.tcp([100.0, 100.0, 49.0, 100.0], reverse=True)
        m = Report.measure(run)
        self.assertEqual(12.5, m["stalled"])
        self.assertEqual(75, Report.marks(m, 100)["steady"])

        # Ping spikes count as much as stalls
        m["stalled"], m["p95"] = 0, 110
        self.assertEqual(75, Report.marks(m, 100)["steady"])
        m["stalled"], m["p95"] = 40, 500
        self.assertEqual(0, Report.marks(m, 100)["steady"])

        # Either half is enough on its own
        m["stalled"], m["p95"] = 12.5, None
        self.assertEqual(50, Report.marks(m, 100)["steady"])

    def test_steady_channel_beats_faster_stalling_one(self) -> None:
        stalls = visit(110, 110)
        stalls["tcp_down"] = Fake.tcp([150.0] * 5 + [10.0] * 3, reverse=True)
        report = Report.build({36: {"runs": [visit(100, 100)]}, 40: {"runs": [stalls]}})
        self.assertEqual(36, report["best"])

    def test_falls_back_when_a_test_failed(self) -> None:
        run = visit()
        del run["udp_up"], run["udp_down"]
        run["ping_udp_up"] = Fake.ping(3, lost=5)
        m = Report.measure(run)
        self.assertEqual(("ping", "ping"), (m["sources"]["loss"], m["sources"]["jitter"]))
        self.assertGreater(m["loss"], 0)

        del run["ping_udp_up"], run["ping_udp_down"]
        m = Report.measure(run)
        self.assertEqual("idle ping", m["sources"]["latency"])
        self.assertEqual(2, m["latency"])

    def test_results_from_before_the_overhaul(self) -> None:
        old = {"36": Fake.tcp([100.0] * 4, rtt_ms=20, retransmits=100), "40": {"error": "no ping"}}
        report = Report.build(old)
        c = report["channels"][0]
        self.assertEqual({"loss": "tcp", "latency": "tcp", "jitter": None}, c["sources"])
        self.assertEqual(["latency", "loss", "speed", "steady"], sorted(c["marks"]))
        self.assertEqual(20, c["latency"])
        self.assertEqual("no ping", report["channels"][1]["error"])
        self.assertEqual(3, len(report["notes"]))
        self.assertEqual(36, report["best"])

    def test_clean_channel_beats_faster_lossy_one(self) -> None:
        results = {36: {"runs": [visit(100, 100)]}, 40: {"runs": [visit(110, 110, loss=0.9)]}}
        report = Report.build(results)
        self.assertEqual(36, report["best"])
        self.assertEqual([], report["close"])
        self.assertEqual([], report["notes"])

    def test_rounds_use_the_middle_value(self) -> None:
        runs = [visit(100, 100), visit(300, 300, latency=40), visit(200, 200), {"error": "no ping"}]
        report = Report.build({36: {"runs": runs}})
        c = report["channels"][0]
        self.assertEqual((200, 3, 3, 1), (c["speed"], c["latency"], c["runs"], c["failed"]))
        self.assertLess(c["scoreMin"], c["score"])
        self.assertNotIn("rounds", c)
        self.assertIn("3 rounds", report["meta"])

    def test_just_as_good(self) -> None:
        steady = {"runs": [visit(100, 100)]}
        report = Report.build({36: steady, 40: {"runs": [visit(90, 90)]}})
        self.assertEqual((36, [40]), (report["best"], report["close"]))

        report = Report.build({36: steady, 40: {"runs": [visit(80, 80)]}})
        self.assertEqual([], report["close"])

        # 36 still wins, but its own rounds differ by more than its lead
        shaky = {"runs": [visit(100, 100), visit(100, 100), visit(100, 100, latency=45)]}
        report = Report.build({36: shaky, 40: {"runs": [visit(80, 80)]}})
        self.assertEqual((36, [40]), (report["best"], report["close"]))

    def test_channel_with_no_speed_test_is_an_error(self) -> None:
        run = {"ping_idle": Fake.ping(2), "errors": {"tcp_up": "it broke", "tcp_down": "it broke"}}
        report = Report.build({36: {"runs": [run]}, 40: {"runs": []}, 44: {}})
        self.assertEqual(
            ["it broke", "no data", "no data"], [c["error"] for c in report["channels"]]
        )
        self.assertIsNone(report["best"])

    def test_failed_steps_are_reported(self) -> None:
        run = visit()
        del run["udp_down"]
        run["errors"] = {"udp_down": "it broke"}
        report = Report.build({36: {"runs": [run]}})
        self.assertEqual(["udp_down: it broke"], report["channels"][0]["problems"])
        self.assertIn("Some measurements failed", report["notes"][0])

    def test_write(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "report.html"
            meta = {"band": "2", "width": 20, "seconds": 4, "start": 1796327112, "udp_rate": "20M"}
            best = Report.write({"meta": meta, 1: {"runs": [visit()]}, 6: {"runs": []}}, out)
            html = out.read_text()
        assert best is not None
        self.assertEqual(1, best["ch"])
        self.assertNotIn("/*DATA*/", html)
        self.assertIn("2.4 GHz channel test", html)
        self.assertIn("loss and jitter at 20 Mb/s, 20 MHz wide", html)

    def test_write_with_no_results(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(Report.write({"36": {"error": "no ping"}}, Path(d) / "r.html"))

    def test_dump_data_writes_json_and_html(self) -> None:
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d, mock.patch(
            "main.RESULTS_DIR", Path(d) / "results"
        ):
            with contextlib.redirect_stdout(out):
                main.dump_data(123, {36: {"runs": [visit()]}}, {"band": "5"})
            names = sorted(p.name for p in (Path(d) / "results").iterdir())
        self.assertEqual(["results.123.html", "results.123.json"], names)
        self.assertIn("Best so far: channel 36", out.getvalue())


class TestSay(unittest.TestCase):
    def test_say(self) -> None:
        f = io.StringIO()
        with contextlib.redirect_stdout(f):
            Say.start("foobar")
            self.assertEqual("-- foobar: ", f.getvalue())
            Say.end()
        self.assertEqual("-- foobar: done\n", f.getvalue())


class TestUtils(unittest.TestCase):
    def test_mbps(self) -> None:
        self.assertEqual("12.35 Mbs", Utils.mbps(12345678))


class TestChannels(unittest.TestCase):
    def test_select_channels(self) -> None:
        self.assertEqual(25, len(Utils.select_channels("5")))
        self.assertEqual(11, len(Utils.select_channels("2")))
        self.assertEqual([36, 149], Utils.select_channels("5", "149, 36"))
        self.assertEqual([36, 149], Utils.select_channels("5", "36,100,149", no_dfs=True))
        self.assertEqual(9, len(Utils.select_channels("5", no_dfs=True)))

    def test_bad_channels(self) -> None:
        for mode, only in [("5", "6"), ("2", "36"), ("5", "abc"), ("5", "36;40")]:
            with self.assertRaises(ValueError):
                Utils.select_channels(mode, only)
        with self.assertRaisesRegex(ValueError, "no channels left"):
            Utils.select_channels("5", "100", no_dfs=True)

    def test_parse_link(self) -> None:
        out = "Connected to aa:bb\n\tsignal: -49 dBm\n\trx bitrate: 780.0 MBit/s\n\ttx bitrate: 866.6 MBit/s"
        expected = {"signal": -49.0, "tx_rate": 866.6, "rx_rate": 780.0}
        self.assertEqual(expected, Utils.parse_link(out))
        self.assertEqual({}, Utils.parse_link("Not connected."))


class TestClient(unittest.TestCase):
    def make(self, channel: object = 6) -> Client:
        c = Client("example.com", ap_id="ap")
        self.table = [
            {"radio": "na", "channel": 36, "ht": 40, "tx_power_mode": "low"},
            {"radio": "ng", "channel": channel, "ht": 20, "tx_power_mode": "medium"},
        ]
        stats = [{"radio": "ng", "channel": 6, "cu_total": 30, "cu_self_rx": 4, "cu_self_tx": 6}]
        device = {
            "_id": "ap",
            "name": "attic",
            "radio_table": self.table,
            "radio_table_stats": stats,
        }
        c.get = mock.Mock(return_value=response({"data": [device]}))
        c.put = mock.Mock(return_value=response({"meta": {"rc": "ok"}}))
        return c

    def test_change_chan_only_touches_channel(self) -> None:
        c = self.make()
        expected = copy.deepcopy(self.table)
        expected[1]["channel"] = 11
        c.change_chan("ng", 11)
        self.assertEqual({"radio_table": expected}, c.put.call_args[0][1])

    def test_change_chan_rejected(self) -> None:
        c = self.make()
        c.put.return_value = response({"meta": {"rc": "error", "msg": "api.err.Nope"}}, 400)
        with self.assertRaisesRegex(ClientError, "api.err.Nope"):
            c.change_chan("ng", 11)

    def test_radio_stats(self) -> None:
        c = self.make()
        self.assertEqual({"busy": 30, "busy_others": 20}, c.get_radio_stats("ng", 6))
        # still about the channel the AP just left
        self.assertEqual({}, c.get_radio_stats("ng", 11))
        self.assertEqual({}, c.get_radio_stats("na", 36))

    def test_width(self) -> None:
        self.assertEqual(20, self.make().get_width("ng"))

    def test_get_chan_auto(self) -> None:
        self.assertEqual("auto", self.make("auto").get_chan("ng"))

    def test_auth(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            c = Client("example.com")
            c.auth_file = Path(d) / "new" / "auth.json"

            c.post = mock.Mock(return_value=response({"meta": {"rc": "error"}}, 400))
            with self.assertRaises(ClientError):
                c.auth("user", "bad")
            self.assertFalse(c.auth_file.exists())

            good = response({"meta": {"rc": "ok"}})
            good.cookies.get_dict.return_value = {"unifises": "x"}
            c.post.return_value = good
            c.auth("user", "good")
            self.assertEqual(0o600, c.auth_file.stat().st_mode & 0o777)

    def test_get_url(self) -> None:
        c = Client("example.com")
        self.assertEqual("https://example.com/foo", c.get_url("foo"))
        self.assertEqual("https://example.com/barfoo", c.get_url("/barfoo"))


if __name__ == "__main__":
    unittest.main()
