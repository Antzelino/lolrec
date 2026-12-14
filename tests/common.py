"""Shared paths for the test scripts. Everything the tests create lives in tests/.work (safe to delete).

run_all.py runs several suites at the same time. Each one gets a "slot" (environment variable LOLREC_TEST_SLOT) with its
own copy of the app (tests/.work/proj<slot>) and its own viewer port, so they cannot disturb each other. Slot 0 (no
variable set) is tests/.work/proj on port 8799, for running one test script by hand."""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent      # the lolrec folder
WORK = Path(__file__).resolve().parent / ".work"
SLOT = int(os.environ.get("LOLREC_TEST_SLOT") or 0)


def proj_dir(slot: int) -> Path:
    return WORK / ("proj" if slot == 0 else f"proj{slot}")


def viewer_port(slot: int) -> int:
    return 8799 if slot == 0 else 29900 + slot


PROJ = proj_dir(SLOT)                               # a throw-away copy of the app with its own config.json and games/
PORT = viewer_port(SLOT)
BASE = f"http://127.0.0.1:{PORT}"
DESKTOP_LOG = WORK / ("desktop.log" if SLOT == 0 else f"desktop{SLOT}.log")  # what the viewer would have opened in Explorer / put on the clipboard
SHOTS = WORK / "shots"                              # screenshots the tests take (look at them!)
for d in (WORK, SHOTS):
    d.mkdir(exist_ok=True)
# Whatever a test starts (the recorder, the viewer, the whole app) must not touch this PC: it never looks at the real
# running programs (League may be open while the tests run), and Explorer / clipboard / browser / notifications /
# the Windows start-up list are only written to the desktop log; the recorder never films this PC's screen (see below). Set here so it also holds when a test
# script is run by hand; child processes inherit it.
os.environ["LOLREC_DATA"] = str(PROJ)               # config.json, cache/ and logs/ of everything started here live in the test copy, never in the real %LOCALAPPDATA%
os.environ.setdefault("LOLREC_TEST_NO_PROC", "1")
os.environ.setdefault("LOLREC_TEST_CAPTURE", "fake")    # the recorder films a generated picture, not a League window
os.environ.setdefault("LOLREC_TEST_DESKTOP_LOG", str(DESKTOP_LOG))
# A folder that can never be created, on any OS: its "parent" is a regular file. (Do not use /proc/...: on Windows that
# just means C:\proc\..., which is writable and would litter the user's drive.)
_nf = WORK / "not-a-folder"
if not _nf.is_file():
    try:
        _nf.write_text("x")
    except OSError:
        pass   # another suite running at the same moment is writing it
UNWRITABLE = str(_nf / "library")
DDRAGON_PORT = 29992


class Ending:
    """How a fake game ends, for the suites that play one in real time against the recorder: the game's API goes away (and the
    game process with it) `click` seconds after the recorder was SHOWN GameEnd - the player clicking "Continue" - and not a fixed
    time into the game. (A fixed time is a bet on how fast the PC is: if the recorder has not looked in time, it never sees the
    end, and the suite fails because the PC was busy, not because of anything in lolrec.)
    The fake API calls shown(events) with the events it is about to send, and closed() before it answers anything."""

    def __init__(self, click: float = 0.8):
        self.click, self.shown_at = click, None

    def shown(self, events) -> None:
        if self.shown_at is None and any(e.get("EventName") == "GameEnd" for e in events):
            self.shown_at = time.time()

    @property
    def closes_at(self):
        return None if self.shown_at is None else self.shown_at + self.click

    def closed(self) -> bool:
        return self.shown_at is not None and time.time() >= self.shown_at + self.click


def ffmpeg() -> str:
    """The ffmpeg the app itself uses (bundled via imageio-ffmpeg), else whatever is on PATH."""
    if os.environ.get("LOLREC_FFMPEG"):
        return os.environ["LOLREC_FFMPEG"]
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg") or "ffmpeg"


def fake_recording(name: str, args: list) -> Path:
    """A test video made by ffmpeg (for tests that need a finished video file). Encoding one takes seconds, so it is made once and kept in
    tests/.work/fakevideo; the file name includes a hash of the ffmpeg arguments, so changing them makes a new one."""
    import hashlib
    d = WORK / "fakevideo"; d.mkdir(exist_ok=True)
    f = d / f"{name}-{hashlib.sha1(json.dumps(args).encode()).hexdigest()[:10]}.mkv"
    if not f.exists():
        tmp = f.with_suffix(f".{os.getpid()}.tmp.mkv")
        subprocess.run([ffmpeg(), "-y", "-loglevel", "error", *args, str(tmp)], check=True)
        os.replace(tmp, f)
    return f


# (__pycache__ is copied along: compiled once by run_all, instead of again by every copy of the app)
_IGNORE = shutil.ignore_patterns("games", "cache", "logs", "config.json", "tests", ".git", "*.zip", "build", "dist", "library", "docs", "tools")


def fresh_project():
    """Copy the app (without user data or tests) to PROJ."""
    if PROJ.exists():
        shutil.rmtree(PROJ, ignore_errors=True)
    shutil.copytree(ROOT, PROJ, ignore=_IGNORE)
    # a test config from the start: with the plain defaults a test would put games in the real Videos folder
    (PROJ / "config.json").write_text(json.dumps(test_config(PROJ, PORT)))
    sys.path.insert(0, str(PROJ))


def test_config(proj: Path, port: int) -> dict:
    """config.json of a test project: its own games folder, mock League / Data Dragon, no real recording."""
    return {
        "library_dir": str(proj / "games"),
        # (nothing listens there: a suite with a fake game gives its own address, so no suite ever records another's)
        "live_client_url": "http://127.0.0.1:29993",
        "post_game_max_seconds": 2, "poll_interval": 0.5, "loading_timeout_seconds": 30,
        "viewer": {"port": port, "open_browser": False}, "ddragon_url": f"http://127.0.0.1:{DDRAGON_PORT}",
        "cdragon_url": f"http://127.0.0.1:{DDRAGON_PORT}/cdragon",
        "start_with_windows": False}


def project_from_library(slot: int, library: Path) -> Path:
    """A fresh app copy for `slot` with a copy of the test library (made once per run by fixture.py)."""
    proj = proj_dir(slot)
    if proj.exists():
        shutil.rmtree(proj)
    shutil.copytree(ROOT, proj, ignore=_IGNORE)
    shutil.copytree(library, proj / "games")
    shutil.copytree(library.parent / "library", proj / "library")     # the games' data (see lolrec/storage.py)
    (proj / "config.json").write_text(json.dumps(test_config(proj, viewer_port(slot))))
    return proj
