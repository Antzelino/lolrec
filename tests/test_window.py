"""lolrec's own window: the command that opens it is Edge/Chrome in "app" mode with a profile of its own, the tray's
"Open lolrec" asks for it, and the real window appears, is called "LoL Recorder", and leaves nothing running when closed.
(The real windows are opened for a few seconds on a desktop of the tests' own that is never on screen - see hidden_desktop.py;
they never touch your own browser or its profile.)

Parts, so that run_all can run them side by side:
    py test_window.py app        # the window itself
    py test_window.py dialog     # Windows' folder window behind "Browse..." """
import ctypes
import json
import sys
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BASE, DESKTOP_LOG, PROJ
from hidden_desktop import HiddenDesktop

sys.path.insert(0, str(PROJ))
import psutil                                         # noqa: E402
from lolrec import winsys                             # noqa: E402

res = []
PARTS = sys.argv[1:] or ["app", "dialog"]


def ok(c, m):
    res.append(bool(c))
    print(("PASS " if c else "FAIL ") + m, flush=True)


cmd = winsys.app_window_command(BASE + "/")
if sys.platform != "win32" or cmd is None:
    print("SKIPPED: no Edge or Chrome here")
    raise SystemExit(0)

ok(Path(cmd[0]).name in ("msedge.exe", "chrome.exe"), f"the window is made by {Path(cmd[0]).name}")
ok(f"--app={BASE}/" in cmd, "it opens the viewer as an app (no tabs, no address bar)")
profile = [a for a in cmd if a.startswith("--user-data-dir=")]
ok(profile and Path(profile[0].split("=", 1)[1]) == PROJ / "cache" / "window",
   "with a profile of its own inside lolrec's cache folder (your own browser, its tabs and its sign-ins are not touched)")
ok("--disable-background-mode" in cmd, "and it does not stay running in the background after you close it")

# Edge's pop-up over selected text is switched off in that profile, keeping whatever else is in it
pf = PROJ / "cache" / "window" / "Default" / "Preferences"
pf.parent.mkdir(parents=True, exist_ok=True)
pf.write_text(json.dumps({"other": 1, "edge_quick_search": {"x": 2}}), encoding="utf-8")
winsys.prepare_window_profile()
ok(json.loads(pf.read_text(encoding="utf-8")) == {"other": 1, "edge_quick_search": {"x": 2, "show_mini_menu": False}},
   "the selection pop-up is switched off in the window's profile, the rest of it is kept")
pf.unlink()
winsys.prepare_window_profile()
ok(json.loads(pf.read_text(encoding="utf-8"))["edge_quick_search"] == {"show_mini_menu": False}, "also on a brand-new profile")

# size and place are always given: the remembered ones if usable, else the default in the middle of the main screen
def _args():
    c = winsys.app_window_command(BASE + "/")
    size = next(a for a in c if a.startswith("--window-size=")).split("=")[1].split(",")
    pos = next(a for a in c if a.startswith("--window-position=")).split("=")[1].split(",")
    return [int(x) for x in size], [int(x) for x in pos]
size, pos = _args()
ok(size[0] <= 1500 and size[1] <= 920 and size[0] >= 800, "a first start asks for the starting size and place")
pf.write_text(json.dumps({"browser": {"app_window_placement": {"x": {"left": 30, "top": 40, "right": 1230, "bottom": 940}}}}), encoding="utf-8")
ok(_args() == ([1200, 900], [30, 40]), "once a place is saved, the window opens where and how big it was left")
pf.write_text(json.dumps({"browser": {"app_window_placement": {"x": {"left": 90000, "top": 40, "right": 91200, "bottom": 940}}}}), encoding="utf-8")
ok(_args() == (size, pos), "a place on a screen that is gone falls back to the default")
pf.unlink()
winsys.prepare_window_profile()

# the tray's "Open lolrec": under the tests it is only logged
winsys.open_viewer(BASE + "/")
ok(f"open-viewer\t{BASE}/" in DESKTOP_LOG.read_text(encoding="utf-8"), "'Open lolrec' asks to open the viewer (only logged under the tests)")

PROFILE = PROJ / "cache" / "window"
desk = HiddenDesktop()      # the real windows open there: never in front of you
user32 = ctypes.windll.user32
proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class Entry(ctypes.Structure):          # PROCESSENTRY32W
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t),
                ("module", wintypes.DWORD), ("threads", wintypes.DWORD), ("parent", wintypes.DWORD), ("priority", ctypes.c_long),
                ("flags", wintypes.DWORD), ("name", ctypes.c_wchar * 260)]


def pids_named(names):
    """Process numbers by program name, from Windows' own list (a few ms; asking every process for its command line
    through psutil takes about a second each time, which was most of this suite's running time)."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    for fn in (k.Process32FirstW, k.Process32NextW):
        fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    snap = k.CreateToolhelp32Snapshot(2, 0)             # TH32CS_SNAPPROCESS
    e = Entry(dwSize=ctypes.sizeof(Entry))
    out, more = [], k.Process32FirstW(snap, ctypes.byref(e))
    while more:
        if e.name.lower() in names:
            out.append(e.pid)
        more = k.Process32NextW(snap, ctypes.byref(e))
    k.CloseHandle(snap)
    return out


def browser_pids():
    """Every process of the browser that uses lolrec's window profile (Edge starts a second copy of itself, so we cannot
    just follow the process we started)."""
    out = set()
    for pid in pids_named({Path(cmd[0]).name.lower()}):
        try:
            if any(str(PROFILE) in str(a) for a in psutil.Process(pid).cmdline()):
                out.add(pid)
        except psutil.Error:
            pass
    return out


def tree_windows():
    """Visible windows of that browser: [(hwnd, title)]."""
    pids = browser_pids()
    found = []

    def each(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            if buf.value:
                found.append((int(hwnd), buf.value))
        return True
    user32.EnumWindows(proto(each), 0)
    return found


def wait(cond, secs, what):
    end = time.time() + secs
    while time.time() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.05)
    return None


def app_part():
    # the real window (on the hidden desktop, and off to the side there too)
    desk.start(cmd + ["--window-position=-3000,100"])
    w = wait(lambda: [x for x in tree_windows() if x[1] == winsys.PAGE_TITLE], 25, "the window")
    ok(w, f"the window appears and is called exactly {winsys.PAGE_TITLE!r}: {tree_windows()}")
    if w:
        def prefs():   # (Edge rewrites this file now and then while it runs: a read at that moment is refused, so try again)
            try: return [json.loads(pf.read_text(encoding="utf-8"))]
            except (PermissionError, ValueError): return None
        kept = (wait(prefs, 10, "Edge's settings file") or [{}])[0].get("edge_quick_search", {}).get("show_mini_menu")
        ok(kept is False, f"the real window starts with the setting in place ({kept})")
        user32.PostMessageW(w[0][0], 0x0010, 0, 0)       # WM_CLOSE: what the X button does
        gone = wait(lambda: not browser_pids(), 20, "exit")
        ok(gone, f"closing the window ends it completely (still running: {sorted(browser_pids())})")
    for pid in browser_pids():                           # (only if something went wrong)
        try:
            psutil.Process(pid).kill()
        except psutil.Error:
            pass

    # "Quit lolrec": the window is closed with it (found by its profile, so no other browser window is ever touched)
    desk.start(cmd + ["--window-position=-3000,100"])
    w = wait(lambda: [x for x in tree_windows() if x[1] == winsys.PAGE_TITLE], 25, "the window")
    ok(w, "the window is open again")
    if w:
        # the tray's "Open lolrec" / a click on a notification while the window is open: that window is used, never a second
        ok(winsys._focus_viewer_window() and len([x for x in tree_windows() if x[1] == winsys.PAGE_TITLE]) == 1,
           "with the window open, opening lolrec uses that window (even where Windows does not let it come to the front)")
        n = winsys.close_app_windows()
        ok(n >= 1, f"quitting finds lolrec's window ({n})")
        gone = wait(lambda: not browser_pids(), 20, "exit")
        ok(gone, f"...and closes it (still running: {sorted(browser_pids())})")
    for pid in browser_pids():
        try:
            psutil.Process(pid).kill()
        except psutil.Error:
            pass


if "app" in PARTS:
    try:
        desk.run(app_part)
    finally:   # a crash in the middle must not leave the test's Edge running (it would keep the test folder locked)
        for pid in browser_pids():
            try:
                psutil.Process(pid).kill()
            except psutil.Error:
                pass

if "dialog" in PARTS:
    # "Browse..." in Settings: Windows' real folder window. It opens on the test folder, and its buttons are pressed for it
    # (the tests of the page only pretend to choose a folder).
    import threading                                      # noqa: E402


    def child_windows(hwnd):
        """The window classes of everything inside a window."""
        found = set()

        def each(child, _):
            name = ctypes.create_unicode_buffer(100)
            user32.GetClassNameW(wintypes.HWND(child), name, 100)
            found.add(name.value)
            return True
        user32.EnumChildWindows(wintypes.HWND(hwnd), proto(each), 0)
        return found


    def folder_window(button):
        """Open the folder window, press `button` (1 = Select folder, 2 = Cancel). Returns (window found, its answer)."""
        title = f"lolrec test: choose a folder ({button})"
        answer = {}
        t = threading.Thread(target=lambda: answer.update(path=desk.run(winsys._folder_dialog, str(PROJ / "games"), title)),
                             daemon=True)
        t.start()
        user32.FindWindowW.restype = wintypes.HWND
        hwnd = wait(lambda: user32.FindWindowW("#32770", title), 15, "the folder window")
        # A button pressed before it has finished loading makes Windows report a failure instead of an answer, and on a
        # busy PC that takes a while: wait for its list and tree of folders (the last parts to appear), then a moment.
        wait(lambda: hwnd and {"SHELLDLL_DefView", "SysTreeView32"} <= child_windows(hwnd), 20, "the folders in it")
        time.sleep(0.4)
        if hwnd:
            user32.PostMessageW(wintypes.HWND(hwnd), 0x0111, button, 0)      # WM_COMMAND
        t.join(10)
        return bool(hwnd), answer.get("path", "no answer")


    found, path = desk.run(folder_window, 1)
    ok(found and path == str(PROJ / "games"), f"the folder window opens at the current folder, and 'Select folder' returns it: {path!r}")
    found, path = desk.run(folder_window, 2)
    ok(found and path is None, f"Cancel chooses nothing: {path!r}")

desk.close()
fails = res.count(False)
print(f"{res.count(True)} passed, {fails} failed")
raise SystemExit(1 if fails else 0)
