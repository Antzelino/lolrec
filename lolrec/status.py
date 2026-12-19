"""What the recorder is doing right now, for the tray icon and the viewer (both live in the same process as the
recorder when lolrec runs as the app; a viewer started on its own has no recorder and reports state None)."""
from __future__ import annotations

import threading
import time

from .util import log

_lock = threading.Lock()
_changed = threading.Condition(_lock)    # the viewer's page waits on this (see wait_change): it hears of a change at once
_seq = 0                                 # goes up with every change the page shows
_listeners: list = []
_now = {"state": None, "champion": None, "mode": None, "since": None, "warning": None, "recorder": False, "library": 0}

# state: None (no recorder in this process) | "waiting" | "loading" (game process seen, recording the loading
# screen) | "recording" (the game is running) | "saving" (game over, storing the video)


_show = {"id": None, "n": 0, "at": 0.0}     # the last "show this game" request (a game was just saved, or its notification was clicked)


def snapshot() -> dict:
    with _lock:
        out = dict(_now, seq=_seq)
        if _show["id"]:
            out["show"] = {"id": _show["id"], "n": _show["n"], "age": round(time.time() - _show["at"], 1)}
        return out


def _bump() -> None:
    """(with _lock held) Something the viewer shows has changed: wake the pages waiting in wait_change()."""
    global _seq
    _seq += 1
    _changed.notify_all()


def wait_change(seen, timeout: float) -> int:
    """Wait until something is different from `seen` (a snapshot's "seq"; None = whatever there is now), at
    most `timeout` seconds. Returns the "seq" now."""
    with _changed:
        _changed.wait_for(lambda: _seq != seen, timeout)
        return _seq


def request_show(game_id: str) -> None:
    """Ask the viewer to open this game (its page hears of it at once, see wait_change; it also looks when its window
    comes to the front)."""
    with _lock:
        _show.update(id=game_id, n=_show["n"] + 1, at=time.time())
        _bump()
    log(f"Asked the viewer to show {game_id}.")


def library_changed() -> None:
    """A game's record changed in the background (its result arrived): the viewer's page loads its list again."""
    with _lock:
        _now["library"] += 1
        _bump()


def set_recorder(on: bool) -> None:
    """This process runs the recorder (the lolrec app), so the viewer shows the recorder's state."""
    with _lock:
        _now["recorder"] = on
        _bump()


def set_state(state, champion=None, mode=None) -> None:
    with _lock:
        if _now["state"] == state and _now["champion"] == champion and _now["mode"] == mode:
            return
        _now.update(state=state, champion=champion, mode=mode, since=time.time())
        _bump()
    log(f"State: {state or 'off'}")
    _emit("state", None)


def warn(text) -> None:
    """A problem the user should know about (e.g. a game recorded without video). Stays until clear_warning()."""
    with _lock:
        _now["warning"] = text
        _bump()
    log(f"Warning shown to the user: {text}")
    _emit("state", None)


def clear_warning() -> None:
    with _lock:
        if _now["warning"] is None:
            return
        _now["warning"] = None
        _bump()
    _emit("state", None)


def notify(title: str, text: str, level: str = "info", game: str | None = None) -> None:
    """A one-off message (the tray shows it as a Windows notification). level: info | warning. game: the game it is
    about (clicking the notification opens it)."""
    log(f"Notification: {title} | {text}")
    _emit("notify", {"title": title, "text": text, "level": level, "game": game})


def subscribe(fn) -> None:
    """fn(kind, data) is called on every change (kind "state") and message (kind "notify"), from any thread."""
    _listeners.append(fn)


def _emit(kind, data) -> None:
    for fn in list(_listeners):
        try:
            fn(kind, data)
        except Exception:
            pass
