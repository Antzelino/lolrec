"""Which programs are running: League's game (recording starts on its loading screen) and the League client (a game
may start any moment, so the recorder looks more often)."""
from __future__ import annotations

import os

try:
    import psutil
except ImportError:  # optional: the recorder then falls back to watching the game's API only
    psutil = None

# The in-game process. (The launcher/client is LeagueClient*.exe - deliberately not matched.)
GAME_EXES = {"league of legends.exe", "league of legends"}
CLIENT_EXES = {"leagueclient.exe", "leagueclientux.exe", "leagueclient", "leagueclientux"}
# Tests never look at this PC's real processes (the owner might be playing League while they run).
_OFF = bool(os.environ.get("LOLREC_TEST_NO_PROC"))


def available() -> bool:
    return psutil is not None and not _OFF


def names() -> set:
    """Lower-case names of all running programs (about 5 ms on Windows, so callers keep the rate low)."""
    if psutil is None or _OFF:
        return set()
    out = set()
    for p in psutil.process_iter(["name"]):
        try:
            out.add((p.info.get("name") or "").lower())
        except Exception:
            continue
    return out


def game_running() -> bool:
    return bool(names() & GAME_EXES)


def client_running() -> bool:
    """The League client (or a game) is open, so a game may start soon."""
    return bool(names() & (CLIENT_EXES | GAME_EXES))

