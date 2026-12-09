"""The recorder's main loop: notice a League game, start OBS right away, log it, clean up."""
from __future__ import annotations

import time
from pathlib import Path

from . import proc
from .config import load_config
from .liveclient import LiveClient
from .obs import ObsController, ObsError, wait_for_file
from .session import Session
from .storage import prune, upgrade_games
from .util import log


class Watcher:
    def __init__(self, use_obs: bool = True, once: bool = False):
        self.use_obs = use_obs
        self.once = once

    # ------------------------------------------------------------ waiting

    def _wait_for_game(self, cfg, lc):
        """Block until a game exists. Returns (stats, via_process): either the API answered (stats),
        or only the game *process* is up (loading screen; stats is None)."""
        use_proc = cfg["start_on_loading_screen"] and proc.available()
        last_proc = 0.0
        while True:
            try:
                stats = lc.game_stats(timeout=0.6)
                if isinstance(stats, dict) and "gameTime" in stats:
                    return stats, False
            except Exception:
                pass
            if use_proc and time.monotonic() - last_proc >= 0.5:
                last_proc = time.monotonic()
                if proc.game_running():
                    return None, True
            time.sleep(0.25)

    def _wait_for_api(self, cfg, lc):
        """Loading screen: wait for the game's API. Returns stats, or None if the game never starts."""
        deadline = time.monotonic() + float(cfg["loading_timeout_seconds"])
        gone = 0
        last_check = 0.0
        while time.monotonic() < deadline:
            try:
                stats = lc.game_stats(timeout=0.6)
                if isinstance(stats, dict) and "gameTime" in stats:
                    return stats
            except Exception:
                pass
            if time.monotonic() - last_check >= 1.0:
                last_check = time.monotonic()
                gone = 0 if proc.game_running() else gone + 1
                if gone >= 4:
                    return None
            time.sleep(0.25)
        return None

    def _wait_until_gone(self, lc, quiet=5.0):
        """Block until the game's API is down and its process has exited (so one game = one recording)."""
        gone_since = None
        while True:
            busy = lc.reachable() or proc.game_running()
            now = time.monotonic()
            if busy:
                gone_since = None
            elif gone_since is None:
                gone_since = now
            elif now - gone_since >= quiet:
                return
            time.sleep(1.0)

    # ------------------------------------------------------------ recording

    def _discard(self, obs, why: str) -> None:
        log(f"Not keeping this recording: {why}")
        if obs is None:
            return
        try:
            out = obs.stop()
            obs.close()
            if out:
                wait_for_file(out, timeout=20)
                Path(out).unlink(missing_ok=True)
        except Exception as e:
            log(f"(could not remove the OBS file: {e})")

    def _record_one(self, cfg, lc, stats, via_process: bool):
        obs = rec_start = None
        if self.use_obs:
            try:
                obs = ObsController(**cfg["obs"])
                rec_start = obs.start()
                log("OBS recording started" + (" (loading screen)." if via_process else "."))
            except ObsError as e:
                log(f"WARNING: recording events only, no video - {e}")
                obs = None
        try:
            if stats is None:
                log("Waiting for the game to start...")
                stats = self._wait_for_api(cfg, lc)
                if stats is None:
                    self._discard(obs, "the game never started")
                    return None
            if lc.is_replay():
                self._discard(obs, "this is a replay")
                return None
            modes = cfg.get("record_modes") or []
            if modes and stats.get("gameMode") not in modes:
                self._discard(obs, f"game mode {stats.get('gameMode')!r} is not in record_modes {modes}")
                return None
            session = Session(cfg, lc, obs, rec_start)
            session.run(stats)
            return session
        except KeyboardInterrupt:
            raise

    # ------------------------------------------------------------ main loop

    def run(self) -> None:
        cfg = load_config()
        log(f"Recorder running. Library: {cfg['library_dir']}")
        try:
            n = upgrade_games(cfg)
            if n:
                log(f"Updated the event data of {n} older game(s).")
        except Exception:
            pass
        if cfg["start_on_loading_screen"] and not proc.available():
            log("Note: 'psutil' is not installed, so recording starts about 1 second into the game. "
                "Run setup.bat to fix that.")
        log("Waiting for a League game to start... (Ctrl+C to quit)")
        try:
            while True:
                cfg = load_config()  # picks up settings changed in the viewer
                lc = LiveClient(cfg["live_client_url"])
                stats, via_process = self._wait_for_game(cfg, lc)
                session = self._record_one(cfg, lc, stats, via_process)
                if session is not None and session.folder is not None:
                    removed = prune(cfg, protect={session.folder.name})
                    for r in removed:
                        log(f"Clean-up: deleted old game {r['id']} ({r['size'] / 1e6:.0f} MB).")
                    if self.once:
                        return
                self._wait_until_gone(lc)
                log("Waiting for the next game...")
        except KeyboardInterrupt:
            log("Bye.")
