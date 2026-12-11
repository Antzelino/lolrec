"""What the recorder is doing right now, for the tray icon and the viewer (both live in the same process as the
recorder when lolrec runs as the app; a viewer started on its own has no recorder and reports state None)."""
from __future__ import annotations

import threading
import time

from .util import log

_lock = threading.Lock()
_listeners: list = []
_now = {"state": None, "champion": None, "mode": None, "since": None, "warning": None, "recorder": False}

# state: None (no recorder in this process) | "waiting" | "loading" (game process seen, recording the loading
# screen) | "recording" (the game is running) | "saving" (game over, storing the video)


def snapshot() -> dict:
    with _lock:
        return dict(_now)


def set_recorder(on: bool) -> None:
    """This process runs the recorder (the lolrec app), so the viewer shows the recorder's state."""
    with _lock:
        _now["recorder"] = on


def set_state(state, champion=None, mode=None) -> None:
    with _lock:
        if _now["state"] == state and _now["champion"] == champion and _now["mode"] == mode:
            return
        _now.update(state=state, champion=champion, mode=mode, since=time.time())
    log(f"State: {state or 'off'}")
    _emit("state", None)


def warn(text) -> None:
    """A problem the user should know about (e.g. a game recorded without video). Stays until clear_warning()."""
    with _lock:
        _now["warning"] = text
    log(f"Warning shown to the user: {text}")
    _emit("state", None)


def clear_warning() -> None:
    with _lock:
        if _now["warning"] is None:
            return
        _now["warning"] = None
    _emit("state", None)


def notify(title: str, text: str, level: str = "info") -> None:
    """A one-off message (the tray shows it as a Windows notification). level: info | warning."""
    log(f"Notification: {title} | {text}")
    _emit("notify", {"title": title, "text": text, "level": level})


def subscribe(fn) -> None:
    """fn(kind, data) is called on every change (kind "state") and message (kind "notify"), from any thread."""
    _listeners.append(fn)


def _emit(kind, data) -> None:
    for fn in list(_listeners):
        try:
            fn(kind, data)
        except Exception:
            pass
