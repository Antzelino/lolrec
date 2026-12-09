"""Human-readable names for things that can kill you that are not players (monsters, turrets, minions)."""
from __future__ import annotations

import re

# Live Client API names look like "SRU_Red.8.1" or "sru_dragon_fire.6.1" (type + spawn numbers).
MONSTERS = {
    "sru_blue": "Blue Sentinel", "sru_red": "Red Brambleback", "sru_gromp": "Gromp",
    "sru_murkwolf": "Greater Murk Wolf", "sru_murkwolfmini": "Murk Wolf",
    "sru_razorbeak": "Crimson Raptor", "sru_razorbeakmini": "Raptor",
    "sru_krug": "Ancient Krug", "sru_krugmini": "Krug", "sru_krugminimini": "Krug",
    "sru_crab": "Rift Scuttler", "sru_baron": "Baron Nashor", "sru_riftherald": "Rift Herald",
    "sru_horde": "Void Grub", "sru_atakhan": "Atakhan",
    "sru_dragon_fire": "Infernal Drake", "sru_dragon_water": "Ocean Drake", "sru_dragon_earth": "Mountain Drake",
    "sru_dragon_air": "Cloud Drake", "sru_dragon_hextech": "Hextech Drake", "sru_dragon_chemtech": "Chemtech Drake",
    "sru_dragon_elder": "Elder Dragon", "sru_dragon": "Dragon",
    "sru_plant_health": "Honeyfruit", "sru_plant_vision": "Scryer's Bloom", "sru_plant_satchel": "Blast Cone",
}

# Game modes: the Live Client API's gameStats.gameMode is an internal code ("KIWI" = ARAM Mayhem). Riot's official list
# (static.developer.riotgames.com/docs/lol/gameModes.json) lags behind new modes, so newer codes are added by hand below it.
# Unknown codes are shown as they are; to add one, add a line here. Saved games keep the raw code.
GAME_MODES = {
    # from Riot's gameModes.json
    "CLASSIC": "Classic", "ODIN": "Dominion", "ARAM": "ARAM", "TUTORIAL": "Tutorial", "URF": "URF",
    "DOOMBOTSTEEMO": "Doom Bots", "ONEFORALL": "One for All", "ASCENSION": "Ascension", "FIRSTBLOOD": "Snowdown Showdown",
    "KINGPORO": "Legend of the Poro King", "SIEGE": "Nexus Siege", "ASSASSINATE": "Blood Hunt Assassin",
    "ARSR": "All Random Summoner's Rift", "DARKSTAR": "Dark Star: Singularity", "STARGUARDIAN": "Star Guardian Invasion",
    "PROJECT": "PROJECT: Hunters", "GAMEMODEX": "Nexus Blitz", "ODYSSEY": "Odyssey: Extraction", "NEXUSBLITZ": "Nexus Blitz",
    "ULTBOOK": "Ultimate Spellbook", "SWIFTPLAY": "Swiftplay", "BRAWL": "Brawl",
    # newer code names, not (yet) in Riot's list
    "KIWI": "ARAM Mayhem", "CHERRY": "Arena", "STRAWBERRY": "Swarm", "PRACTICETOOL": "Practice Tool",
}


def game_mode_name(code) -> str | None:
    """'KIWI' -> 'ARAM Mayhem'; unknown codes come back unchanged, None stays None."""
    if not code:
        return code
    return GAME_MODES.get(str(code).strip().upper(), code)


_SUFFIX = re.compile(r"(\.\d+)+$")
_PREFIX = re.compile(r"^(sru|srx|ha|ap|cherry)_", re.IGNORECASE)

# kinds that read better with an article in a sentence ("Killed by a turret")
ARTICLE_KINDS = {"turret": "a", "minion": "a", "inhibitor": "an"}


def describe(raw: str):
    """(name, kind) for a killer/victim name that is not a known player. kind: monster|turret|minion|inhibitor|other"""
    raw = (raw or "").strip()
    if not raw:
        return "Something", "other"
    base = _SUFFIX.sub("", raw).rstrip("0123456789")  # the game sometimes appends a number: SRU_Baron12
    key = base.lower()
    if key in MONSTERS:
        return MONSTERS[key], "monster"
    if key.startswith("sru_dragon"):
        return "Dragon", "monster"
    if "turret" in key:
        return "Turret", "turret"
    if key.startswith("barracks") or "inhib" in key:
        return "Inhibitor", "inhibitor"
    if "minion" in key:
        if "siege" in key:
            return "Cannon minion", "minion"
        if "super" in key:
            return "Super minion", "minion"
        if "ranged" in key or "caster" in key:
            return "Caster minion", "minion"
        if "melee" in key:
            return "Melee minion", "minion"
        return "Minion", "minion"
    # unknown: make the raw id at least readable, e.g. "SRU_Plant_Foo" -> "Plant Foo"
    words = re.sub(r"([a-z])([A-Z])", r"\1 \2", _PREFIX.sub("", base)).replace("_", " ").split()
    pretty = " ".join(w[:1].upper() + w[1:] for w in words) or "Something"
    return pretty, "monster" if key.startswith("sru_") else "other"


def prose(name: str, kind: str) -> str:
    """How to write the name in a sentence: 'a turret', 'an inhibitor', 'Red Brambleback', 'Zed'."""
    art = ARTICLE_KINDS.get(kind)
    return f"{art} {name.lower()}" if art else name
