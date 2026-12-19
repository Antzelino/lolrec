"""Which programs are running: League's game (recording starts on its loading screen) and the League client (a game
may start any moment, so the recorder looks more often)."""
from __future__ import annotations

import os
from pathlib import Path

try:
    import psutil
except ImportError:  # optional: the recorder then falls back to watching the game's API only
    psutil = None

# The in-game process. (The launcher/client is LeagueClient*.exe - deliberately not matched.)
GAME_EXES = {"league of legends.exe", "league of legends"}
CLIENT_EXES = {"leagueclient.exe", "leagueclientux.exe", "leagueclient", "leagueclientux"}
# Tests never look at this PC's real processes (the owner might be playing League while they run).
_OFF = bool(os.environ.get("LOLREC_TEST_NO_PROC"))


def available() -> bool:
    return psutil is not None and not _OFF


def names() -> set:
    """Lower-case names of all running programs (about 5 ms on Windows, so callers keep the rate low)."""
    if psutil is None or _OFF:
        return set()
    out = set()
    for p in psutil.process_iter(["name"]):
        try:
            out.add((p.info.get("name") or "").lower())
        except Exception:
            continue
    return out


def game_running() -> bool:
    return bool(names() & GAME_EXES)


def _command_line(pid: int) -> str:
    """A program's command line, asked of Windows with the least access there is (PROCESS_QUERY_LIMITED_INFORMATION).
    Not psutil's cmdline(): that first tries to read the program's memory, which lolrec must never do to the game (an
    anti-cheat may well object). Raises OSError if Windows says no."""
    import ctypes
    from ctypes import wintypes

    class UNICODE_STRING(ctypes.Structure):
        _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    query = ctypes.WinDLL("ntdll").NtQueryInformationProcess
    query.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        raise OSError(ctypes.get_last_error(), "cannot ask about the process")
    try:
        buf = ctypes.create_string_buffer(0x10000 + 64)     # a UNICODE_STRING, then its text
        needed = wintypes.ULONG()
        if query(handle, 60, buf, len(buf), ctypes.byref(needed)) < 0:      # 60: ProcessCommandLineInformation
            raise OSError("Windows would not give the command line")
        text = UNICODE_STRING.from_buffer(buf)
        return ctypes.wstring_at(text.Buffer, text.Length // 2) if text.Buffer else ""
    finally:
        kernel32.CloseHandle(handle)


def watching_replay():
    """Is the running game only a replay? League plays a replay by starting the game with the replay file (.rofl) on its
    command line. None = it cannot be told (Windows would not let us read the command line)."""
    if psutil is None or _OFF:
        return False
    unknown = False
    for p in psutil.process_iter(["name"]):
        if (p.info.get("name") or "").lower() in GAME_EXES:
            try:
                if ".rofl" in _command_line(p.pid).lower():
                    return True
            except Exception:
                unknown = True
    return None if unknown else False


def league_processes() -> list:
    """League's programs and anti-cheat that are running, for the log: ["League of Legends.exe (process 12, started 20:01:02)"].
    Only names, process numbers and start times - never the command line."""
    if psutil is None or _OFF:
        return []
    import time
    out = []
    for p in psutil.process_iter(["name"]):
        try:
            name = p.info.get("name") or ""
            if name.lower() not in GAME_EXES | CLIENT_EXES and not name.lower().startswith(("riotclient", "vgc", "vgtray")):
                continue
            try:
                since = f", started {time.strftime('%H:%M:%S', time.localtime(p.create_time()))}"
            except Exception:
                since = ""
            out.append(f"{name} (process {p.pid}{since})")
        except Exception:
            continue
    return out


def game_processes() -> list:
    return [p for p in league_processes() if p.lower().startswith("league of legends")]


def client_folder():
    """The folder the League client runs from (its "lockfile" is there), or None if it is not open."""
    if psutil is None or _OFF:
        return None
    for p in psutil.process_iter(["name"]):
        if (p.info.get("name") or "").lower() in CLIENT_EXES:
            try:
                folder = Path(p.exe()).parent
                if (folder / "lockfile").is_file():
                    return folder
            except Exception:
                continue
    return None


def client_running() -> bool:
    """The League client (or a game) is open, so a game may start soon."""
    return bool(names() & (CLIENT_EXES | GAME_EXES))

