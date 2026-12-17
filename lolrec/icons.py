"""Champion square icons from Riot's public Data Dragon, and the game's pictures of turrets, minions and monsters from
Community Dragon (Data Dragon has only champions, items and spells; Community Dragon is a fan-run copy of the game's
files; the list is names.GAME_PICTURES), downloaded once and cached on disk.

The browser never talks to Riot: it asks this program for /api/icon/champion/<name> or /api/icon/game/<picture>, and
this program serves the cached file, downloading it the first time. If the download is impossible (offline, blocked),
the viewer simply shows the champion's initials, or a drawn symbol, instead.
"""
from __future__ import annotations

import re
import threading
import time

import requests

from .config import DATA
from .names import GAME_PICTURES
from .util import log, read_json, short_error, write_json_atomic

CACHE = DATA / "cache"
# A picture that is on disk already is served at once. Downloading one waits only for another request downloading the
# same picture (it then finds it on disk), never for the others: one slow download used to hold up every icon of the page.
_LOCKS: dict = {}
_LOCKS_LOCK = threading.Lock()
_INDEX_LOCK = threading.Lock()   # (Riot's champion list is fetched by one request at a time)
_failed: dict = {}            # name -> time of the last failed attempt (do not hammer the network)
FAIL_RETRY_SECONDS = 600
INDEX_MAX_AGE = 7 * 24 * 3600


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _get(url: str, **kw):
    r = requests.get(url, timeout=8, **kw)
    r.raise_for_status()
    return r


def _lock(key: str) -> threading.Lock:
    with _LOCKS_LOCK:
        return _LOCKS.setdefault(key, threading.Lock())


def _load_index() -> dict:
    try:
        return read_json(CACHE / "champions.json")      # (waits a moment while another request replaces it)
    except Exception:
        return {}


def _refresh_index(base: str) -> dict:
    """{'version': ..., 'fetched': ..., 'byname': {normalized display name or id: ddragon id}}"""
    version = _get(f"{base}/api/versions.json").json()[0]
    data = _get(f"{base}/cdn/{version}/data/en_US/champion.json").json()["data"]
    byname = {}
    for champ in data.values():
        byname[_norm(champ["name"])] = champ["id"]
        byname.setdefault(_norm(champ["id"]), champ["id"])
    idx = {"version": version, "fetched": time.time(), "byname": byname}
    CACHE.mkdir(parents=True, exist_ok=True)
    write_json_atomic(CACHE / "champions.json", idx)    # (other requests may be reading it)
    return idx


def champion_icon(name: str, base: str):
    """Path to the cached icon for a champion's display name (e.g. "Kai'Sa", "Wukong"), or None."""
    key = _norm(name)
    if not key:
        return None
    cid = _load_index().get("byname", {}).get(key)
    if cid and (CACHE / "champion" / f"{cid}.png").is_file():
        return CACHE / "champion" / f"{cid}.png"
    with _lock("champion:" + key):
        if time.time() - _failed.get(key, 0) < FAIL_RETRY_SECONDS:
            return None
        try:
            idx = _load_index()
            stale = time.time() - idx.get("fetched", 0) > INDEX_MAX_AGE
            cid = idx.get("byname", {}).get(key)
            if cid:
                cached = CACHE / "champion" / f"{cid}.png"
                if cached.is_file():
                    return cached
            if not idx or stale or not cid:   # unknown champion or old list -> look again (a new champion?)
                with _INDEX_LOCK:
                    newer = _load_index()
                    # (unless another request fetched it while this one waited)
                    idx = newer if newer.get("fetched") != idx.get("fetched") else _refresh_index(base.rstrip("/"))
                cid = idx["byname"].get(key)
            if not cid:
                _failed[key] = time.time()
                return None
            out = CACHE / "champion" / f"{cid}.png"
            with _lock("file:" + cid):           # (two names can be the same champion: "Wukong", "MonkeyKing")
                if not out.is_file():
                    out.parent.mkdir(parents=True, exist_ok=True)
                    png = _get(f"{base.rstrip('/')}/cdn/{idx['version']}/img/champion/{cid}.png").content
                    tmp = out.with_suffix(".tmp")
                    tmp.write_bytes(png)
                    tmp.replace(out)
            return out
        except Exception:
            _failed[key] = time.time()
            return None


def game_picture(name: str, base: str):
    """Path to the cached game picture (a key of names.GAME_PICTURES, e.g. 'turret-red'), or None (unknown, or it could
    not be downloaded)."""
    if name not in GAME_PICTURES:
        return None
    out = CACHE / "game" / f"{name}.png"
    if out.is_file():
        return out
    key = "game:" + name
    with _lock(key):
        if out.is_file():
            return out
        if time.time() - _failed.get(key, 0) < FAIL_RETRY_SECONDS:
            return None
        try:
            png = _get(f"{base.rstrip('/')}/{GAME_PICTURES[name]}").content
            if png[:4] != b"\x89PNG":
                raise ValueError("not a PNG picture")
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(".tmp")
            tmp.write_bytes(png)
            tmp.replace(out)
            return out
        except Exception as e:
            _failed[key] = time.time()
            log(f"Could not download the game's picture {name} (a drawn symbol is shown; trying again in "
                f"{FAIL_RETRY_SECONDS // 60} min): {short_error(e)}")
            return None
