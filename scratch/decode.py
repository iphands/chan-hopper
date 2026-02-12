import json
import sys
import os
import logging

# Configure logging to maintain exact output format
logging.basicConfig(
    level=logging.INFO,
    format='%(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)


def mbps(n: int) -> str:
    return "{:.2f}".format(n / 1000 / 1000)



def process(fname: str, dt: str = "") -> None:
    with open(fname, "r") as f:
        o = json.loads(f.read())
        for chan, data in o.items():
            if "end" not in data:
                continue

            zeros = 0
            for i in data["intervals"]:
                bps = i["sum"]["bits_per_second"]
                if bps == 0:
                    zeros += 1

            s_bps = data["end"]["sum_sent"]["bits_per_second"]
            r_bps = data["end"]["sum_received"]["bits_per_second"]
            s_mbps = mbps(s_bps)
            r_mbps = mbps(r_bps)
            sum_mbps_val = float(s_mbps) + float(r_mbps)
            sum_mbps = str(round(sum_mbps_val, 2))

            sender = data["end"]["streams"][0]["sender"]
            max_rtt = sender["max_rtt"]
            min_rtt = sender["min_rtt"]
            mean_rtt = sender["mean_rtt"]
            retrans = sender["retransmits"]

            arr = [chan, s_mbps, r_mbps, sum_mbps, max_rtt, min_rtt, mean_rtt, retrans, zeros]

            if dt != "":
                arr.insert(0, dt)

            arr = list(map(lambda x: str(x), arr))
            logging.info(", ".join(arr))


def process_all(path: str) -> None:
    files = [f for f in os.listdir(path) if "json" in f]
    for f in files:
        dt = f.split(".")[1]
        process(f"{path}/{f}", dt=dt)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "many":
        process_all(sys.argv[2])
        sys.exit(0)

    process(sys.argv[1])
