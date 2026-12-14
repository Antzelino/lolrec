import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import http.server, json, subprocess
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lolrec.names import GAME_PICTURES
from pathlib import Path
D = Path(__file__).resolve().parent / ".work" / "ddmock"; D.mkdir(parents=True, exist_ok=True)
CH = {"KaiSa": "Kai'Sa", "Zed": "Zed", "Ahri": "Ahri", "Ornn": "Ornn", "Lulu": "Lulu", "Lux": "Lux", "Ashe": "Ashe"}  # no Brand on purpose
png = D / "x.png"
if not png.exists():
    subprocess.run([__import__("common").ffmpeg(),"-y","-loglevel","error","-f","lavfi","-i","testsrc2=size=120x120:rate=1","-frames:v","1",str(png)],check=True)
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def do_GET(self):
        if self.path == "/api/versions.json": b, t = json.dumps(["99.9.1"]).encode(), "application/json"
        elif self.path == "/cdn/99.9.1/data/en_US/champion.json": b, t = json.dumps({"data": {k: {"id": k, "name": v} for k, v in CH.items()}}).encode(), "application/json"
        elif self.path.startswith("/cdn/99.9.1/img/champion/") and self.path.split("/")[-1][:-4] in CH: b, t = png.read_bytes(), "image/png"
        # Community Dragon: the game's pictures that lolrec asks for (names.GAME_PICTURES; that they exist on the real site
        # is checked by hand: py tests/check_cdragon.py)
        elif self.path.startswith("/cdragon/") and self.path[len("/cdragon/"):] in GAME_PICTURES.values(): b, t = png.read_bytes(), "image/png"
        else: self.send_response(404); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Type", t); self.end_headers(); self.wfile.write(b)
http.server.ThreadingHTTPServer(("127.0.0.1", 29992), H).serve_forever()
