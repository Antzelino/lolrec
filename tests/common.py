"""Shared paths for the test scripts. Everything the tests create lives in tests/.work (safe to delete)."""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent      # the lolrec folder
WORK = Path(__file__).resolve().parent / ".work"
PROJ = WORK / "proj"                                # a throw-away copy of the app with its own config.json and games/
DESKTOP_LOG = WORK / "desktop.log"                  # what the viewer would have opened in Explorer / put on the clipboard
SHOTS = WORK / "shots"                              # screenshots the tests take (look at them!)
BASE = "http://127.0.0.1:8799"
for d in (WORK, SHOTS):
    d.mkdir(exist_ok=True)
# A folder that can never be created, on any OS: its "parent" is a regular file. (Do not use /proc/...: on Windows that
# just means C:\proc\..., which is writable and would litter the user's drive.)
(WORK / "not-a-folder").write_text("x")
UNWRITABLE = str(WORK / "not-a-folder" / "library")


def ffmpeg() -> str:
    """The ffmpeg the app itself uses (bundled via imageio-ffmpeg), else whatever is on PATH."""
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg") or "ffmpeg"


def fresh_project():
    """Copy the app (without user data or tests) to PROJ."""
    if PROJ.exists():
        shutil.rmtree(PROJ, ignore_errors=True)
    shutil.copytree(ROOT, PROJ, ignore=shutil.ignore_patterns("__pycache__", "games", "cache", "config.json", "tests", ".git", "*.zip"))
    sys.path.insert(0, str(PROJ))
