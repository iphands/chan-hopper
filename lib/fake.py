"""Made-up measurements, shaped like the real ones. Used by --debug and the unit tests."""

import random

from typing import Any, Dict, List

from .iperf import UDP_LENGTH
from .pinger import Pinger


class Fake:
    @staticmethod
    def tcp(
        mbps: List[float], rtt_ms: float = 20, retransmits: int = 0, reverse: bool = False
    ) -> Dict[str, Any]:
        """An iperf3 TCP result with one entry in mbps per second."""
        bps = sum(mbps) / len(mbps) * 1e6
        sent = {"bits_per_second": bps, "bytes": bps * len(mbps) / 8, "retransmits": retransmits}
        sender = {"mean_rtt": rtt_ms * 1000, "min_rtt": rtt_ms * 500, "max_rtt": rtt_ms * 2000}
        sender["retransmits"] = retransmits
        return {
            "start": {
                "tcp_mss_default": 1448,
                "connecting_to": {"host": "iperf.example.com"},
                "test_start": {"duration": len(mbps), "reverse": 1 if reverse else 0},
            },
            "intervals": [
                {
                    "sum": {"bits_per_second": m * 1e6, "retransmits": 0, "omitted": False},
                    "streams": [{"rtt": rtt_ms * 1000}],
                }
                for m in mbps
            ],
            "end": {
                "streams": [{"sender": sender}],
                "sum_sent": sent,
                "sum_received": {"bits_per_second": bps},
            },
        }

    @staticmethod
    def udp(loss: float = 0, jitter_ms: float = 0.5, mbps: float = 20, seconds: int = 10) -> Any:
        """An iperf3 UDP result. loss is in percent."""
        packets = int(mbps * 1e6 * seconds / 8 / UDP_LENGTH)
        received = {
            "bits_per_second": mbps * 1e6 * (1 - loss / 100),
            "jitter_ms": jitter_ms,
            "lost_packets": round(packets * loss / 100),
            "packets": packets,
            "lost_percent": loss,
        }
        return {"start": {"test_start": {"duration": seconds}}, "end": {"sum_received": received}}

    @staticmethod
    def ping(avg_ms: float = 3, spread_ms: float = 0, lost: int = 0, count: int = 50) -> Any:
        rtts = [avg_ms + spread_ms * (1 if i % 2 else -1) for i in range(0, count - lost)]
        return Pinger.stats(rtts, count)

    @staticmethod
    def run(chan: int, seconds: int = 20, udp_seconds: int = 10, rnd: int = 0) -> Dict[str, Any]:
        """A whole made-up visit to a channel. The same channel always gets similar numbers."""
        r = random.Random(chan)
        quality = r.uniform(0.4, 1.0)
        r = random.Random(chan * 1000 + rnd)

        def speeds(top: float) -> List[float]:
            return [top * quality * r.uniform(0.85, 1.1) for _ in range(0, seconds)]

        idle = r.uniform(2, 4)
        loaded = idle + (1 - quality) * r.uniform(5, 40)
        loss = max(0.0, (0.75 - quality) * r.uniform(0, 1.5))
        jitter = 0.3 + (1 - quality) * r.uniform(1, 8)
        return {
            "link": {"signal": -45 - r.randrange(0, 15), "tx_rate": 866.6, "rx_rate": 866.6},
            "ping_idle": Fake.ping(idle, 0.4),
            "tcp_up": Fake.tcp(speeds(450), loaded * 3, r.randrange(0, 400)),
            "tcp_down": Fake.tcp(speeds(600), loaded * 3, 0, reverse=True),
            "udp_up": Fake.udp(loss, jitter, seconds=udp_seconds),
            "ping_udp_up": Fake.ping(loaded, jitter),
            "udp_down": Fake.udp(loss * r.uniform(0.5, 1.5), jitter * r.uniform(0.7, 1.3)),
            "ping_udp_down": Fake.ping(loaded * r.uniform(0.8, 1.2), jitter),
            "radio": {"busy": round((1 - quality) * 60), "busy_others": round((1 - quality) * 50)},
            "errors": {},
        }
