"""Windows integration: start with Windows, message boxes, opening the viewer.

Standard library only (the launcher uses it before the packages are installed). Under the test runner every action is
only written to the test desktop log (see util.test_desktop), so tests never change the owner's PC."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import webbrowser
from pathlib import Path

from .config import DATA, FROZEN, ROOT
from .util import log, test_desktop

WINDOWS = sys.platform.startswith("win")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "lolrec"
ENTRY = ROOT / "app.pyw"
PAGE_TITLE = "LoL Recorder"      # the viewer's <title>; used to find its browser window
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def gui_python() -> str:
    """The windowless Python (pythonw.exe) next to the one running now: lolrec runs in the background with no console."""
    exe = Path(sys.executable)
    if WINDOWS:
        w = exe.with_name("pythonw.exe")
        if w.is_file():
            return str(w)
    return str(exe)


def console_python() -> str:
    exe = Path(sys.executable)
    if WINDOWS and exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").is_file():
        return str(exe.with_name("python.exe"))
    return str(exe)


def _quote(args) -> str:
    return subprocess.list2cmdline([str(a) for a in args])


def launch_command(*args) -> list:
    """The command that starts lolrec itself (with these arguments): lolrec.exe when packaged, else
    pythonw app.pyw. Used for the start-up entry and the launcher's child processes."""
    if FROZEN:
        return [sys.executable, *args]
    return [gui_python(), str(ENTRY), *args]


# ------------------------------------------------------------------ start with Windows

def autostart_command() -> str:
    return _quote(launch_command("--autostart"))


def sync_autostart(enabled: bool) -> None:
    """Make the Windows start-up list match the setting (and point at this folder and this Python)."""
    if test_desktop("autostart", f"{'on' if enabled else 'off'} {autostart_command() if enabled else ''}".strip()):
        return
    if not WINDOWS:
        return
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            try:
                current = winreg.QueryValueEx(k, RUN_VALUE)[0]
            except OSError:
                current = None
            if enabled and current != autostart_command():
                winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, autostart_command())
            elif not enabled and current is not None:
                winreg.DeleteValue(k, RUN_VALUE)
    except OSError as e:
        log(f"Could not change the Windows start-up list: {e}")


# ------------------------------------------------------------------ messages

def message_box(text: str, title: str = "lolrec", flags: int = 0x40) -> int:
    """A Windows message box (0x40 = information icon, 0x30 = warning, 0x10 = error; + 0x4 = Yes/No buttons).
    Returns the button pressed (6 = Yes, 7 = No, 1 = OK)."""
    if test_desktop("messagebox", f"{title}: {text}"):
        return 6
    if not WINDOWS:
        print(f"{title}: {text}")
        return 1
    import ctypes
    return ctypes.windll.user32.MessageBoxW(None, text, title, flags | 0x10000)   # 0x10000: in front


def open_file(path) -> None:
    """Open a file with its usual program (the log in Notepad)."""
    if test_desktop("open-file", path):
        return
    if WINDOWS:
        os.startfile(str(path))
    else:
        subprocess.Popen(["xdg-open", str(path)])


# ------------------------------------------------------------------ the viewer: lolrec's own window

WINDOW_PROFILE = DATA / "cache" / "window"   # the app window's own settings (size, position); separate from your browsing


def _find_app_browser() -> Path | None:
    """Microsoft Edge (every Windows 10/11 has it) or Chrome. Either can show a web page as an "app" window: no tabs,
    no address bar, its own taskbar button."""
    import winreg
    for exe in ("msedge.exe", "chrome.exe"):
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as k:
                    path = Path(winreg.QueryValueEx(k, "")[0])
                    if path.is_file():
                        return path
            except OSError:
                pass
    roots = [os.environ.get(v) for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
        for r in roots:
            if r and (Path(r) / rel).is_file():
                return Path(r) / rel
    return None


def _focus_viewer_window() -> bool:
    """If lolrec's window is already open, bring it to the front. (A browser tab that shows the viewer is left alone.)"""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        t = buf.value
        # Only lolrec's own window (its title is exactly the page title; a browser tab would say "... - Google Chrome").
        if t == PAGE_TITLE:
            found.append(hwnd)
            return False
        return True
    user32.EnumWindows(proto(each), 0)
    if not found:
        return False
    hwnd = found[0]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)   # SW_RESTORE
    return bool(user32.SetForegroundWindow(hwnd))


def prepare_window_profile() -> None:
    """Switch off Edge's pop-up over selected text, in the profile of lolrec's window only (a page cannot do that, and your
    own Edge is not touched). Call before opening the window: a running Edge would overwrite the file."""
    path = WINDOW_PROFILE / "Default" / "Preferences"
    try:
        try:
            prefs = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            prefs = {}
        quick = prefs.setdefault("edge_quick_search", {})
        if quick.get("show_mini_menu") is False:
            return
        quick["show_mini_menu"] = False
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name("Preferences.lolrec")
        tmp.write_text(json.dumps(prefs), encoding="utf-8")
        tmp.replace(path)
    except Exception as e:
        log(f"Could not set up the window's profile ({e}).")


def app_window_command(url: str):
    """The command that opens lolrec's window, or None if there is no Edge/Chrome."""
    exe = _find_app_browser() if WINDOWS else None
    if exe is None:
        return None
    return [str(exe), f"--app={url}", f"--user-data-dir={WINDOW_PROFILE}", "--window-size=1500,920",
            "--no-first-run", "--no-default-browser-check", "--disable-background-mode",
            "--disable-features=Translate,msEdgeShoppingUI", "--disable-sync"]


def open_viewer(url: str) -> None:
    """Show lolrec: bring its window to the front if it is open, else open it (a plain browser tab if this PC has no
    Edge or Chrome)."""
    if test_desktop("open-viewer", url):
        return
    try:
        if WINDOWS and _focus_viewer_window():
            return
    except Exception:
        pass
    cmd = app_window_command(url)
    if cmd:
        prepare_window_profile()
        try:
            subprocess.Popen(cmd, creationflags=0x00000008 | 0x00000200,   # detached: it lives on if lolrec restarts
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError as e:
            log(f"Could not open the app window ({e}); using the browser instead.")
    webbrowser.open(url)
