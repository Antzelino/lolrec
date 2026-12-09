"""The lolrec app's life cycle: starting, one copy only, restarting itself when its code or requirements.txt change,
(A launcher that replaces itself, crashes, closing when the launcher is gone, Start lolrec.bat: test_app3.py.
Recording inside the app, and that it never restarts during a game: test_app2.py.)"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from apphelp import (LOG, PIP_LOG, PROJ, alive, app_up, cleanup, desktop, kill, launcher_pids, log_text, ok, setup,
                     start, status, touch, wait)
from common import BASE, PORT

setup()
try:
    # ---- start (like the Start-menu entry the first time: open the viewer, say hello)
    t = time.time()
    first = start("--supervise", "--open", "--welcome")
    pid1 = app_up()
    print(f"app up after {time.time() - t:.1f} s")
    d = desktop()
    ok(f"open-viewer\t{BASE}" in d, "the viewer is opened in the browser once the app is up")
    ok("notify\tlolrec is running" in d, "first start: a notification says lolrec is running")
    ok("autostart\toff" in d, "the Windows start-up list is synced with the setting (off in the test config)")
    ok((PROJ / "cache" / "packages.ok").is_file() and not PIP_LOG.exists(),
       "packages already installed: checked once, pip is not run")
    ok(LOG.is_file() and "lolrec started" in log_text() and f"Viewer running at http://127.0.0.1:{PORT}" in log_text(),
       "everything is written to logs/lolrec.log")
    s = status()
    ok(s["app"] == "lolrec" and s["recorder"] is True and s["warning"] is None, f"status: {s}")

    # ---- starting it again only opens the viewer
    t = time.time()
    again = start("--supervise", "--open")
    rc = again.wait(20)
    ok(rc == 0 and time.time() - t < 8, f"a second start exits at once ({time.time() - t:.1f} s, exit code {rc})")
    ok(desktop().count("open-viewer") == 2, "... and just opens the viewer")
    ok(status()["pid"] == pid1 and len(launcher_pids()) == 1, "... no second copy runs")
    again = start("--autostart")
    ok(again.wait(20) == 0 and desktop().count("open-viewer") == 2, "a Windows start-up while running: nothing happens")

    # ---- an edit/update of the code: it restarts itself to use it
    t = time.time()
    touch("lolrec/names.py")
    pid2 = app_up(not_pid=pid1)
    print(f"restarted after {time.time() - t:.1f} s")
    ok("files changed (names.py) - restarting" in log_text(), "code change -> the app restarted itself")
    ok(not alive(pid1) and len(launcher_pids()) == 1, "the old app process is gone; the same launcher goes on")
    ok(desktop().count("open-viewer") == 2 and desktop().count("lolrec is running") == 1,
       "a restart does not open the viewer or notify again")

    # ---- requirements.txt changed: the packages are installed before the app starts again
    touch("requirements.txt", "lolrec-test-missing-package>=1.0\n")
    pid3 = app_up(not_pid=pid2)
    pip = PIP_LOG.read_text() if PIP_LOG.exists() else ""
    ok("install" in pip and "-r" in pip and "requirements.txt" in pip, f"pip was run for requirements.txt: {pip.strip()!r}")
    ok("lolrec-test-missing-package" in log_text(), "the log says which package was missing")

    print("APP LIFE-CYCLE TESTS OK")
finally:
    cleanup()
