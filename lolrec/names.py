"""Human-readable names, and the game's own pictures, for things that can kill you that are not players (monsters,
turrets, minions)."""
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

MINION_NAMES = {"siege": "Cannon minion", "super": "Super minion", "ranged": "Caster minion", "melee": "Melee minion"}

# The game's own pictures (its square portraits), by lolrec's name for them -> their place in the game's files, as
# Community Dragon (a fan-run copy of those files) serves them; icons.game_picture downloads and caches them.
# Turrets and minions come in blue (your team's) and red (the enemy's): the game keeps both colours for each one and
# shows them as seen by you. Monsters have one picture.
_C = "game/assets/characters/"
GAME_PICTURES = {
    "turret-blue": _C + "turret/hud/turret_blue_square.png",
    "turret-red": _C + "turret/hud/turret_red_square.png",
    "turret-purple": _C + "ha_ap_chaosturretshrine/hud/turret_purple_square.png",
    **{f"minion-{typ}-{c}": f"{_C}sru_orderminion{typ}/hud/{c}{file}_square.png"
       for typ, file in (("melee", "melee"), ("ranged", "range"), ("siege", "mechcannon"), ("super", "mechmelee"))
       for c in ("blue", "red")},
    **{f"monster-{k[4:]}": _C + v for k, v in {    # sru_baron -> monster-baron
        "sru_blue": "sru_blue/hud/bluesentinel_square.png", "sru_red": "sru_red/hud/brambleback_square.png",
        "sru_gromp": "sru_gromp/hud/gromp_square.png",
        "sru_murkwolf": "sru_murkwolf/hud/greatermurkwolf_square.png", "sru_murkwolfmini": "sru_murkwolfmini/hud/murkwolf_square.png",
        "sru_razorbeak": "sru_razorbeak/hud/razorbeak_square.png", "sru_razorbeakmini": "sru_razorbeakmini/hud/razorbeakmini_square.png",
        "sru_krug": "sru_krug/hud/ancientkrug_square.png", "sru_krugmini": "sru_krugmini/hud/krug_square.png",
        "sru_krugminimini": "sru_krugmini/hud/krug_square.png",
        "sru_crab": "sru_crab/hud/crab_square_0.png", "sru_baron": "sru_baron/hud/baron_square.png",
        "sru_riftherald": "sru_riftherald/hud/sruriftherald_square.png", "sru_horde": "sru_horde/hud/sru_voidgrub_square.png",
        "sru_atakhan": "sru_atakhan/hud/atakhan_v_square_128.png",    # the game's name does not say which of its two forms
        "sru_dragon_fire": "sru_dragon_fire/hud/dragon_square_fire.png", "sru_dragon_water": "sru_dragon_water/hud/dragon_square_water.png",
        "sru_dragon_earth": "sru_dragon_earth/hud/dragon_square_earth.png", "sru_dragon_air": "sru_dragon_air/hud/dragon_air_square.png",
        "sru_dragon_hextech": "sru_dragon_hextech/hud/icons2d/dragon_square_hextech.png",
        "sru_dragon_chemtech": "sru_dragon_chemtech/hud/icons2d/dragon_square_chemtech.png",
        "sru_dragon_elder": "sru_dragon_elder/hud/dragon_square_elder.png", "sru_dragon": "sru_dragon/hud/dragon_square.png",
    }.items()},
}


def picture(raw: str, kind: str, colour):
    """Which of GAME_PICTURES shows this killer, or None (a drawn symbol is shown). colour: 'blue' if it is on your team,
    'red' if on the enemy's, None if unknown (red: what kills you or your teammates is the enemy's).
    The red side's last turret on the ARAM maps (Turret_TChaos_L1_P0...) has its own purple picture, which the game
    shows to both teams (seen in its kill banners, Dec 2026). A minion whose name does not say its type gets the melee
    minion's picture (the game's names for minions, e.g. Minion_T200L1S04N0004, may not)."""
    key = _base(raw).lower()
    colour = colour if colour in ("blue", "red") else "red"
    if kind == "turret":
        return "turret-purple" if re.search(r"tchaos_l\d+_p0(_|$)", (raw or "").lower()) else f"turret-{colour}"
    if kind == "minion":
        return f"minion-{_minion_type(key) or 'melee'}-{colour}"
    if kind == "monster":
        name = "monster-" + key.removeprefix("sru_")
        if key.startswith("sru_dragon") and name not in GAME_PICTURES:
            name = "monster-dragon"
        return name if name in GAME_PICTURES else None
    return None


# kinds that read better with an article in a sentence ("Killed by a turret")
ARTICLE_KINDS = {"turret": "a", "minion": "a", "inhibitor": "an"}


def _base(raw: str) -> str:
    return _SUFFIX.sub("", (raw or "").strip()).rstrip("0123456789")  # the game sometimes appends a number: SRU_Baron12


def _minion_type(key: str):
    for word, typ in (("siege", "siege"), ("super", "super"), ("ranged", "ranged"), ("caster", "ranged"), ("melee", "melee")):
        if word in key:
            return typ
    return None


def describe(raw: str):
    """(name, kind) for a killer/victim name that is not a known player. kind: monster|turret|minion|inhibitor|other"""
    raw = (raw or "").strip()
    if not raw:
        return "Something", "other"
    base = _base(raw)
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
        return MINION_NAMES.get(_minion_type(key), "Minion"), "minion"
    # unknown: make the raw id at least readable, e.g. "SRU_Plant_Foo" -> "Plant Foo"
    words = re.sub(r"([a-z])([A-Z])", r"\1 \2", _PREFIX.sub("", base)).replace("_", " ").split()
    pretty = " ".join(w[:1].upper() + w[1:] for w in words) or "Something"
    return pretty, "monster" if key.startswith("sru_") else "other"


def prose(name: str, kind: str) -> str:
    """How to write the name in a sentence: 'a turret', 'an inhibitor', 'Red Brambleback', 'Zed'."""
    art = ARTICLE_KINDS.get(kind)
    return f"{art} {name.lower()}" if art else name
