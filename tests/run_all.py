"""Run the lolrec test suites.

    py tests/run_all.py            # everything (about 20 s; 40 s right after a change to lolrec/)
    py tests/run_all.py ui follow  # only these (names without 'test_'; see --list)
    py tests/run_all.py -j 4       # at most 4 suites at once (default: one per CPU thread; -j 1 = one after another)

Use `py`, the same Python that "Start lolrec.bat" starts (on Windows `python` can be a different install).
Needs:  py -m pip install -r requirements.txt -r requirements-dev.txt   and once:  py -m playwright install chromium

How it is fast:
- Suites run side by side. Each one gets its own "slot": a brand-new copy of the app in tests/.work/proj<N> with its own
  copy of the fake game library and its own viewer process and port, so suites cannot disturb each other.
- make_library records the fake game library the browser suites use, in real time (~20 s). A copy of the last good one
  is kept in tests/.work/library: while the recorder code (lolrec/*.py) is unchanged, the browser suites start from that
  copy at once, and make_library still runs alongside them as a test.
- The recorder films a generated picture in these suites (LOLREC_TEST_CAPTURE=fake). Two suites use the real thing
  and briefly show a window: "capture" (films a test window with the real encoder) and "window" (lolrec's app window).
Each suite's output is printed when it finishes (and kept in tests/.work/logs).
Screenshots are written to tests/.work/shots - look at them after changing anything visual.
"""
import hashlib
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DDRAGON_PORT, ROOT, WORK, proj_dir, project_from_library, viewer_port  # noqa: E402

HERE = Path(__file__).resolve().parent
PY = sys.executable
LOGS = WORK / "logs"
LIB_CACHE = WORK / "library"    # a copy of the last good fake game library
# name -> "browser" (needs a viewer on a fresh copy of the library) or "recorder" (drives the recorder, no viewer).
# Listed longest first: that is also the start order.
SUITES = {
    "app": "recorder",       # the whole app: starts, one copy only, restarts on code changes, installs packages, crashes
    "app3": "recorder",      # the whole app: a launcher replacing itself, crashes, launcher killed, Start lolrec.bat
    "app2": "recorder",      # the whole app recording a game (and never restarting during one), its status in the viewer
    "ui": "browser",         # the big browser test, part 1: timeline, seeking, dragging, zoom, shortcuts, frame steps
    "capture": "recorder",   # the real recorder films a real test window: picture, sound, colours, timing, window closing
    "window": "browser",     # lolrec's own app window (Edge/Chrome in app mode): opens, is called "LoL Recorder", closes cleanly
    "save": "recorder",      # saving never hangs or loses a recording; a picture that stopped is started again
    "session": "recorder",   # recorder against a fake game (also checks that recording stops when the game closes)
    "ui2": "browser",        # the big browser test, part 2: History, event rows, player controls, deleting games, settings
    "resize": "browser",     # resizable panes
    "volume": "browser",     # volume controls under stress (M mid-drag, keyboard, reload, bad prefs) + mouse wheel
    "follow": "browser",     # live highlight of the current event
    "leftcol": "browser",    # left column minimum width, filter order, 3-row events minimum
    "clips": "browser",      # clip export: range, quality, frame accuracy, size target, Clips tab
    "layout": "browser",     # window fit, controls under the video, volume slider
    "clips2": "browser",     # delete clips from the list
    "edge": "recorder",      # recorder edge cases: replays, game-mode filter, game never starts
    "api": "browser",        # viewer HTTP API, security guards, retention, icons, names
    "export": "recorder",    # clip export: no quality setting or size limit makes a clip much bigger than the recording
    "diag": "recorder",      # the log says what happened (waiting, recording, crashes), and the zip somebody can send
    "logic": "recorder",     # multikills as the game counts them; config.json holds only your own choices
    "buttons": "browser",    # every button, measured in screen pixels: centred at all zoom steps, two heights
    "package": "recorder",   # build.py makes the portable lolrec.exe; it runs alone in an empty folder, records, clips, recovers (last: the build is heavy)
}
LATE = {"package"}                                       # run after all the others have finished
SLOTS = {name: i + 1 for i, name in enumerate(SUITES)}   # each suite's own app copy + viewer port
LIB_SLOT = 99                                            # where make_library.py builds the library
# children print champion names etc.; make them UTF-8 whatever Python/Windows locale runs them
ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "LOLREC_TEST_NO_PROC": "1"}
ENV.pop("LOLREC_DATA", None)               # (likewise: every suite and every test viewer gets its own slot's)
ENV.pop("LOLREC_TEST_DESKTOP_LOG", None)   # (common.py set slot 0's here; each suite sets its own slot's)
# every port the tests listen on or must find empty: viewers, mock League APIs (29990 session, 29991 library,
# 29994 edge, 29995 app2, 29996 package), mock Data Dragon, "no API here" (29993)
PORTS = (*[viewer_port(s) for s in SLOTS.values()], 29990, 29991, DDRAGON_PORT, 29993, 29994, 29995, 29996)
_print_lock = threading.Lock()


def wait_http(url, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=1).read()
            return True
        except Exception:
            time.sleep(0.1)
    return False


def busy_ports():
    """Ports something already answers on. On Windows a leftover server from an interrupted run can share a port with a
    new one (SO_REUSEADDR), and the tests would then silently talk to the old one - so refuse to start instead.
    (All checked at once: on Windows a refused connection takes a while.)"""
    def answers(port):
        with socket.socket() as s:
            s.settimeout(0.3)
            return s.connect_ex(("127.0.0.1", port)) == 0
    with ThreadPoolExecutor(len(PORTS)) as ex:
        return [p for p, busy in zip(PORTS, ex.map(answers, PORTS)) if busy]


def library_key():
    """Fingerprint of what decides how the fake library comes out: the recorder code and the scripts that drive it."""
    h = hashlib.sha1(sys.version.encode())
    h.update(os.environ.get("LOLREC_FFMPEG", "").encode())   # (a different ffmpeg can make a different library)
    for f in sorted((ROOT / "lolrec").rglob("*.py")) + [ROOT / "requirements.txt", HERE / "common.py", HERE / "make_library.py"]:
        h.update(f.relative_to(ROOT).as_posix().encode()); h.update(f.read_bytes())
    return h.hexdigest()


def run_script(script, slot, log):
    """Run a test script in its slot; its output goes to `log`. Returns True if it passed."""
    with open(log, "w", encoding="utf-8") as f:
        return subprocess.run([PY, script], cwd=HERE, env={**ENV, "LOLREC_TEST_SLOT": str(slot)},
                              stdout=f, stderr=subprocess.STDOUT).returncode == 0


def report(name, status, secs, log):
    with _print_lock:
        print(f"\n===== {name}: {status} ({secs:.0f} s) =====", flush=True)
        try:
            print(log.read_text(encoding="utf-8", errors="replace").rstrip(), flush=True)
        except OSError:
            pass


class Library:
    """The fake game library the browser suites start from, recorded by make_library.py (which is also the recorder's
    loading-screen test). A copy of the last good one is kept in tests/.work/library; while the recorder code is
    unchanged, the browser suites start from that copy right away instead of waiting ~20 s for the new recording."""
    def __init__(self):
        self.key = library_key()
        self.ready = threading.Event()
        self.games = None   # folder the browser suites copy their games from; None = there is none
        keyfile = LIB_CACHE / "key.txt"
        if keyfile.is_file() and keyfile.read_text() == self.key and (LIB_CACHE / "games").is_dir() and (LIB_CACHE / "library").is_dir():
            self.games = LIB_CACHE / "games"; self.ready.set()

    def build(self):
        t0, log = time.time(), LOGS / "make_library.log"
        ok = False
        try:
            ok = run_script("make_library.py", LIB_SLOT, log)
            if ok and not self.ready.is_set():   # (if the suites already use the kept copy, leave it alone)
                self.games = proj_dir(LIB_SLOT) / "games"
                self.ready.set()
                keyfile = LIB_CACHE / "key.txt"  # written last: a half-saved copy is never used
                keyfile.unlink(missing_ok=True)
                shutil.rmtree(LIB_CACHE, ignore_errors=True)
                shutil.copytree(self.games, LIB_CACHE / "games")
                shutil.copytree(self.games.parent / "library", LIB_CACHE / "library")
                keyfile.write_text(self.key)
        finally:
            self.ready.set()
            report("make_library (records a fake game = the browser suites' library)", "ok" if ok else "FAILED", time.time() - t0, log)
        return "make_library", ok, time.time() - t0


def run_suite(name, library):
    """One suite in its own slot. Browser suites wait for the library, then get a fresh app copy + viewer."""
    slot, log = SLOTS[name], LOGS / f"{name}.log"
    t0 = time.time()
    ok, viewer = False, None
    try:
        if SUITES[name] == "browser":
            library.ready.wait()
            t0 = time.time()
            if library.games is None:
                log.write_text("not run: the test library could not be built (see make_library)\n", encoding="utf-8")
                return name, ok, 0.0
            proj = project_from_library(slot, library.games)
            desktop_log = WORK / f"desktop{slot}.log"
            desktop_log.unlink(missing_ok=True)   # "Show in folder" / "Copy file" are logged here, never really done
            viewer = subprocess.Popen([PY, "viewer.py"], cwd=proj, stdout=open(WORK / f"viewer{slot}.log", "w", encoding="utf-8"),
                                      stderr=subprocess.STDOUT, env={**ENV, "LOLREC_TEST_DESKTOP_LOG": str(desktop_log), "LOLREC_DATA": str(proj)})
            if not wait_http(f"http://127.0.0.1:{viewer_port(slot)}/api/config"):
                log.write_text(f"the viewer did not start - see tests/.work/viewer{slot}.log\n", encoding="utf-8")
                return name, ok, time.time() - t0
        ok = run_script(f"test_{name}.py", slot, log)
        return name, ok, time.time() - t0
    finally:
        if viewer:
            viewer.terminate()
            try: viewer.wait(5)
            except Exception: viewer.kill()
        report(name, "ok" if ok else "FAILED", time.time() - t0, log)


def main(argv):
    if "--list" in argv:
        print("\n".join(SUITES)); return 0
    jobs = os.cpu_count() or 4
    if "-j" in argv:
        i = argv.index("-j"); jobs = int(argv[i + 1]); argv = argv[:i] + argv[i + 2:]
    named = [a for a in argv if not a.startswith("-")]
    bad = [n for n in named if n not in SUITES]
    if bad:
        print("unknown suite(s):", ", ".join(bad), "- try --list"); return 2
    names = sorted(named or SUITES, key=list(SUITES).index)
    busy = busy_ports()
    if busy:
        print("These test ports are already in use:", ", ".join(map(str, busy)))
        print("Probably a test run is still going (or was interrupted). Close it - or end the stray python.exe in Task Manager -"
              " and try again.")
        return 2
    print("Python:", sys.version.split()[0], "-", PY, f"- up to {jobs} suites at once", flush=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    t_start = time.time()

    library, ddragon, results = Library(), None, []
    browser = any(SUITES[n] == "browser" for n in names)
    try:
        with ThreadPoolExecutor(max_workers=max(1, jobs) + 1) as ex:   # +1: the library build
            # make_library runs in every full run (it is a test too); for a few named suites only when there is no library yet
            lib_job = ex.submit(library.build) if (browser and not library.ready.is_set()) or not named else None
            if browser:
                ddragon = subprocess.Popen([PY, "mock_ddragon.py"], cwd=HERE, env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if not wait_http(f"http://127.0.0.1:{DDRAGON_PORT}/api/versions.json"):
                    print("the mock Data Dragon server did not start"); return 1
            early = [n for n in names if n not in LATE]
            results += ex.map(lambda n: run_suite(n, library), early)
            # the heavy ones run alone, after the others: the build would slow the suites that time recordings
            results += [run_suite(n, library) for n in names if n in LATE]
            if lib_job:
                results.insert(0, lib_job.result())
    finally:
        if ddragon:
            ddragon.terminate()
            try: ddragon.wait(5)
            except Exception: ddragon.kill()

    failed = [n for n, ok, _ in results if not ok]
    print("\nTimes: " + ", ".join(f"{n} {s:.0f}s" for n, _, s in sorted(results, key=lambda r: -r[2])))
    print(f"Total: {time.time() - t_start:.0f} s")
    print("\n" + ("ALL SUITES PASSED" if not failed else "FAILED: " + ", ".join(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
