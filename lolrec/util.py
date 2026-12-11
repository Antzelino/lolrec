"""Small shared helpers."""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path


def _home_pattern():
    parts = [p for p in re.split(r"[\\/]+", os.path.expanduser("~")) if p]
    # (either kind of slash, once or doubled as in a repr(); only a whole folder name, not "Ann" inside "Anna")
    return re.compile(r"[\\/]+".join(map(re.escape, parts)) + r"(?![\w.-])", re.IGNORECASE) if len(parts) > 1 else None


_HOME = _home_pattern()


def scrub(text: str) -> str:
    """Logs get sent to other people: the home folder (and with it the Windows user name) is written as ~."""
    return _HOME.sub("~", text) if _HOME else text


def log(msg: str) -> None:
    """One entry in lolrec's log (the app's output goes to logs/lolrec.log, see lolrec/launcher.py)."""
    now = time.time()
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now))}.{int(now * 1000) % 1000:03d} {scrub(str(msg))}\n"
    out = sys.stdout
    if out is None:
        return
    try:
        try:
            out.write(line)     # one write, so that lines of different threads do not run into each other
        except UnicodeEncodeError:
            out.write(line.encode("ascii", "replace").decode("ascii"))
        out.flush()
    except (OSError, ValueError):
        pass


class Changes:
    """Log something that is looked at again and again only when it is different from last time."""

    def __init__(self):
        self.seen = {}

    def __call__(self, key: str, value, message: str = None) -> bool:
        if key in self.seen and self.seen[key] == value:
            return False
        self.seen[key] = value
        log(message or f"{key}: {value}")
        return True


def short_error(e: BaseException) -> str:
    """One line that says what kind of error this was ("ConnectionError", "HTTPError: 404 ...")."""
    name = type(e).__name__
    if name in ("ConnectionError", "ConnectTimeout"):
        return "no connection"
    if name == "ReadTimeout":
        return "no answer in time"
    return f"{name}: {str(e)[:200]}"


def test_desktop(action: str, detail) -> bool:
    """Under the test runner (env LOLREC_TEST_DESKTOP_LOG = a file), write what would have happened on the desktop
    (Explorer, clipboard, browser, notifications, the Windows start-up list...) to that file instead of
    doing it, so running the tests never touches the owner's real PC. Returns True when it was only logged."""
    path = os.environ.get("LOLREC_TEST_DESKTOP_LOG")
    if not path:
        return False
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"{action}\t{detail}\n")
    return True


def norm(name) -> str:
    """Normalise a player name for matching: drop the #TAG, trim, case-fold."""
    return (name or "").split("#")[0].strip().casefold()


def _when_free(action):
    """Read or replace a file, trying again for a moment if Windows says no: it does while the file is open or being
    replaced elsewhere (another request of the viewer, the recorder, an antivirus looking at it)."""
    pause, until = 0.002, time.monotonic() + 2.0
    while True:
        try:
            return action()
        except PermissionError:
            if time.monotonic() >= until:
                raise
            time.sleep(pause)
            pause = min(pause * 2, 0.05)


def read_text(path) -> str:
    return _when_free(lambda: Path(path).read_text(encoding="utf-8"))


def write_text_atomic(path, text: str) -> None:
    """Write a file so that a reader sees the old content or the new, never half of it."""
    path = Path(path)
    # (a name of this writer's own: two writing the same temporary file would spoil each other)
    tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    try:
        _when_free(lambda: os.replace(tmp, path))
    finally:
        tmp.unlink(missing_ok=True)


def write_json_atomic(path, data) -> None:
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=1))


def read_json(path):
    return json.loads(read_text(path))
