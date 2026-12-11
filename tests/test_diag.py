"""Debugging somebody else's PC from their log: the log says what lolrec was waiting for and what the recorder was doing,
crashes end up in it, and "Save logs for support" makes a zip without the Windows user name."""
import contextlib
import io
import os
import re
import sys
import threading
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROJ, fresh_project

fresh_project()
from lolrec import diag, proc, util, watcher
from lolrec.capture import Capture


def ok(c, what):
    print(("PASS " if c else "FAIL ") + what, flush=True)
    if not c:
        print(out.getvalue()[-4000:], file=sys.__stdout__)
        raise AssertionError(what)


out = io.StringIO()


@contextlib.contextmanager
def logged():
    out.seek(0)
    out.truncate()
    with contextlib.redirect_stdout(out):
        yield


home = os.path.expanduser("~")
with logged():
    util.log(f"file {home}{os.sep}Videos and {home.replace(os.sep, '/')}/x, not {home}else")
line = out.getvalue()
ok(re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} ", line), "every line has the date and the time")
ok(f"file ~{os.sep}Videos and ~/x, not {home}else" in line, "the home folder (the user name) is written as ~: " + line)

# the first game's process never goes away: the log must say that this is why no next game is recorded
running = [True]
proc.game_running = lambda: running[0]
proc.league_processes = lambda: ["League of Legends.exe (process 4242, started 20:00:00)"] if running[0] else []
watcher.STILL_WAITING = 0.5


class Gone:
    def reachable(self):
        return False


threading.Timer(2.0, lambda: running.__setitem__(0, False)).start()
with logged():
    watcher.Watcher()._wait_until_gone(Gone(), quiet=0.5)
text = out.getvalue()
ok("Still waiting for the last game to close" in text and "process 4242" in text,
   "a game that does not close: the log names the process that is still there")
ok("The last game has closed" in text, "... and says when it has closed")

with logged():
    cap = Capture({}, PROJ / "rec-diag")
    cap.start()
    ok(cap.wait_for_picture(90), "recording")
    threading.Event().wait(0.6)
    cap._frame_at -= 60                      # as if no picture had arrived for a minute
    cap.watch()
    video = cap.stop()
text = out.getvalue()
for part in ("starting ffmpeg", "First picture after", "no new picture", "Stopping the recording. Picture:",
             "ffmpeg (video) ended with exit code 0", "sound ended", "Saving: joining"):
    ok(part in text, f"the recorder logs: {part}")
ok(video is not None, "the video was saved")

with logged():
    old = threading.excepthook, sys.excepthook
    diag.catch_crashes()
    t = threading.Thread(target=lambda: 1 / 0, name="helper")
    t.start()
    t.join()
    threading.excepthook, sys.excepthook = old
ok("CRASH in thread 'helper'" in out.getvalue() and "ZeroDivisionError" in out.getvalue(), "a crashing thread is logged")

from lolrec import server

client = server.app.test_client()
with logged():
    r = client.post("/api/log", json={"message": "script error: boom"}, headers={"X-LolRec": "1"},
                    base_url="http://127.0.0.1")
    client.post("/api/clips", json={"gameId": "nope"}, headers={"X-LolRec": "1"}, base_url="http://127.0.0.1")
ok(r.status_code == 200 and "Viewer page: script error: boom" in out.getvalue(), "errors in the viewer page are logged")
ok("POST /api/clips was refused" in out.getvalue(), "a refused request is logged with its reason")

logs = PROJ / "logs"
logs.mkdir(exist_ok=True)
(logs / "lolrec.log").write_text(f"something in {home}{os.sep}AppData\n", encoding="utf-8")
path = diag.save_report()
with zipfile.ZipFile(path) as z:
    names = set(z.namelist())
    report = z.read("report.txt").decode()
    everything = "".join(z.read(n).decode() for n in names)
print(report)
ok(names == {"report.txt", "lolrec.log"}, f"the zip holds the report and the log: {names}")
for part in ("lolrec:", "windows:", "graphics:", "screens:", "ffmpeg: ffmpeg version", "games folder:", "Last 20 games:",
             "Files in unfinished:"):
    ok(part in report, f"the report has: {part}")
ok("could not read" not in report, "every part of the report could be read")
ok(home.lower() not in everything.lower(), "the Windows user name is not in it")

from lolrec.app import App

ok("Save logs for support" in [getattr(m, "text", None) for m in App()._menu()], "the tray menu offers it")
print("DIAG TEST OK")
