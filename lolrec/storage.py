"""The game library on disk: listing, summaries, deleting, automatic clean-up."""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from .names import game_mode_name
from .util import read_json, write_json_atomic

_cache: dict = {}
STALE_RECORDING_SECONDS = 300  # game.json is re-saved every 30 s while recording


def library_path(cfg) -> Path:
    p = Path(cfg["library_dir"])
    p.mkdir(parents=True, exist_ok=True)
    return p


def iter_games(lib: Path):
    """Yield (folder_name, game_dict) newest first. Folder names start with the timestamp."""
    for d in sorted(lib.iterdir(), reverse=True):
        gj = d / "game.json"
        if not (d.is_dir() and gj.is_file()):
            continue
        try:
            mtime = gj.stat().st_mtime
            hit = _cache.get(str(gj))
            if hit and hit[0] == mtime:
                yield d.name, hit[1]
                continue
            game = read_json(gj)
            game["id"] = d.name
            game["_mtime"] = mtime
            _cache[str(gj)] = (mtime, game)
            yield d.name, game
        except Exception:
            continue  # being written right now, or damaged - skip it


def safe_game_dir(lib: Path, gid: str):
    """The folder of game `gid`, or None. Only direct children of the library that hold a game.json."""
    if not gid or gid in (".", "..") or gid != Path(gid).name:
        return None
    d = lib / gid
    return d if (d / "game.json").is_file() else None


def folder_size(d: Path) -> int:
    total = 0
    try:
        for e in os.scandir(d):
            if e.is_file(follow_symlinks=False):
                total += e.stat().st_size
    except OSError:
        pass
    return total


def live_status(game: dict) -> str:
    st = game.get("status")
    if st == "recording" and time.time() - game.get("_mtime", time.time()) > STALE_RECORDING_SECONDS:
        return "interrupted"
    return st or "complete"


def summarize(game: dict, lib: Path = None) -> dict:
    players = game.get("players") or []
    me_i = (game.get("me") or {}).get("index")
    me = players[me_i] if me_i is not None and me_i < len(players) else None
    sc = (me or {}).get("scores") or {}
    kda = f"{sc.get('kills', 0)}/{sc.get('deaths', 0)}/{sc.get('assists', 0)}" if sc else None
    multis = [m for m in game.get("markers", []) if m["type"] == "multikill"]
    best = max(multis, key=lambda m: m["tier"], default=None)
    return {
        "id": game["id"],
        "status": live_status(game),
        "startedAt": game.get("startedAt"),
        "mode": game_mode_name(game.get("gameMode")),   # readable name ("KIWI" -> "ARAM Mayhem")
        "modeCode": game.get("gameMode"),
        "duration": game.get("duration"),
        "result": game.get("result"),
        "champion": me["champion"] if me else None,
        "kda": kda,
        "hasVideo": bool(game.get("video")),
        "sizeBytes": folder_size(lib / game["id"]) if lib else None,
        "pentas": sum(1 for m in multis if m["tier"] >= 5),
        "bestTier": best["tier"] if best else 0,
        "bestLabel": best["label"].split(": ")[-1] if best else None,   # "Kai'Sa: Penta Kill" -> "Penta Kill"
    }


# ------------------------------------------------------------------ changing the library

def delete_game(lib: Path, gid: str) -> int:
    """Delete a game folder; returns bytes freed. Retries because Windows locks files that are playing."""
    d = safe_game_dir(lib, gid)
    if not d:
        raise FileNotFoundError(gid)
    size = folder_size(d)
    last = None
    for _ in range(6):
        try:
            shutil.rmtree(d)
            _cache.pop(str(d / "game.json"), None)
            return size
        except OSError as e:
            last = e
            time.sleep(0.4)
    raise OSError(f"could not delete {gid} (is the video still open somewhere?): {last}")


def usage(cfg) -> dict:
    lib = library_path(cfg)
    games = list(iter_games(lib))
    used = sum(folder_size(lib / gid) for gid, _ in games)
    try:
        du = shutil.disk_usage(lib)
        free, total = du.free, du.total
    except OSError:
        free = total = None
    clips = Path(cfg["clips_dir"])
    clips_bytes = folder_size(clips) if clips.is_dir() else 0
    return {"library": str(lib), "games": len(games), "usedBytes": used, "clipsDir": str(clips),
            "clipsBytes": clips_bytes, "freeBytes": free, "totalBytes": total,
            "maxGames": cfg.get("max_games", 0), "maxGb": cfg.get("max_total_gb", 0)}


def plan_prune(cfg, protect=()) -> list:
    """Which games the limits in the config would delete, oldest first. Never touches the newest game,
    a game that is still being recorded, or anything in `protect`. If both limits are set (config.json only;
    the viewer sets one), whichever is exceeded first triggers deletion."""
    lib = library_path(cfg)
    max_games = int(cfg.get("max_games") or 0)
    max_bytes = float(cfg.get("max_total_gb") or 0) * 1e9
    if not max_games and not max_bytes:
        return []
    games = list(iter_games(lib))  # newest first
    if not games:
        return []
    rows = [{"id": gid, "size": folder_size(lib / gid), "live": live_status(g) == "recording",
             "champion": summarize(g)["champion"]} for gid, g in games]
    newest = rows[0]["id"]
    total = sum(r["size"] for r in rows)
    count = len(rows)
    victims = []
    for r in reversed(rows):  # oldest first
        over_count = max_games and count > max_games
        over_size = max_bytes and total > max_bytes
        if not (over_count or over_size):
            break
        if r["live"] or r["id"] == newest or r["id"] in protect:
            continue
        victims.append(r)
        count -= 1
        total -= r["size"]
    return victims


def prune(cfg, protect=()) -> list:
    done = []
    lib = library_path(cfg)
    for v in plan_prune(cfg, protect):
        try:
            delete_game(lib, v["id"])
            done.append(v)
        except OSError:
            continue
    return done


def upgrade_games(cfg) -> int:
    """Re-run the analyzers on games analysed by an older version (e.g. to get readable monster names)."""
    from .analyzers import ANALYSIS_VERSION, run_all
    lib = library_path(cfg)
    n = 0
    for gid, game in list(iter_games(lib)):
        if game.get("status") != "complete" or game.get("analysisVersion", 1) >= ANALYSIS_VERSION:
            continue
        try:
            game = {k: v for k, v in game.items() if k != "_mtime"}
            game["markers"] = run_all(game, cfg)
            game["analysisVersion"] = ANALYSIS_VERSION
            write_json_atomic(lib / gid / "game.json", game)
            n += 1
        except Exception:
            continue
    return n
