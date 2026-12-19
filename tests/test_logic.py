"""Two things that need no game and no browser:
- multikills are the ones the game itself reports (its "Multikill" events), not worked out from kill times;
- config.json holds only what differs from the defaults, so better defaults reach people who did not choose otherwise."""
import json
import re
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROJ, fresh_project

fresh_project()
from lolrec import analyzers, config           # noqa: E402
from lolrec.util import read_json, write_json_atomic      # noqa: E402

res = []


def ok(c, m):
    res.append(bool(c))
    print(("PASS " if c else "FAIL ") + m, flush=True)


# ---------------------------------------------------------------- multikills
players = [{"champion": c, "aliases": [c.lower()]} for c in ("Ashe", "Zed", "Lux", "Brand", "Ahri", "Garen")]
events = []


def add(name, t, **kw):
    events.append({"EventID": len(events), "EventName": name, "EventTime": t, **kw})


def kill(t, killer, victim, streak=0):
    add("ChampionKill", t, KillerName=killer, VictimName=victim, Assisters=[])
    if streak:
        add("Multikill", t, KillerName=killer, KillStreak=streak)


# a penta whose last kill comes 25 s after the fourth: the game counts it, a fixed 10 s rule would not
for n, (t, victim) in enumerate([(10, "Zed"), (18, "Lux"), (26, "Brand"), (34, "Ahri"), (59, "Garen")], start=1):
    kill(t, "Ashe", victim, n if n > 1 else 0)
kill(100, "Ashe", "Zed"); kill(104, "Ashe", "Lux", 2)              # two double kills of their own
kill(200, "Ashe", "Zed"); kill(203, "Ashe", "Lux", 2)
kill(300, "Zed", "Ashe"); kill(305, "Zed", "Lux")                  # quick, but the game reports no multikill
marks = analyzers.multikills({"players": players, "me": {"index": 0}, "events": events}, {})
got = [(m["type"], m["tier"], m["t"], m["tEnd"]) for m in marks]
ok(got == [("multikill", 5, 10, 59), ("multikill", 2, 100, 104), ("multikill", 2, 200, 203)], f"one marker per chain, as the game counts it: {got}")
ok(marks[0]["label"] == "Ashe: Penta Kill" and marks[0]["data"]["victims"] == ["Zed", "Lux", "Brand", "Ahri", "Garen"],
   f"with its victims: {marks[0]['data']['victims']}")

# ---------------------------------------------------------------- config.json
path = config.CONFIG_PATH
read = lambda: json.loads(path.read_text(encoding="utf-8"))
path.unlink()
cfg = config.load_config()
ok(read() == {"library_dir": config.DEFAULTS["library_dir"], "config_version": config.CONFIG_VERSION},
   f"a new config.json says only where the games go: {read()}")
ok(cfg["video_fps"] == 30 and cfg["clips_follow"], "everything else comes from the defaults")

# an earlier version's file, with everything spelled out and one own choice
lib = str(PROJ / "games")
old = {**config.DEFAULTS, "config_version": 5, "library_dir": lib, "clips_dir": lib + "\\clips", "multikill_window": 10.0,
       "clip_before_seconds": 6, "viewer": {"host": "127.0.0.1", "port": 9000, "open_browser": True}}
path.write_text(json.dumps(old), encoding="utf-8")
cfg = config.load_config()
ok(read() == {"config_version": config.CONFIG_VERSION, "library_dir": lib, "clip_before_seconds": 6, "viewer": {"port": 9000}},
   f"an older file is cut down to your own choices: {read()}")
ok(cfg["clip_before_seconds"] == 6 and cfg["viewer"] == {"host": "127.0.0.1", "port": 9000, "open_browser": True}, "and means the same as before")

config.update_config({"clip_before_seconds": 4.0, "seek_lead_seconds": 3, "max_games": 5, "clips_dir": lib + "/clips/"})
ok(read() == {"config_version": config.CONFIG_VERSION, "library_dir": lib, "max_games": 5, "viewer": {"port": 9000}},
   f"saving a default value removes the setting instead of fixing it: {read()}")
config.update_config({"max_games": 0, "library_dir": str(PROJ / "elsewhere")})
ok("max_games" not in read() and config.load_config()["clips_dir"] == str(PROJ / "elsewhere" / "clips"), "the clips folder follows the games folder")
config.update_config({"clips_dir": str(PROJ / "my clips")})
config.update_config({"library_dir": lib})
ok(config.load_config()["clips_dir"] == str(PROJ / "my clips"), "a clips folder of your own stays put")

# Windows refuses to replace a file while something has it open (lolrec itself reading it, an antivirus looking at it):
# saving waits for that moment to pass
for what, target, save in (("settings", path, lambda: config.update_config({"max_games": 7})),
                           ("a game's record", PROJ / "record.json", lambda: write_json_atomic(PROJ / "record.json", {"n": 7}))):
    target.write_text(target.read_text(encoding="utf-8") if target.exists() else "{}", encoding="utf-8")
    held = open(target, encoding="utf-8")
    threading.Timer(0.3, held.close).start()
    try:
        save()
        saved = "7" in target.read_text(encoding="utf-8")
    except OSError as e:
        saved = repr(e)
    ok(saved is True, f"{what}: saved although the file was open elsewhere at that moment ({saved})")
config.update_config({"max_games": 0})

# two requests of the viewer at once: one reads a record (or the settings) while another rewrites it. Windows says "access
# denied" to either at the wrong instant, and a clip or a game then silently went missing from the list
record = PROJ / "busy.json"
write_json_atomic(record, {"n": 1})
for what, write, read_back in (("records", lambda: write_json_atomic(record, {"n": 1}), lambda: read_json(record)),
                               ("the settings", lambda: config.update_config({"max_games": 1}), config.load_config)):
    trouble, until = [], time.monotonic() + 0.8

    def keep_doing(action):
        while time.monotonic() < until and not trouble:
            try:
                action()
            except BaseException as e:      # (load_config ends the program for a half-written file: also trouble)
                trouble.append(f"{type(e).__name__}: {e}"[:120])

    threads = [threading.Thread(target=keep_doing, args=(action,)) for action in (write, write, read_back, read_back)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ok(not trouble, f"{what} can be read and rewritten by several at once: {trouble[:1]}")
ok(not list(PROJ.glob("busy.json*.tmp")) and not list(path.parent.glob("config.json*.tmp")), "no temporary files are left behind")
config.update_config({"max_games": 0})

# ---------------------------------------------------------------- is it a replay?
from lolrec import proc                        # noqa: E402
import subprocess                              # noqa: E402

# the real question to Windows, about a real program started with a replay file on its command line
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", r"C:\Replays\Some Folder\EUW1-123.rofl"])
try:
    line = proc._command_line(child.pid)
finally:
    child.kill()
ok("EUW1-123.rofl" in line and "Some Folder" in line, f"a program's command line can be read: ...{line[-45:]!r}")
ok(".cmdline(" not in (config.ROOT / "lolrec" / "proc.py").read_text(encoding="utf-8").replace("psutil's cmdline()", ""),
   "psutil's cmdline() is not used (it asks to read the program's memory)")


class FakeProcess:
    def __init__(self, pid, name):
        self.pid, self.info = pid, {"name": name}


def replay(*processes):
    """processes: (name, command line or None if Windows will not say)"""
    def command_line(pid):
        if processes[pid][1] is None:
            raise OSError("access denied")
        return processes[pid][1]
    proc._command_line, proc._OFF = command_line, False
    proc.psutil = type("FakePsutil", (), {"process_iter": staticmethod(
        lambda attrs=None: iter([FakeProcess(i, name) for i, (name, _) in enumerate(processes)]))})
    return proc.watching_replay()


GAME = "League of Legends.exe"
ok(replay((GAME, r'"C:\Riot Games\Game\League of Legends.exe" "C:\Users\x\Documents\Replays\EUW1-123.ROFL" "-SkipBuild"')) is True,
   "a game started with a replay file is a replay")
ok(replay((GAME, '"League of Legends.exe" "1.2.3.4 5000 key 123" "-Product=LoL"')) is False, "a normal game is not")
ok(replay(("ReplayBook.exe", "ReplayBook.exe a.rofl"), (GAME, "League of Legends.exe")) is False,
   "another program holding a replay file does not count")
ok(replay((GAME, None)) is None, "a command line that cannot be read is 'cannot tell', not a replay")

# ---------------------------------------------------------------- a drive getting full: told once per level, before a game
from lolrec import status as status_mod, watcher     # noqa: E402
said = []
status_mod.subscribe(lambda kind, data: said.append(data["title"]) if kind == "notify" else None)
w, room = watcher.Watcher(), {"free": 500e9}
watcher.free_space = lambda folder: room["free"]
cfg = {"library_dir": "X:\\lolrec\\games"}
w.check_space(cfg)
ok(said == [], "plenty of room: nothing is said")
room["free"] = 12e9; w.check_space(cfg); w.check_space(cfg)
ok(said == ["lolrec: the drive is getting full"], f"under 20 GB: one warning, not one after every game: {said}")
room["free"] = 2e9; w.check_space(cfg)
ok(said[-1] == "lolrec: the drive is almost full" and len(said) == 2, "under 3 GB: warned again, more urgently")
room["free"] = 10e9; w.check_space(cfg)
ok(len(said) == 2, "a little room freed (still low): no new warning")
room["free"] = 300e9; w.check_space(cfg); room["free"] = 15e9; w.check_space(cfg)
ok(len(said) == 3, "room again, then low again: warned again")

# ---------------------------------------------------------------- the tray menu names the version
from lolrec import app as app_mod      # noqa: E402
items = [m for m in app_mod.App()._menu() if m]
line = [m for m in items if re.fullmatch(r"v0\.\d+\+?", m.text)]
ok(len(line) == 1 and not line[0].enabled and items[-1].text == "Quit lolrec", f"a greyed-out version line above Quit: {[m.text for m in items]}")

# ---------------------------------------------------------------- the picture is recorded at the game's own size
from lolrec import capture      # noqa: E402
d = config.DEFAULTS
ok(capture.video_size(2560, 1440, d) == (2560, 1440) and capture.video_size(1600, 900, d) == (1600, 900)
   and capture.video_size(3840, 2160, d) == (3840, 2160), "by default the recording is as big as the game window, never scaled")
ok(capture.video_size(5120, 1440, d) == (4096, 1152), "a super-wide screen is narrowed to what H.264 encoders take (same shape)")
ok(capture.video_size(2560, 1440, dict(d, video_height=1080)) == (1920, 1080)
   and capture.video_size(1280, 720, dict(d, video_height=1080)) == (1280, 720), "a height set in config.json still limits, never enlarges")


def ceiling(size):
    a = capture._encoder_args("h264_nvenc", d, size)[0]
    return float(a[a.index("-maxrate") + 1].rstrip("M"))


ok(ceiling((1920, 1080)) == 10 and ceiling((1600, 900)) == 10 and abs(ceiling((2560, 1440)) - 17.8) < 0.01,
   f"the busy-moment ceiling grows with a bigger picture, never shrinks: {ceiling((2560, 1440))}")

# ---------------------------------------------------------------- "Game saved - click to watch it"
heard = []
status_mod.subscribe(lambda kind, data: heard.append(data) if kind == "notify" else None)
status_mod.notify("Game saved: Ahri", "Win - click to watch it.", game="2026-12-13_01-00-00_Ahri")
ok(heard and heard[-1]["game"] == "2026-12-13_01-00-00_Ahri", "a 'Game saved' notification says which game it is about")
ok("show" not in status_mod.snapshot(), "nothing is asked of the viewer before a notification is clicked")
status_mod.request_show("2026-12-13_01-00-00_Ahri")
first = status_mod.snapshot()["show"]
status_mod.request_show("2026-12-13_01-00-00_Ahri")
again = status_mod.snapshot()["show"]
ok(first["id"] == "2026-12-13_01-00-00_Ahri" and first["age"] < 5 and again["n"] == first["n"] + 1,
   f"clicking it asks the viewer to show that game, each click anew: {first} {again}")
tray_src = (PROJ / "lolrec" / "tray.py").read_text(encoding="utf-8")
ok("elif ev == NIN_BALLOONUSERCLICK:\n                    self.on_notice_click()" in tray_src,
   "the tray tells a click on a notification from a click on its icon")

# ---------------------------------------------------------------- Windows' sound capture leaks handles: a restart gives them back
from lolrec import app as app_module           # noqa: E402


def restart_for(piled_up, idle_after):
    """What the app's watcher does when `piled_up` handles have come since it started, and it is busy for a while (or for good)."""
    counts = iter([500])
    real = app_module._handles, app_module.CODE_CHECK, app_module.HANDLE_CHECK
    app_module._handles = lambda: next(counts, 500 + piled_up)
    app_module.CODE_CHECK, app_module.HANDLE_CHECK = 0.005, 0.0
    a, looks, asked = app_module.App(), [], []

    def idle():
        looks.append(1)
        if len(looks) >= 60:
            a.finished.set()              # (enough looking)
        return idle_after is not None and len(looks) > idle_after

    def quit_(code=0):
        asked.append((code, len(looks)))
        a.finished.set()

    a.idle, a.quit = idle, quit_
    giving_up = threading.Timer(0.6, a.finished.set)
    giving_up.start()
    try:
        a._watch_code()
    finally:
        giving_up.cancel()
        app_module._handles, app_module.CODE_CHECK, app_module.HANDLE_CHECK = real
    return asked


ok(restart_for(app_module.HANDLE_LIMIT + 1, idle_after=5) == [(app_module.EXIT_RESTART, 6)],
   "enough handles left behind by the sound capture: lolrec restarts itself, and only once it is idle")
ok(restart_for(app_module.HANDLE_LIMIT + 1, idle_after=None) == [], "... never while a game is on")
ok(restart_for(app_module.HANDLE_LIMIT - 1, idle_after=0) == [], "... and not for fewer")

# ---------------------------------------------------------------- icons: one slow download holds up no other icon
# (It held all of them: a picture already on disk waited until another one had come from Riot, or given up after 8 s.)
from lolrec import icons, names as names_mod      # noqa: E402

slow_started, release = threading.Event(), threading.Event()
PNG = b"\x89PNG\r\n\x1a\n" + bytes(40)


class Answer:
    def __init__(self, data):
        self.data = data
        self.content = data if isinstance(data, bytes) else b""

    def json(self):
        return self.data


def fake_get(url, **kw):
    if url.endswith("/api/versions.json"):
        return Answer(["1.0"])
    if url.endswith("/data/en_US/champion.json"):
        return Answer({"data": {c: {"id": c, "name": c} for c in ("Ahri", "Zed", "Lux", "Ornn")}})
    if url.endswith("/Lux.png") or url.endswith(names_mod.GAME_PICTURES["turret-red"]):
        slow_started.set()           # Riot answers slowly for this one...
        if not release.wait(60):
            raise TimeoutError("never released")
    return Answer(PNG)


icons._get = fake_get
BASE_URL = "http://riot.invalid"
ok(icons.champion_icon("Ahri", BASE_URL) is not None and icons.game_picture("turret-blue", BASE_URL) is not None,
   "icons: Ahri's and the blue turret's are downloaded and kept")
slow = [threading.Thread(target=icons.champion_icon, args=("Lux", BASE_URL)),
        threading.Thread(target=icons.game_picture, args=("turret-red", BASE_URL))]
for t in slow:
    t.start()
ok(slow_started.wait(20), "icons: a slow download is under way (Lux)")
got = {}
others = threading.Thread(target=lambda: got.update(ahri=icons.champion_icon("Ahri", BASE_URL), zed=icons.champion_icon("Zed", BASE_URL),
                                                    blue=icons.game_picture("turret-blue", BASE_URL),
                                                    minion=icons.game_picture("minion-melee-blue", BASE_URL)))
others.start()
others.join(20)
ok(not others.is_alive() and all(got.get(k) for k in ("ahri", "zed", "blue", "minion")) and not release.is_set(),
   f"icons: while it is still coming, a kept icon is served and other ones are downloaded ({sorted(k for k, v in got.items() if v)})")
release.set()
for t in [*slow, others]:
    t.join(20)
ok((icons.CACHE / "champion" / "Lux.png").is_file() and (icons.CACHE / "game" / "turret-red.png").is_file(),
   "icons: and the slow ones arrive too")

# ---------------------------------------------------------------- "Show in folder" with a comma in the path
# (Explorer takes a comma as the end of the path: "X:\Videos, games\a.mp4" opened This PC, nothing selected. In quotes,
# measured on this PC, the folder opens with the file selected - also with spaces, commas, ; = ' % ( ) in the names.)
from lolrec import clips as clips_mod      # noqa: E402
ok(clips_mod.reveal_command(r"X:\Videos, games\clips\Penta, finally.mp4") == r'explorer /select,"X:\Videos, games\clips\Penta, finally.mp4"',
   "Show in folder: Explorer gets the whole path in quotes, commas and all")

# ---------------------------------------------------------------- the viewer hears of the recorder's changes at once
# (it asked every 3 s: a game that was just saved took up to 3 s to show up)
seq = status_mod.snapshot()["seq"]
ok(status_mod.wait_change(seq, 0.05) == seq, "status: with nothing new, a page waiting for news waits")
woke = {}
waiter = threading.Thread(target=lambda: woke.update(seq=status_mod.wait_change(seq, 30), at=time.monotonic()))
waiter.start()
changed_at = time.monotonic()
status_mod.set_state("loading")
waiter.join(30)
ok(woke.get("seq") == status_mod.snapshot()["seq"] != seq and woke["at"] - changed_at < 10,
   f"status: a change wakes it at once ({(woke.get('at', 0) - changed_at) * 1000:.0f} ms)")
status_mod.set_state(None)

# ---------------------------------------------------------------- Win / Lose from the League client (no "GameEnd" seen)
import base64, http.server, os                      # noqa: E402,E401
from datetime import datetime, timezone             # noqa: E402
from lolrec import clientresult, storage            # noqa: E402

started = time.time()


def played(ago, length, win):
    return {"gameCreationDate": datetime.fromtimestamp(started - ago, timezone.utc).isoformat().replace("+00:00", "Z"),
            "gameDuration": length, "participants": [{"stats": {"win": win}}]}


history = [played(1500, 1131, True), played(7, 700, True)]       # an earlier game as long, and a recent one of another length
ok(clientresult.pick(history, started, 1131) is None, "result: another game's result is never taken")
ok(clientresult.pick([*history, played(7, 1131, False)], started, 1130.6) == "Lose", "result: this game's is")
asked = []
server = {"ready_after": 2, "account": "Tester", "games": [played(7, 1131, False), *history]}


class Client(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        if "current-summoner/matches" in self.path:
            asked.append(self.headers.get("Authorization"))
            body = {"games": {"games": server["games"] if len(asked) > server["ready_after"] else history}}
        else:
            body = {"gameName": server["account"]}
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(body).encode())


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 29993), Client)
threading.Thread(target=srv.serve_forever, daemon=True).start()
lock = PROJ / "lockfile"
lock.write_text("LeagueClient:1:29993:secret-word:http")
os.environ["LOLREC_TEST_LOCKFILE"] = str(lock)
record = lambda gid: read_json(storage.game_record_path(gid))


def game(gid, length=1131, riot="Tester#EUW", **kw):
    storage.save_game({"id": gid, "result": None, "status": "complete", "duration": length, "me": {"index": 0},
                       "startedAt": datetime.fromtimestamp(started).isoformat(), "players": [{"riotId": riot}], **kw})


told = []
game("g1")
changes = status_mod.snapshot()["library"]
clientresult.fill_in("g1", started, 1131.0, done=told.append, tries=200, every=0.05).join(30)
got = record("g1")
ok(got["result"] == "Lose" and got["resultAsked"] and got["status"] == "complete" and len(asked) == 3,
   f"result: asked until the client has the game, then written into the record ({got['result']}, asked {len(asked)} times)")
ok(status_mod.snapshot()["library"] == changes + 1, "result: the viewer's page is told that a game changed")
ok(told == ["Lose"] and not clientresult.busy(), f"result: and only then the notification is sent, with it: {told}")
ok(asked[0] == "Basic " + base64.b64encode(b"riot:secret-word").decode(), "result: with the lockfile's password")

stop = threading.Event()
game("g2")                          # in the history
game("g3", length=500)              # not in it
game("g4", riot="Smurf#EUW")        # another account's
asked.clear(); server["ready_after"] = 0
clientresult.catch_up(stop, every=0.05).join(30)
ok((record("g2")["result"], record("g2")["resultAsked"]) == ("Lose", True), "at start: an older game gets its result")
ok(record("g3")["result"] is None and record("g3")["resultAsked"], "at start: one the history lacks is noted as asked")
ok(record("g4").get("resultAsked") is None, "at start: another account's game is left for when that account is signed in")
server["account"] = "Smurf"
clientresult.catch_up(stop, every=0.05).join(30)
ok(record("g4")["result"] == "Lose", "at start: and gets it then")
asked.clear()
ok(clientresult.catch_up(stop) is None and not asked, "at start: a game already asked about is never asked about again")
srv.shutdown()

# the client is not there: the notification is sent all the same, and the game is looked up at a later start
lock.unlink()
told.clear(); game("g5")
clientresult.fill_in("g5", started, 1131.0, done=told.append, tries=200, every=0.01).join(30)
ok(told == [None] and record("g5").get("resultAsked") is None, "result: no client = notification without it, and not noted as asked")
waiting = clientresult.catch_up(stop, every=0.01)
stop.set(); waiting.join(30)
ok(not waiting.is_alive() and record("g5").get("resultAsked") is None, "at start: waits for the client until lolrec closes")
logged = "".join(p.read_text(encoding="utf-8") for p in (PROJ / "logs").glob("*.log"))
ok("secret-word" not in logged, "result: the password is never logged")

print(f"{res.count(True)} passed, {res.count(False)} failed")
raise SystemExit(1 if False in res else 0)
