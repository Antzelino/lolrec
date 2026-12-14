"""Champion square icons from Riot's public Data Dragon, and the game's pictures of turrets, minions and monsters from
Community Dragon (Data Dragon has only champions, items and spells; Community Dragon is a fan-run copy of the game's
files; the list is names.GAME_PICTURES), downloaded once and cached on disk.

The browser never talks to Riot: it asks this program for /api/icon/champion/<name> or /api/icon/game/<picture>, and
this program serves the cached file, downloading it the first time. If the download is impossible (offline, blocked),
the viewer simply shows the champion's initials, or a drawn symbol, instead.
"""
from __future__ import annotations

import json
import re
import threading
import time

import requests

from .config import DATA
from .names import GAME_PICTURES
from .util import log, short_error

CACHE = DATA / "cache"
_LOCK = threading.Lock()
_failed: dict = {}            # name -> time of the last failed attempt (do not hammer the network)
FAIL_RETRY_SECONDS = 600
INDEX_MAX_AGE = 7 * 24 * 3600


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _get(url: str, **kw):
    r = requests.get(url, timeout=8, **kw)
    r.raise_for_status()
    return r


def _load_index() -> dict:
    f = CACHE / "champions.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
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
    tmp = CACHE / "champions.json.tmp"
    tmp.write_text(json.dumps(idx), encoding="utf-8")
    tmp.replace(CACHE / "champions.json")
    return idx


def champion_icon(name: str, base: str):
    """Path to the cached icon for a champion's display name (e.g. "Kai'Sa", "Wukong"), or None."""
    key = _norm(name)
    if not key:
        return None
    with _LOCK:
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
                idx = _refresh_index(base.rstrip("/"))
                cid = idx["byname"].get(key)
            if not cid:
                _failed[key] = time.time()
                return None
            out = CACHE / "champion" / f"{cid}.png"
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
    key = "game:" + name
    with _LOCK:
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
