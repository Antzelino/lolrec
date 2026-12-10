"""Analyzers turn a recorded game into timeline markers.

Each analyzer is a function  fn(game: dict, cfg: dict) -> list[marker]  registered with @analyzer.
A marker is a dict:
    {"id": str, "t": game_seconds, "type": str, "label": str,
     "tEnd": optional game_seconds (draws a span), "tier": optional int (min-tier filter), "data": {...}}

The viewer builds its filter chips from whatever marker `type`s exist, so adding a new analyzer
(objectives, first blood, big damage, ...) only needs a function here - no viewer changes.
Already-recorded games are re-analyzed on start when ANALYSIS_VERSION (below) goes up.
"""
from __future__ import annotations

from .names import describe, prose
from .util import norm

ANALYZERS = []

# Bump when analyzers change what they produce; games recorded with an older version are re-analyzed
# automatically (see storage.upgrade_games).
ANALYSIS_VERSION = 3

TIER_NAMES = {2: "Double Kill", 3: "Triple Kill", 4: "Quadra Kill", 5: "Penta Kill"}


def analyzer(fn):
    ANALYZERS.append(fn)
    return fn


def run_all(game: dict, cfg: dict) -> list:
    markers = []
    for fn in ANALYZERS:
        try:
            markers.extend(fn(game, cfg) or [])
        except Exception as e:  # one broken analyzer must never lose a recorded game
            print(f"analyzer {fn.__name__} failed: {e}")
    markers.sort(key=lambda m: (m["t"], m["type"]))
    return markers


# ---------------------------------------------------------------- helpers

def _players(game):
    return game.get("players") or []


def _alias_index(game) -> dict:
    idx = {}
    for i, p in enumerate(_players(game)):
        for a in p.get("aliases", []):
            idx.setdefault(a, i)
    return idx


def _who(game, i, raw):
    """(name, kind) of a killer/victim: a player's champion, or a readable name for a monster/turret/minion."""
    if i is not None:
        return _players(game)[i]["champion"], "champion"
    return describe(raw)


def champion_kills(game) -> list:
    """All ChampionKill events with killer/victim/assisters resolved to player indexes."""
    idx = _alias_index(game)
    out = []
    for e in game.get("events", []):
        if e.get("EventName") != "ChampionKill":
            continue
        out.append({
            "id": e.get("EventID"),
            "t": float(e.get("EventTime", 0)),
            "killer": idx.get(norm(e.get("KillerName"))),
            "killerRaw": e.get("KillerName", ""),
            "victim": idx.get(norm(e.get("VictimName"))),
            "victimRaw": e.get("VictimName", ""),
            "assisters": [idx[norm(n)] for n in e.get("Assisters", []) if norm(n) in idx],
        })
    out.sort(key=lambda k: k["t"])
    return out


# ---------------------------------------------------------------- analyzers

@analyzer
def kills(game, cfg):
    """One marker per champion kill: my kill / my death / my assist / somebody else's kill."""
    me = (game.get("me") or {}).get("index")
    out = []
    for k in champion_kills(game):
        killer, kk = _who(game, k["killer"], k["killerRaw"])
        victim, vk = _who(game, k["victim"], k["victimRaw"])
        assist_names = [_players(game)[a]["champion"] for a in k["assisters"]]
        killer_p, victim_p = prose(killer, kk), prose(victim, vk)
        if me is not None and k["killer"] == me:
            typ, label = "kill", f"You killed {victim_p}"
        elif me is not None and k["victim"] == me:
            typ, label = "death", f"{killer_p[:1].upper() + killer_p[1:]} killed you"
        elif me is not None and me in k["assisters"]:
            typ, label = "assist", f"Assist: {killer_p} killed {victim_p}"
        else:
            typ, label = "kill_other", f"{killer_p[:1].upper() + killer_p[1:]} killed {victim_p}"
        out.append({
            "id": f"kill-{k['id']}", "t": k["t"], "type": typ, "label": label,
            "data": {"killer": killer, "killerKind": kk, "victim": victim, "victimKind": vk,
                     "assisters": assist_names},
        })
    return out


@analyzer
def multikills(game, cfg):
    """Chains of kills by one champion, each within `multikill_window` seconds of the previous."""
    window = float(cfg.get("multikill_window", 10.0))
    me = (game.get("me") or {}).get("index")
    by_killer = {}
    for k in champion_kills(game):
        if k["killer"] is not None:
            by_killer.setdefault(k["killer"], []).append(k)

    out = []

    def emit(killer_idx, chain):
        n = len(chain)
        if n < 2:
            return
        capped = min(n, 5)
        name = TIER_NAMES[capped] + ("+" if n > 5 else "")
        mine = me is not None and killer_idx == me
        who = _players(game)[killer_idx]["champion"]
        out.append({
            "id": f"multi-{killer_idx}-{chain[0]['id']}",
            "t": chain[0]["t"], "tEnd": chain[-1]["t"], "tier": n,
            "type": "multikill" if mine else "multikill_other",
            "label": f"{who}: {name}",
            "data": {
                "kills": n, "killer": who, "killerKind": "champion",
                "victims": [_who(game, c["victim"], c["victimRaw"])[0] for c in chain],
                "killTimes": [round(c["t"], 1) for c in chain],
            },
        })

    for killer_idx, ks in by_killer.items():
        chain = [ks[0]]
        for k in ks[1:]:
            if k["t"] - chain[-1]["t"] <= window:
                chain.append(k)
            else:
                emit(killer_idx, chain)
                chain = [k]
        emit(killer_idx, chain)
    return out
