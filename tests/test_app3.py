"""The lolrec app's life cycle, part 2: a launcher that replaces itself (its own code changed), coming back after a
crash, closing when the launcher is gone, and Start lolrec.bat (the console start)."""
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from apphelp import (ENV, PROJ, alive, app_up, cleanup, desktop, kill, launcher_pids, log_text, ok, setup, start, status,
                     touch, wait)

setup()
try:
    start("--supervise", "--open")
    pid3 = app_up()
    # ---- the launcher's own code changed: a new launcher takes over
    old_launcher = launcher_pids()[-1]
    touch("lolrec/launcher.py")
    pid4 = app_up(not_pid=pid3, timeout=40)
    pids = launcher_pids()
    ok(len(pids) == 2 and pids[1] != old_launcher and alive(pids[1]),
       f"launcher code change -> a new launcher started ({pids})")
    wait(lambda: not alive(old_launcher), 10, "the old launcher to exit")

    # ---- a crash: the launcher starts the app again
    t = time.time()
    kill(pid4)
    pid5 = app_up(not_pid=pid4)
    print(f"back after a crash in {time.time() - t:.1f} s")
    ok("stopped unexpectedly" in log_text(), "the crash is logged")

    # ---- the launcher is killed: the app (idle) closes too, and lolrec can be started again
    kill(pids[1])
    wait(lambda: not alive(pid5), 15, "the app to close after its launcher was killed")
    ok(status() is None, "the viewer is gone too")
    ok(desktop().count("close-viewer") == 1, "quitting closed lolrec's window (the restarts before it did not)")
    again = start("--autostart")
    pid6 = app_up(not_pid=pid5)
    ok(desktop().count("open-viewer") == 1, "it can be started again (at Windows start-up: no browser)")

    # ---- Start lolrec.bat (the console start): already running -> opens the viewer
    console = lambda: subprocess.run([sys.executable, "-c", "import sys; from lolrec.launcher import console_start; "
                                      "sys.exit(console_start())"], cwd=PROJ, env=ENV, capture_output=True, text=True, timeout=90)
    r = console()
    ok(r.returncode == 0 and "already running" in r.stdout and desktop().count("open-viewer") == 2,
       f"Start lolrec.bat while running: opens the viewer ({r.stdout.strip()!r})")
    # ... and when it is not running: starts it in the background, then the console closes
    kill(launcher_pids()[-1])
    wait(lambda: not alive(pid6), 15, "the app to close")
    (PROJ / "cache" / "welcomed").unlink(missing_ok=True)
    t = time.time()
    r = console()
    print(r.stdout)
    ok(r.returncode == 0 and "lolrec is running" in r.stdout and time.time() - t < 30,
       f"Start lolrec.bat starts lolrec and returns ({time.time() - t:.1f} s)")
    pid7 = app_up()
    d = desktop()
    ok("shortcut" not in d and "lolrec.lnk" not in d, "... adds no Start-menu entry")
    ok(d.count("open-viewer") == 3 and d.count("notify\tlolrec is running") == 1, "... opens the viewer and says hello (first time)")
    print("APP LIFE-CYCLE TESTS (2) OK")
finally:
    cleanup()
