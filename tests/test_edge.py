import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, WORK, PROJ, SHOTS, BASE, ffmpeg, fresh_project
FFMPEG = ffmpeg()
import http.server, json, threading, time
if not PROJ.exists():
    fresh_project()
sys.path.insert(0, str(PROJ))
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
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 29992), H); threading.Thread(target=srv.serve_forever, daemon=True).start()

made = []; starts = []
class FakeObs:
    def __init__(self, **kw): pass
    def start(self): starts.append(1); return time.monotonic()
    def stop(self):
        f = WORK / f"edge_{len(made)}.mkv"; f.write_bytes(b"x" * 1000); made.append(f); return str(f)
    def close(self): pass
W.ObsController = FakeObs
cfg = load_config(); cfg["live_client_url"] = "http://127.0.0.1:29992"
lc = LiveClient(cfg["live_client_url"]); w = W.Watcher(use_obs=True)
def ok(c, m): print(("PASS " if c else "FAIL ") + m); assert c, m

MODE["replay"] = True
ok(w._record_one(cfg, lc, {"gameMode": "ARAM", "gameTime": 5}, False) is None and not made[-1].exists(), "a replay is not kept (OBS recording stopped and file removed)")
MODE["replay"] = False
# every game mode is recorded - even if an old config.json still lists record_modes (no longer a setting)
class FakeSession:
    def __init__(self, *a): self.stats = None
    def run(self, stats): self.stats = stats
real_session, W.Session = W.Session, FakeSession
r = w._record_one(dict(cfg, record_modes=["ARAM"]), lc, {"gameMode": "CLASSIC", "gameTime": 5}, False)
W.Session = real_session
ok(isinstance(r, FakeSession) and r.stats["gameMode"] == "CLASSIC" and len(starts) == 2, "any game mode is recorded (an old record_modes list is ignored)")
proc.available = lambda: True; proc.game_running = lambda: False
cfg3 = dict(cfg, loading_timeout_seconds=30)
dead = LiveClient("http://127.0.0.1:29993")
t = time.time(); r = w._record_one(cfg3, dead, None, True)
ok(r is None and not made[-1].exists() and time.time() - t < 12, f"process vanished before the game started -> discarded after {time.time()-t:.1f}s")
ok(len(starts) == 3, "each of the three cases started an OBS recording")
print("EDGE TESTS OK")
