import datetime
import json

from pathlib import Path
from typing import Any, Dict, List, Optional

TEMPLATE: Path = Path(__file__).with_name("report.html")

# Percent of packets resent at which a channel gets no marks for loss
LOSS_NO_MARKS = 1.0

# A channel's score is the average of three marks out of 100:
#   loss:    100 with nothing resent, falling to 0 at LOSS_NO_MARKS
#   latency: the lowest latency of any channel, as a share of this channel's
#   speed:   this channel's speed, as a share of the fastest channel's


class Report:
    @staticmethod
    def summarize(chan: int, d: Dict[str, Any]) -> Dict[str, Any]:
        """Boil one channel's iperf3 output down to what the report shows."""
        if "end" not in d:
            return {"ch": chan, "error": d.get("error", "no data")}

        end = d["end"]
        sender = end["streams"][0]["sender"]
        sent = end["sum_sent"]
        mss = d.get("start", {}).get("tcp_mss_default") or 1448
        packets = max(1.0, sent["bytes"] / mss)
        retr = sent.get("retransmits", 0)
        intervals = d.get("intervals", [])

        return {
            "ch": chan,
            "mbps": (sent["bits_per_second"] + end["sum_received"]["bits_per_second"]) / 2e6,
            "rtt": sender.get("mean_rtt", 0) / 1000,
            "rttMin": sender.get("min_rtt", 0) / 1000,
            "rttMax": sender.get("max_rtt", 0) / 1000,
            "retr": retr,
            "loss": 100 * retr / packets,
            "sec": [i["sum"]["bits_per_second"] / 1e6 for i in intervals],
            "rttSec": [i["streams"][0].get("rtt", 0) / 1000 for i in intervals],
            "retrSec": [i["sum"].get("retransmits", 0) for i in intervals],
        }

    @staticmethod
    def score(channels: List[Dict[str, Any]]) -> None:
        ok = [c for c in channels if "error" not in c]
        if not ok:
            return

        fastest = max(c["mbps"] for c in ok) or 1.0
        latencies = [c["rtt"] for c in ok if c["rtt"] > 0]
        lowest = min(latencies) if latencies else 0.0

        for c in ok:
            marks = {
                "loss": 100 * max(0.0, 1 - c["loss"] / LOSS_NO_MARKS),
                "latency": 100 * lowest / c["rtt"] if c["rtt"] > 0 else 0.0,
                "speed": 100 * c["mbps"] / fastest,
            }
            c["marks"] = marks
            c["score"] = sum(marks.values()) / len(marks)

    @staticmethod
    def describe(results: Dict[Any, Any], band: str) -> str:
        meta = results.get("meta", {})
        runs = (d for k, d in results.items() if k != "meta" and "start" in d)
        first = next(runs, {}).get("start", {})

        parts = []
        when = meta.get("start") or first.get("timestamp", {}).get("timesecs")
        if when:
            t = datetime.datetime.fromtimestamp(when)
            parts.append(f"{t:%b} {t.day}, {t.year}, {t.hour}:{t:%M}.")

        host = meta.get("iperf_host") or first.get("connecting_to", {}).get("host")
        seconds = meta.get("seconds") or first.get("test_start", {}).get("duration")
        details = []
        if host:
            details.append(f"Upload to {host}")
        if seconds:
            details.append(f"{seconds} seconds per channel")
        if meta.get("width"):
            details.append(f"{meta['width']} MHz wide")
        if details:
            parts.append(", ".join(details) + ".")
        return " ".join(parts)

    @staticmethod
    def build(results: Dict[Any, Any]) -> Dict[str, Any]:
        """results is what main.py saves: channel -> iperf3 output, plus an optional "meta"."""
        channels = [Report.summarize(int(k), v) for k, v in results.items() if k != "meta"]
        channels.sort(key=lambda c: c["ch"])
        Report.score(channels)

        band = results.get("meta", {}).get("band")
        if not band:
            band = "5" if any(c["ch"] > 14 for c in channels) else "2"
        band = "2.4 GHz" if str(band) == "2" else "5 GHz"

        return {
            "title": f"{band} channel test",
            "meta": Report.describe(results, band),
            "lossNoMarks": LOSS_NO_MARKS,
            "channels": channels,
        }

    @staticmethod
    def best(report: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ok = [c for c in report["channels"] if "error" not in c]
        if not ok:
            return None
        return max(ok, key=lambda c: (c["score"], c["mbps"]))

    @staticmethod
    def write(results: Dict[Any, Any], out: Path) -> Optional[Dict[str, Any]]:
        """Write the HTML report. Returns the best channel, if any channel has a result."""
        report = Report.build(results)
        data = json.dumps(report).replace("</", "<\\/")
        out.write_text(TEMPLATE.read_text().replace("/*DATA*/", data))
        return Report.best(report)
