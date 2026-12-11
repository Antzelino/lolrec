import shutil, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROJ, fresh_project
import http.server, json, threading, time
fresh_project()
import lolrec.watcher as W, lolrec.proc as proc
from lolrec.config import load_config
from lolrec.liveclient import LiveClient

MODE = {"mode": "ARAM", "replay": False}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path == "/replay/playback" and not MODE["replay"]:
            self.send_response(404); self.end_headers(); return
        body = {"gameMode": MODE["mode"], "gameTime": 5.0} if "gamestats" in self.path else {}
        d = json.dumps(body).encode(); self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(d)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 29994), H); threading.Thread(target=srv.serve_forever, daemon=True).start()

made = []; starts = []
class FakeCapture:
    """Stands in for the recorder: 'records' a file, remembers whether it was kept or discarded."""
    def __init__(self, cfg, workdir, **kw):
        self.dir = Path(workdir); self.file = None; self.problem = None; self.audio_problem = None; self.discarded = False
    @property
    def rec_start(self): return self._t0
    def start(self): starts.append(1); self._t0 = time.monotonic()
    def trouble(self, s): return None
    def describe(self): return "(a stand-in recorder)"
    def watch(self): pass
    def abort(self): pass
    def stop(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        self.file = self.dir / "video.mp4"; self.file.write_bytes(b"x" * 1000); made.append(self); return self.file
    def discard(self):
        self.discarded = True; shutil.rmtree(self.dir, ignore_errors=True)
W.Capture = FakeCapture
cfg = load_config(); cfg["live_client_url"] = "http://127.0.0.1:29994"
lc = LiveClient(cfg["live_client_url"]); w = W.Watcher()
def ok(c, m): print(("PASS " if c else "FAIL ") + m); assert c, m

MODE["replay"] = True
caps = []
_orig = W.Capture
W.Capture = lambda *a, **k: caps.append(_orig(*a, **k)) or caps[-1]
ok(w._record_one(cfg, lc, {"gameMode": "ARAM", "gameTime": 5}, False) is None and caps[-1].discarded, "a replay is not kept (the recording is thrown away)")
MODE["replay"] = False
# the usual way to know: League started the game with a replay file (the answer above needs a League setting that is off)
real_check, proc.watching_replay = proc.watching_replay, lambda: True
n = len(starts)
ok(w._record_one(cfg, lc, None, True) is None and len(starts) == n, "a replay file on the game's command line: nothing is filmed")
proc.watching_replay = real_check
# every game mode is recorded - even if an old config.json still lists record_modes (no longer a setting)
class FakeSession:
    def __init__(self, *a, **k): self.stats = None
    def run(self, stats): self.stats = stats
real_session, W.Session = W.Session, FakeSession
r = w._record_one(dict(cfg, record_modes=["ARAM"]), lc, {"gameMode": "CLASSIC", "gameTime": 5}, False)
W.Session = real_session
ok(isinstance(r, FakeSession) and r.stats["gameMode"] == "CLASSIC" and len(starts) == 2, "any game mode is recorded (an old record_modes list is ignored)")
proc.available = lambda: True; proc.game_running = lambda: False
cfg3 = dict(cfg, loading_timeout_seconds=30)
dead = LiveClient("http://127.0.0.1:29993")
t = time.time(); r = w._record_one(cfg3, dead, None, True)
ok(r is None and caps[-1].discarded and time.time() - t < 25, f"process vanished before the game started -> discarded after {time.time()-t:.1f}s")
ok(len(starts) == 3, "each of the three cases started a recording")
# quitting lolrec in the middle of a game: the recorder stops quickly and saves the game as far as it got
import threading
stop = threading.Event()
w2 = W.Watcher(stop=stop)
sessions = []
class Watched(W.Session):      # (to quit only once the game is really being logged)
    def __init__(self, *a, **k):
        super().__init__(*a, **k); sessions.append(self)
W.Session = Watched
res = {}
th = threading.Thread(target=lambda: res.setdefault("s", w2._record_one(cfg, lc, {"gameMode": "ARAM", "gameTime": 5}, False)))
th.start()
t = time.time()
while not (sessions and len(sessions[0].samples) >= 2) and time.time() - t < 60:
    time.sleep(0.05)
t = time.time(); stop.set(); th.join(15)
s = res.get("s")
saved = json.loads((PROJ / "library/games" / f"{s.id}.json").read_text(encoding="utf-8")) if s and s.id else {}
ok(not th.is_alive() and time.time() - t < 12 and saved.get("status") == "complete" and saved.get("video"),
   f"quit during a game: stopped in {time.time() - t:.1f} s, game saved with its video")
print("EDGE TESTS OK")
