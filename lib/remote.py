import time
import paramiko

from typing import Dict

from .utils import Say, Utils


class Remote:
    def __init__(self, host: str, dev: str, debug: bool = False) -> None:
        self.host = host
        self.dev = dev
        self.debug = debug

    def run(self, cmd: str) -> str:
        client = paramiko.client.SSHClient()
        try:
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            client.connect(self.host, username="root", timeout=10)
            _stdin, _stdout, _stderr = client.exec_command(cmd, timeout=10)
            return _stdout.read().decode()
        finally:
            client.close()

    def link_info(self) -> Dict[str, float]:
        """Signal and link rates of the remote wifi device. Empty if they cannot be read."""
        if self.debug:
            return {}
        try:
            return Utils.parse_link(self.run(f"iw dev {self.dev} link"))
        except Exception:
            return {}

    def wait_for_chan(self, desired_chan: int) -> bool:
        Say.start("Waiting for channel switch")
        if self.debug:
            Say.end()
            return True

        retried = False
        for i in range(0, 100):
            try:
                chan = int(self.run(f"iw {self.dev} info | fgrep channel | awk '{{print $2}}'"))
                if chan == desired_chan:
                    if retried:
                        Say.mid(" ")
                    Say.end()
                    return True

                Say.mid(".")
                time.sleep(1)
                retried = True
            except Exception:
                Say.mid(".")
                time.sleep(1)
                retried = True

        Say.end(" WARN: wait_for_chan failed!")
        return False
