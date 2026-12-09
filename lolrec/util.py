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
