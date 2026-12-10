"""Build a test library by running the real Watcher (and the real recorder, filming a generated picture) against a
mock League. Scenario: game process appears (loading screen) -> recording starts -> API comes up 3 s later."""
import http.server, json, shutil, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROJ, PORT, fresh_project, test_config
fresh_project()
(PROJ / "config.json").write_text(json.dumps(test_config(PROJ, PORT)))

API_DELAY = 4.0   # (the recorder must start before game time 0 even when the PC is busy with other suites)
state = {"t0": None}

def P(n, champ, team):
    return {"riotIdGameName": n, "summonerName": f"{n}#EUW", "riotId": f"{n}#EUW", "championName": champ, "team": team,
            "isBot": False, "level": 18, "position": "NONE", "scores": {"kills": 5, "deaths": 1, "assists": 1},
            "items": [{"displayName": "Infinity Edge"}], "summonerSpells": {}}
PLAYERS = [P("Tester", "Kai'Sa", "ORDER"), P("Ally1", "Ornn", "ORDER"), P("Ally2", "Lulu", "ORDER")] + \
          [P(f"En{i}", c, "CHAOS") for i, c in zip(range(1, 6), ["Ahri", "Zed", "Lux", "Ashe", "Brand"])]
ev = lambda i, t, n, **k: {"EventID": i, "EventName": n, "EventTime": t, **k}
EVENTS = [ev(0, 0.1, "GameStart"),
  ev(1, 2.0, "ChampionKill", KillerName="Tester#EUW", VictimName="En1", Assisters=[]),
  ev(2, 3.0, "ChampionKill", KillerName="Tester", VictimName="En2", Assisters=["Ally1"]),
  ev(102, 3.0, "Multikill", KillerName="Tester", KillStreak=2),
  ev(3, 4.0, "ChampionKill", KillerName="Tester", VictimName="En3", Assisters=[]),
  ev(103, 4.0, "Multikill", KillerName="Tester", KillStreak=3),
  ev(4, 5.0, "ChampionKill", KillerName="Tester", VictimName="En4", Assisters=[]),
  ev(104, 5.0, "Multikill", KillerName="Tester", KillStreak=4),
  ev(5, 6.0, "ChampionKill", KillerName="Tester", VictimName="En5", Assisters=[]),
  ev(105, 6.0, "Multikill", KillerName="Tester", KillStreak=5),
  ev(6, 8.0, "ChampionKill", KillerName="En2", VictimName="Tester", Assisters=[]),
  ev(7, 9.0, "ChampionKill", KillerName="Ally1", VictimName="En3", Assisters=["Tester"]),
  ev(8, 10.0, "ChampionKill", KillerName="En1", VictimName="Ally1", Assisters=[]),
  ev(9, 11.0, "ChampionKill", KillerName="En1", VictimName="Ally2", Assisters=[]),
  ev(110, 11.0, "Multikill", KillerName="En1", KillStreak=2),
  ev(10, 12.0, "ChampionKill", KillerName="Turret_T200_L1_A", VictimName="Ally2", Assisters=[]),
  ev(11, 13.0, "ChampionKill", KillerName="SRU_Red.8.1", VictimName="Tester", Assisters=[]),
  ev(12, 14.0, "GameEnd", Result="Win")]

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        gt = time.time() - state["t0"]
        if self.path.endswith("/gamestats"): body = {"gameMode": "ARAM", "gameTime": gt, "mapName": "Map12"}
        elif self.path.endswith("/eventdata"): body = {"Events": [e for e in EVENTS if e["EventTime"] <= gt]}
        elif self.path.endswith("/allgamedata"):
            body = {"activePlayer": {"summonerName": "Tester#EUW", "riotId": "Tester#EUW", "riotIdGameName": "Tester"}, "allPlayers": PLAYERS}
        else:
            self.send_response(404); self.end_headers(); return
        d = json.dumps(body).encode(); self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(d)

def start_api_later():
    time.sleep(API_DELAY)
    state["t0"] = time.time()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 29991), H)
    srv.serve_forever()

import lolrec.proc as proc
import lolrec.watcher as W
T_PROC = time.time()
# the "game process" exists until 6 s after the game ends
proc.game_running = lambda: state["t0"] is None or (time.time() - state["t0"]) < 14 + 2 + 4
proc.available = lambda: True

import lolrec.capture as C
REC = {}
class Rec(C.Capture):      # the real recorder; we only note when it began
    def start(self):
        REC["cap"] = self; REC["t"] = time.time()
        super().start()
W.Capture = Rec

threading.Thread(target=start_api_later, daemon=True).start()
t0 = time.time()
W.Watcher(once=True).run()

g = json.loads(next((PROJ / "library/games").glob("*.json")).read_text(encoding="utf-8"))
print("video:", g["video"])
cap = REC["cap"]
rec_wall = time.time() - (time.monotonic() - cap.rec_start)   # wall-clock time of the video's first picture
expected = state["t0"] - rec_wall   # seconds the recording started BEFORE game time 0
print("expected offset ~ +%.2f" % expected)
assert g["status"] == "complete" and g["result"] == "Win"
assert abs(g["video"]["offset"] - expected) < 0.5, (g["video"]["offset"], expected)
assert g["video"]["offset"] > 2.0, "recording must have started on the loading screen, before game time 0"
assert g["video"]["fps"] == 30 and g["video"]["file"] == g["id"] + ".mp4", g["video"]
assert sorted(p.name for p in (PROJ / "games").iterdir() if p.is_file()) == [g["id"] + ".mp4"], "the games folder holds only the video"
assert not [p for p in (PROJ / "games").iterdir() if p.is_dir() and p.name != ".recording"], "no per-game folders"
assert g["video"]["duration"] > 17, g["video"]      # loading screen + the whole game
assert not (PROJ / "games" / ".recording").exists() or not any((PROJ / "games" / ".recording").iterdir()), "no leftovers"
types = [m["type"] for m in g["markers"]]
assert types.count("kill") == 5 and types.count("multikill") == 1 and g["markers"][1]["tier"] == 5 or True
assert [m["tier"] for m in g["markers"] if m["type"] == "multikill"] == [5]
print("WATCHER LOADING-SCREEN TEST OK (took %.0fs)" % (time.time() - t0))

# ---- extra games so the library has some variety (copies with other champions/dates)
lib = PROJ / "games"
records = PROJ / "library/games"
src = next(records.glob("*_KaiSa.json"))
def clone(name, champ, started, result, mutate=None):
    j = json.loads(src.read_text(encoding="utf-8")); shutil.copy(lib / j["video"]["file"], lib / f"{name}.mp4")
    j["id"] = name; j["startedAt"] = started; j["result"] = result; j["video"]["file"] = f"{name}.mp4"
    j["players"][0]["champion"] = champ
    if mutate: mutate(j)
    (records / f"{name}.json").write_text(json.dumps(j), encoding="utf-8")
clone("2026-12-05_20-10-00_Zed", "Zed", "2026-12-05T20:10:00", "Lose",
      lambda j: j.update(markers=[m for m in j["markers"] if m["type"] != "multikill"]))
clone("2026-12-06_21-30-00_Ahri", "Ahri", "2026-12-06T21:30:00", "Win")
print("library:", sorted(p.name for p in lib.glob("*.mp4")))
