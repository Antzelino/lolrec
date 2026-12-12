"""The portable lolrec.exe (build.py): builds it, then runs it by itself in an empty folder - nothing but the exe - as a
friend's PC would: it starts, serves the viewer (web files inside it), records a game with its own ffmpeg, makes a clip,
starts only once, recovers from a crash, keeps its settings/cache/log in "%LOCALAPPDATA%/lolrec" (here a made-up
LOCALAPPDATA inside the folder, so the real one is never touched), adds no Start-menu entry, and writes nothing else.
Test mode as always: desktop actions only go to the desktop log, no real League process, a generated picture."""
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
import time

import psutil
import requests

from common import BASE, DESKTOP_LOG, PORT, PROJ, ROOT, SLOT, WORK, fresh_project, test_config

MOCK_PORT = 29996
RUN = WORK / f"pkg{SLOT}"            # where the exe runs: its own folder
T0 = time.time()
DATA_RUN = RUN / "appdata" / "lolrec"   # what it will think %LOCALAPPDATA%/lolrec is
LOG = DATA_RUN / "logs" / "lolrec.log"
SLIM = ROOT / "build" / "ffmpeg" / "ffmpeg.exe"   # our own slim ffmpeg (tools/ffmpeg-build), when it has been built
EXE_MB_LIMIT = 40 if SLIM.is_file() else 90       # a safety net against bundling something huge by accident


def ok(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        try:
            print("---- end of logs/lolrec.log ----\n" + LOG.read_text(encoding="utf-8", errors="replace")[-3000:])
        except OSError:
            pass
        raise AssertionError(m)


def wait(cond, timeout, what):
    end = time.time() + timeout
    while time.time() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.1)
    ok(False, f"timed out ({timeout} s) waiting for: {what}")


def status():
    try:
        return requests.get(BASE + "/api/status", timeout=(0.25, 2)).json()     # (see apphelp.status)
    except Exception:
        return None


def log_text():
    try:
        return LOG.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


# ---------------------------------------------------------------- a mock League game that starts when the exe is up
# (game time 0 is the moment the exe first asks about the game, not a moment the exe has to catch: how long it takes to
# notice the game depends on how busy the PC is)
GAME = {"armed": False, "t0": None}
P = lambda n, c, t: {"riotIdGameName": n, "summonerName": n + "#EUW", "riotId": n + "#EUW", "championName": c, "team": t,
                     "isBot": False, "level": 18, "position": "NONE", "scores": {"kills": 1, "deaths": 0, "assists": 0},
                     "items": [], "summonerSpells": {}}
PLAYERS = [P("Tester", "Kai'Sa", "ORDER"), P("En1", "Ahri", "CHAOS")]
EVENTS = [{"EventID": 0, "EventName": "GameStart", "EventTime": 0.1},
          {"EventID": 1, "EventName": "ChampionKill", "EventTime": 1.0, "KillerName": "Tester#EUW", "VictimName": "En1",
           "Assisters": []},
          {"EventID": 2, "EventName": "GameEnd", "EventTime": 5.0, "Result": "Win"}]


class Mock(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if not GAME["armed"]:
            self.send_response(404); self.end_headers(); return
        if GAME["t0"] is None:
            GAME["t0"] = time.time()
        gt = time.time() - GAME["t0"]
        if self.path.endswith("/gamestats"):
            body = {"gameMode": "ARAM", "gameTime": gt, "mapName": "Map12"}
        elif self.path.endswith("/eventdata"):
            body = {"Events": [e for e in EVENTS if e["EventTime"] <= gt]}
        elif self.path.endswith("/allgamedata"):
            body = {"activePlayer": {"summonerName": "Tester#EUW", "riotId": "Tester#EUW", "riotIdGameName": "Tester"},
                    "allPlayers": PLAYERS}
        else:
            self.send_response(404); self.end_headers(); return
        d = json.dumps(body).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(d)


def exe_processes():
    """Every running lolrec.exe that is the one in RUN."""
    out = []
    for p in psutil.process_iter(["exe"]):
        try:
            if p.info["exe"] and os.path.normcase(p.info["exe"]) == os.path.normcase(str(RUN / "lolrec.exe")):
                out.append(p)
        except psutil.Error:
            pass
    return out


def stop_all():
    for p in exe_processes():
        try:
            p.kill()
        except psutil.Error:
            pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", MOCK_PORT), Mock)
threading.Thread(target=server.serve_forever, daemon=True).start()
try:
    # ---- build
    fresh_project()
    # (at this suite's own priority: it is the longest one, and run_all lets it go first)
    r = subprocess.run([sys.executable, "build.py", *(["--ffmpeg", str(SLIM)] if SLIM.is_file() else [])], cwd=PROJ, capture_output=True, text=True, encoding="utf-8", errors="replace")
    built = PROJ / "dist" / "lolrec.exe"
    ok(r.returncode == 0 and built.is_file(), "build.py builds dist/lolrec.exe" + ("" if r.returncode == 0 else "\n" + r.stdout[-1500:] + r.stderr[-1500:]))
    mb = built.stat().st_size / 1e6
    ok(mb < EXE_MB_LIMIT, f"the exe is one file of {mb:.1f} MB (limit {EXE_MB_LIMIT})")

    # ---- an empty folder with only the exe and a test config
    shutil.rmtree(RUN, ignore_errors=True)
    RUN.mkdir(parents=True)
    shutil.copy2(built, RUN / "lolrec.exe")
    cfg = test_config(RUN, PORT) | {"live_client_url": f"http://127.0.0.1:{MOCK_PORT}", "poll_interval": 0.5,
                                                  "start_with_windows": True}
    DATA_RUN.mkdir(parents=True)
    (DATA_RUN / "config.json").write_text(json.dumps(cfg))
    DESKTOP_LOG.unlink(missing_ok=True)
    # the exe unpacks itself into Temp: give it a Temp of its own, with two old unpack folders (one is lolrec's, one is not)
    tmp = RUN / "tmp"
    for name, mark in (("_MEIstale1", True), ("_MEIother2", False)):
        (tmp / name).mkdir(parents=True)
        (tmp / name / "big.bin").write_bytes(b"x" * 100_000)
        if mark:
            (tmp / name / "lolrec.marker").write_text("lolrec")
    env = {**os.environ, "LOLREC_TEST_DESKTOP_LOG": str(DESKTOP_LOG), "LOLREC_TEST_NO_PROC": "1",
           "LOLREC_TEST_CAPTURE": "fake", "TEMP": str(tmp), "TMP": str(tmp), "LOCALAPPDATA": str(RUN / "appdata")}
    env.pop("LOLREC_DATA", None)    # (the other suites' way to move the data folder: here the default path is what is tested)

    def start():
        # (a pipe, not DEVNULL: Windows calls the null device a console, and lolrec.exe would take its console path.
        # Double-clicked, it has no console.)
        return subprocess.Popen([str(RUN / "lolrec.exe")], cwd=RUN, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT)

    start()
    s = wait(lambda: (st := status()) and st.get("recorder") and st["state"] == "waiting" and st, 40, "the exe to be up")
    ok(True, f"lolrec.exe starts by itself and its viewer answers (app process {s['pid']})")
    html = requests.get(BASE + "/").text
    ok("LoL Recorder" in html and requests.get(BASE + "/static/app.js").status_code == 200
       and requests.get(BASE + "/static/style.css").status_code == 200, "the web viewer files are inside the exe")
    ok(requests.get(BASE + "/api/config").json().get("ffmpeg") is True, "it has its own ffmpeg")
    import re
    from lolrec.version import from_git
    want = from_git()["version"]
    ok(status().get("version") == want and re.search(rf"lolrec started: version {re.escape(want)} \(lolrec\.exe built [\d-]+ [\d:]+, commit \w+", log_text()),
       f"it carries its own version ({want}, git is not asked), and its log names it")
    # (the app answers a moment before it has opened the viewer, a thread of its own does that)
    wait(lambda: DESKTOP_LOG.is_file() and "open-viewer" in DESKTOP_LOG.read_text(encoding="utf-8"), 20, "the viewer to be opened")
    desk = DESKTOP_LOG.read_text(encoding="utf-8")
    exe = str(RUN / "lolrec.exe")
    ok(f"{exe} --autostart" in desk, "the start-up entry points at the exe")
    ok("shortcut" not in desk and "lolrec.lnk" not in desk, "it adds no Start-menu entry (that is for an installer)")
    ok((DATA_RUN / "cache" / "welcomed").is_file() and (DATA_RUN / "logs" / "lolrec.log").is_file(),
       "its cache and log are in the data folder (%LOCALAPPDATA%/lolrec)")
    ok("open-viewer" in desk, "the first start opens the viewer")
    ok("pip" not in log_text().lower() and not (DATA_RUN / "cache" / "packages.ok").exists(), "nothing is installed (no pip)")

    ok(not (tmp / "_MEIstale1").exists() and not (tmp / "_MEIstale1_gone").exists(), "it removes leftovers of an earlier lolrec.exe from Temp")
    ok((tmp / "_MEIother2").exists(), "... but not folders of other programs")
    ok(len([d for d in tmp.glob("_MEI*") if (d / "lolrec.marker").is_file()]) == 1, "its own unpacked files are there while it runs (one folder)")

    # ---- one copy only
    n_open = DESKTOP_LOG.read_text(encoding="utf-8").count("open-viewer")
    subprocess.run([exe], cwd=RUN, env=env, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    ok(wait(lambda: DESKTOP_LOG.read_text(encoding="utf-8").count("open-viewer") > n_open, 30, "second start to open the viewer"),
       "starting it again only opens the viewer")
    ok(status()["pid"] == s["pid"], "... and no second app was started")

    # ---- a crash of the app: the launcher starts it again
    psutil.Process(s["pid"]).kill()
    s2 = wait(lambda: (st := status()) and st.get("recorder") and st["state"] == "waiting" and st["pid"] != s["pid"] and st, 40,
              "the app to come back")
    ok(True, f"after a crash it is started again (process {s2['pid']})")

    # ---- a game: recorded with the exe's own ffmpeg
    GAME["armed"] = True
    game = wait(lambda: next(iter((DATA_RUN / "library" / "games").glob("*.json")), None), 60, "a recorded game")
    gj = wait(lambda: (g := json.loads(game.read_text(encoding="utf-8"))) and g.get("status") == "complete" and g, 60, "the game to be saved")
    ok(gj["result"] == "Win" and gj["video"]["file"] == game.stem + ".mp4" and (RUN / "games" / gj["video"]["file"]).is_file() and gj["video"]["duration"] > 2, f"a game was recorded: {gj['video']}")
    ok(any(m["type"] == "kill" for m in gj["markers"]), "its events became timeline markers")
    ok(requests.get(BASE + "/api/games").json()[0]["id"] == game.stem, "the viewer lists it")

    # ---- a clip
    h = {"X-LolRec": "1", "Origin": BASE}
    jid = requests.post(BASE + "/api/clips", headers=h, json={"gameId": game.stem, "start": 0.5, "end": 2.0, "name": "pkg clip",
                                                              "quality": "balanced"}).json()["jobId"]
    job = wait(lambda: (j := requests.get(BASE + f"/api/jobs/{jid}").json()) and j["state"] in ("done", "error") and j, 60, "the clip")
    ok(job["state"] == "done" and (RUN / "games" / "clips" / "pkg clip.mp4").is_file(), f"a clip is made: {job}")

    # ---- it stayed in its folder and left nothing running
    ok("Traceback" not in log_text(), "no errors in the log")
    left = {p.name for p in RUN.iterdir()}
    ok(left <= {"lolrec.exe", "games", "appdata", "tmp"}, f"next to the exe it only wrote the games: {sorted(left)}")
    ok({p.name for p in DATA_RUN.iterdir()} <= {"config.json", "cache", "logs", "library"}, "its data folder holds only config.json, cache, logs and the library data")
    ok(sorted(p.suffix for p in (RUN / "games").rglob("*") if p.is_file()) == [".mp4", ".mp4"], "the games and clips folders hold only videos")
    print(f"PACKAGE TEST OK (took {time.time() - T0:.0f}s)")
finally:
    stop_all()
    server.shutdown()
