"""The recorder's main loop: notice a League game, start filming it right away, log it, clean up."""
from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path

from . import proc, status
from .capture import Capture
from .config import DATA, load_config
from .liveclient import LiveClient
from .session import Session
from .storage import prune, upgrade_games
from .util import log

# How often to look for League's game process (each look costs ~5 ms of CPU). Quick while the League client is open
# (a game can start any moment), slow otherwise: the game cannot start without the client, so nothing is missed.
SCAN_CLIENT_OPEN = 0.5
SCAN_IDLE = 2.0
CLIENT_CHECK = 5.0


class Stopped(Exception):
    """lolrec is quitting (or restarting): leave the loop, saving whatever is being recorded."""


def keep_unfinished(library: Path) -> None:
    """Recordings that were never saved (lolrec was killed, a power cut): move them to <library>/unfinished."""
    for d in (library / ".recording").glob("*"):
        try:
            if any(f.is_file() and f.stat().st_size > 0 for f in d.iterdir()):
                dest = library / "unfinished" / d.name
                dest.parent.mkdir(exist_ok=True)
                d.rename(dest)
                log(f"A recording that was never saved is in {dest}.")
            else:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


class Watcher:
    def __init__(self, record_video: bool = True, once: bool = False, stop: threading.Event = None):
        self.record_video = record_video
        self.once = once
        self.stop = stop or threading.Event()

    def _sleep(self, seconds: float) -> None:
        if self.stop.wait(seconds):
            raise Stopped

    # ------------------------------------------------------------ waiting

    def _wait_for_game(self, cfg, lc):
        """Block until a game exists. Returns (stats, via_process): either the API answered (stats),
        or only the game *process* is up (loading screen; stats is None)."""
        use_proc = proc.available()   # recording always starts on the loading screen (needs psutil)
        last_scan = last_client = last_api = -1e9
        client = False
        while True:
            now = time.monotonic()
            if use_proc and now - last_client >= CLIENT_CHECK:
                last_client = now
                client = proc.client_running()
            # first the quick look at the processes (a few ms), then the API (a refused connection takes ~0.6 s)
            if use_proc and now - last_scan >= (SCAN_CLIENT_OPEN if client else SCAN_IDLE):
                last_scan = now
                if proc.game_running():
                    return None, True
            # The game's API is served by the game process: ask it often only while League is open.
            if not use_proc or client or now - last_api >= 5.0:
                last_api = now
                try:
                    stats = lc.game_stats(timeout=0.6)
                    if isinstance(stats, dict) and "gameTime" in stats:
                        return stats, False
                except Exception:
                    pass
            self._sleep(0.25)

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
            self._sleep(0.25)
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
            self._sleep(1.0)

    # ------------------------------------------------------------ recording

    def _discard(self, cap, why: str) -> None:
        log(f"Not keeping this recording: {why}")
        if cap is not None:
            cap.discard()

    def _record_one(self, cfg, lc, stats, via_process: bool):
        replay = proc.watching_replay()     # a replay you are watching is not a game of yours: do not even film it
        if replay:
            log("This is a replay - not recording it.")
            return None
        if replay is None:
            log("(Could not check whether this is a replay: the game's command line cannot be read.)")
        cap = None
        if self.record_video:
            cap = Capture(cfg, Path(cfg["library_dir"]) / ".recording" / time.strftime("%Y%m%d-%H%M%S"),
                          encoder_file=DATA / "cache" / "encoder.txt")
            cap.start()
            log("Recording started" + (" (loading screen)." if via_process else "."))
            status.clear_warning()
        status.set_state("loading" if stats is None else "recording")
        try:
            if stats is None:
                log("Waiting for the game to start...")
                stats = self._wait_for_api(cfg, lc)
                if stats is None:
                    self._discard(cap, "the game never started")
                    return None
            if lc.is_replay():
                self._discard(cap, "this is a replay")
                return None
            session = Session(cfg, lc, cap, stop=self.stop)
            session.run(stats)
            return session
        except (Stopped, KeyboardInterrupt):
            if stats is None:   # still on the loading screen: nothing worth keeping
                self._discard(cap, "lolrec was closed before the game started")
            raise
        except BaseException:   # a bug: never leave ffmpeg filming in the background (but delete nothing)
            if cap is not None:
                cap.abort()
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
        if proc.psutil is None:
            log("Note: 'psutil' is not installed, so recording starts about 1 second into the game.")
        keep_unfinished(Path(cfg["library_dir"]))
        log("Waiting for a League game to start...")
        try:
            while True:
                cfg = load_config()  # picks up settings changed in the viewer
                lc = LiveClient(cfg["live_client_url"])
                status.set_state("waiting")
                stats, via_process = self._wait_for_game(cfg, lc)
                session = self._record_one(cfg, lc, stats, via_process)
                if session is not None and session.id is not None:
                    removed = prune(cfg, protect={session.id})
                    for r in removed:
                        log(f"Clean-up: deleted old game {r['id']} ({r['size'] / 1e6:.0f} MB).")
                    if self.once or self.stop.is_set():
                        return
                status.set_state("waiting")
                self._wait_until_gone(lc)
                log("Waiting for the next game...")
        except (Stopped, KeyboardInterrupt):
            log("Recorder stopped.")
        finally:
            status.set_state(None)
