import time

# pyre-ignore[21]:
from icmplib import ping
from .utils import Say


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
