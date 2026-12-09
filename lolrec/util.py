"""Small shared helpers."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path


def log(msg: str) -> None:
    line = time.strftime("[%H:%M:%S] ") + msg
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        print(line.encode("ascii", "replace").decode("ascii"), flush=True)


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


def write_json_atomic(path, data) -> None:
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))
