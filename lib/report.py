import datetime
import json
import statistics

from pathlib import Path
from typing import Any, Dict, List, Optional

TEMPLATE: Path = Path(__file__).with_name("report.html")

# A channel's score is the average of five marks out of 100.
#
#   loss:    percent of packets lost. LOSS_FULL or less gets 100, LOSS_NONE or more gets 0
#   latency: ms, same idea
#   jitter:  ms, same idea
#   speed:   Mb/s, as a share of the fastest channel
#   steady:  the average of two marks: one for the percent of seconds the speed
#            stalled, one for the slowest 5% of pings under load, in ms
LOSS_FULL, LOSS_NONE = 0.0, 1.0
LATENCY_FULL, LATENCY_NONE = 5.0, 50.0
JITTER_FULL, JITTER_NONE = 1.0, 20.0
STALLED_FULL, STALLED_NONE = 0.0, 25.0
SPIKE_FULL, SPIKE_NONE = 20.0, 200.0

# A second of a speed test has stalled when it is slower than this share of
# that test's middle second
STALL = 0.5

# Channels this many points or fewer behind the best count as just as good
CLOSE = 3.0

# Where each scored measurement can come from, best first
SOURCES: Dict[str, List[str]] = {
    "loss": ["udp", "ping", "tcp"],
    "latency": ["ping under load", "idle ping", "tcp"],
    "jitter": ["udp", "ping"],
}

# What is shown from one visit as it is, not as the median of them all
SERIES = ("sec", "secOf", "secUp", "secDown")

Run = Dict[str, Any]


def mean(values: List[Optional[float]]) -> Optional[float]:
    have = [v for v in values if v is not None]
    return sum(have) / len(have) if have else None


def first(values: List[Optional[float]]) -> int:
    """Index of the first value that is there, or -1."""
    for i, v in enumerate(values):
        if v is not None:
            return i
    return -1


def stalled(tests: List[Optional[List[float]]]) -> Optional[float]:
    """Percent of the seconds of these speed tests that stalled."""
    seconds = slow = 0
    for sec in tests:
        if not sec:
            continue
        limit = STALL * statistics.median(sec)
        seconds += len(sec)
        slow += sum(1 for v in sec if v < limit)
    return 100 * slow / seconds if seconds else None


def scale(value: float, full: float, none: float) -> float:
    """Mark out of 100 for a lower-is-better value."""
    return 100 * min(1.0, max(0.0, (none - value) / (none - full)))


class Report:
    @staticmethod
    def tcp(d: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """What we use from one iperf3 TCP result."""
        if not d or "end" not in d:
            return {}

        end = d["end"]
        sender = end["streams"][0].get("sender", {})
        sent = end["sum_sent"]
        mss = d.get("start", {}).get("tcp_mss_default") or 1448
        intervals = [i for i in d.get("intervals", []) if not i["sum"].get("omitted")]
        return {
            "mbps": end["sum_received"]["bits_per_second"] / 1e6,
            "rtt": sender.get("mean_rtt", 0) / 1000 or None,
            "retr": sent.get("retransmits", 0),
            "packets": max(1.0, sent.get("bytes", 0) / mss),
            "sec": [round(i["sum"]["bits_per_second"] / 1e6, 1) for i in intervals],
        }

    @staticmethod
    def udp(d: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not d or "end" not in d:
            return {}
        end = d["end"]
        got = end.get("sum_received") or end.get("sum") or {}
        if "lost_percent" not in got:
            return {}
        return {"loss": got["lost_percent"], "jitter": got.get("jitter_ms")}

    @staticmethod
    def measure(run: Run) -> Run:
        """Boil one visit to a channel down to numbers. Has "error" if it has no speed test."""
        up, down = Report.tcp(run.get("tcp_up")), Report.tcp(run.get("tcp_down"))
        if not up and not down:
            errors = list(run.get("errors", {}).values())
            return {"error": run.get("error") or (errors[0] if errors else "no data")}

        udp_up, udp_down = Report.udp(run.get("udp_up")), Report.udp(run.get("udp_down"))
        idle = run.get("ping_idle", {})
        loaded = [run.get("ping_udp_up", {}), run.get("ping_udp_down", {})]
        retr = up.get("retr", 0) + down.get("retr", 0)
        tcp_loss = 100 * retr / (up.get("packets", 0) + down.get("packets", 0))

        loss = [
            mean([udp_up.get("loss"), udp_down.get("loss")]),
            mean([p.get("loss") for p in loaded + [idle]]),
            tcp_loss,
        ]
        latency = [
            mean([p.get("avg") for p in loaded]),
            idle.get("avg"),
            mean([up.get("rtt"), down.get("rtt")]),
        ]
        jitter = [
            mean([udp_up.get("jitter"), udp_down.get("jitter")]),
            mean([p.get("jitter") for p in loaded + [idle]]),
        ]
        p95 = [p["p95"] for p in loaded if "p95" in p]
        worst = [p["max"] for p in loaded + [idle] if "max" in p]
        series = down or up

        m: Run = {
            "speed": mean([up.get("mbps"), down.get("mbps")]),
            "up": up.get("mbps"),
            "down": down.get("mbps"),
            "loss": loss[first(loss)],
            "lossUp": udp_up.get("loss"),
            "lossDown": udp_down.get("loss"),
            "latency": latency[first(latency)],
            "idle": idle.get("avg"),
            "p95": max(p95) if p95 else None,
            "pingMax": max(worst) if worst else None,
            "jitter": jitter[first(jitter)] if first(jitter) >= 0 else None,
            "jitterUp": udp_up.get("jitter"),
            "jitterDown": udp_down.get("jitter"),
            "stalled": stalled([up.get("sec"), down.get("sec")]),
            "tcpRtt": latency[2],
            "retr": retr,
            "signal": run.get("link", {}).get("signal"),
            "linkRate": run.get("link", {}).get("tx_rate"),
            "busy": run.get("radio", {}).get("busy_others"),
            "pingLoss": loss[1],
            "sec": series["sec"],
            "secUp": up.get("sec"),
            "secDown": down.get("sec"),
            "secOf": "down" if down else "up",
            "sources": {
                "loss": SOURCES["loss"][first(loss)],
                "latency": SOURCES["latency"][first(latency)],
                "jitter": SOURCES["jitter"][first(jitter)] if first(jitter) >= 0 else None,
            },
            "problems": run.get("errors", {}),
        }
        return m

    @staticmethod
    def marks(m: Run, fastest: float) -> Dict[str, float]:
        marks = {
            "loss": scale(m["loss"], LOSS_FULL, LOSS_NONE),
            "latency": scale(m["latency"], LATENCY_FULL, LATENCY_NONE),
            "speed": 100 * min(1.0, m["speed"] / fastest) if fastest else 0.0,
        }
        # Old results have nothing to work jitter out from
        if m["jitter"] is not None:
            marks["jitter"] = scale(m["jitter"], JITTER_FULL, JITTER_NONE)
        steady = [
            None if m["stalled"] is None else scale(m["stalled"], STALLED_FULL, STALLED_NONE),
            None if m["p95"] is None else scale(m["p95"], SPIKE_FULL, SPIKE_NONE),
        ]
        if first(steady) >= 0:
            marks["steady"] = mean(steady)
        return marks

    @staticmethod
    def score(m: Run, fastest: float) -> float:
        marks = Report.marks(m, fastest)
        return sum(marks.values()) / len(marks)

    @staticmethod
    def runs(d: Dict[str, Any]) -> List[Run]:
        """The visits to one channel. Results from before there were rounds have just one."""
        if "runs" in d:
            return d["runs"]
        if "end" in d:
            return [{"tcp_up": d}]
        return [{"error": d.get("error", "no data")}]

    @staticmethod
    def channel(chan: int, d: Dict[str, Any]) -> Run:
        """One channel, with each number the median of its visits."""
        measured = [Report.measure(r) for r in Report.runs(d)]
        ok = [m for m in measured if "error" not in m]
        if not ok:
            return {"ch": chan, "error": measured[-1]["error"] if measured else "no data"}

        c: Run = {"ch": chan, "rounds": ok, "failed": len(measured) - len(ok)}
        for key, value in ok[0].items():
            if key in SERIES + ("sources", "problems"):
                continue
            have = [m[key] for m in ok if m[key] is not None]
            c[key] = statistics.median(have) if have else None

        # Show the second-by-second speeds of the most typical visit
        typical = min(ok, key=lambda m: abs(m["speed"] - c["speed"]))
        for key in SERIES + ("sources",):
            c[key] = typical[key]
        c["problems"] = sorted({f"{k}: {v}" for m in ok for k, v in m["problems"].items()})
        return c

    @staticmethod
    def rank(channels: List[Run]) -> None:
        """Score every channel that has results."""
        ok = [c for c in channels if "error" not in c]
        fastest = max((c["speed"] for c in ok), default=0.0)
        for c in ok:
            c["marks"] = Report.marks(c, fastest)
            c["steady"] = c["marks"].get("steady")
            c["score"] = Report.score(c, fastest)
            scores = [Report.score(m, fastest) for m in c.pop("rounds")]
            c["runs"] = len(scores)
            c["scoreMin"], c["scoreMax"] = min(scores + [c["score"]]), max(scores + [c["score"]])

    @staticmethod
    def describe(results: Dict[Any, Any], channels: List[Run]) -> str:
        meta = results.get("meta", {})
        old = (d for k, d in results.items() if k != "meta" and "start" in d)
        start = next(old, {}).get("start", {})

        parts = []
        when = meta.get("start") or start.get("timestamp", {}).get("timesecs")
        if when:
            t = datetime.datetime.fromtimestamp(when)
            parts.append(f"{t:%b} {t.day}, {t.year}, {t.hour}:{t:%M}.")

        host = meta.get("iperf_host") or start.get("connecting_to", {}).get("host")
        seconds = meta.get("seconds") or start.get("test_start", {}).get("duration")
        details = []
        if host:
            details.append(f"Tested against {host}")
        if seconds:
            details.append(f"{seconds} second speed tests")
        if meta.get("udp_rate"):
            rate = str(meta["udp_rate"])
            rate = f"{rate[:-1]} {rate[-1]}b/s" if rate[-1:] in ("K", "M", "G") else f"{rate} b/s"
            details.append(f"loss and jitter at {rate}")
        if meta.get("width"):
            details.append(f"{meta['width']} MHz wide")
        rounds = max((c.get("runs", 0) for c in channels), default=0)
        if rounds > 1:
            details.append(f"{rounds} rounds")
        if details:
            parts.append(", ".join(details) + ".")
        return " ".join(parts)

    @staticmethod
    def notes(channels: List[Run]) -> List[str]:
        """Plain warnings about what the scores are built on."""
        ok = [c for c in channels if "error" not in c]
        notes = []
        if any(c["sources"]["loss"] == "tcp" for c in ok):
            notes.append(
                "Loss is a rough guess from packets TCP had to resend, "
                "because these results have no UDP test."
            )
        elif any(c["sources"]["loss"] == "ping" for c in ok):
            notes.append("Loss comes from ping where the UDP test failed.")
        if any(c["sources"]["latency"] == "tcp" for c in ok):
            notes.append(
                "Latency is TCP's round trip on a saturated link, "
                "because these results have no ping measurements."
            )
        elif any(c["sources"]["latency"] == "idle ping" for c in ok):
            notes.append("Latency comes from the idle ping where the ping under load failed.")
        if any(c["jitter"] is None for c in ok):
            notes.append("Jitter was not measured, so it is left out of the score.")
        if any(c["problems"] for c in ok):
            notes.append("Some measurements failed. Show the numbers to see which.")
        return notes

    @staticmethod
    def build(results: Dict[Any, Any]) -> Dict[str, Any]:
        """results is what main.py saves: channel -> its visits, plus an optional "meta"."""
        meta = results.get("meta", {})
        channels = [Report.channel(int(k), v) for k, v in results.items() if k != "meta"]
        channels.sort(key=lambda c: c["ch"])
        Report.rank(channels)

        band = meta.get("band")
        if not band:
            band = "5" if any(c["ch"] > 14 for c in channels) else "2"
        band = "2.4 GHz" if str(band) == "2" else "5 GHz"

        report = {
            "title": f"{band} channel test",
            "meta": Report.describe(results, channels),
            "notes": Report.notes(channels),
            "scales": {
                "loss": [LOSS_FULL, LOSS_NONE],
                "latency": [LATENCY_FULL, LATENCY_NONE],
                "jitter": [JITTER_FULL, JITTER_NONE],
                "stalled": [STALLED_FULL, STALLED_NONE],
                "spike": [SPIKE_FULL, SPIKE_NONE],
                "stall": STALL,
            },
            "channels": channels,
            "best": None,
            "close": [],
        }

        best = Report.best(report)
        if best:
            # With several rounds, a channel is only better if it wins by more than
            # the best channel's own scores moved between rounds
            margin = max(CLOSE, best["scoreMax"] - best["scoreMin"])
            report["best"] = best["ch"]
            report["margin"] = margin
            report["close"] = [
                c["ch"]
                for c in channels
                if "error" not in c and c is not best and c["score"] >= best["score"] - margin
            ]
        return report

    @staticmethod
    def best(report: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ok = [c for c in report["channels"] if "error" not in c]
        if not ok:
            return None
        return max(ok, key=lambda c: (c["score"], c["speed"]))

    @staticmethod
    def write(results: Dict[Any, Any], out: Path) -> Optional[Dict[str, Any]]:
        """Write the HTML report. Returns the best channel, if any channel has a result."""
        report = Report.build(results)
        data = json.dumps(report).replace("</", "<\\/")
        out.write_text(TEMPLATE.read_text().replace("/*DATA*/", data))
        return Report.best(report)
