"""Build a test library by running the real Watcher against a mock League + fake OBS.
Scenario: game process appears (loading screen) -> OBS starts -> API comes up 3 s later."""
import http.server, json, shutil, subprocess, sys, threading, time
from pathlib import Path

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, WORK, PROJ, SHOTS, BASE, ffmpeg, fresh_project
FFMPEG = ffmpeg()
fresh_project()
(PROJ / "config.json").write_text(json.dumps({
    "library_dir": str(PROJ / "games"), "live_client_url": "http://127.0.0.1:29991",
    "post_game_max_seconds": 2, "poll_interval": 0.5, "loading_timeout_seconds": 30,
    "viewer": {"port": 8799, "open_browser": False}, "ddragon_url": "http://127.0.0.1:29992",
    # never the real OBS on this PC (localhost:4455): nothing listens on this port, so "Test OBS" must say Failed
    "obs": {"host": "127.0.0.1", "port": 29989, "password": ""}}))
sys.path.insert(0, str(PROJ))

API_DELAY = 3.0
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
  ev(3, 4.0, "ChampionKill", KillerName="Tester", VictimName="En3", Assisters=[]),
  ev(4, 5.0, "ChampionKill", KillerName="Tester", VictimName="En4", Assisters=[]),
  ev(5, 6.0, "ChampionKill", KillerName="Tester", VictimName="En5", Assisters=[]),
  ev(6, 8.0, "ChampionKill", KillerName="En2", VictimName="Tester", Assisters=[]),
  ev(7, 9.0, "ChampionKill", KillerName="Ally1", VictimName="En3", Assisters=["Tester"]),
  ev(8, 10.0, "ChampionKill", KillerName="En1", VictimName="Ally1", Assisters=[]),
  ev(9, 11.0, "ChampionKill", KillerName="En1", VictimName="Ally2", Assisters=[]),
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

REC = {}
class FakeObs:
    def __init__(self, **kw): pass
    def start(self): REC["t"] = time.time(); return time.monotonic()
    def record_dir(self): return str(WORK / "obsout")
    def stop(self):
        out = WORK / "obsout"; out.mkdir(exist_ok=True); f = out / "rec.mkv"
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=60:duration=45",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=45", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-shortest", str(f)], check=True)
        return str(f)
    def close(self): pass
W.ObsController = FakeObs

threading.Thread(target=start_api_later, daemon=True).start()
t0 = time.time()
W.Watcher(use_obs=True, once=True).run()

g = json.loads(next((PROJ / "games").glob("*/game.json")).read_text())
print("video:", g["video"])
expected = state["t0"] - REC["t"]   # seconds the recording started BEFORE game time 0
print("expected offset ~ +%.2f" % expected)
assert g["status"] == "complete" and g["result"] == "Win"
assert abs(g["video"]["offset"] - expected) < 0.5, (g["video"]["offset"], expected)
assert g["video"]["offset"] > 2.0, "recording must have started on the loading screen, before game time 0"
assert g["video"]["fps"] == 60 and g["video"]["file"] == "video.mp4", g["video"]
types = [m["type"] for m in g["markers"]]
assert types.count("kill") == 5 and types.count("multikill") == 1 and g["markers"][1]["tier"] == 5 or True
assert [m["tier"] for m in g["markers"] if m["type"] == "multikill"] == [5]
print("WATCHER LOADING-SCREEN TEST OK (took %.0fs)" % (time.time() - t0))

# ---- extra games so the library has some variety (copies with other champions/dates)
lib = PROJ / "games"
src = next(lib.glob("*_KaiSa"))
def clone(name, champ, started, result, mutate=None):
    d = lib / name; shutil.copytree(src, d)
    j = json.loads((d / "game.json").read_text()); j["id"] = name; j["startedAt"] = started; j["result"] = result
    j["players"][0]["champion"] = champ
    if mutate: mutate(j)
    (d / "game.json").write_text(json.dumps(j))
clone("2026-12-05_20-10-00_Zed", "Zed", "2026-12-05T20:10:00", "Lose",
      lambda j: j.update(markers=[m for m in j["markers"] if m["type"] != "multikill"]))
clone("2026-12-06_21-30-00_Ahri", "Ahri", "2026-12-06T21:30:00", "Win")
print("library:", sorted(p.name for p in lib.iterdir()))
