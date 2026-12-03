import json
import subprocess

from .utils import Say, Utils
from typing import Any, Dict


class Tester:
    def __init__(self, host: str, t: int, debug: bool = False) -> None:
        self.host = host
        self.time = t
        self.best = 0
        self.best_chan = 0
        self.debug = debug

        # pyre-ignore[4]:
        self.results: Dict[int, Any] = {}

    # pyre-ignore[3]:
    def get_results(self) -> Dict[int, Any]:
        return self.results

    def fail(self, chan: int, reason: str) -> None:
        self.results[chan] = {"error": reason}

    def _run(self, chan: int) -> float:
        if self.debug:
            self.results[chan] = {}
            return 12345678

        # Use the CLI, the python bindings block Ctrl-C until the test is over
        res = subprocess.run(
            ["iperf3", "-c", self.host, "-p", "5201", "-t", str(self.time), "-J"],
            stdout=subprocess.PIPE,
            text=True,
        )
        o = json.loads(res.stdout)
        if "error" in o:
            raise RuntimeError(o["error"])
        self.results[chan] = o

        rbps = o["end"]["sum_received"]["bits_per_second"]
        sbps = o["end"]["sum_sent"]["bits_per_second"]

        return (rbps + sbps) / 2

    def run(self, chan: int) -> None:
        Say.start("Running test")
        summary = 0
        try:
            summary = self._run(chan)
        except Exception as e:
            Say.end(f"ERROR: test failed ({e})")
            self.fail(chan, str(e))
            return

        if summary > self.best:
            self.best = summary
            self.best_chan = chan

        deets = (
            f"done, curr: {Utils.mbps(summary)}, best: {Utils.mbps(self.best)} on {self.best_chan}"
        )
        Say.end(deets)
