"""Locate ffmpeg, probe videos, run ffmpeg with progress reporting."""
from __future__ import annotations

import os
import re
import shutil
import subprocess

from .config import BUNDLE, FROZEN

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # no flashing console windows on Windows
# Making a clip is heavy processor work (libx264) that may happen while a game is played: below normal, the game comes
# first (with nothing else to do, the processor still gives the clip all it has)
_BELOW_NORMAL = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
_cached = None

_PROGRESS_KEYS = {"frame", "fps", "bitrate", "total_size", "dup_frames", "drop_frames", "speed", "progress",
                  "out_time", "out_time_us", "out_time_ms"}


def find_ffmpeg():
    """The ffmpeg inside the packaged lolrec.exe; else the one of the imageio-ffmpeg package (a recent one: recording
    needs it); else one on PATH."""
    global _cached
    if _cached:
        return _cached
    packaged = BUNDLE / "ffmpeg.exe"
    own = os.environ.get("LOLREC_FFMPEG")      # a particular ffmpeg.exe (trying a new build of it)
    if own and os.path.isfile(own):
        path = own
    elif FROZEN and packaged.is_file():
        path = str(packaged)
    else:
        try:
            import imageio_ffmpeg
            path = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            path = shutil.which("ffmpeg")
    _cached = path
    return path


def probe(path) -> dict:
    """{duration, fps, width, height} of a video file (any key may be missing)."""
    ff = find_ffmpeg()
    if not ff:
        return {}
    # stdin here and below: see Capture._mux - an ffmpeg that inherits lolrec's standard input can freeze
    r = subprocess.run([ff, "-hide_banner", "-nostdin", "-i", str(path)], stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, errors="replace", creationflags=_NOWIN, timeout=60)
    text = r.stderr or ""
    out = {}
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if m:
        out["duration"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    vline = next((ln for ln in text.splitlines() if "Video:" in ln), "")
    m = re.search(r"(?<=[ ,])(\d{2,5})x(\d{2,5})(?=[ ,\[])", vline)
    if m:
        out["width"], out["height"] = int(m[1]), int(m[2])
    m = re.search(r"(\d+(?:\.\d+)?)\s*fps", vline) or re.search(r"(\d+(?:\.\d+)?)\s*tbr", vline)
    if m:
        out["fps"] = float(m[1])
    return out


def run_ffmpeg(args, total_seconds=None, on_progress=None) -> None:
    """Run ffmpeg (below normal priority, and tied to lolrec: it ends if lolrec does); call on_progress(0..1) while it
    encodes. Raises RuntimeError with ffmpeg's message."""
    from .capture import _bind_to_job      # (capture imports this module)
    ff = find_ffmpeg()
    if not ff:
        raise RuntimeError("ffmpeg was not found - restart lolrec (Quit in its tray menu, then start it again): it installs a copy automatically.")
    cmd = [ff, "-hide_banner", "-loglevel", "error", "-nostdin", "-progress", "pipe:1", "-nostats", *args]
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         errors="replace", creationflags=_NOWIN | _BELOW_NORMAL)
    _bind_to_job(p)
    tail = []
    for line in p.stdout:
        line = line.strip()
        key, _, val = line.partition("=")
        if key in ("out_time_us", "out_time_ms"):
            try:
                if on_progress and total_seconds:
                    on_progress(max(0.0, min(1.0, int(val) / 1e6 / total_seconds)))
            except ValueError:
                pass  # "N/A" before the first frame
        elif key not in _PROGRESS_KEYS and not key.startswith("stream_") and line:
            tail.append(line)
    if p.wait() != 0:
        raise RuntimeError("ffmpeg failed: " + " | ".join(tail[-4:]))
