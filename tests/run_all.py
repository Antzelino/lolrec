"""Run the lolrec test suites.

    py tests/run_all.py            # everything
    py tests/run_all.py ui follow  # only these (names without 'test_')
    py tests/run_all.py --list

Use `py`, the same Python that recorder.bat / viewer.bat start (on Windows `python` can be a different install).
Each browser suite gets a brand-new copy of the app with a freshly generated library of fake games, a fake Riot
"Data Dragon" server (champion icons) and its own viewer process, so suites cannot disturb each other.
Needs:  py -m pip install -r requirements.txt -r requirements-dev.txt   and once:  py -m playwright install chromium
Screenshots are written to tests/.work/shots - look at them after changing anything visual.
"""
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BASE, DESKTOP_LOG, PROJ, WORK  # noqa: E402

HERE = Path(__file__).resolve().parent
PY = sys.executable
# name -> needs a running viewer on a fresh library?
SUITES = {
    "session": False,    # recorder against a fake game + fake OBS (also checks that recording stops when the game closes)
    "edge": False,       # recorder edge cases: replays, game-mode filter, game never starts
    "api": True,         # viewer HTTP API, security guards, retention, icons, names
    "ui": True,          # the big browser test: timeline, clips, History, settings ...
    "follow": True,      # live highlight of the current event
    "layout": True,      # window fit, controls under the video, volume slider
    "volume": True,      # volume controls under stress (M mid-drag, keyboard, reload, bad prefs) + mouse wheel
    "resize": True,      # resizable panes
    "leftcol": True,     # left column minimum width, filter order, 3-row events minimum
    "clips2": True,      # delete clips from the list
}


def wait_http(url, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(url, timeout=1).read()
            return True
        except Exception:
            time.sleep(0.3)
    return False


# every port the tests listen on or must find empty (viewer, mock League APIs, mock Data Dragon, "no OBS here", "no API here")
PORTS = (8799, 29989, 29990, 29991, 29992, 29993)
# children print champion names etc.; make them UTF-8 whatever Python/Windows locale runs them
ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}


def busy_ports():
    """Ports something already answers on. On Windows a leftover server from an interrupted run can share a port with a
    new one (SO_REUSEADDR), and the tests would then silently talk to the old one - so refuse to start instead."""
    busy = []
    for port in PORTS:
        with socket.socket() as s:
            s.settimeout(0.3)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                busy.append(port)
    return busy


def run(cmd, **kw):
    kw.setdefault("env", ENV)
    return subprocess.run([PY, *cmd], cwd=HERE, **kw)


def main(argv):
    if "--list" in argv:
        print("\n".join(SUITES)); return 0
    names = [a for a in argv if not a.startswith("-")] or list(SUITES)
    bad = [n for n in names if n not in SUITES]
    if bad:
        print("unknown suite(s):", ", ".join(bad), "- try --list"); return 2
    busy = busy_ports()
    if busy:
        print("These test ports are already in use:", ", ".join(map(str, busy)))
        print("Probably a test run is still going (or was interrupted). Close it - or end the stray python.exe in Task Manager -"
              " and try again.")
        return 2
    print("Python:", sys.version.split()[0], "-", PY)
    failed = []
    for name in names:
        print(f"\n===== {name} =====", flush=True)
        procs = []
        try:
            if SUITES[name]:
                if run(["make_library.py"], stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT).returncode != 0:
                    print("could not build the test library"); failed.append(name); continue
                procs.append(subprocess.Popen([PY, "mock_ddragon.py"], cwd=HERE, env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
                DESKTOP_LOG.unlink(missing_ok=True)   # "Show in folder" / "Copy file" are logged here, never really done
                procs.append(subprocess.Popen([PY, "viewer.py"], cwd=PROJ, stdout=open(WORK / "viewer.log", "w", encoding="utf-8"), stderr=subprocess.STDOUT,
                                              env={**ENV, "LOLREC_TEST_DESKTOP_LOG": str(DESKTOP_LOG)}))
                if not wait_http(BASE + "/api/config"):
                    print("the viewer did not start - see tests/.work/viewer.log"); failed.append(name); continue
            r = run([f"test_{name}.py"])
            out_bad = r.returncode != 0
        finally:
            for p in procs:
                p.terminate()
            for p in procs:
                try: p.wait(5)
                except Exception: p.kill()
        if out_bad:
            failed.append(name)
    print("\n" + ("ALL SUITES PASSED" if not failed else "FAILED: " + ", ".join(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
