import json
import os
import requests
import urllib3

from .utils import Say

from pathlib import Path
from typing import Any, Dict, List, Optional, Union

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# A channel number, or "auto"
Channel = Union[int, str]

TIMEOUT = 15


class ClientError(Exception):
    pass


class Unreachable(ClientError):
    pass


class Client:
    def __init__(self, host: str, ap_id: str = "", debug: bool = False) -> None:
        self.rerun_auth_msg: str = "run the auth command to store temp auth tokens"
        self.ap_id = ap_id
        self.host = host
        self.base_url = f"https://{host}"
        self.debug = debug
        self.auth_file: Path = Path.home() / ".config" / "chan-hopper.json"

        self.cookies: Dict[str, str] = {}

        self.headers: Dict[str, str] = {
            "authority": self.base_url,
            "accept": "application/json, text/plain, */*",
            "accept-language": "en-US,en;q=0.9",
            "content-type": "application/json;charset=utf-8",
            "dnt": "1",
            "sec-ch-ua": '"Chromium";v="122", "Not(A:Brand";v="24", "Google Chrome";v="122"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Linux"',
            "sec-fetch-dest": "empty",
            "sec-fetch-mode": "cors",
            "sec-fetch-site": "same-origin",
            "user-agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        }

    def init(self) -> bool:
        if self.debug:
            return True

        Say.start("Loading auth")
        try:
            self.cookies = json.loads(self.auth_file.read_text())
        except (OSError, ValueError):
            self.cookies = {}

        if not self.cookies:
            Say.err(f"Unable to load auth config, {self.rerun_auth_msg}")
            return False

        if "csrf_token" in self.cookies:
            self.headers["x-csrf-token"] = self.cookies["csrf_token"]
        Say.end()
        return True

    def get_url(self, frag: str) -> str:
        sep = ""
        if not frag.startswith("/"):
            sep = "/"
        return f"{self.base_url}{sep}{frag}"

    def post(self, frag: str, data: Dict[str, Any]) -> requests.Response:
        res = requests.post(
            self.get_url(frag),
            cookies=self.cookies,
            headers=self.headers,
            json=data,
            verify=False,
            timeout=TIMEOUT,
        )
        return res

    def put(self, frag: str, data: Dict[str, Any]) -> requests.Response:
        res = requests.put(
            self.get_url(frag),
            cookies=self.cookies,
            headers=self.headers,
            json=data,
            verify=False,
            timeout=TIMEOUT,
        )
        return res

    def get(self, frag: str) -> requests.Response:
        res = requests.get(
            self.get_url(frag),
            cookies=self.cookies,
            headers=self.headers,
            verify=False,
            timeout=TIMEOUT,
        )
        return res

    def check(self, res: requests.Response) -> Dict[str, Any]:
        """Return the decoded body, or raise ClientError if the controller refused."""
        try:
            body = res.json()
        except ValueError:
            body = {}

        meta = body.get("meta", {})
        if res.status_code != 200 or meta.get("rc", "ok") != "ok":
            msg = f"controller returned {res.status_code} {meta.get('msg', '')}".strip()
            if res.status_code in (401, 403):
                msg = f"{msg}, {self.rerun_auth_msg}"
            raise ClientError(msg)
        return body

    def get_radio_table(self) -> List[Dict[str, Any]]:
        return self.get_device()["radio_table"]

    @staticmethod
    def find_radio(radio_table: List[Dict[str, Any]], radio: str) -> Dict[str, Any]:
        for r in radio_table:
            if r["radio"] == radio:
                return r
        raise ClientError(f"AP has no '{radio}' radio")

    def get_chan(self, radio: str) -> Channel:
        """Current channel setting of a radio ("ng" or "na"). May be "auto"."""
        if self.debug:
            return "auto"
        return self.find_radio(self.get_radio_table(), radio).get("channel", "auto")

    def get_width(self, radio: str) -> Optional[int]:
        """Channel width of a radio in MHz, if the controller says."""
        if self.debug:
            return None
        try:
            return int(self.find_radio(self.get_radio_table(), radio)["ht"])
        except (KeyError, ValueError):
            return None

    def get_device(self) -> Dict[str, Any]:
        try:
            body = self.check(self.get("/api/s/default/stat/device"))
        except requests.RequestException as e:
            raise Unreachable(f"could not reach controller: {e}") from e

        for d in body.get("data", []):
            if d["_id"] == self.ap_id:
                return d
        raise ClientError(f"AP {self.ap_id} not found on controller")

    def get_radio_stats(self, radio: str, chan: int) -> Dict[str, float]:
        """How busy the AP says the channel is, in percent of air time. Empty if unknown.

        The controller only hears from the AP every so often, so ignore stats that are
        still about another channel.
        """
        if self.debug:
            return {}
        try:
            stats = self.find_radio(self.get_device().get("radio_table_stats", []), radio)
            if stats.get("channel") != chan or stats.get("cu_total") is None:
                return {}
            ours = (stats.get("cu_self_rx") or 0) + (stats.get("cu_self_tx") or 0)
            return {"busy": stats["cu_total"], "busy_others": max(0, stats["cu_total"] - ours)}
        except (ClientError, KeyError):
            return {}

    def change_chan(self, radio: str, chan: Channel) -> None:
        """Change one radio's channel, sending every other radio setting back as is."""
        if self.debug:
            return

        radio_table = self.get_radio_table()
        self.find_radio(radio_table, radio)["channel"] = chan
        try:
            res = self.put(f"/api/s/default/rest/device/{self.ap_id}", {"radio_table": radio_table})
        except requests.RequestException as e:
            raise Unreachable(f"could not reach controller: {e}") from e
        self.check(res)

    def auth(self, user: str, passw: str) -> None:
        data = {
            "username": user,
            "password": passw,
            "remember": True,
            "strict": False,
        }

        try:
            res = self.post("/api/login", data)
        except requests.RequestException as e:
            raise Unreachable(f"could not reach controller: {e}") from e
        self.check(res)

        cookies = res.cookies.get_dict()
        if not cookies:
            raise ClientError("controller did not return a session cookie")

        self.cookies = cookies
        self.auth_file.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.auth_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            os.fchmod(fd, 0o600)  # tighten files made by older versions
            f.write(json.dumps(self.cookies))
