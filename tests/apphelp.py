"""Running the whole lolrec app (launcher + recorder + viewer, as "Start lolrec.bat" does) in a test
slot. There is no tray icon under the tests, and every desktop action (opening the browser, notifications, the Windows
start-up list) is only written to the slot's desktop log (see common.py)."""
import json
import os
import re
import subprocess
import sys
import time

import psutil
import requests

from common import BASE, DESKTOP_LOG, PORT, PROJ, SLOT, WORK, fresh_project, test_config

LOG = PROJ / "logs" / "lolrec.log"
PIP_LOG = WORK / f"fakepip{SLOT}.log"
FAKE_PIP = WORK / f"fakepip{SLOT}.py"
T0 = time.time()


def ok(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        print("---- end of logs/lolrec.log ----\n" + log_text()[-3000:])
        raise AssertionError(m)


def log_text() -> str:
    try:
        return LOG.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def desktop() -> str:
    try:
        return DESKTOP_LOG.read_text(encoding="utf-8")
    except OSError:
        return ""


def setup(**cfg):
    """A fresh app copy in this slot with the test config (+ cfg)."""
    fresh_project()
    (PROJ / "config.json").write_text(json.dumps(test_config(PROJ, PORT) | cfg))
    DESKTOP_LOG.unlink(missing_ok=True)
    PIP_LOG.unlink(missing_ok=True)
    FAKE_PIP.write_text("import sys, os\nwith open(os.environ['LOLREC_TEST_PIP_LOG'], 'a') as f: f.write(' '.join(sys.argv[1:]) + '\\n')\n")


ENV = {**os.environ, "LOLREC_TEST_DESKTOP_LOG": str(DESKTOP_LOG), "LOLREC_TEST_NO_PROC": "1",
       "LOLREC_TEST_PIP": str(FAKE_PIP), "LOLREC_TEST_PIP_LOG": str(PIP_LOG)}


def start(*args) -> subprocess.Popen:
    """py app.pyw <args> in the app copy (what a double-click / Windows start-up run, but with a console Python)."""
    return subprocess.Popen([sys.executable, "app.pyw", *args], cwd=PROJ, env=ENV,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def status():
    try:
        # (0.25 s to connect: Windows takes 2 s to say that nothing listens, which made every "is it up yet?" that slow)
        return requests.get(BASE + "/api/status", timeout=(0.25, 2)).json()
    except Exception:
        return None


def wait(cond, timeout, what):
    end = time.time() + timeout
    while time.time() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.05)
    ok(False, f"timed out ({timeout} s) waiting for: {what}")


def app_up(timeout=30, not_pid=None):
    """Wait until the app's viewer answers and the recorder waits for a game; returns the app's process id."""
    def up():
        s = status()
        return s and s.get("recorder") and s["state"] == "waiting" and s["pid"] != not_pid and s
    return wait(up, timeout, "the app to be up" + (f" again (not process {not_pid})" if not_pid else ""))["pid"]


def launcher_pids() -> list:
    return [int(p) for p in re.findall(r"=== lolrec launcher \(process (\d+)", log_text())]


def touch(rel: str, extra: str = "\n") -> None:
    """Change a file of the app copy, as an update or an edit would."""
    with open(PROJ / rel, "a", encoding="utf-8") as f:
        f.write(extra)


def ours(p: psutil.Process) -> bool:
    """Is it a lolrec of this test copy? The process numbers used here come from the log and outlive their programs, and
    Windows soon gives an ended program's number to another one: anything of anybody's."""
    return os.path.normcase(p.cwd()) == os.path.normcase(str(PROJ)) and any("app.pyw" in a for a in p.cmdline())


def kill(pid) -> None:
    try:
        p = psutil.Process(pid)
        if ours(p):
            p.kill()
    except psutil.Error:
        pass


def alive(pid) -> bool:
    """Is this lolrec of the test copy still running?"""
    try:
        p = psutil.Process(pid)
        return p.status() != psutil.STATUS_ZOMBIE and ours(p)
    except psutil.Error:
        return False


def cleanup() -> None:
    """Never leave a test app running (it would keep the slot's port busy)."""
    s = status()
    for pid in launcher_pids() + ([s["pid"]] if s else []):
        kill(pid)
