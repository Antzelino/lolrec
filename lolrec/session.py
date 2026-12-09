"""Logs one game's events while OBS (already recording) captures the video.

Result: <library>/<timestamp>_<champion>/game.json + video.mp4
"""
from __future__ import annotations

import shutil
import statistics
import subprocess
import time
from datetime import datetime
from pathlib import Path

from . import proc
from .analyzers import ANALYSIS_VERSION, run_all
from .ffmpegutil import find_ffmpeg, probe
from .names import game_mode_name
from .obs import ObsController, ObsError, newest_file, wait_for_file
from .util import log, norm, write_json_atomic


def _safe(s) -> str:
    return "".join(c for c in (s or "") if c.isalnum() or c in "-_") or "game"


class Session:
    def __init__(self, cfg: dict, lc, obs: ObsController = None, rec_start: float = None):
        """obs/rec_start: an OBS controller that is already recording, and time.monotonic() at its start."""
        self.cfg = cfg
        self.lc = lc
        self.obs = obs
        self.rec_start = rec_start
        self.players: list = []
        self.me: dict = {"index": None, "aliases": []}
        self.events: list = []
        self.seen: set = set()
        self.samples: list = []   # (seconds since recording start) - (game time), one per poll
        self.game_time = 0.0
        self.result = None
        self.folder: Path = None
        self.game: dict = {}

    # ------------------------------------------------------------ game data

    def _snapshot(self) -> bool:
        """Read roster + scores from allgamedata. Keeps the previous snapshot if the call fails."""
        try:
            d = self.lc.all_game_data()
        except Exception:
            return False
        players = []
        for p in d.get("allPlayers", []):
            name = p.get("riotIdGameName") or p.get("summonerName") or ""
            aliases = sorted({a for a in (norm(p.get("summonerName")), norm(p.get("riotId")),
                                          norm(p.get("riotIdGameName"))) if a})
            players.append({
                "name": name,
                "riotId": p.get("riotId") or p.get("summonerName") or name,
                "champion": p.get("championName") or p.get("rawChampionName") or "?",
                "team": p.get("team"),
                "isBot": bool(p.get("isBot")),
                "level": p.get("level"),
                "position": p.get("position"),
                "scores": p.get("scores") or {},
                "items": [i["displayName"] for i in p.get("items", []) if i.get("displayName")],
                "summonerSpells": [s["displayName"] for s in (p.get("summonerSpells") or {}).values()
                                   if isinstance(s, dict) and s.get("displayName")],
                "aliases": aliases,
            })
        ap = d.get("activePlayer") or {}
        mine = {norm(ap.get("summonerName")), norm(ap.get("riotId")), norm(ap.get("riotIdGameName"))}
        mine |= {norm(n) for n in self.cfg.get("my_names", [])}
        mine.discard("")
        idx = next((i for i, p in enumerate(players) if mine & set(p["aliases"])), None)
        self.players = players
        self.me = {"index": idx, "aliases": sorted(mine)}
        return True

    def _my_champion(self):
        i = self.me.get("index")
        return self.players[i]["champion"] if i is not None and i < len(self.players) else None

    def _save(self, status: str) -> None:
        g = self.game
        g.update(status=status, players=self.players, me=self.me, events=self.events,
                 duration=round(self.game_time, 2), result=self.result)
        write_json_atomic(self.folder / "game.json", g)

    # ------------------------------------------------------------ main flow

    def run(self, first_stats: dict) -> None:
        cfg = self.cfg
        started = datetime.now()
        for _ in range(3):
            if self._snapshot():
                break
            time.sleep(0.5)
        if self.me["index"] is None:
            log("WARNING: could not work out which player is you - add your name to 'my_names' in config.json")

        self.folder = Path(cfg["library_dir"]) / f"{started:%Y-%m-%d_%H-%M-%S}_{_safe(self._my_champion())}"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.game = {
            "schema": 2, "id": self.folder.name, "status": "recording",
            "startedAt": started.isoformat(timespec="seconds"),
            "gameMode": first_stats.get("gameMode"), "mapName": first_stats.get("mapName"),
            "video": None, "markers": [],
        }
        log(f"Game detected: {self._my_champion() or '?'} ({game_mode_name(first_stats.get('gameMode'))}).")

        interrupted = False
        try:
            self._poll_loop()
        except KeyboardInterrupt:
            interrupted = True
            log("Interrupted - saving what we have...")
        self._finish(started)
        if interrupted:
            raise KeyboardInterrupt

    def _poll_loop(self) -> None:
        """Log events until the game is over *and left*. After the game ends we keep recording while the end screen is
        up and stop the moment you click Continue (the game's API goes away / its process exits), so the video never
        shows your desktop or the launcher."""
        cfg = self.cfg
        interval = float(cfg["poll_interval"])
        last_ok = time.monotonic()
        last_save = last_ok
        ended_at = None
        misses = 0          # consecutive failed polls after the game ended
        proc_gone = 0
        proc_seen = False   # only trust "the process is gone" if we have actually seen that process during this game
        last_proc = 0.0
        while True:
            t0 = time.monotonic()
            try:
                stats = self.lc.game_stats()
                t1 = time.monotonic()
                evs = self.lc.events()
                last_ok = time.monotonic()
                misses = 0
                self.game_time = float(stats.get("gameTime", self.game_time))
                if self.rec_start is not None and ended_at is None:
                    self.samples.append(((t0 + t1) / 2 - self.rec_start) - self.game_time)
                for e in evs:
                    eid = e.get("EventID")
                    if eid in self.seen:
                        continue
                    self.seen.add(eid)
                    self.events.append(e)
                    if e.get("EventName") == "GameEnd" and ended_at is None:
                        ended_at = time.monotonic()
                        self.result = e.get("Result")
                        self._snapshot()  # final scoreboard, while the game is still up
                        log(f"Game ended ({self.result}). Recording until you leave the end screen...")
            except Exception:
                if ended_at is not None:
                    misses += 1

            now = time.monotonic()
            if ended_at is None and not proc_seen and proc.available() and now - last_proc >= 5.0:
                last_proc = now
                proc_seen = proc.game_running()
            if ended_at is not None:
                if proc_seen:
                    proc_gone = 0 if proc.game_running() else proc_gone + 1
                if misses >= 2 or proc_gone >= 2:
                    log("The game was closed (you left the end screen) - stopping the recording.")
                    return
                if now - ended_at >= float(cfg["post_game_max_seconds"]):
                    log("Still on the end screen after a long time - stopping the recording.")
                    return
            elif now - last_ok >= float(cfg["lost_grace_seconds"]):
                log("Lost contact with the game - finishing up.")
                return
            if now - last_save >= 30:
                self._save("recording")
                last_save = now
            wait = 0.25 if ended_at is not None else interval   # react quickly once the end screen is up
            time.sleep(max(0.0, wait - (time.monotonic() - t0)))

    # ------------------------------------------------------------ wrap-up

    def _finish(self, started) -> None:
        cfg = self.cfg
        self._snapshot()  # best effort; fails quietly if the game already closed
        video = None
        obs = self.obs
        if obs is not None:
            rec_dir = obs.record_dir()
            try:
                out = obs.stop()
            except ObsError as e:
                log(f"WARNING: {e}")
                out = None
            obs.close()
            src = Path(out) if out else None
            if not (src and src.exists()) and rec_dir:
                src = newest_file(rec_dir, started.timestamp() - 600)
            if src and src.exists() and self.samples:
                try:
                    dest = self._store_video(src)
                    offset = statistics.median(self.samples) + float(cfg.get("sync_adjust_seconds", 0))
                    info = probe(dest)
                    video = {"file": dest.name, "offset": round(offset, 3),
                             "fps": round(info["fps"], 3) if info.get("fps") else None,
                             "duration": round(info["duration"], 3) if info.get("duration") else None}
                except Exception as e:
                    log(f"WARNING: could not store the video ({e}); it is still at {src}")
            else:
                log("WARNING: could not find the OBS recording file.")
        self.game["video"] = video
        self.game["markers"] = run_all({**self.game, "players": self.players, "me": self.me,
                                        "events": self.events}, cfg)
        self.game["analysisVersion"] = ANALYSIS_VERSION
        self._save("complete")
        self._report()

    def _store_video(self, src: Path) -> Path:
        wait_for_file(src)
        dest = self.folder / ("video" + src.suffix.lower())
        shutil.move(str(src), str(dest))
        ff = find_ffmpeg()
        if dest.suffix == ".mkv" and self.cfg.get("remux_mkv_to_mp4") and ff:
            mp4 = self.folder / "video.mp4"
            log("Converting .mkv to .mp4 (no re-encoding)...")
            r = subprocess.run([ff, "-y", "-loglevel", "error", "-i", str(dest), "-c", "copy",
                                "-movflags", "+faststart", str(mp4)], capture_output=True)
            if r.returncode == 0 and mp4.exists() and mp4.stat().st_size > 0:
                dest.unlink()
                dest = mp4
            else:
                log("ffmpeg conversion failed - keeping the .mkv")
        return dest

    def _report(self) -> None:
        ms = self.game["markers"]
        mine_kills = sum(1 for m in ms if m["type"] == "kill")
        multis = [m for m in ms if m["type"] == "multikill"]
        log(f"Saved {self.folder.name}: {mine_kills} kills, {len(multis)} multikills"
            f"{', video OK' if self.game['video'] else ', NO video'}.")
        for m in multis:
            if m["tier"] >= 5:
                log("  *** PENTAKILL! ***")
