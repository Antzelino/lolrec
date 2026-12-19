"""Win or Lose from the League client, only for a game that ended without the game itself saying so.

The game's API says who won in its last message, "GameEnd", and closes a fraction of a second later: click "Continue" as
soon as it can be clicked and that message is never seen. The client (the window you come back to) stays open and lists
the finished game in your match history, so it is asked then - and only then.

A game without a result that was never looked up (lolrec was closed, the client was not there) is looked up once when
lolrec starts. "resultAsked" in a game's record says the client's history has been searched for it: never again.

It is the client's own local API (127.0.0.1): its port and temporary password are in the "lockfile" in League's folder.
Riot does not officially support it. Never log the password."""
from __future__ import annotations

import os
import threading
import time
import warnings
from datetime import datetime
from pathlib import Path

import requests

from . import proc, status
from .storage import GAMES_DB, game_record_path, save_game
from .util import log, norm, read_json, short_error

HISTORY = "/lol-match-history/v1/products/lol/current-summoner/matches?begIndex=0&endIndex=99"
ACCOUNT = "/lol-summoner/v1/current-summoner"
TRIES, EVERY = 36, 5.0       # the client takes a moment to have the game: ask for up to 3 minutes
NO_CLIENT_TRIES = 3          # ... but not for a client that is not there at all
CATCH_UP_EVERY = 30.0        # at start: how often to look whether the client is open now
SAME_LENGTH = 15.0           # seconds the history's length may differ from the game time lolrec last saw
CREATED = (-600.0, 120.0)    # the game was made within this many seconds of when lolrec started logging it


def _lockfile():
    test = os.environ.get("LOLREC_TEST_LOCKFILE")     # tests: a pretend client
    if test:
        return Path(test)
    folder = proc.client_folder()
    return folder / "lockfile" if folder else None


def ask_client():
    """(the last games of the match history, the name of the account that is signed in or ""). Raises if the client is
    not there or does not answer."""
    path = _lockfile()
    if path is None:
        raise OSError("the League client is not open")
    _, _, port, password, protocol = path.read_text().strip().split(":")
    with requests.Session() as s, warnings.catch_warnings():
        warnings.simplefilter("ignore")                # (the client's certificate is its own; it is on this PC)
        s.trust_env = False
        s.auth, s.verify = ("riot", password), False

        def get(what):
            r = s.get(f"{protocol}://127.0.0.1:{port}{what}", timeout=10, verify=False)
            r.raise_for_status()
            return r.json()

        games = get(HISTORY)["games"]["games"]
        try:
            me = get(ACCOUNT)
            account = norm(me.get("gameName") or me.get("displayName"))
        except Exception:
            account = ""
        return games, account


def pick(games: list, started: float, length: float):
    """"Win" / "Lose" of the game that lolrec logged from `started` (clock time) and saw for `length` seconds, or None
    if the list does not have it. Both must fit, so another game's result is never taken."""
    for g in games:
        try:
            created = datetime.fromisoformat(g["gameCreationDate"].replace("Z", "+00:00")).timestamp()
            if CREATED[0] <= created - started <= CREATED[1] and abs(g["gameDuration"] - length) <= SAME_LENGTH:
                # (the history lists only you)
                return "Win" if g["participants"][0]["stats"]["win"] else "Lose"
        except (KeyError, IndexError, TypeError, ValueError):
            continue
    return None


def _other_account(game: dict, account: str) -> bool:
    """The game was played on another account than the one signed in now: its history cannot have it."""
    try:
        mine = game["players"][game["me"]["index"]]
        names = {norm(mine.get("riotId")), norm(mine.get("name"))} - {""}
    except (KeyError, IndexError, TypeError):
        return False
    return bool(account and names and account not in names)


def _write(gid: str, result) -> None:
    """The history has been searched for this game: note it, with the result if it was there."""
    try:
        path = game_record_path(gid)
        if not path.is_file():
            return                                      # deleted meanwhile
        game = {**read_json(path), "resultAsked": True}
        if result:
            game["result"] = result
        save_game(game)
        status.library_changed()
        log(f"Result of {gid} from the League client: {result or 'not in the match history'}.")
    except Exception as e:
        log(f"WARNING: could not save the result of {gid} ({short_error(e)}).")


def _wanted() -> dict:
    """id -> record of the games without a result that the client was never asked about."""
    out = {}
    for p in sorted(GAMES_DB.glob("*.json")):
        try:
            game = read_json(p)
            if not game.get("result") and not game.get("resultAsked") and not game.get("deleted"):
                out[p.stem] = game
        except Exception:
            continue
    return out


def _catch_up(wanted: dict, stop: threading.Event, every: float) -> None:
    why = None
    while True:
        try:
            games, account = ask_client()
            now = "its match history is still empty"
        except Exception as e:
            games, now = [], short_error(e)
        if games:
            break
        if now != why:
            why = now
            log(f"{len(wanted)} game(s) without a result; waiting for the League client: {why}.")
        if stop.wait(every):
            return
    for gid, game in wanted.items():
        if _other_account(game, account):
            log(f"{gid} was played on another account: leaving its result for later.")
            continue
        try:
            started = datetime.fromisoformat(game["startedAt"]).timestamp()
            result = pick(games, started, float(game["duration"]))
        except (KeyError, TypeError, ValueError):
            result = None
        _write(gid, result)


def catch_up(stop: threading.Event, every: float = CATCH_UP_EVERY):
    """At start: look up, once, the older games that have no result. Returns the thread, or None if there is nothing to
    do. Waits (in the background) until the client is open."""
    wanted = _wanted()
    if not wanted:
        return None
    t = threading.Thread(target=_catch_up, args=(wanted, stop, every), daemon=True, name="results")
    t.start()
    return t


_looking = 0                 # lookups after a game that are still going (lolrec must not restart meanwhile)
_count = threading.Lock()


def busy() -> bool:
    return _looking > 0


def _fill_in(gid: str, started: float, length: float, done, tries: int, every: float) -> None:
    global _looking
    result, why, answered, missed = None, None, False, 0
    try:
        for n in range(tries):
            if n:
                time.sleep(every)
            try:
                games, _ = ask_client()
                answered = answered or bool(games)
                result = pick(games, started, length)
                now = "the game is not in the match history yet"
            except Exception as e:
                missed, now = missed + 1, short_error(e)
            if result or (not answered and missed >= NO_CLIENT_TRIES):
                break
            if now != why:
                why = now
                log(f"Asking the League client who won: {why}.")
        if answered:
            _write(gid, result)
        else:
            log(f"No result for {gid}: the League client did not answer ({now}). Trying again when lolrec next starts.")
        if done:
            done(result)
    finally:
        with _count:
            _looking -= 1


def fill_in(gid: str, started: float, length: float, done=None, tries: int = TRIES, every: float = EVERY):
    """After a game: look the result up in the background, put it in the game's record, then call done(result or
    None)."""
    global _looking
    log("The game closed before it said who won - asking the League client.")
    with _count:
        _looking += 1
    t = threading.Thread(target=_fill_in, args=(gid, started, length, done, tries, every), daemon=True, name="result")
    t.start()
    return t
