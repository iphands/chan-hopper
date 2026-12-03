import re
import sys
from typing import Dict, List, Tuple


class Say:
    @staticmethod
    def start(s: str) -> None:
        sys.stdout.write(f"-- {s}: ")
        sys.stdout.flush()

    @staticmethod
    def mid(s: str) -> None:
        sys.stdout.write(f"{s}")
        sys.stdout.flush()

    @staticmethod
    def end(s: str = "done") -> None:
        print(s)

    @staticmethod
    def err(s: str) -> None:
        print(f"ERROR: {s}")


class Utils:

    @staticmethod
    def get_channels() -> Tuple[List[int], List[int]]:
        channels_two = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]

        # fmt: off
        channels_five = [
            36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124,
            128, 132, 136, 140, 144, 149, 153, 157, 161, 165,
        ]
        # fmt: on

        return channels_two, channels_five

    @staticmethod
    def mbps(n: float) -> str:
        return "{:.2f} Mbs".format(n / 1000 / 1000)

    @staticmethod
    def is_dfs(chan: int) -> bool:
        """Channels where the AP must check for radar before, and while, using them."""
        return 52 <= chan <= 144

    @staticmethod
    def select_channels(mode: str, only: str = "", no_dfs: bool = False) -> List[int]:
        """Channels to test. only is a comma separated list. Raises ValueError if it is bad."""
        channels_two, channels_five = Utils.get_channels()
        chans = channels_five if mode == "5" else channels_two

        if only:
            try:
                picked = [int(c) for c in only.split(",") if c.strip()]
            except ValueError:
                raise ValueError(f"'{only}' is not a comma separated list of channel numbers")
            bad = [c for c in picked if c not in chans]
            if bad:
                band = "5 GHz" if mode == "5" else "2.4 GHz"
                raise ValueError(f"not {band} channels: {', '.join(str(c) for c in bad)}")
            chans = [c for c in chans if c in picked]

        if no_dfs:
            chans = [c for c in chans if not Utils.is_dfs(c)]
        if not chans:
            raise ValueError("no channels left to test")
        return chans

    @staticmethod
    def parse_link(out: str) -> Dict[str, float]:
        """Signal (dBm) and link rates (Mb/s) from the output of 'iw dev <dev> link'."""
        link = {}
        for key, pattern in [
            ("signal", r"signal:\s*(-?[\d.]+) dBm"),
            ("tx_rate", r"tx bitrate:\s*([\d.]+) MBit/s"),
            ("rx_rate", r"rx bitrate:\s*([\d.]+) MBit/s"),
        ]:
            found = re.search(pattern, out)
            if found:
                link[key] = float(found.group(1))
        return link
