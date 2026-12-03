import click
import json
import time
import sys
import getpass

from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, TypeVar

from lib.remote import Remote
from lib.tester import IDLE_PING, Tester
from lib.client import Channel, Client, ClientError, Unreachable
from lib.pinger import Pinger
from lib.report import Report
from lib.nm import NetworkManager
from lib.utils import Say, Utils

RESULTS_DIR = Path("results")

# Seconds. A DFS channel takes the AP off air for at least 60s
RECONNECT_AFTER = 90
MAX_UNREACHABLE = 5 * 60

# Seconds. How long things take, to estimate the length of a run
SETTLE = 5
SWITCH = 10
DFS_SWITCH = 75


class Mode(Enum):
    WIRELESS = 1
    WIRED = 2


@click.group("cli")
def cli() -> None:
    pass


@click.command()
@click.option("--unifi-host", help="Hostname of the Unifi controller", required=True)
@click.option("--user", help="Username", required=True)
def auth(unifi_host: str, user: str) -> None:
    client = Client(unifi_host)
    passw = getpass.getpass()
    try:
        client.auth(user, passw)
    except ClientError as e:
        Say.err(str(e))
        sys.exit(1)


F = TypeVar("F", bound=Callable[..., Any])


def test_options(f: F) -> F:
    """The options every kind of test takes."""
    options = [
        click.option("--ap-id", help="The ID of the AP in Unif controller", required=True),
        click.option("--unifi-host", help="Hostname of the Unifi controller", required=True),
        click.option("--iperf-host", help="Hostname of the iperf3 server", required=True),
        click.option(
            "--mode", type=click.Choice(["2", "5"]), help="2.4Ghz or 5Ghz mode", required=True
        ),
        click.option("--time", "t", default=20, help="Seconds for each speed test"),
        click.option("--omit", default=2, help="Warm-up seconds left out of each speed test"),
        click.option("--udp-time", default=10, help="Seconds for each loss and jitter test"),
        click.option("--udp-rate", default="20M", help="Bitrate of the loss and jitter tests"),
        click.option("--rounds", default=1, help="How many times to test every channel"),
        click.option("--channels", default="", help="Only test these, e.g. 36,40,149"),
        click.option("--no-dfs", is_flag=True, help="Skip channels that need a radar check"),
        click.option("--debug", "debug", default=False, help="Dry run with mock calls"),
    ]
    for option in reversed(options):
        f = option(f)
    return f


@click.command()
@test_options
@click.option("--nm-uuid", help="UUID of NetworkManager connection to activate", required=True)
def test_from_client(
    ap_id: str,
    unifi_host: str,
    iperf_host: str,
    mode: str,
    nm_uuid: str,
    t: int,
    debug: bool,
    **kw: Any,
) -> None:
    """Test from this machine, which is on the wifi being tested."""
    test(Mode.WIRELESS, ap_id, unifi_host, iperf_host, mode, nm_uuid, t, debug, **kw)


@click.command()
@test_options
def test_from_wired(
    ap_id: str, unifi_host: str, iperf_host: str, mode: str, t: int, debug: bool, **kw: Any
) -> None:
    """Test from this machine on the wired network. The iperf3 host is the wifi device."""
    test(Mode.WIRED, ap_id, unifi_host, iperf_host, mode, "", t, debug, **kw)


def dump_data(start: int, results: Dict[Any, Any], meta: Dict[str, Any]) -> None:
    """Save the raw results and the HTML report made from them."""
    RESULTS_DIR.mkdir(exist_ok=True)
    data = {"meta": meta, **results}
    out_file = RESULTS_DIR / f"results.{start}.json"
    out_file.write_text(json.dumps(data))
    write_report(out_file, data)


def write_report(json_file: Path, data: Dict[Any, Any]) -> None:
    html_file = json_file.with_suffix(".html")
    best = Report.write(data, html_file)
    print(f"Wrote {json_file} and {html_file}")
    if best:
        print(f"Best so far: channel {best['ch']}, score {best['score']:.0f} out of 100")


@click.command()
@click.argument("json_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
def report(json_file: Path) -> None:
    """Rebuild the HTML report for a results JSON file."""
    write_report(json_file, json.loads(json_file.read_text()))


def estimate(chans: List[int], rounds: int, t: int, omit: int, udp_time: int) -> float:
    """Roughly how many minutes the whole run takes."""
    visit = SETTLE + IDLE_PING + 2 * (t + omit) + 2 * udp_time
    switches = sum(DFS_SWITCH if Utils.is_dfs(c) else SWITCH for c in chans)
    return rounds * (len(chans) * visit + switches) / 60


def test(
    m: Mode,
    ap_id: str,
    unifi_host: str,
    iperf_host: str,
    mode: str,
    nm_uuid: str,
    t: int = 20,
    debug: bool = False,
    omit: int = 2,
    udp_time: int = 10,
    udp_rate: str = "20M",
    rounds: int = 1,
    channels: str = "",
    no_dfs: bool = False,
) -> None:
    start = time.time()
    radio = "na" if mode == "5" else "ng"
    try:
        chans = Utils.select_channels(mode, channels, no_dfs)
    except ValueError as e:
        Say.err(str(e))
        sys.exit(1)

    client = Client(unifi_host, ap_id=ap_id, debug=debug)
    if not client.init():
        sys.exit(1)

    nm = NetworkManager(nm_uuid, debug=debug)
    remote = Remote(iperf_host, "wlan0", debug=debug)
    tester = Tester(
        iperf_host,
        t,
        debug=debug,
        omit=omit,
        udp_time=udp_time,
        udp_rate=udp_rate,
        wired=m == Mode.WIRED,
        link_info=nm.link_info if m == Mode.WIRELESS else remote.link_info,
    )

    # Find out now, not after the AP has been through every channel
    Say.start(f"Checking the tests can run against {iperf_host}")
    problem = tester.preflight()
    if problem:
        Say.end("failed")
        Say.err(f"{problem}. Is 'iperf3 -s' running on {iperf_host}?")
        sys.exit(1)
    Say.end()

    try:
        original_chan = client.get_chan(radio)
        width = client.get_width(radio)
    except ClientError as e:
        Say.err(str(e))
        sys.exit(1)
    print(f"Original channel: {original_chan}")
    print(
        "Testing {} channels, {} time(s) each: about {:.0f} minutes".format(
            len(chans), rounds, estimate(chans, rounds, t, omit, udp_time)
        )
    )

    meta = {
        "version": 2,
        "start": int(start),
        "band": mode,
        "width": width,
        "from": "client" if m == Mode.WIRELESS else "wired",
        "iperf_host": iperf_host,
        "seconds": t,
        "omit": omit,
        "udp_seconds": udp_time,
        "udp_rate": udp_rate,
        "rounds": rounds,
    }

    def switch_chan(chan: int) -> str:
        """Switch to chan and wait for the link. Returns why it failed, or an empty string."""
        error = change_chan(client, nm, m, radio, chan)
        if error:
            return error

        if m == Mode.WIRELESS:
            if not nm.wait_for_chan(chan):
                return "channel switch not seen"
        else:
            if not debug:
                time.sleep(5)
            if not Pinger.wait_for_ping(iperf_host, debug):
                return "no ping"
            if not remote.wait_for_chan(chan):
                return "channel switch not seen"

        if not Pinger.wait_for_ping(iperf_host, debug):
            return "no ping"
        return ""

    try:
        for rnd in range(0, rounds):
            # Go back the other way on every other round, so that a channel is not
            # always tested at the same point in the run
            for chan in chans if rnd % 2 == 0 else reversed(chans):
                of = f", round {rnd + 1} of {rounds}" if rounds > 1 else ""
                print(f"\n#### Testing channel: {chan}{of}")

                error = switch_chan(chan)
                if error:
                    Say.err(f"skipping channel {chan}: {error}")
                    tester.fail(chan, error)
                else:
                    if not debug:
                        time.sleep(SETTLE)  # settle just a bit
                    tester.run(chan, rnd)
                    tester.note(chan, "radio", client.get_radio_stats(radio, chan))
                dump_data(int(start), tester.get_results(), meta)
    finally:
        print()
        Say.start(f"Restoring original channel ({original_chan}), this can take a few minutes")
        error = "interrupted"
        try:
            error = change_chan(client, nm, m, radio, original_chan)
        finally:
            if error:
                Say.end("failed")
                Say.err(f"set the channel to {original_chan} by hand: {error}")
            else:
                Say.end()

    end = time.time()
    delta = end - start
    print("\nDone!")
    print("Run took {:.2f}s".format(delta))


def change_chan(client: Client, nm: NetworkManager, m: Mode, radio: str, chan: Channel) -> str:
    """Returns why the change failed, or an empty string."""
    start = last_reconnect = time.time()
    while True:
        try:
            client.change_chan(radio, chan)
            return ""
        except Unreachable as e:
            # The previous channel may have left us without a link. Any network that reaches
            # the controller will do, so only force a reconnect if nothing has come up by itself
            now = time.time()
            if now - start > MAX_UNREACHABLE:
                return str(e)
            if m == Mode.WIRELESS and now - last_reconnect > RECONNECT_AFTER:
                nm.try_reconnect()
                last_reconnect = time.time()
            time.sleep(3)
        except ClientError as e:
            return str(e)


if __name__ == "__main__":
    cli.add_command(auth)
    cli.add_command(test_from_client)
    cli.add_command(test_from_wired)
    cli.add_command(report)
    cli()
