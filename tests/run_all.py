"""Run the lolrec test suites.

    py tests/run_all.py             # every suite - a change is not done until this has passed
    py tests/run_all.py --changed   # only what your change can have broken: a quick look while working, never the last word
    py tests/run_all.py ui follow   # only these (names without 'test_'; see --list)
    py tests/run_all.py --fresh     # also the heavy suites that a normal run skips when nothing they depend on has changed
    py tests/run_all.py -j 1        # one at a time (and -v: show the output of the suites that pass, too)

Use `py`, the same Python that "Start lolrec.bat" starts (on Windows `python` can be a different install).
Needs:  py -m pip install -r requirements.txt -r requirements-dev.txt   and once:  py -m playwright install chromium

How it is fast (keep it so when adding tests):
- Everything runs side by side. Each suite, and each part of a suite, gets its own "slot": a brand-new copy of the app in
  tests/.work/proj<N> with its own viewer process and port, so they cannot disturb each other. A long suite is cut into
  parts (SUITES below); the test script gets the part's name as its argument.
- The next suite starts only while the whole PC is less busy than what it does without us plus a third (never pinned, so
  the PC stays usable), longest first, going by how long each took last time; -j N also limits how many run at once. A suite
  that fails when the PC is busy is a wrong test: nothing here is made faster by taking more of the PC, or by priorities.
- No suite waits for a fixed time where it can wait for the thing itself (tests/web.py for the viewer page).
- The browser suites' fake game library is made in a second by the recorder's own code (tests/fixture.py).
- With --changed, a suite is left out when none of the files it used the last time it passed has changed. Which files those were is noted
  while it runs (tests/trace/sitecustomize.py), so there is no list to keep up to date. For the browser suites it is the
  viewer's files and what is in the fake library (so a change to the recorder reruns them only if it changes what gets
  written). The exception is "package" (the exe): see exe_inputs().
  This can miss things (that rule is written by hand; an update of Windows, Edge or the graphics driver reruns nothing; a
  suite that passed by luck stays passed), which is why only a full run counts.
Two suites use the real thing and briefly show windows: "capture" (films test windows with the real encoder) and "window"
(lolrec's app window and the folder window).
Screenshots are written to tests/.work/shots - look at them after changing anything visual. Output: tests/.work/logs.
"""
import compileall
import hashlib
import json
import os
import psutil
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from importlib import metadata
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DDRAGON_PORT, ROOT, WORK, proj_dir, project_from_library, viewer_port  # noqa: E402

HERE = Path(__file__).resolve().parent
PY = sys.executable
LOGS = WORK / "logs"
TRACES = WORK / "trace"
PASSED = WORK / "passed.json"    # for each suite: the files it used when it last passed, and what was in them
TIMES = WORK / "times.json"      # how long each took the last time (the longest are started first)
HEADROOM = 33                    # percent of the whole PC the tests may use on top of what the PC does anyway (a third of it)...
LIMIT = 85                       # ...but no suite is started while the whole PC is this busy


class Suite(NamedTuple):
    kind: str                # "browser": gets a viewer on a copy of the fake library; "plain": drives things itself
    parts: tuple = ()        # run side by side; the script gets the part's name as its argument
    reuse: bool = False      # a normal run skips it when everything it depends on is as it was when it last passed (see main)
    real: bool = False       # uses the real graphics-card recorder or opens real windows: not while a League game is on (see main)


# (the order here only numbers the slots)
SUITES = {
    "app": Suite("plain"),                    # the whole app: starts, one copy only, restarts on changes, installs packages
    "app2": Suite("plain"),                   # the whole app recording a game (never restarting during one), status in the viewer
    "app3": Suite("plain", ("relaunch", "console")),   # a launcher replacing itself, crashes, launcher killed, Start lolrec.bat
    "ui": Suite("browser"),                   # the big browser test, part 1: timeline, seeking, dragging, zoom, shortcuts, frame steps
    "ui2": Suite("browser"),                  # part 2: History, event rows, player controls, deleting games, settings
    "resize": Suite("browser"),               # resizable panes
    "volume": Suite("browser"),               # volume controls under stress + mouse wheel
    "follow": Suite("browser"),               # live highlight of the current event
    "leftcol": Suite("browser"),              # left column minimum width, filter order, events column minimum
    "layout": Suite("browser"),               # window fit, controls under the video, volume slider
    "clips": Suite("browser"),                  # clip export: range, quality, frame accuracy, size target, Clips tab
    "clips2": Suite("browser"),               # delete clips from the list
    "api": Suite("browser"),                  # viewer HTTP API, security guards, retention, icons, names
    "buttons": Suite("browser", ("100", "110", "125", "150", "175"), reuse=True),   # every button, measured in screen pixels
    "window": Suite("browser", ("app", "dialog"), real=True),     # lolrec's own app window, and Windows' folder window
    "capture": Suite("plain", ("video", "sound", "edges"), real=True),   # the real recorder films real test windows
    "mend": Suite("plain"),                   # tiny holes in the game's sound are smoothed over, real silences left alone
    "loading": Suite("plain"),                # recording starts on the loading screen, against a mock League, in real time
    "session": Suite("plain"),                # recorder against a fake game (also: recording stops when the game closes)
    "save": Suite("plain"),                   # saving never hangs or loses a recording; a stopped picture is started again
    "edge": Suite("plain"),                   # recorder edge cases: replays, game-mode filter, game never starts
    "diag": Suite("plain"),                   # the log says what happened, and the zip somebody can send
    "export": Suite("plain"),                   # clip export: no quality or size limit makes a clip much bigger than the recording
    "logic": Suite("plain"),                  # multikills as the game counts them; config.json holds only your own choices
    "package": Suite("plain", reuse=True),                  # build.py makes lolrec.exe; it runs alone in an empty folder, records, clips
    "move": Suite("plain"),                   # a new games / clips folder: the videos move there, and nothing gets lost
}
FIXTURE_SLOT = 99                # where fixture.py makes the fake game library
# children print champion names etc.; make them UTF-8 whatever Python/Windows locale runs them
ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "LOLREC_TEST_NO_PROC": "1"}
ENV.pop("LOLREC_DATA", None)               # (every suite and every test viewer gets its own slot's)
ENV.pop("LOLREC_TEST_DESKTOP_LOG", None)   # (common.py set slot 0's here; each suite sets its own slot's)
_print_lock = threading.Lock()


class Job(NamedTuple):
    suite: str
    part: str
    slot: int

    @property
    def name(self):
        return f"{self.suite}:{self.part}" if self.part else self.suite


JOBS = [Job(suite, part, slot) for slot, (suite, part) in
        enumerate(((s, p) for s, spec in SUITES.items() for p in (spec.parts or ("",))), start=1)]
# every port the tests listen on or must find empty: viewers, mock League APIs (29990 session, 29991 loading, 29994 edge,
# 29995 app2, 29996 package), mock Data Dragon, "no API here" (29993)
PORTS = (*[viewer_port(j.slot) for j in JOBS], 29990, 29991, DDRAGON_PORT, 29993, 29994, 29995, 29996)


# ------------------------------------------------------------------ what has changed since a suite last passed

def snapshot() -> dict:
    """Every file of the project (not what is generated), by path: a fingerprint of its content."""
    skip = {".git", ".work", "__pycache__", "build", "dist", "docs", "games", "cache", "logs"}
    out = {}
    for folder, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in skip]
        for name in files:
            f = Path(folder, name)
            out[f.relative_to(ROOT).as_posix()] = hashlib.sha1(f.read_bytes()).hexdigest()
    return out


def environment() -> str:
    """What else decides how a test comes out: this Python and the packages the tests drive."""
    found = [sys.version, os.environ.get("LOLREC_FFMPEG", "")]
    for name in ("playwright", "imageio-ffmpeg", "flask", "requests", "psutil", "pyinstaller"):
        try:
            found.append(f"{name} {metadata.version(name)}")
        except metadata.PackageNotFoundError:
            found.append(f"no {name}")
    found += windows_versions()
    return "; ".join(found)


def windows_versions() -> list[str]:
    """Windows' build, Edge and the graphics driver: an update of any of them can change how a page is drawn or how the exe
    runs, with no file of ours changed."""
    import winreg
    asked = (("Windows", winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", ("CurrentBuild", "UBR")),
             ("Edge", winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Edge\BLBeacon", ("version",)))
    out = []
    for label, root, path, names in asked:
        try:
            with winreg.OpenKey(root, path) as key:
                out.append(f"{label} " + ".".join(str(winreg.QueryValueEx(key, n)[0]) for n in names))
        except OSError:
            out.append(f"no {label} version")
    display = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    for i in range(6):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{display}\\{i:04d}") as key:
                out.append(f"graphics {winreg.QueryValueEx(key, 'DriverDesc')[0]} {winreg.QueryValueEx(key, 'DriverVersion')[0]}")
        except OSError:
            pass
    return out


def digest(deps, files: dict, env: str) -> str:
    text = env + "".join(f"\n{d} {files.get(d, '(gone)')}" for d in sorted(deps))
    return hashlib.sha1(text.encode()).hexdigest()


# The exe suite builds from every file, so "what it used" would be everything and it would run after any change. It is run
# for changes to what can differ between the exe and the source: how it is built, started and finds its files, what it
# imports, what it asks of ffmpeg (the exe carries a cut-down one), and anything printed (the exe has no console).
EXE_WHOLE = ("build.py", "requirements.txt", "requirements-build.txt", "app.pyw", "lolrec/launcher.py", "lolrec/config.py",
             "lolrec/winsys.py", "lolrec/ffmpegutil.py", "lolrec/capture.py", "lolrec/clips.py", "lolrec/procaudio.py",
             "tests/test_package.py", "tests/common.py", "tests/run_all.py")
EXE_LINES = re.compile(r"^\s*(import|from)\s|FROZEN|BUNDLE|\bROOT\b|_MEIPASS|__file__|sys\.(executable|argv|stdout|stderr|stdin)"
                       r"|\bprint\(|ffmpeg", re.I)


def exe_inputs(files: dict, env: str) -> str:
    text = [env, *(f"{f} {files.get(f, '(gone)')}" for f in EXE_WHOLE)]
    for f in sorted(files):
        if f.startswith(("lolrec/", "web/")):
            text.append(f)                                   # (a file added or removed)
        if f.startswith("lolrec/") and f.endswith(".py"):
            lines = (ROOT / f).read_text(encoding="utf-8", errors="replace").splitlines()
            text += [ln.strip() for ln in lines if EXE_LINES.search(ln)]
    slim = ROOT / "build" / "ffmpeg" / "ffmpeg.exe"
    if slim.is_file():
        text.append(f"ffmpeg {slim.stat().st_size} {slim.stat().st_mtime_ns}")
    return hashlib.sha1("\n".join(text).encode()).hexdigest()


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def fingerprint(job: Job, deps, files: dict, env: str, library: str) -> str:
    """Of everything that decides how this suite comes out (deps: the files it used)."""
    if job.suite == "package":
        return exe_inputs(files, env)
    return digest(deps, files, env + (library if SUITES[job.suite].kind == "browser" else ""))


def unchanged(job: Job, record: dict, files: dict, env: str, library: str) -> bool:
    """Did this suite pass with exactly what is there now?"""
    last = record.get(job.name)
    return bool(last) and last["digest"] == fingerprint(job, last["deps"], files, env, library)


# ------------------------------------------------------------------ running

def wait_http(url, timeout=30):
    end = time.time() + timeout
    address = urllib.parse.urlsplit(url)
    while time.time() < end:
        try:
            # is anything listening? Asked with a short time-out, as Windows takes 2 s to say no. The answer itself gets
            # all the time it needs: on a busy PC a first answer is slow, and asking again and again would make it slower.
            socket.create_connection((address.hostname, address.port), timeout=0.25).close()
            urllib.request.urlopen(url, timeout=timeout).read()
            return True
        except Exception:
            time.sleep(0.05)
    return False


def league_game_running() -> bool:
    """Is a League game on? (Only the names of the programs are looked at, as lolrec itself does: lolrec/proc.py.)"""
    return any((p.info["name"] or "").lower() in {"league of legends.exe", "league of legends"} for p in psutil.process_iter(["name"]))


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


def traced(env: dict, out: Path) -> dict:
    """The environment that makes a test (and everything it starts) note which files it uses, into `out`."""
    out.unlink(missing_ok=True)
    path = os.pathsep.join(p for p in (str(HERE / "trace"), env.get("PYTHONPATH")) if p)
    return {**env, "PYTHONPATH": path, "LOLREC_TEST_TRACE": str(out)}


def used_files(trace: Path) -> set:
    try:
        return set(trace.read_text(encoding="utf-8").split("\n")) - {""}
    except OSError:
        return set()


def run_script(script, args, slot, log, env):
    """Run a test script in its slot; its output goes to `log`. Returns True if it passed."""
    with open(log, "w", encoding="utf-8") as f:
        return subprocess.run([PY, script, *args], cwd=HERE, env={**env, "LOLREC_TEST_SLOT": str(slot)},
                              stdout=f, stderr=subprocess.STDOUT).returncode == 0


def log_of(name: str) -> Path:
    return LOGS / f"{name.replace(':', '-')}.log"


def library_contents(games: Path) -> str:
    """What is in the fake library, without what differs from one run to the next (names made from the time, folders)."""
    out = []
    for f in sorted((games.parent / "library" / "games").glob("*.json")):
        g = json.loads(f.read_text(encoding="utf-8"))
        for key in ("id", "folder", "startedAt"):
            g.pop(key, None)
        (g.get("video") or {}).pop("file", None)
        out.append(json.dumps(g, sort_keys=True))
    return hashlib.sha1("".join(sorted(out)).encode()).hexdigest()


def make_library():
    """Run fixture.py. Returns {"games": the folder the browser suites copy (None = it failed), "library": what is in it,
    "deps": the files that made it}."""
    log, trace = log_of("fixture"), TRACES / "fixture.txt"
    ok = run_script("fixture.py", [], FIXTURE_SLOT, log, traced(ENV, trace))
    if not ok:
        with _print_lock:
            print("FAIL   fixture (makes the browser suites' fake library)\n" + log.read_text(encoding="utf-8", errors="replace"))
        return {"games": None, "library": "none", "deps": []}
    games = proj_dir(FIXTURE_SLOT) / "games"
    deps = used_files(trace) | {"tests/fixture.py", "tests/common.py", "tests/run_all.py", "tests/trace/sitecustomize.py"}
    return {"games": games, "library": library_contents(games), "deps": sorted(deps)}


def fixture_record(made: dict, files: dict, env: str) -> dict:
    """What PASSED keeps about the fake library: what it was made from, and what is in it."""
    deps = [d for d in made["deps"] if d in files]
    return {"deps": deps, "digest": digest(deps, files, env), "library": made["library"]}


def run_job(job: Job, library):
    """One suite (or part) in its own slot. Returns (passed, seconds, files it used)."""
    log, trace = log_of(job.name), TRACES / f"{job.name.replace(':', '-')}.txt"
    # (the exe suite's inputs are not noted but listed, see exe_inputs; and PyInstaller should not see the test folder)
    env = ENV if job.suite == "package" else traced(ENV, trace)
    t0, ok, viewer, extra = time.time(), False, None, set()
    try:
        if SUITES[job.suite].kind == "browser":
            games = library.result()["games"]
            extra = {"tests/fixture.py", "tests/mock_ddragon.py"}
            if games is None:
                log.write_text("not run: the test library could not be built (see the fixture's output above)\n", encoding="utf-8")
                return ok, 0.0, set()
            t0 = time.time()
            proj = project_from_library(job.slot, games)
            desktop_log = WORK / f"desktop{job.slot}.log"
            desktop_log.unlink(missing_ok=True)   # "Show in folder" / "Copy file" are logged here, never really done
            viewer = subprocess.Popen([PY, "viewer.py"], cwd=proj, stdout=open(WORK / f"viewer{job.slot}.log", "w", encoding="utf-8"),
                                      stderr=subprocess.STDOUT,
                                      env={**env, "LOLREC_TEST_DESKTOP_LOG": str(desktop_log), "LOLREC_DATA": str(proj)})
            if not wait_http(f"http://127.0.0.1:{viewer_port(job.slot)}/api/config"):
                log.write_text(f"the viewer did not start - see tests/.work/viewer{job.slot}.log\n", encoding="utf-8")
                return ok, time.time() - t0, set()
        ok = run_script(f"test_{job.suite}.py", [job.part] if job.part else [], job.slot, log, env)
        used = used_files(trace) | extra | {"tests/run_all.py", "tests/common.py", "tests/trace/sitecustomize.py", f"tests/test_{job.suite}.py"}
        return ok, time.time() - t0, used
    finally:
        if viewer:
            viewer.terminate()
            try: viewer.wait(5)
            except Exception: viewer.kill()


def report(job: Job, ok: bool, secs: float, verbose: bool) -> None:
    try:
        text = log_of(job.name).read_text(encoding="utf-8", errors="replace").rstrip()
    except OSError:
        text = "(no output)"
    checks = len(re.findall(r"^(PASS |ok   )", text, re.M))
    with _print_lock:
        print(f"{'ok  ' if ok else 'FAIL'}   {job.name:18} {secs:5.1f} s" + (f"   {checks} checks" if checks else ""), flush=True)
        if verbose or not ok:
            print(text + "\n", flush=True)


def run(jobs, at_once: int, verbose: bool, files: dict, env_key: str, made=None):
    """Run the jobs, longest first, as many together as the processor can carry. Returns the names of those that failed."""
    names = {j.name for j in JOBS} | {"fixture"}
    record = {k: v for k, v in read_json(PASSED).items() if k in names}
    times = read_json(TIMES)
    waiting = sorted(jobs, key=lambda j: -times.get(j.name, 99))
    running, failed = {}, []
    ddragon = None
    with ThreadPoolExecutor(max_workers=len(jobs) + 1) as ex:
        library = None
        try:
            if any(SUITES[j.suite].kind == "browser" for j in jobs):
                ddragon = subprocess.Popen([PY, "mock_ddragon.py"], cwd=HERE, env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                library = ex.submit(lambda: made or make_library())     # (made: already done while choosing the suites)
                if not wait_http(f"http://127.0.0.1:{DDRAGON_PORT}/api/versions.json"):
                    print("the mock Data Dragon server did not start")
                    return [j.name for j in jobs]
            ceiling = min(psutil.cpu_percent(0.5) + HEADROOM, LIMIT)     # (what the PC is doing without us, and then some)
            last_start = 0.0
            while waiting or running:
                # The next suite starts only while the whole PC is less busy than the ceiling (what League or anything else is doing
                # counts too): most suites mostly wait, so many of them overlap, and the processor is never pinned. One suite always
                # runs, and a new one is given a moment to show what it costs before another follows.
                busy = psutil.cpu_percent(None)
                for job in list(waiting):
                    if len(running) >= at_once or (running and (busy >= ceiling or time.time() - last_start < 0.5)):
                        break
                    if SUITES[job.suite].kind == "browser" and not library.done():
                        continue
                    running[ex.submit(run_job, job, library)] = job
                    waiting.remove(job)
                    last_start = time.time()
                    break
                pending = [library] if library and not library.done() else []
                done, _ = wait([*running, *pending], timeout=0.25 if waiting else None, return_when=FIRST_COMPLETED)
                for future in done:
                    job = running.pop(future, None)
                    if job is None:
                        continue
                    try:
                        ok, secs, used = future.result()
                    except Exception as e:     # the runner itself, not the test
                        ok, secs, used = False, 0.0, set()
                        log_of(job.name).write_text(f"run_all could not run it: {type(e).__name__}: {e}\n", encoding="utf-8")
                    report(job, ok, secs, verbose)
                    if ok:
                        times[job.name] = round(secs, 1)
                        deps = sorted(used & files.keys())
                        inside = library.result()["library"] if SUITES[job.suite].kind == "browser" else ""
                        record[job.name] = {"deps": deps, "digest": fingerprint(job, deps, files, env_key, inside)}
                    else:
                        failed.append(job.name)
                        record.pop(job.name, None)
                    PASSED.write_text(json.dumps(record), encoding="utf-8")
                    TIMES.write_text(json.dumps(times), encoding="utf-8")
            if library and library.result()["games"] is not None:     # (also after --all: never keep an old one)
                record["fixture"] = fixture_record(library.result(), files, env_key)
                PASSED.write_text(json.dumps(record), encoding="utf-8")
        finally:
            if ddragon:
                ddragon.terminate()
                try: ddragon.wait(5)
                except Exception: ddragon.kill()
    return failed


def main(argv):
    if "--list" in argv:
        print("\n".join(f"{n}  ({', '.join(s.parts)})" if s.parts else n for n, s in SUITES.items())); return 0
    at_once = 99
    if "-j" in argv:
        i = argv.index("-j"); at_once = max(1, int(argv[i + 1])); argv = argv[:i] + argv[i + 2:]
    named = [a for a in argv if not a.startswith("-")]
    bad = [n for n in named if n not in SUITES and n not in {j.name for j in JOBS}]
    if bad:
        print("unknown suite(s):", ", ".join(bad), "- try --list"); return 2
    busy = busy_ports()
    if busy:
        print("These test ports are already in use:", ", ".join(map(str, busy)))
        print("Probably a test run is still going (or was interrupted). Close it - or end the stray python.exe in Task Manager -"
              " and try again.")
        return 2
    LOGS.mkdir(parents=True, exist_ok=True)
    TRACES.mkdir(parents=True, exist_ok=True)
    t_start = time.time()
    compileall.compile_dir(ROOT / "lolrec", quiet=2)     # copies of the app take this along (see common._IGNORE)
    files, env_key = snapshot(), environment()
    skipped, made = [], None
    fresh = "--fresh" in argv
    if named:                                   # asked for by name: run them, changed or not
        jobs = [j for j in JOBS if j.suite in named or j.name in named]
    else:
        # What may be left out: with --changed every suite whose files are as they were when it passed; in a normal run only the
        # suites that say so (SUITES: reuse), which are the heavy ones and depend on nothing but files and versions (--fresh: none)
        candidates = [] if fresh else [j for j in JOBS if "--changed" in argv or SUITES[j.suite].reuse]
        jobs = list(JOBS)
        if candidates:
            record = read_json(PASSED)
            # what is in the fake library now? (made again only if a file that makes it has changed)
            last = record.get("fixture")
            if last and last["digest"] == digest(last["deps"], files, env_key):
                inside = last["library"]
            else:
                made = make_library()
                inside = made["library"]
                if made["games"] is not None:
                    record["fixture"] = fixture_record(made, files, env_key)
                    PASSED.write_text(json.dumps(record), encoding="utf-8")
            skipped = [j.name for j in candidates if unchanged(j, record, files, env_key, inside)]
            jobs = [j for j in JOBS if j.name not in skipped]
    held = []
    if any(SUITES[j.suite].real for j in jobs) and league_game_running():
        # These film the screen with the graphics card's encoder and open windows: during a game they would slow the recording
        # of that game (and its game down), and what they measure would be the game's, not lolrec's.
        held = [j for j in jobs if SUITES[j.suite].real]
        jobs = [j for j in jobs if j not in held]
        print("A League game is on, so these are not run now (they use the graphics card's recorder and open windows, which would "
              "disturb the game and its recording, and be thrown off by it): " + ", ".join(j.name for j in held) + ". Run again after the game.")
    if skipped:
        print(f"Not run again, as nothing they depend on has changed since they passed ({len(skipped)}): " + ", ".join(skipped))
    if not jobs:
        print("\nNothing has changed since it passed." + ("" if "--changed" not in argv else " (A quick check: only a full run counts.)")); return 0
    print(f"Python {sys.version.split()[0]} - running {len(jobs)}", flush=True)
    failed = run(jobs, at_once, "-v" in argv, files, env_key, made)
    times = read_json(TIMES)
    slowest = sorted((j.name for j in jobs if j.name in times and j.name not in failed), key=lambda n: -times[n])[:5]
    print("\nSlowest: " + ", ".join(f"{n} {times[n]:.0f}s" for n in slowest))
    print(f"Total: {time.time() - t_start:.0f} s")
    if failed:
        print("\nFAILED: " + ", ".join(failed))
    elif held:
        print(f"\nPASSED the {len(jobs)} that ran. NOT a full run: {', '.join(j.name for j in held)} were not run, as a League game is on.")
    elif named or (skipped and "--changed" in argv):
        print(f"\nPASSED the {len(jobs)} that ran. Not a full run: before calling a change done, run  py tests/run_all.py")
    else:
        print("\nALL SUITES PASSED" + (" (a full run: the others passed before, and nothing they depend on has changed; --fresh runs them too)" if skipped else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
