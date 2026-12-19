"""Logs one game's events while the built-in recorder (lolrec/capture.py, already filming) captures the video.

Result: <games folder>/<timestamp>_<champion>.mp4, and its events in lolrec's data folder (see lolrec/storage.py).
"""
from __future__ import annotations

import shutil
import statistics
import time
import traceback
from datetime import datetime
from pathlib import Path

from . import clientresult, proc, status
from .analyzers import ANALYSIS_VERSION, champion_kills, run_all
from .capture import Capture
from .config import load_config
from .ffmpegutil import probe
from .names import game_mode_name
from .storage import game_record_path, same_folder, save_game
from .util import log, norm, short_error


def _safe(s) -> str:
    return "".join(c for c in (s or "") if c.isalnum() or c in "-_") or "game"


def count_scores(players: list, events: list) -> None:
    """Make sure nobody's kills / deaths / assists are below what the kill events say. The scoreboard is not read again
    if a game closes before "GameEnd" is seen (clicking Continue early); the events are complete."""
    kills = champion_kills({"players": players, "events": events})
    for i, p in enumerate(players):
        s = p["scores"] = dict(p.get("scores") or {})
        for key, n in (("kills", sum(k["killer"] == i for k in kills)),
                       ("deaths", sum(k["victim"] == i for k in kills)),
                       ("assists", sum(i in k["assisters"] for k in kills))):
            s[key] = max(n, s.get(key) or 0)


class Session:
    def __init__(self, cfg: dict, lc, capture: Capture = None, stop=None):
        """capture: the recorder that is already filming this game (None = events only, no video).
        stop: a threading.Event; when it is set (lolrec is quitting) the game is saved as far as it was recorded."""
        self.cfg = cfg
        self.stop = stop
        self.lc = lc
        self.capture = capture
        self.players: list = []
        self.me: dict = {"index": None, "aliases": []}
        self.events: list = []
        self.seen: set = set()
        self._warned = False
        self.samples: list = []   # (clock time of a poll) - (game time at that poll), one per poll; the video's start comes off later
        self.game_time = 0.0
        self.result = None
        self.id: str = None
        self.library: Path = None
        self.game: dict = {}

    # ------------------------------------------------------------ game data

    def _snapshot(self, connect: float = 4.0) -> bool:
        """Read roster + scores from allgamedata. Keeps the previous snapshot if the call fails."""
        try:
            d = self.lc.all_game_data(connect=connect)
        except Exception as e:
            log(f"Could not read the players and scores: {short_error(e)}")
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
        if not players:      # a game that is closing can answer with an empty list
            return False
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
        save_game(g)

    # ------------------------------------------------------------ main flow

    def run(self, first_stats: dict) -> None:
        cfg = self.cfg
        started = datetime.now()
        for _ in range(3):
            if self._snapshot():
                break
            time.sleep(0.5)
        log(f"Read {len(self.players)} players; you are player number {self.me['index']}.")
        if self.me["index"] is None:
            log("WARNING: could not work out which player is you - add your name to 'my_names' in config.json")

        self.library = Path(cfg["library_dir"])
        self.library.mkdir(parents=True, exist_ok=True)
        base = self.id = f"{started:%Y-%m-%d_%H-%M-%S}_{_safe(self._my_champion())}"
        n = 2
        while game_record_path(self.id).exists():
            self.id, n = f"{base}_{n}", n + 1
        self.game = {
            "schema": 3, "id": self.id, "status": "recording", "folder": str(self.library),
            "startedAt": started.isoformat(timespec="seconds"),
            "gameMode": first_stats.get("gameMode"), "mapName": first_stats.get("mapName"),
            "video": None, "markers": [],
        }
        log(f"Game detected: {self._my_champion() or '?'} ({game_mode_name(first_stats.get('gameMode'))}).")
        status.set_state("recording", self._my_champion(), game_mode_name(first_stats.get("gameMode")))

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
        closing_in = False   # an inhibitor has fallen: the game can end any moment
        failing = None       # (what went wrong, since when) while the game's API does not answer
        last_alive = time.monotonic()
        while True:
            if self.stop is not None and self.stop.is_set():
                log("lolrec is closing - saving the game as far as it was recorded.")
                return
            t0 = time.monotonic()
            try:
                stats = self.lc.game_stats()
                t1 = time.monotonic()
                evs = self.lc.events()
                if failing:
                    log(f"The game API answers again after {time.monotonic() - failing[1]:.0f} s.")
                    failing = None
                last_ok = time.monotonic()
                misses = 0
                self.game_time = float(stats.get("gameTime", self.game_time))
                if self.capture is not None and ended_at is None:
                    self.samples.append((t0 + t1) / 2 - self.game_time)
                for e in evs:
                    eid = e.get("EventID")
                    if eid in self.seen:
                        continue
                    self.seen.add(eid)
                    self.events.append(e)
                    if e.get("EventName") in ("GameStart", "InhibKilled", "GameEnd"):
                        log(f"Game event: {e.get('EventName')} at game time {float(e.get('EventTime') or 0):.0f} s.")
                    if e.get("EventName") == "InhibKilled":
                        closing_in = True
                    if e.get("EventName") == "GameEnd" and ended_at is None:
                        ended_at = time.monotonic()
                        self.result = e.get("Result")
                        self._snapshot()  # final scoreboard, while the game is still up
                        log(f"Game ended ({self.result}). Recording until you leave the end screen...")
            except Exception as e:
                if ended_at is not None:
                    misses += 1
                why = short_error(e)
                if failing is None or failing[0] != why:
                    log(f"The game API stopped answering at game time {self.game_time:.0f} s: {why}")
                    failing = (why, failing[1] if failing else time.monotonic())

            now = time.monotonic()
            if now - last_alive >= 60:
                last_alive = now
                log(f"In game: game time {self.game_time:.0f} s, {len(self.events)} events, "
                    f"game process {'running' if proc.game_running() else 'NOT seen'}. "
                    + (self.capture.describe() if self.capture is not None else "No video."))
            if self.capture is not None:
                self.capture.watch()
            if self.capture is not None and not self._warned and ended_at is None:
                why = self.capture.trouble(self.game_time)
                if why:    # tell the user now, not after a whole game without video
                    self._warned = True
                    log(f"WARNING: no video - {why}")
                    status.warn(f"No video for this game: {why}")
                    status.notify("lolrec: recording without video",
                                  f"Events are still logged, but there is no video: {why}", "warning")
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
                log(f"Lost contact with the game for {now - last_ok:.0f} s - finishing up. League programs: "
                    f"{', '.join(proc.league_processes()) or 'none'}.")
                return
            if now - last_save >= 30:
                self._save("recording")
                last_save = now
            # react quickly once the end screen is up, and near the end: "GameEnd" may only be there for a second
            wait = 0.25 if ended_at is not None or closing_in else interval
            pause = max(0.0, wait - (time.monotonic() - t0))
            if self.stop is not None:
                self.stop.wait(pause)
            else:
                time.sleep(pause)

    # ------------------------------------------------------------ wrap-up

    def _finish(self, started) -> None:
        cfg = self.cfg
        status.set_state("saving", self._my_champion(), game_mode_name(self.game.get("gameMode")))
        # best effort: usually the game is closed by now (the scoreboard was taken at GameEnd), so do not wait the 2 s
        # Windows takes to say so; a game that is still up takes the call at once
        self._snapshot(connect=0.3)
        video = None
        cap = self.capture
        log(f"Finishing the game: game time {self.game_time:.0f} s, {len(self.events)} events, result {self.result}, "
            f"{len(self.samples)} clock samples.")
        if cap is not None:
            out = cap.stop()      # ends the recording and joins picture and sound (a few seconds)
            if out and self.samples:
                try:
                    dest = self._store_video(out)
                    cap.discard()     # removes what is left in its working folder
                    # video time = game time + offset: the clock time of game second 0, counted from the video's start
                    offset = statistics.median(self.samples) - cap.rec_start + float(cfg.get("sync_adjust_seconds", 0))
                    info = probe(dest)
                    log(f"Video: {dest} ({dest.stat().st_size / 1e6:.0f} MB, {info}), offset {offset:.2f} s.")
                    if cap.audio_problem:
                        status.warn(f"The last game was recorded without sound: {cap.audio_problem}")
                    video = {"file": dest.name, "offset": round(offset, 3),
                             "fps": round(info["fps"], 3) if info.get("fps") else None,
                             "duration": round(info["duration"], 3) if info.get("duration") else None,
                             "size": dest.stat().st_size}
                except Exception as e:
                    log(f"WARNING: could not store the video ({e}); it is still at {out}\n" + traceback.format_exc().rstrip())
            else:
                if out:
                    log("WARNING: there is a video but the game API never gave a game time to line it up with.")
                why = cap.problem or "the recording could not be found."
                log(f"WARNING: no video - {why}")
                raw = self.library / "unfinished" / self.id
                raw.mkdir(parents=True, exist_ok=True)
                kept = cap.keep(raw)     # whatever was recorded stays
                if kept:
                    log(f"The raw recording is in {raw} ({', '.join(kept)}).")
                    why += " The raw recording is in the games folder, under 'unfinished'."
                else:
                    try:
                        raw.rmdir()
                        raw.parent.rmdir()
                    except OSError:
                        pass
                status.warn(f"No video for the last game: {why}")
        self.game["video"] = video
        count_scores(self.players, self.events)
        self.game["markers"] = run_all({**self.game, "players": self.players, "me": self.me,
                                        "events": self.events}, cfg)
        self.game["analysisVersion"] = ANALYSIS_VERSION
        self._save("complete")
        self._report()
        # only without a "GameEnd" (and not when lolrec itself is closing: the game is not over then)
        if self.result is None and not (self.stop is not None and self.stop.is_set()):
            clientresult.fill_in(self.id, started.timestamp(), self.game_time, done=self._notify)
        else:
            self._notify(self.result)

    @staticmethod
    def _games_folder():
        try:
            return load_config()["library_dir"]
        except BaseException:
            return None

    def _store_video(self, src: Path) -> Path:
        now = self._games_folder()
        if now and not same_folder(now, self.library):   # changed in Settings while the game was on (lolrec/move.py)
            log(f"The games folder was changed during the game: saving it in {now}.")
            self.library = Path(now)
            self.library.mkdir(parents=True, exist_ok=True)
            self.game["folder"] = str(self.library)
        dest = self.library / f"{self.id}.mp4"
        shutil.move(str(src), str(dest))
        return dest

    def _report(self) -> None:
        ms = self.game["markers"]
        mine_kills = sum(1 for m in ms if m["type"] == "kill")
        multis = [m for m in ms if m["type"] == "multikill"]
        log(f"Saved {self.id}: {mine_kills} kills, {len(multis)} multikills"
            f"{', video OK' if self.game['video'] else ', NO video'}.")
        status.request_show(self.id)     # the viewer opens it right away, as if it had been clicked in History
        for m in multis:
            if m["tier"] >= 5:
                log("  *** PENTAKILL! ***")

    def _notify(self, result) -> None:
        """The "Game saved" notification (after the League client was asked, if the game did not say who won)."""
        multis = [m for m in self.game["markers"] if m["type"] == "multikill"]
        me = self.players[self.me["index"]] if self.me.get("index") is not None and self.me["index"] < len(self.players) else {}
        sc = me.get("scores") or {}
        best = max(multis, key=lambda m: m["tier"], default=None)
        parts = [result or "", f"{sc.get('kills', 0)}/{sc.get('deaths', 0)}/{sc.get('assists', 0)}" if sc else "",
                 best["label"].split(": ")[-1] if best else "", "" if self.game["video"] else "no video"]
        status.notify(f"Game saved: {self._my_champion() or 'League game'}",
                      " · ".join(p for p in parts if p) + " - click to watch it.",
                      "info" if self.game["video"] else "warning", game=self.id)
