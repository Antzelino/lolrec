"""lolrec's version, so that a bug report says which lolrec it came from: 0.<number of commits>.

Every commit is a new version with nothing to do by hand: it always goes up, and leads back to its commit. Below 1.0 while
lolrec is early. "+" after it: run from files changed since that commit (not committed yet).
- Running from source, git says it (once per start).
- lolrec.exe carries its own, written into it by build.py (version.json); the people who run it have no git.
"""
from __future__ import annotations

import json
import subprocess
import threading

from .config import BUNDLE, FROZEN, ROOT

_lock = threading.Lock()
_info = None


def _git(*args) -> str:
    r = subprocess.run(["git", *args], cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise OSError(r.stderr.strip() or f"git {args[0]} failed")
    return r.stdout.strip()


def from_git() -> dict:
    """The version of the checkout in ROOT (build.py writes the same into the exe)."""
    count = int(_git("rev-list", "--count", "HEAD"))
    changed = bool(_git("status", "--porcelain", "--untracked-files=no"))
    return {"version": f"0.{count}" + ("+" if changed else ""), "commit": _git("rev-parse", "--short", "HEAD"),
            "changed": changed}


def info() -> dict:
    """{"version": "0.31", "commit": "8d33afc", "changed": False, "built": "2026-12-12 14:03" (lolrec.exe only)}"""
    global _info
    with _lock:
        if _info is None:
            try:
                if FROZEN:
                    _info = json.loads((BUNDLE / "version.json").read_text(encoding="utf-8"))
                else:
                    _info = from_git()
            except (OSError, ValueError, subprocess.SubprocessError):
                _info = {"version": None}
        return dict(_info)


def version() -> str:
    return info().get("version") or "unknown"


def describe() -> str:
    """One line for the log: "0.31 (lolrec.exe built 2026-12-12 14:03, commit 8d33afc)"."""
    i = info()
    if not i.get("version"):
        return "unknown version (" + ("lolrec.exe" if FROZEN else "from source, without git") + ")"
    where = f"lolrec.exe built {i.get('built', '?')}" if FROZEN else "from source"
    extra = ", with changes not committed yet" if i.get("changed") else ""
    return f"{i['version']} ({where}, commit {i.get('commit', '?')}{extra})"
