"""What is needed to debug somebody else's PC from their log alone: what PC and which lolrec it is, every crash, and
one zip file with everything that they can send ("Save logs for support" in the tray menu).

Nothing here may include summoner names, chat, or the game's command line (it holds login tokens)."""
from __future__ import annotations

import faulthandler
import os
import platform
import subprocess
import sys
import threading
import time
import traceback
import zipfile
from pathlib import Path

from . import proc, status
from .config import BUNDLE, DATA, DEFAULTS, FROZEN, ROOT, load_config
from .util import log, scrub

WINDOWS = sys.platform.startswith("win")


def version() -> str:
    """Which lolrec this is: the build date of lolrec.exe, or the git commit of a checkout."""
    try:
        if FROZEN:
            text = (BUNDLE / "lolrec.marker").read_text(encoding="utf-8").strip()
            return "lolrec.exe " + (text.removeprefix("lolrec").strip() or "(unknown build)")
        head = (ROOT / ".git" / "HEAD").read_text().strip()
        if head.startswith("ref:"):
            head = (ROOT / ".git" / head.split()[1]).read_text().strip()
        return f"from source, commit {head[:7]}"
    except (OSError, IndexError):
        return "from source"


def _registry(path: str, name: str):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def _windows_version() -> str:
    if not WINDOWS:
        return platform.platform()
    build = sys.getwindowsversion().build
    release = _registry(r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "DisplayVersion") or "?"
    return f"Windows {11 if build >= 22000 else 10} {release} (build {build})"


def _graphics_cards() -> list:
    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    out = []
    for i in range(16):
        name = _registry(rf"{base}\{i:04d}", "DriverDesc")
        if name:
            card = f"{name} (driver {_registry(rf'{base}\{i:04d}', 'DriverVersion') or '?'})"
            if card not in out:
                out.append(card)
    return out


def _screens() -> list:
    """["2560x1440 at 144 Hz (main)", ...]"""
    import ctypes
    from ctypes import wintypes

    class DEVICE(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("DeviceName", wintypes.WCHAR * 32), ("DeviceString", wintypes.WCHAR * 128),
                    ("StateFlags", wintypes.DWORD), ("DeviceID", wintypes.WCHAR * 128), ("DeviceKey", wintypes.WCHAR * 128)]

    user32 = ctypes.WinDLL("user32")
    out = []
    for i in range(16):
        d = DEVICE()
        d.cb = ctypes.sizeof(d)
        if not user32.EnumDisplayDevicesW(None, i, ctypes.byref(d), 0):
            break
        if not d.StateFlags & 1:      # not part of the desktop
            continue
        mode = (ctypes.c_ubyte * 220)()      # a DEVMODEW; only its size, resolution and refresh rate are needed
        ctypes.c_ushort.from_buffer(mode, 68).value = 220
        if user32.EnumDisplaySettingsW(d.DeviceName, -1, ctypes.byref(mode)):
            w, h, hz = (ctypes.c_uint32.from_buffer(mode, at).value for at in (172, 176, 184))
            out.append(f"{w}x{h} at {hz} Hz" + (" (main)" if d.StateFlags & 4 else ""))
    return out


def _memory_gb():
    try:
        return f"{proc.psutil.virtual_memory().total / 2 ** 30:.0f} GB"
    except Exception:
        return "?"


def _ffmpeg_line() -> str:
    from .ffmpegutil import find_ffmpeg
    ff = find_ffmpeg()
    if not ff:
        return "NOT FOUND"
    try:
        r = subprocess.run([ff, "-version"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20,
                           errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return f"{(r.stdout or '?').splitlines()[0]} [{ff}]"
    except (OSError, subprocess.SubprocessError, IndexError) as e:
        return f"does not run: {e} [{ff}]"


def free_gb(folder) -> str:
    import shutil
    p = Path(folder)
    for d in (p, *p.parents):
        try:
            return f"{shutil.disk_usage(d).free / 1e9:.1f} GB free"
        except OSError:
            continue
    return "drive not found"


def changed_settings(cfg: dict) -> dict:
    out = {k: v for k, v in cfg.items() if k in DEFAULTS and v != DEFAULTS[k] and k not in ("library_dir", "clips_dir")}
    if out.get("my_names"):
        out["my_names"] = f"({len(out['my_names'])} set)"     # names stay private
    return out


def system_lines() -> list:
    """Everything about this PC and this lolrec that can matter. Each part may fail without taking the others along."""
    cfg = load_config()
    parts = {
        "lolrec": version,
        "program": lambda: f"{sys.executable} (Python {sys.version.split()[0]})",
        "windows": _windows_version,
        "processor": lambda: f"{_registry(r'HARDWARE\DESCRIPTION\System\CentralProcessor\0', 'ProcessorNameString') or platform.processor()}"
                             f", {os.cpu_count()} threads, {_memory_gb()} memory",
        "graphics": lambda: "; ".join(_graphics_cards()) or "?",
        "screens": lambda: "; ".join(_screens()) or "?",
        "ffmpeg": _ffmpeg_line,
        "psutil": lambda: "yes" if proc.psutil else "MISSING",
        "data folder": lambda: f"{DATA} ({free_gb(DATA)})",
        "games folder": lambda: f"{cfg['library_dir']} ({free_gb(cfg['library_dir'])})",
        "clips folder": lambda: cfg["clips_dir"],
        "changed settings": lambda: changed_settings(cfg) or "none",
    }
    out = []
    for name, fn in parts.items():
        try:
            out.append(f"  {name}: {fn()}")
        except Exception as e:
            out.append(f"  {name}: (could not read: {e})")
    return out


def log_system() -> None:
    log("This PC:\n" + "\n".join(system_lines()))


def catch_crashes() -> None:
    """Every error nobody handles ends up in the log, also from background threads and from inside Windows calls."""
    def report(kind, value, tb, where):
        log(f"CRASH in {where}:\n" + "".join(traceback.format_exception(kind, value, tb)).rstrip())

    sys.excepthook = lambda k, v, t: report(k, v, t, "the main thread")
    threading.excepthook = lambda a: report(a.exc_type, a.exc_value, a.exc_traceback,
                                            f"thread '{a.thread.name if a.thread else '?'}'")
    try:
        faulthandler.enable()      # a hard crash (inside a Windows or graphics-driver call) prints where it was
    except (RuntimeError, ValueError, AttributeError, OSError):
        pass


# ------------------------------------------------------------------ the zip to send

def _folder_lines(folder: Path) -> list:
    out = []
    try:
        for f in sorted(folder.rglob("*")):
            if f.is_file():
                st = f.stat()
                out.append(f"  {f.relative_to(folder)}  {st.st_size / 1e6:.1f} MB  "
                           f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime))}")
    except OSError as e:
        out.append(f"  (could not read: {e})")
    return out or ["  (nothing)"]


def _report_text() -> str:
    from .storage import iter_games, library_path, summarize
    cfg = load_config()
    lines = [f"lolrec report, {time.strftime('%Y-%m-%d %H:%M:%S %z')}", "", "This PC:", *system_lines(), "",
             f"Now: {status.snapshot()}", "", "League programs running:"]
    lines += [f"  {p}" for p in proc.league_processes()] or ["  (none)"]
    lib = Path(cfg["library_dir"])
    lines += ["", "Last 20 games:"]
    try:
        games = sorted((summarize(g) for _, g in iter_games(library_path(cfg))), key=lambda g: g["id"])[-20:]
        for g in games:
            lines.append(f"  {g['id']}  {g.get('status')}  {g.get('gameMode')}  video={bool(g.get('hasVideo'))}")
        if not games:
            lines.append("  (none)")
    except Exception as e:
        lines.append(f"  (could not read: {e})")
    for name in (".recording", "unfinished"):
        lines += ["", f"Files in {name}:", *_folder_lines(lib / name)]
    return "\n".join(lines) + "\n"


def save_report() -> Path:
    """lolrec-logs-<time>.zip with the logs and a description of this PC, in the data folder's "reports" folder."""
    from .launcher import LOG_DIR
    out_dir = DATA / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"lolrec-logs-{time.strftime('%Y-%m-%d_%H-%M-%S')}.zip"
    try:
        report = _report_text()
    except Exception:
        report = "The report could not be made:\n" + traceback.format_exc()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("report.txt", scrub(report))
        for f in sorted(LOG_DIR.glob("*.log")):
            z.writestr(f.name, scrub(f.read_text(encoding="utf-8", errors="replace")))
    return out
