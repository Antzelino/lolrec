"""Thin client for League's local Live Client Data API (https://127.0.0.1:2999)."""
from __future__ import annotations

import requests
import urllib3

# The game serves a self-signed certificate on localhost.
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class LiveClient:
    def __init__(self, base_url: str):
        self.base = base_url.rstrip("/")
        self.s = requests.Session()
        self.s.verify = False

    def _get(self, path: str, timeout: float = 2.0):
        r = self.s.get(self.base + path, timeout=timeout)
        r.raise_for_status()
        return r.json()

    def game_stats(self, timeout: float = 2.0) -> dict:
        return self._get("/liveclientdata/gamestats", timeout=timeout)

    def events(self) -> list:
        return self._get("/liveclientdata/eventdata").get("Events", [])

    def all_game_data(self, connect: float = 4.0) -> dict:
        """connect: how long to wait for the game to take the call (Windows takes 2 s to say that nothing is there)."""
        return self._get("/liveclientdata/allgamedata", timeout=(connect, 4.0))

    def reachable(self) -> bool:
        try:
            self.game_stats(timeout=1.0)
            return True
        except Exception:
            return False

    def is_replay(self) -> bool:
        """Best effort: the replay API only answers while a replay is being watched."""
        try:
            return self.s.get(self.base + "/replay/playback", timeout=1.5).status_code == 200
        except requests.RequestException:
            return False
