"""Two things that need no game and no browser:
- multikills are the ones the game itself reports (its "Multikill" events), not worked out from kill times;
- config.json holds only what differs from the defaults, so better defaults reach people who did not choose otherwise."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROJ, fresh_project

fresh_project()
from lolrec import analyzers, config           # noqa: E402

res = []


def ok(c, m):
    res.append(bool(c))
    print(("PASS " if c else "FAIL ") + m, flush=True)


# ---------------------------------------------------------------- multikills
players = [{"champion": c, "aliases": [c.lower()]} for c in ("Ashe", "Zed", "Lux", "Brand", "Ahri", "Garen")]
events = []


def add(name, t, **kw):
    events.append({"EventID": len(events), "EventName": name, "EventTime": t, **kw})


def kill(t, killer, victim, streak=0):
    add("ChampionKill", t, KillerName=killer, VictimName=victim, Assisters=[])
    if streak:
        add("Multikill", t, KillerName=killer, KillStreak=streak)


# a penta whose last kill comes 25 s after the fourth: the game counts it, a fixed 10 s rule would not
for n, (t, victim) in enumerate([(10, "Zed"), (18, "Lux"), (26, "Brand"), (34, "Ahri"), (59, "Garen")], start=1):
    kill(t, "Ashe", victim, n if n > 1 else 0)
kill(100, "Ashe", "Zed"); kill(104, "Ashe", "Lux", 2)              # two double kills of their own
kill(200, "Ashe", "Zed"); kill(203, "Ashe", "Lux", 2)
kill(300, "Zed", "Ashe"); kill(305, "Zed", "Lux")                  # quick, but the game reports no multikill
marks = analyzers.multikills({"players": players, "me": {"index": 0}, "events": events}, {})
got = [(m["type"], m["tier"], m["t"], m["tEnd"]) for m in marks]
ok(got == [("multikill", 5, 10, 59), ("multikill", 2, 100, 104), ("multikill", 2, 200, 203)], f"one marker per chain, as the game counts it: {got}")
ok(marks[0]["label"] == "Ashe: Penta Kill" and marks[0]["data"]["victims"] == ["Zed", "Lux", "Brand", "Ahri", "Garen"],
   f"with its victims: {marks[0]['data']['victims']}")

# ---------------------------------------------------------------- config.json
path = config.CONFIG_PATH
read = lambda: json.loads(path.read_text(encoding="utf-8"))
path.unlink()
cfg = config.load_config()
ok(read() == {"library_dir": config.DEFAULTS["library_dir"], "config_version": config.CONFIG_VERSION},
   f"a new config.json says only where the games go: {read()}")
ok(cfg["video_fps"] == 30 and cfg["clips_follow"], "everything else comes from the defaults")

# an earlier version's file, with everything spelled out and one own choice
lib = str(PROJ / "games")
old = {**config.DEFAULTS, "config_version": 5, "library_dir": lib, "clips_dir": lib + "\\clips", "multikill_window": 10.0,
       "clip_before_seconds": 6, "viewer": {"host": "127.0.0.1", "port": 9000, "open_browser": True}}
path.write_text(json.dumps(old), encoding="utf-8")
cfg = config.load_config()
ok(read() == {"config_version": config.CONFIG_VERSION, "library_dir": lib, "clip_before_seconds": 6, "viewer": {"port": 9000}},
   f"an older file is cut down to your own choices: {read()}")
ok(cfg["clip_before_seconds"] == 6 and cfg["viewer"] == {"host": "127.0.0.1", "port": 9000, "open_browser": True}, "and means the same as before")

config.update_config({"clip_before_seconds": 4.0, "seek_lead_seconds": 3, "max_games": 5, "clips_dir": lib + "/clips/"})
ok(read() == {"config_version": config.CONFIG_VERSION, "library_dir": lib, "max_games": 5, "viewer": {"port": 9000}},
   f"saving a default value removes the setting instead of fixing it: {read()}")
config.update_config({"max_games": 0, "library_dir": str(PROJ / "elsewhere")})
ok("max_games" not in read() and config.load_config()["clips_dir"] == str(PROJ / "elsewhere" / "clips"), "the clips folder follows the games folder")
config.update_config({"clips_dir": str(PROJ / "my clips")})
config.update_config({"library_dir": lib})
ok(config.load_config()["clips_dir"] == str(PROJ / "my clips"), "a clips folder of your own stays put")

print(f"{res.count(True)} passed, {res.count(False)} failed")
raise SystemExit(1 if False in res else 0)
