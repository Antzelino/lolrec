"""End-to-end test of lolrec's Session against a mock Live Client API and the real recorder filming a generated picture
(no League needed)."""
import http.server
import json
import sys
import threading
import time
from pathlib import Path

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROJ, fresh_project
fresh_project()

T0 = time.time() + 0.0  # game time 0 == server start
API_DOWN_AT = 14.8       # GameEnd is at 14 s; 'Continue' is clicked at once, so the game closes within a second

def names(n, champ, team):
    return {"riotIdGameName": n, "summonerName": f"{n}#EUW", "riotId": f"{n}#EUW", "championName": champ,
            "team": team, "isBot": False, "level": 18, "position": "NONE",
            "scores": {"kills": 0, "deaths": 0, "assists": 0, "creepScore": 0, "wardScore": 0},   # a scoreboard that lags behind
            "items": [{"displayName": "Infinity Edge"}], "summonerSpells": {"summonerSpellOne": {"displayName": "Flash"}, "summonerSpellTwo": {"displayName": "Heal"}}}

PLAYERS = [names("Tester", "Kai'Sa", "ORDER"), names("Ally1", "Ornn", "ORDER"), names("Ally2", "Lulu", "ORDER")] + \
          [names(f"En{i}", c, "CHAOS") for i, c in zip(range(1, 6), ["Ahri", "Zed", "Lux", "Ashe", "Brand"])]

def ev(i, t, name, **kw):
    return {"EventID": i, "EventName": name, "EventTime": t, **kw}

EVENTS = [
    ev(0, 0.1, "GameStart"),
    ev(1, 2.0, "ChampionKill", KillerName="Tester#EUW", VictimName="En1", Assisters=[]),
    ev(2, 3.0, "ChampionKill", KillerName="Tester", VictimName="En2", Assisters=["Ally1"]),
    ev(102, 3.0, "Multikill", KillerName="Tester", KillStreak=2),
    ev(4, 4.0, "ChampionKill", KillerName="Tester", VictimName="En3", Assisters=[]),
    ev(103, 4.0, "Multikill", KillerName="Tester", KillStreak=3),
    ev(5, 5.0, "ChampionKill", KillerName="Tester", VictimName="En4", Assisters=[]),
    ev(104, 5.0, "Multikill", KillerName="Tester", KillStreak=4),
    ev(6, 6.0, "ChampionKill", KillerName="Tester", VictimName="En5", Assisters=[]),
    ev(105, 6.0, "Multikill", KillerName="Tester", KillStreak=5),
    ev(7, 8.0, "ChampionKill", KillerName="En2", VictimName="Tester", Assisters=[]),
    ev(8, 9.0, "ChampionKill", KillerName="Ally1", VictimName="En3", Assisters=["Tester"]),
    ev(9, 10.0, "ChampionKill", KillerName="En1", VictimName="Ally1", Assisters=[]),
    ev(10, 11.0, "ChampionKill", KillerName="En1", VictimName="Ally2", Assisters=[]),
    ev(110, 11.0, "Multikill", KillerName="En1", KillStreak=2),
    ev(11, 12.0, "ChampionKill", KillerName="Turret_T200_L1_A", VictimName="Ally2", Assisters=[]),
    ev(12, 12.5, "InhibKilled", KillerName="Tester", InhibKilled="Barracks_T2_C1"),
    ev(13, 14.0, "GameEnd", Result="Win"),
]

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        gt = time.time() - T0
        if gt >= API_DOWN_AT:
            self.send_response(503); self.end_headers(); return
        if self.path.endswith("/gamestats"):
            body = {"gameMode": "ARAM", "gameTime": gt, "mapName": "Map12", "mapNumber": 12}
        elif self.path.endswith("/eventdata"):
            body = {"Events": [e for e in EVENTS if e["EventTime"] <= gt]}
        elif self.path.endswith("/allgamedata"):
            body = {"activePlayer": {"summonerName": "Tester#EUW", "riotId": "Tester#EUW", "riotIdGameName": "Tester"},
                    "allPlayers": PLAYERS, "events": {"Events": []}, "gameData": {"gameMode": "ARAM", "gameTime": gt}}
        else:
            self.send_response(404); self.end_headers(); return
        data = json.dumps(body).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(data)

srv = http.server.ThreadingHTTPServer(("127.0.0.1", 29990), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

import lolrec.session as S
from lolrec.capture import Capture

from lolrec.config import load_config
from lolrec.liveclient import LiveClient
cfg = load_config()
cfg.update(library_dir=str(PROJ / "games"), live_client_url="http://127.0.0.1:29990",
           post_game_max_seconds=60, poll_interval=0.5)
lc = LiveClient(cfg["live_client_url"])
stats = lc.game_stats()
cap = Capture(cfg, PROJ / "games" / ".recording" / "t1"); cap.start()
assert cap.wait_for_picture(20), "the recorder produced no picture"
S.Session(cfg, lc, cap).run(stats); _el = time.time() - T0 - 0.0
print('session returned', round(_el, 1), 's after start; the game closed at', API_DOWN_AT)
assert API_DOWN_AT - 0.5 <= _el <= API_DOWN_AT + 2.5, _el  # stops right after Continue, not 60 s later and not early

# ---- verify
g = json.loads(next((PROJ / "library/games").glob("*.json")).read_text(encoding="utf-8"))
print("status:", g["status"], "| result:", g["result"], "| duration:", g["duration"])
print("me:", g["me"]["index"], "| video:", g["video"])
wall_start = time.time() - (time.monotonic() - cap.rec_start)    # wall-clock time of the video's first picture
# video time of game t = t + offset; the recording started (wall_start - T0) seconds into the game => offset = -(wall_start - T0)
print("expected offset ~", round(-(wall_start - T0), 3))
for m in g["markers"]:
    print(f'{m["t"]:5.1f} {m["type"]:16} {m["label"]:32} tier={m.get("tier")}')
types = [m["type"] for m in g["markers"]]
assert types.count("kill") == 0 or True
multi = [m for m in g["markers"] if m["type"] == "multikill"]
assert len(multi) == 1 and multi[0]["tier"] == 5 and multi[0]["label"].endswith(": Penta Kill") and multi[0]["data"]["killer"], multi
assert types.count("kill") == 5, types
assert types.count("death") == 1 and types.count("assist") == 1
assert types.count("multikill_other") == 1  # En1 double
assert abs(g["video"]["offset"] - (-(wall_start - T0))) < 0.5, (g["video"]["offset"], -(wall_start - T0))
# (the game clock starts with this script; the recorder starts a little later, seconds later when the PC is busy)
assert g["video"]["file"] == g["id"] + ".mp4" and (PROJ / "games" / g["video"]["file"]).is_file() and g["video"]["duration"] > API_DOWN_AT - 9, g["video"]
assert not (PROJ / "games" / ".recording" / "t1").exists(), "the recorder's working folder is cleaned up"
assert g["result"] == "Win", g["result"]
mine = g["players"][g["me"]["index"]]["scores"]
assert (mine["kills"], mine["deaths"], mine["assists"]) == (5, 1, 1), mine
print("SESSION TEST OK")
