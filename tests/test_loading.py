"""Recording starts on the loading screen: the real Watcher and the real recorder (filming a generated picture) against a
mock League whose game process appears first and whose API only answers a few seconds later. In real time.
(The game is the one in fixture.py, played faster.)"""
import http.server, json, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROJ, PORT, Ending, fresh_project, test_config
from fixture import EVENTS, api_answer

fresh_project()
(PROJ / "config.json").write_text(json.dumps(test_config(PROJ, PORT) | {"live_client_url": "http://127.0.0.1:29991"}))

API_DELAY = 1.0     # the loading screen goes on this long after the first picture was recorded
SPEED = 3.0         # the game's events come this much faster than in the fixture
GAME = [e | {"EventTime": round(e["EventTime"] / SPEED, 2)} for e in EVENTS]
ENDS = GAME[-1]["EventTime"]
state = {"t0": None}
END = Ending(click=1.0)      # the game process closes a second after the recorder was shown the end (see common.Ending)


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = api_answer(self.path, time.time() - state["t0"], GAME)
        if body is None:
            self.send_response(404); self.end_headers(); return
        END.shown(body.get("Events", []))
        d = json.dumps(body).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(d)


def start_api_later():
    # The game's API comes up only once the recorder has its first picture (and a moment after): on a busy PC the recorder
    # can take seconds to get going, and a fixed time would then not be a loading screen any more. A recorder that waited for
    # the API before it started filming would never get a picture before that, and fails the offset below.
    waited = time.time()
    while "cap" not in REC and time.time() - waited < 90:
        time.sleep(0.05)
    if "cap" in REC:
        REC["cap"].wait_for_picture(90)
    time.sleep(API_DELAY)
    state["t0"] = time.time()
    http.server.ThreadingHTTPServer(("127.0.0.1", 29991), H).serve_forever()


import lolrec.proc as proc
import lolrec.watcher as W
# the "game process" exists until the player has clicked Continue on the end screen
proc.game_running = lambda: not END.closed()
proc.available = lambda: True

import lolrec.capture as C
REC = {}


class Rec(C.Capture):      # the real recorder; we only note which one it was
    def start(self):
        REC["cap"] = self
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
assert g["video"]["offset"] > 0.3, "recording must have started on the loading screen, before game time 0"
assert g["video"]["fps"] == 30 and g["video"]["file"] == g["id"] + ".mp4", g["video"]
assert sorted(p.name for p in (PROJ / "games").iterdir() if p.is_file()) == [g["id"] + ".mp4"], "the games folder holds only the video"
assert not [p for p in (PROJ / "games").iterdir() if p.is_dir() and p.name != ".recording"], "no per-game folders"
assert g["video"]["duration"] > expected + ENDS, g["video"]      # loading screen + the whole game
assert not (PROJ / "games" / ".recording").exists() or not any((PROJ / "games" / ".recording").iterdir()), "no leftovers"
types = [m["type"] for m in g["markers"]]
assert types.count("kill") == 5 and types.count("death") == 2 and types.count("assist") == 1, types
assert [m["tier"] for m in g["markers"] if m["type"] == "multikill"] == [5]
print("WATCHER LOADING-SCREEN TEST OK (took %.0fs)" % (time.time() - t0))
