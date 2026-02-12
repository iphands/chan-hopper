import click
import json
import time
import sys
import getpass
import logging

from enum import Enum

# Allow network connections to stabilize after configuration changes
SETTLE_TIME_SECONDS = 5

# Configure logging to maintain exact output format
logging.basicConfig(
    level=logging.INFO,
    format='%(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)

from lib.remote import Remote
from lib.tester import Tester
from lib.client import Client
from lib.pinger import Pinger
from lib.nm import NetworkManager
from lib.utils import Utils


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
    client.auth(user, passw)
    pass


@click.command()
@click.option("--ap-id", help="The ID of the AP in Unif controller", required=True)
@click.option("--unifi-host", help="Hostname of the Unifi controller", required=True)
@click.option("--iperf-host", help="Hostname of the iperf3 server", required=True)
@click.option("--mode", type=click.Choice(["2", "5"]), help="2.4Ghz or 5Ghz mode", required=True)
@click.option("--nm-uuid", help="UUID of NetworkManager connection to activate", required=True)
@click.option("--time", "t", default=90, help="Time in seconds to run each iperf3 test")
@click.option("--debug", "debug", default=False, help="Dry run with mock calls")
def test_from_client(
    ap_id: str,
    unifi_host: str,
    iperf_host: str,
    mode: int,
    nm_uuid: str,
    t: int = 90,
    debug: bool = False,
) -> None:
    test(Mode.WIRELESS, ap_id, unifi_host, iperf_host, mode, nm_uuid, t, debug)


@click.command()
@click.option("--ap-id", help="The ID of the AP in Unif controller", required=True)
@click.option("--unifi-host", help="Hostname of the Unifi controller", required=True)
@click.option("--iperf-host", help="Hostname of the iperf3 server", required=True)
@click.option("--mode", type=click.Choice(["2", "5"]), help="2.4Ghz or 5Ghz mode", required=True)
@click.option("--time", "t", default=90, help="Time in seconds to run each iperf3 test")
@click.option("--debug", "debug", default=False, help="Dry run with mock calls")
def test_from_wired(
    ap_id: str,
    unifi_host: str,
    iperf_host: str,
    mode: int,
    t: int = 90,
    debug: bool = False,
) -> None:
    test(Mode.WIRED, ap_id, unifi_host, iperf_host, mode, "", t, debug)


def dump_data(start: int, data: str, debug: bool) -> None:
    out_file = f"results.{start}.json"
    with open(out_file, "w") as f:
        f.write(data)
        logging.info(f"Wrote results to: {out_file}")


def test(
    m: Mode,
    ap_id: str,
    unifi_host: str,
    iperf_host: str,
    mode: int,
    nm_uuid: str,
    t: int = 90,
    debug: bool = False,
) -> None:
    if debug:
        logging.info(
            f"""DEBUG:
m: {m}
ap_id: {ap_id}
unifi_host: {unifi_host}
iperf_host: {iperf_host}
mode: {mode}
nm_uuid: {nm_uuid}
t: {t}
debug: {debug}

"""
        )

    start = time.time()
    channels_two, channels_five = Utils.get_channels()
    chans = channels_two
    if mode == "5":
        chans = channels_five



    client = Client(unifi_host, ap_id=ap_id, debug=debug)
    if not client.init():
        sys.exit(1)

    nm = NetworkManager(nm_uuid, debug=debug)
    tester = Tester(iperf_host, t, debug=debug)
    remote = Remote(iperf_host, "wlan0", debug=debug)

    chan_two = chan_five = 0

    try:
        chan_two, chan_five = client.get_current_chans()
    except Exception:
        return

    for chan in chans:
        logging.info(f"\n#### Testing channel: {chan}")

        if mode == "5":
            chan_five = chan
        else:
            chan_two = chan

        client.change_chan(chan_two, chan_five)

        if m == Mode.WIRELESS:
            if not nm.wait_for_chan(chan):
                continue
        else:
            time.sleep(SETTLE_TIME_SECONDS)
            Pinger.wait_for_ping(iperf_host, debug)
            if not remote.wait_for_chan(chan):
                continue

        Pinger.wait_for_ping(iperf_host, debug)

        if not debug:
            time.sleep(SETTLE_TIME_SECONDS)  # settle just a bit
            tester.run(chan)
        dump_data(int(start), json.dumps(tester.get_results()), debug)

    end = time.time()
    delta = end - start
    logging.info("\nDone!")
    logging.info("Run took {:.2f}s".format(delta))
    dump_data(int(start), json.dumps(tester.get_results()), debug)


if __name__ == "__main__":
    cli.add_command(auth)
    cli.add_command(test_from_client)
    cli.add_command(test_from_wired)
    cli()
