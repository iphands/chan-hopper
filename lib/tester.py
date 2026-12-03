from typing import Any, Callable, Dict, Optional

from .fake import Fake
from .iperf import Iperf
from .pinger import PingDuring, Pinger
from .utils import Say, Utils

# Seconds of pinging before the load tests
IDLE_PING = 5


def nothing() -> Dict[str, float]:
    return {}


class Tester:
    """Runs every measurement for one visit to a channel.

    Results are kept from the wifi device's point of view: "up" is the wifi device
    sending. When this machine is on the wired side (wired=True) that is iperf3's
    reverse mode.

    results[chan] = {"runs": [run, ...]}, one run per visit. See run() for what is in one.
    """

    def __init__(
        self,
        host: str,
        t: int,
        debug: bool = False,
        omit: int = 2,
        udp_time: int = 10,
        udp_rate: str = "20M",
        wired: bool = False,
        link_info: Callable[[], Dict[str, float]] = nothing,
    ) -> None:
        self.host = host
        self.time = t
        self.debug = debug
        self.omit = omit
        self.udp_time = udp_time
        self.udp_rate = udp_rate
        self.wired = wired
        self.link_info = link_info
        self.iperf = Iperf(host)

        # pyre-ignore[4]:
        self.results: Dict[int, Any] = {}

    # pyre-ignore[3]:
    def get_results(self) -> Dict[int, Any]:
        return self.results

    def add(self, chan: int, run: Dict[str, Any]) -> None:
        self.results.setdefault(chan, {"runs": []})["runs"].append(run)

    def fail(self, chan: int, reason: str) -> None:
        self.add(chan, {"error": reason})

    def reverse(self, direction: str) -> bool:
        """Does the wifi device sending (up) or receiving (down) need iperf3's reverse mode?"""
        return (direction == "up") == self.wired

    def preflight(self) -> str:
        """Check that every kind of test can run. Returns what is wrong, or an empty string."""
        if self.debug:
            return ""
        try:
            Pinger.measure(self.host, 0.5)
            self.iperf.run(1)
            self.iperf.run(1, udp=True, rate=self.udp_rate)
        except Exception as e:
            return str(e)
        return ""

    def step(
        self,
        run: Dict[str, Any],
        name: str,
        label: str,
        measure: Callable[[], Any],
        describe: Callable[[Any], str],
    ) -> None:
        """Run one measurement. A failure is noted in the run and does not stop the others."""
        Say.start(label)
        try:
            run[name] = measure()
            Say.end(describe(run[name]))
        except Exception as e:
            run["errors"][name] = str(e) or type(e).__name__
            Say.end(f"ERROR: {run['errors'][name]}")

    def udp(self, run: Dict[str, Any], direction: str) -> None:
        ping = PingDuring(self.host, self.udp_time)

        def measure() -> Any:
            with ping:
                return self.iperf.run(
                    self.udp_time, udp=True, reverse=self.reverse(direction), rate=self.udp_rate
                )

        def describe(res: Any) -> str:
            got = res["end"]["sum_received"]
            return "{:.2f}% lost, jitter {:.2f} ms".format(got["lost_percent"], got["jitter_ms"])

        word = "upload" if direction == "up" else "download"
        self.step(run, f"udp_{direction}", f"Loss and jitter, {word}", measure, describe)
        if f"udp_{direction}" in run:
            self.step(
                run,
                f"ping_udp_{direction}",
                f"Latency during {word}",
                ping.result,
                lambda p: "{:.1f} ms".format(p["avg"]) if "avg" in p else "no replies",
            )

    def run(self, chan: int, rnd: int = 0) -> None:
        if self.debug:
            Say.start("Running tests")
            self.add(chan, Fake.run(chan, self.time, self.udp_time, rnd))
            Say.end("done (made-up results)")
            return

        run: Dict[str, Any] = {"errors": {}}
        link = self.link_info()
        if link:
            run["link"] = link

        self.step(
            run,
            "ping_idle",
            "Idle latency",
            lambda: Pinger.measure(self.host, IDLE_PING),
            lambda p: "{:.1f} ms".format(p["avg"]) if "avg" in p else "no replies",
        )

        for direction, word in [("up", "upload"), ("down", "download")]:
            self.step(
                run,
                f"tcp_{direction}",
                f"Speed, {word}",
                lambda: self.iperf.run(self.time, reverse=self.reverse(direction), omit=self.omit),
                lambda res: Utils.mbps(res["end"]["sum_received"]["bits_per_second"]),
            )

        self.udp(run, "up")
        self.udp(run, "down")
        self.add(chan, run)

    def note(self, chan: int, name: str, value: Optional[Dict[str, float]]) -> None:
        """Attach something measured elsewhere to the latest run of a channel."""
        if value and chan in self.results:
            self.results[chan]["runs"][-1][name] = value
