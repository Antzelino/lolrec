"""The lolrec app recording a game: the recorder and the viewer in one process, its status line in the viewer, the
notifications, and that a code change during a game waits until the game is saved. Also the Start with Windows
setting. The recorder films a generated picture here (LOLREC_TEST_CAPTURE=fake, see common.py)."""
import http.server
import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from apphelp import PROJ, app_up, cleanup, desktop, log_text, ok, setup, start, status, touch, wait
from common import BASE, SHOTS
from playwright.sync_api import sync_playwright
import requests

API_PORT = 29995
setup(live_client_url=f"http://127.0.0.1:{API_PORT}", post_game_max_seconds=3, poll_interval=0.5, lost_grace_seconds=6)

# ---- a mock League game: starts when the server starts, ends at 7 s, the game closes at 9 s
GAME = {"t0": None}
ev = lambda i, t, n, **k: {"EventID": i, "EventName": n, "EventTime": t, **k}
EVENTS = [ev(0, 0.1, "GameStart"), ev(1, 2.0, "ChampionKill", KillerName="Tester", VictimName="En1", Assisters=[]),
          ev(2, 7.0, "GameEnd", Result="Win")]
PLAYERS = [{"riotIdGameName": "Tester", "summonerName": "Tester#EUW", "riotId": "Tester#EUW", "championName": "Kai'Sa",
            "team": "ORDER", "scores": {"kills": 1, "deaths": 0, "assists": 0}, "items": [], "summonerSpells": {}},
           {"riotIdGameName": "En1", "summonerName": "En1#EUW", "riotId": "En1#EUW", "championName": "Ahri",
            "team": "CHAOS", "scores": {}, "items": [], "summonerSpells": {}}]


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        gt = time.time() - GAME["t0"]
        if self.path.endswith("/gamestats"):
            body = {"gameMode": "KIWI", "gameTime": gt, "mapName": "Map12"}
        elif self.path.endswith("/eventdata"):
            body = {"Events": [e for e in EVENTS if e["EventTime"] <= gt]}
        elif self.path.endswith("/allgamedata"):
            body = {"activePlayer": {"summonerName": "Tester#EUW", "riotId": "Tester#EUW", "riotIdGameName": "Tester"},
                    "allPlayers": PLAYERS}
        else:
            self.send_response(404); self.end_headers(); return
        d = json.dumps(body).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(d)


def play_game():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", API_PORT), H)
    GAME["t0"] = time.time()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    time.sleep(9.0)
    srv.shutdown(); srv.server_close()     # you clicked Continue: the game closes


def foot(pg, name):
    pg.locator("#sidefoot").screenshot(path=str(SHOTS / name))


start("--supervise")
pid1 = app_up()
try:
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1500, "height": 1000})
        pg.goto(BASE)
        pg.wait_for_function("document.querySelector('#recText').textContent.includes('waiting for a game')")
        ok(pg.locator("#recStatus").is_visible() and pg.locator("#recWarn").is_hidden(),
           "the viewer shows the recorder's state: waiting for a game")
        foot(pg, "app_status_waiting.png")

        # ---- a game
        threading.Thread(target=play_game, daemon=True).start()
        s = wait(lambda: (st := status()) and st["state"] == "recording" and st["champion"] and st, 15, "the app to record the game")
        ok(s["champion"] == "Kai'Sa" and s["mode"] == "ARAM Mayhem" and s["pid"] == pid1, f"recording: {s}")
        pg.wait_for_function("document.querySelector('#recText').textContent.includes(\"Recording Kai'Sa\")", timeout=10000)
        ok(pg.locator("#recWarn").is_hidden(), "no warning while the recording works")
        ok(pg.evaluate("getComputedStyle(document.querySelector('#recStatus .dot')).backgroundColor") == "rgb(229, 72, 77)",
           "the dot is red while recording")
        foot(pg, "app_status_recording.png")

        # ---- the code changes mid-game: the app must not restart until the game is saved
        touch("lolrec/names.py")
        seen = []
        while (st := status()) and st["state"] in ("recording", "saving", "loading"):
            seen.append(st["pid"])
            time.sleep(0.3)
        ok(len(seen) > 5 and set(seen) == {pid1}, f"no restart during the game ({len(seen)} looks, all process {pid1})")
        pid2 = app_up(not_pid=pid1)      # ... the postponed restart happens once the game is saved
        lt = log_text()
        ok(lt.index("Saved ") < lt.index("files changed (names.py)"), "the restart came after the game was saved")
        d = desktop()
        ok("notify\tGame saved: Kai'Sa | Win · 1/0/0 - click to watch it." in d and "no video" not in d, f"notification: the game was saved ({d.splitlines()[-1]})")
        games = requests.get(BASE + "/api/games").json()
        ok(len(games) == 1 and games[0]["champion"] == "Kai'Sa" and games[0]["result"] == "Win" and games[0]["hasVideo"],
           "the game is in the library, with its video")
        pg.wait_for_function("document.querySelector('#title').textContent.includes(\"Kai'Sa\")", timeout=10000)
        ok(True, "the viewer showed the new game as soon as it was saved (it had none open)")

        pg.wait_for_function("document.querySelector('#recText').textContent.includes('waiting for a game')")
        foot(pg, "app_status_after.png")

        # ---- settings: start with Windows
        pg.click("#btnSettings")
        pg.wait_for_function("document.querySelector('#dlgSettings').open")
        ok(not pg.is_checked("#stAutostart"), "the Start with Windows setting shows the config (off here)")
        ok("OBS" not in pg.inner_text("#dlgSettings"), "OBS is gone from the settings")
        pg.check("#stAutostart")
        pg.click("#stSave")
        pg.wait_for_function("document.querySelector('#stMsg').textContent === 'Saved.'")
        cfg = json.loads((PROJ / "config.json").read_text())
        ok(cfg.get("start_with_windows", True) is True, "saved to config.json (true is the default, so it is not written out)")
        ok("autostart\ton" in desktop() and "app.pyw --autostart" in desktop().split("autostart\ton")[-1].splitlines()[0],
           "turning on Start with Windows adds lolrec to the Windows start-up list")
        pg.locator("#dlgSettings").screenshot(path=str(SHOTS / "app_settings.png"))
        pg.uncheck("#stAutostart"); pg.click("#stSave")
        pg.wait_for_function("document.querySelector('#stMsg').textContent === 'Saved.'")
        ok(desktop().rstrip().endswith("autostart\toff"), "turning it off removes it again")
        b.close()
    print("APP RECORDING TESTS OK")
finally:
    cleanup()
