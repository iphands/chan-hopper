import math
import threading
import time

from types import TracebackType
from typing import Any, Dict, List, Optional, Type

# pyre-ignore[21]:
from icmplib import ping
from .utils import Say

# Seconds between pings when measuring
INTERVAL = 0.1


class PingError(Exception):
    pass


class Pinger:

    @staticmethod
    def wait_for_ping(host: str, debug: bool = False) -> bool:
        Say.start("Waiting for ping")
        if debug:
            Say.end()
            return True

        retried = False
        reason = "packet loss"
        for i in range(0, 100):
            try:
                res = ping(
                    host,
                    count=10,
                    interval=0.250,
                    timeout=0.100,
                    id=None,
                    source=None,
                    family=None,
                    privileged=False,
                )

                if res.packet_loss != 0.0:
                    Say.mid(".")
                    retried = True
                    reason = "packet loss"
                    continue

                if retried:
                    Say.mid(" ")

                Say.end()
                return True
            except Exception as e:
                Say.mid(".")
                retried = True
                reason = str(e)
                time.sleep(1)

        Say.end(f" ERROR: no clean ping from {host} ({reason})")
        return False

    @staticmethod
    def stats(rtts: List[float], sent: int) -> Dict[str, Any]:
        """Summary of one round of pings. rtts are the replies, in ms, in the order sent."""
        if not rtts:
            return {"sent": sent, "received": 0, "loss": 100.0, "rtts": []}

        ordered = sorted(rtts)
        gaps = [abs(b - a) for a, b in zip(rtts, rtts[1:])]
        return {
            "sent": sent,
            "received": len(rtts),
            "loss": 100 * max(0, sent - len(rtts)) / max(1, sent),
            "min": ordered[0],
            "avg": sum(rtts) / len(rtts),
            "p95": ordered[math.ceil(0.95 * len(ordered)) - 1],
            "max": ordered[-1],
            # How much the delay changes from one ping to the next
            "jitter": sum(gaps) / len(gaps) if gaps else 0.0,
            "rtts": [round(r, 2) for r in rtts],
        }

    @staticmethod
    def measure(host: str, seconds: float) -> Dict[str, Any]:
        """Ping for about this long and return the stats. Raises PingError if ping cannot run."""
        count = max(1, int(seconds / INTERVAL))
        try:
            res = ping(host, count=count, interval=INTERVAL, timeout=0.5, privileged=False)
        except Exception as e:
            raise PingError(str(e) or type(e).__name__)
        return Pinger.stats(list(res.rtts), res.packets_sent)


class PingDuring:
    """Pings in the background while something else runs.

    with PingDuring(host, seconds) as p:
        ...
    p.result()
    """

    def __init__(self, host: str, seconds: float) -> None:
        self.host = host
        self.seconds = seconds
        self.stats: Optional[Dict[str, Any]] = None
        self.error: str = "ping did not run"
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        try:
            self.stats = Pinger.measure(self.host, self.seconds)
        except PingError as e:
            self.error = str(e)

    def __enter__(self) -> "PingDuring":
        self.thread.start()
        return self

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc: Optional[BaseException],
        tb: Optional[TracebackType],
    ) -> None:
        if exc is None:
            self.thread.join(self.seconds + 60)

    def result(self) -> Dict[str, Any]:
        if self.stats is None:
            raise PingError(self.error)
        return self.stats
