import subprocess
import time

from .utils import Say

# Wait for NetworkManager to process connection changes
RECONNECT_WAIT_SECONDS = 1
# Polling interval for checking channel changes
CHANNEL_CHECK_INTERVAL = 0.250


class NetworkManager:
    def __init__(self, uuid: str, debug: bool = False) -> None:
        self.uuid = uuid
        self.debug = debug

    def try_reconnect(self) -> None:
        Say.end("WARN: trying reconnect!")
        for _ in range(0, 100):
            try:
                try:
                    # Note this will fail if not already active
                    # in that case its okay to continue with up
                    subprocess.check_output(["nmcli", "conn", "down", self.uuid])
                except subprocess.CalledProcessError:
                    pass
                time.sleep(RECONNECT_WAIT_SECONDS)
                subprocess.check_output(["nmcli", "conn", "up", self.uuid])
                time.sleep(RECONNECT_WAIT_SECONDS)
                break
            except subprocess.CalledProcessError:
                pass

    def wait_for_chan(self, chan: int) -> bool:
        Say.start(f"Waiting for channel switch {chan}")
        start = time.time()
        for _ in range(0, 300):
            for _ in range(1, 100):
                if self.debug:
                    out = f"channel {chan}"
                else:
                    out = subprocess.check_output(["iw", "dev"]).decode()

                if f"channel {chan}" in out:
                    end = time.time()
                    delta_val = (end - start) * 1000
                    delta = "{:.2f}".format(delta_val)
                    Say.end(f"channel switch hit after {delta}ms")
                    return True
                time.sleep(CHANNEL_CHECK_INTERVAL)
                continue
            self.try_reconnect()
            time.sleep(RECONNECT_WAIT_SECONDS)
        Say.end("WARN: wait_for_chan failed!")
        return False
