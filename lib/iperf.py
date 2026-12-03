import json
import subprocess
import time

from typing import Any, Dict, List

PORT = 5201
BUSY_RETRIES = 5

# Seconds allowed on top of the test itself before giving up on iperf3
GRACE = 30

# Bytes per UDP datagram. Fixed, and small enough to never be split up, so that
# loss counts mean the same thing on every channel
UDP_LENGTH = 1200


class IperfError(Exception):
    pass


class Iperf:
    """Runs the iperf3 CLI. The python bindings block Ctrl-C until the test is over."""

    def __init__(self, host: str, port: int = PORT) -> None:
        self.host = host
        self.port = port

    def args(
        self, seconds: int, udp: bool = False, reverse: bool = False, omit: int = 0, rate: str = ""
    ) -> List[str]:
        args = ["iperf3", "-c", self.host, "-p", str(self.port), "-J"]
        args += ["-t", str(seconds), "--connect-timeout", "5000"]
        if omit:
            args += ["-O", str(omit)]
        if udp:
            args += ["-u", "-b", rate, "-l", str(UDP_LENGTH)]
        if reverse:
            args += ["-R"]
        return args

    def run(
        self, seconds: int, udp: bool = False, reverse: bool = False, omit: int = 0, rate: str = ""
    ) -> Dict[str, Any]:
        """Returns iperf3's JSON result. Raises IperfError if the test did not complete."""
        args = self.args(seconds, udp, reverse, omit, rate)
        error = "server is busy"
        for _ in range(0, BUSY_RETRIES):
            try:
                res = subprocess.run(
                    args,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    timeout=seconds + omit + GRACE,
                )
            except FileNotFoundError:
                raise IperfError("iperf3 is not installed")
            except subprocess.TimeoutExpired:
                raise IperfError("iperf3 did not finish in time")

            try:
                out = json.loads(res.stdout)
            except ValueError:
                raise IperfError("iperf3 gave no result")

            if "error" not in out:
                if "end" not in out:
                    raise IperfError("iperf3 gave no result")
                return out

            error = str(out["error"]).strip().rstrip(":")
            if "busy" not in error:
                break
            # The server runs one test at a time and may still be closing the last one
            time.sleep(1)
        raise IperfError(error)
