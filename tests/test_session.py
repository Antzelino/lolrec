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
from common import PROJ, Ending, fresh_project
fresh_project()

T0 = time.time()        # game time 0 (set again below, once the recorder is ready: see there)
SPEED = 2.5              # the events below come this much faster than written
# 'Continue' is clicked 0.8 s after the recorder was shown GameEnd (at 14 / SPEED): the game's API goes away then
END = Ending(click=0.8)

def names(n, champ, team):
    return {"riotIdGameName": n, "summonerName": f"{n}#EUW", "riotId": f"{n}#EUW", "championName": champ,
            "team": team, "isBot": False, "level": 18, "position": "NONE",
            "scores": {"kills": 0, "deaths": 0, "assists": 0, "creepScore": 0, "wardScore": 0},   # a scoreboard that lags behind
            "items": [{"displayName": "Infinity Edge"}], "summonerSpells": {"summonerSpellOne": {"displayName": "Flash"}, "summonerSpellTwo": {"displayName": "Heal"}}}

PLAYERS = [names("Tester", "Kai'Sa", "ORDER"), names("Ally1", "Ornn", "ORDER"), names("Ally2", "Lulu", "ORDER")] + \
          [names(f"En{i}", c, "CHAOS") for i, c in zip(range(1, 6), ["Ahri", "Zed", "Lux", "Ashe", "Brand"])]

def ev(i, t, name, **kw):
    return {"EventID": i, "EventName": name, "EventTime": round(t / SPEED, 2), **kw}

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
        if END.closed():
            self.send_response(503); self.end_headers(); return
        if self.path.endswith("/gamestats"):
            body = {"gameMode": "ARAM", "gameTime": gt, "mapName": "Map12", "mapNumber": 12}
        elif self.path.endswith("/eventdata"):
            body = {"Events": [e for e in EVENTS if e["EventTime"] <= gt]}
            END.shown(body["Events"])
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
import lolrec.status as status
saving = []      # when the recorder began saving the game (it stops right after "Continue", or - if it missed that - after 20 s)
status.subscribe(lambda kind, data: saving.append(time.time()) if kind == "state" and status.snapshot()["state"] == "saving" else None)
cap = Capture(cfg, PROJ / "games" / ".recording" / "t1"); cap.start()
assert cap.wait_for_picture(90), "the recorder produced no picture"
# The game is a second old when the recorder joins it: the video begins 1 s after game second 0 (an offset of -1 s).
# Its clock starts only now: how long the recorder took to get going (seconds, on a busy PC) must not decide how much
# of the game is left to record.
T0 = time.time() - (time.monotonic() - cap.rec_start) - 1.0     # (1 s before the video's first picture)
S.Session(cfg, lc, cap).run(stats)
assert END.shown_at and saving, "the recorder was never shown the end of the game"
# stops right after Continue: not early, and not after waiting out the 20 s (contact lost) or 60 s (end screen)
print(f"the game closed {END.closes_at - END.shown_at:.1f} s after the end was shown; the recorder began saving {saving[0] - END.closes_at:+.1f} s later")
assert END.closes_at - 0.5 <= saving[0] <= END.closes_at + 12, saving[0] - END.closes_at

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
assert g["video"]["file"] == g["id"] + ".mp4" and (PROJ / "games" / g["video"]["file"]).is_file(), g["video"]
assert g["video"]["duration"] > END.closes_at - wall_start - 0.7, (g["video"], END.closes_at - wall_start)
assert not (PROJ / "games" / ".recording" / "t1").exists(), "the recorder's working folder is cleaned up"
assert g["result"] == "Win", g["result"]
mine = g["players"][g["me"]["index"]]["scores"]
assert (mine["kills"], mine["deaths"], mine["assists"]) == (5, 1, 1), mine
print("SESSION TEST OK")
