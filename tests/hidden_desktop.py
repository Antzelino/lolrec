"""A Windows desktop of the tests' own that is never shown on screen. Real windows (Windows' folder window, lolrec's
own Edge window) are opened there: they are the same windows and behave exactly as they would on screen, but they never
pop up in front of you or catch what you are typing. (Filming a window cannot work there: Windows only draws the
desktop on the screen, so the capture suite keeps its windows on screen, without taking the keyboard.)

    desk = HiddenDesktop()
    desk.run(fn, *args)     # fn runs in a thread that belongs to that desktop (its windows open there, and it sees them)
    desk.start(cmd)         # a program started there; returns its process number
    desk.close()"""
import ctypes
import os
import subprocess
import threading
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.CreateDesktopW.restype = wintypes.HANDLE
user32.CreateDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                  ctypes.c_void_p]
user32.SetThreadDesktop.argtypes = [wintypes.HANDLE]
user32.CloseDesktop.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


class _StartupInfo(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD), ("dwXSize", wintypes.DWORD),
                ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD),
                ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD), ("wShowWindow", wintypes.WORD),
                ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p), ("hStdInput", wintypes.HANDLE),
                ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE)]


class _ProcessInfo(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE), ("dwProcessId", wintypes.DWORD),
                ("dwThreadId", wintypes.DWORD)]


class HiddenDesktop:
    def __init__(self):
        self.name = f"lolrec-test-{os.getpid()}"
        self.handle = user32.CreateDesktopW(self.name, None, None, 0, 0x10000000, None)     # GENERIC_ALL
        if not self.handle:
            raise OSError(f"could not make a hidden desktop (error {ctypes.get_last_error()})")

    def run(self, fn, *args):
        """fn(*args) in a thread of that desktop; returns what it returns (or raises what it raised)."""
        out = {}

        def body():
            try:
                if not user32.SetThreadDesktop(self.handle):
                    raise OSError(f"could not switch to the hidden desktop (error {ctypes.get_last_error()})")
                out["value"] = fn(*args)
            except BaseException as e:      # (handed to the caller)
                out["error"] = e
        t = threading.Thread(target=body, daemon=True)
        t.start()
        t.join()
        if "error" in out:
            raise out["error"]
        return out.get("value")

    def start(self, cmd: list) -> int:
        """Start a program on that desktop (with no console and no standard input/output). Returns its process number."""
        si = _StartupInfo(cb=ctypes.sizeof(_StartupInfo), lpDesktop=f"WinSta0\\{self.name}")
        pi = _ProcessInfo()
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd))
        if not kernel32.CreateProcessW(None, line, None, None, False, 0x08000000, None, None,      # CREATE_NO_WINDOW
                                       ctypes.byref(si), ctypes.byref(pi)):
            raise OSError(f"could not start {cmd[0]} (error {ctypes.get_last_error()})")
        kernel32.CloseHandle(pi.hThread)
        kernel32.CloseHandle(pi.hProcess)
        return pi.dwProcessId

    def close(self):
        if self.handle:
            user32.CloseDesktop(self.handle)
            self.handle = None
