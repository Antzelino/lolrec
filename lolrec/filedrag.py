"""Dragging a clip out of lolrec's window as a real Windows file drag, the same as dragging it out of a folder, so every
program that takes a dropped file takes it (a chat in a browser too). A web page can only drag a "download", which only
folders accept - so the page stops its own drag and asks lolrec to carry on, while the mouse button is still held."""
from __future__ import annotations

import ctypes
import threading
import uuid
from ctypes import POINTER, byref, c_void_p, wintypes

from .util import log, test_desktop

DROPPED, CANCELLED = 0x00040100, 0x00040101
_busy = threading.Lock()
_thread = _wake = None       # the one thread all drags run on, and the event that hands it one
_path = None


def _guid(text: str):
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _method(obj, index: int, *types):
    vtbl = ctypes.cast(obj, POINTER(POINTER(c_void_p)))[0]
    return ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, *types)(vtbl[index])


def data_object(path):
    """What Explorer hands over when this file is dragged (an IDataObject; COM must be set up on this thread).
    The caller releases it."""
    shell = ctypes.WinDLL("shell32")
    shell.SHParseDisplayName.argtypes = [wintypes.LPCWSTR, c_void_p, POINTER(c_void_p), wintypes.ULONG, c_void_p]
    shell.SHBindToParent.argtypes = [c_void_p, c_void_p, POINTER(c_void_p), POINTER(c_void_p)]
    ole = ctypes.WinDLL("ole32")
    ole.CoTaskMemFree.argtypes = [c_void_p]
    pidl, child, folder, data = c_void_p(), c_void_p(), c_void_p(), c_void_p()
    hr = shell.SHParseDisplayName(str(path), None, byref(pidl), 0, None)
    if hr < 0:
        raise OSError(f"Windows does not find the file ({hr & 0xFFFFFFFF:#x})")
    try:
        hr = shell.SHBindToParent(pidl, _guid("000214e6-0000-0000-c000-000000000046"), byref(folder), byref(child))
        if hr < 0:
            raise OSError(f"no folder for the file ({hr & 0xFFFFFFFF:#x})")
        try:
            get_object = _method(folder, 10, wintypes.HWND, wintypes.UINT, c_void_p, c_void_p, c_void_p, c_void_p)
            hr = get_object(folder, None, 1, byref(child), _guid("0000010e-0000-0000-c000-000000000046"), None, byref(data))
            if hr < 0:
                raise OSError(f"no drag data for the file ({hr & 0xFFFFFFFF:#x})")
        finally:
            _method(folder, 2)(folder)     # Release
    finally:
        ole.CoTaskMemFree(pidl)
    return data


def _button_held(user32) -> bool:
    main = 0x02 if user32.GetSystemMetrics(23) else 0x01       # (left-handed: the buttons are swapped)
    return bool(user32.GetAsyncKeyState(main) & 0x8000)


def _drag(path) -> None:
    user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    shell = ctypes.WinDLL("shell32")
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, c_void_p]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = ([wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
                                       + [ctypes.c_int] * 4 + [c_void_p] * 4)
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    shell.SHDoDragDrop.argtypes = [wintypes.HWND, c_void_p, c_void_p, wintypes.DWORD, POINTER(wintypes.DWORD)]
    shell.SHDoDragDrop.restype = ctypes.c_long
    data = hwnd = None
    theirs = mine = 0
    joined = False
    try:
        data = data_object(path)
        if not _button_held(user32):       # let go already: starting now would drop it wherever the mouse is
            return
        hwnd = user32.CreateWindowExW(0x80, "STATIC", "", 0x80000000, 0, 0, 0, 0, None, None, None, None)   # never shown
        # the button was pressed in another program's window: share its mouse and keyboard state while dragging
        front = user32.GetForegroundWindow()
        theirs = user32.GetWindowThreadProcessId(front, None) if front else 0
        mine = kernel32.GetCurrentThreadId()
        joined = bool(theirs and user32.AttachThreadInput(mine, theirs, True))
        effect = wintypes.DWORD()
        # copy only: a folder on the same drive would otherwise move the clip away. Windows supplies the drop source.
        hr = shell.SHDoDragDrop(hwnd, data, None, 1, byref(effect)) & 0xFFFFFFFF
        if hr not in (DROPPED, CANCELLED):
            log(f"Dragging a clip failed ({hr:#x}, input shared: {joined}).")
    finally:
        if joined:
            user32.AttachThreadInput(mine, theirs, False)
        if hwnd:
            user32.DestroyWindow(hwnd)
        if data:
            _method(data, 2)(data)


def _serve(wake) -> None:
    """The drag thread. It stays for as long as lolrec runs: a program that was given a file may let go of it much later
    (Edge: at the next drag, or when its window closes), and Windows raises an error if the thread that handed it over
    has ended by then. So it keeps answering Windows' messages between drags."""
    user32, ole = ctypes.WinDLL("user32"), ctypes.WinDLL("ole32")
    user32.MsgWaitForMultipleObjects.argtypes = [wintypes.DWORD, POINTER(wintypes.HANDLE), wintypes.BOOL,
                                                 wintypes.DWORD, wintypes.DWORD]
    user32.PeekMessageW.argtypes = [POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
    user32.DispatchMessageW.argtypes = [POINTER(wintypes.MSG)]
    ole.OleInitialize(None)
    handles, message = (wintypes.HANDLE * 1)(wake), wintypes.MSG()
    while True:
        got = user32.MsgWaitForMultipleObjects(1, handles, False, 0xFFFFFFFF, 0x04FF)    # the event, or any message
        while user32.PeekMessageW(byref(message), None, 0, 0, 1):
            user32.DispatchMessageW(byref(message))
        if got == 0:
            try:
                _drag(_path)
            except Exception as e:
                log(f"Dragging a clip failed: {e}")
            finally:
                _busy.release()


def start(path) -> None:
    """Carry on the drag that just began in the window, with this file. Returns at once."""
    global _thread, _wake, _path
    if test_desktop("drag-file", path):
        return
    if not _busy.acquire(blocking=False):      # (one mouse: one drag at a time)
        log("Dragging a clip: the one before has not ended.")
        return
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    _path = path
    if _thread is None or not _thread.is_alive():
        _wake = kernel32.CreateEventW(None, False, False, None)
        _thread = threading.Thread(target=_serve, args=(_wake,), name="file-drag", daemon=True)
        _thread.start()
    kernel32.SetEvent(_wake)
