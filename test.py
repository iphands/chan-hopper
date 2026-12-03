import contextlib
import copy
import io
import tempfile
import unittest

from pathlib import Path
from unittest import mock

import main

from lib.client import Client, ClientError, Unreachable
from lib.nm import NetworkManager
from lib.pinger import Pinger
from lib.remote import Remote
from lib.utils import Utils, Say
from lib.tester import Tester


def response(body: object, status: int = 200) -> mock.Mock:
    res = mock.Mock(status_code=status)
    res.json.return_value = body
    return res


class TestTester(unittest.TestCase):
    def test_run(self) -> None:
        tester = Tester("example.com", 90, debug=True)
        f = io.StringIO()
        expected = actual = ""
        with contextlib.redirect_stdout(f):
            tester.run(11)
            expected = "-- Running test: done, curr: 12.35 Mbs, best: 12.35 Mbs on 11"
            actual = f.getvalue().strip()
        self.assertEqual(expected, actual)

    def test_ctrl_c_is_not_swallowed(self) -> None:
        tester = Tester("example.com", 90)
        with mock.patch("lib.tester.subprocess.run", side_effect=KeyboardInterrupt):
            with contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(KeyboardInterrupt):
                    tester.run(11)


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
    def run_main(self, change_chan: mock.Mock, **run: object) -> None:
        with mock.patch.multiple(
            "main", Client=mock.DEFAULT, Tester=mock.DEFAULT, dump_data=mock.DEFAULT
        ) as m, contextlib.redirect_stdout(io.StringIO()), mock.patch("main.time.sleep"):
            m["Client"].return_value.get_chan.return_value = "auto"
            m["Client"].return_value.change_chan = change_chan
            m["Tester"].return_value.get_results.return_value = {}
            m["Tester"].return_value.run.configure_mock(**run)
            main.test(main.Mode.WIRED, "ap", "unifi", "iperf", "5", "", 1, True)

    def test_restores_channel(self) -> None:
        change = mock.Mock()
        self.run_main(change)
        self.assertEqual(mock.call("na", "auto"), change.call_args)

    def test_restores_channel_on_ctrl_c(self) -> None:
        change = mock.Mock()
        with self.assertRaises(KeyboardInterrupt):
            self.run_main(change, side_effect=KeyboardInterrupt)
        self.assertEqual([mock.call("na", 36), mock.call("na", "auto")], change.call_args_list)

    def test_change_chan_retries_only_when_unreachable(self) -> None:
        client, nm = mock.Mock(), mock.Mock()
        with mock.patch("main.time.sleep"):
            client.change_chan.side_effect = [Unreachable("down"), None]
            self.assertEqual("", main.change_chan(client, nm, main.Mode.WIRELESS, "ng", 1))
            nm.try_reconnect.assert_called_once()

            client.change_chan.side_effect = ClientError("no")
            self.assertEqual("no", main.change_chan(client, nm, main.Mode.WIRELESS, "ng", 1))
        self.assertEqual(3, client.change_chan.call_count)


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


class TestClient(unittest.TestCase):
    def make(self, channel: object = 6) -> Client:
        c = Client("example.com", ap_id="ap")
        self.table = [
            {"radio": "na", "channel": 36, "ht": 40, "tx_power_mode": "low"},
            {"radio": "ng", "channel": channel, "ht": 20, "tx_power_mode": "medium"},
        ]
        device = {"_id": "ap", "name": "attic", "radio_table": self.table}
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
