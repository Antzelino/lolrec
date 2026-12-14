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

from .names import describe, picture, prose
from .util import norm

ANALYZERS = []

# Bump when analyzers change what they produce; games recorded with an older version are re-analyzed
# automatically (see storage.upgrade_games).
ANALYSIS_VERSION = 7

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


def _colour(game, victim):
    """'blue' or 'red' for a turret or minion that killed this player, from the viewer's side as the game colours it:
    blue = your team's, red = the enemy's. They only kill champions of the other team, so their team is the opposite
    of the victim's. Without a known player (a replay), blue = the blue side (ORDER), as when spectating."""
    players = _players(game)
    vt = players[victim].get("team") if victim is not None else None
    if not vt:
        return None
    me = (game.get("me") or {}).get("index")
    mine = players[me].get("team") if me is not None and me < len(players) else None
    return "red" if vt == (mine or "ORDER") else "blue"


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
        data = {"killer": killer, "killerKind": kk, "victim": victim, "victimKind": vk, "assisters": assist_names}
        pic = picture(k["killerRaw"], kk, _colour(game, k["victim"])) if kk != "champion" else None
        if pic:
            data["killerPicture"] = pic
        out.append({"id": f"kill-{k['id']}", "t": k["t"], "type": typ, "label": label, "data": data})
    return out


@analyzer
def multikills(game, cfg):
    """Multikills as the game itself counts them (it knows its own time limits, e.g. the longer one for a penta): it sends
    a "Multikill" event with KillStreak 2, then 3, ... as a chain grows. One marker per chain, from its first kill to
    its last."""
    idx = _alias_index(game)
    me = (game.get("me") or {}).get("index")
    kills_of = {}
    for k in champion_kills(game):
        if k["killer"] is not None:
            kills_of.setdefault(k["killer"], []).append(k)

    chains = {}     # killer -> [(time of the chain's latest Multikill event, its streak)]
    events = [e for e in game.get("events", []) if e.get("EventName") == "Multikill"]
    for e in sorted(events, key=lambda e: float(e.get("EventTime", 0))):
        i, n, t = idx.get(norm(e.get("KillerName"))), int(e.get("KillStreak") or 0), float(e.get("EventTime", 0))
        if i is None or n < 2:
            continue
        mine = chains.setdefault(i, [])
        if mine and (n > mine[-1][1] or (n == mine[-1][1] >= 5 and t - mine[-1][0] <= 30)):   # the same chain goes on
            mine[-1] = (t, n)
        else:
            mine.append((t, n))

    out = []
    for i, found in chains.items():
        for t, n in found:
            chain = [k for k in kills_of.get(i, []) if k["t"] <= t + 0.5][-n:]    # the n kills that made it
            if not chain:
                continue
            who = _players(game)[i]["champion"]
            out.append({
                "id": f"multi-{i}-{chain[0]['id']}",
                "t": chain[0]["t"], "tEnd": chain[-1]["t"], "tier": n,
                "type": "multikill" if me is not None and i == me else "multikill_other",
                "label": f"{who}: {TIER_NAMES[min(n, 5)]}{'+' if n > 5 else ''}",
                "data": {
                    "kills": n, "killer": who, "killerKind": "champion",
                    "victims": [_who(game, c["victim"], c["victimRaw"])[0] for c in chain],
                    "killTimes": [round(c["t"], 1) for c in chain],
                },
            })
    return out
