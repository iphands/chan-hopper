import re
import subprocess
import time

from typing import Dict

from .utils import Say, Utils

# Seconds. Some DFS channels need a 10 minute radar check before the AP may use them
MAX_WAIT = 15 * 60


class NetworkManager:
    def __init__(self, uuid: str, debug: bool = False) -> None:
        self.uuid = uuid
        self.debug = debug

    def device(self) -> str:
        """The wifi device the connection is active on, or an empty string."""
        res = subprocess.run(
            ["nmcli", "-g", "GENERAL.DEVICES", "conn", "show", self.uuid],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return res.stdout.strip().split("\n")[0]

    def link_info(self) -> Dict[str, float]:
        """Signal and link rates of the connection. Empty if they cannot be read."""
        if self.debug:
            return {}
        try:
            dev = self.device()
            if not dev:
                return {}
            out = subprocess.check_output(["iw", "dev", dev, "link"], text=True)
        except (OSError, subprocess.CalledProcessError):
            return {}
        return Utils.parse_link(out)

    def try_reconnect(self) -> None:
        if self.debug:
            return

        Say.end("WARN: trying reconnect!")
        # Note down will fail if not already active, in that case its okay to continue with up
        for action in ["down", "up"]:
            subprocess.run(
                ["nmcli", "--wait", "30", "conn", action, self.uuid],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(1)

    def wait_for_chan(self, chan: int) -> bool:
        Say.start(f"Waiting for channel switch {chan}")
        start = time.time()
        while time.time() - start < MAX_WAIT:
            for _ in range(0, 100):
                if self.debug:
                    out = f"channel {chan}"
                else:
                    out = subprocess.check_output(["iw", "dev"], text=True)

                # \b so that channel 1 does not match channel 11
                if re.search(rf"\bchannel {chan}\b", out):
                    delta = (time.time() - start) * 1000
                    Say.end("channel switch hit after {:.2f}ms".format(delta))
                    return True
                time.sleep(0.250)
            self.try_reconnect()
        Say.end("WARN: wait_for_chan failed!")
        return False
