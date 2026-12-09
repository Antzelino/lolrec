"""Detect the League game process (so recording can begin on the loading screen)."""
from __future__ import annotations

try:
    import psutil
except ImportError:  # optional: the recorder then falls back to watching the game's API only
    psutil = None

# The in-game process. (The launcher/client is LeagueClient*.exe - deliberately not matched.)
GAME_EXES = {"league of legends.exe", "league of legends"}


def available() -> bool:
    return psutil is not None


def game_running() -> bool:
    if psutil is None:
        return False
    for p in psutil.process_iter(["name"]):
        try:
            if (p.info.get("name") or "").lower() in GAME_EXES:
                return True
        except Exception:
            continue
    return False
