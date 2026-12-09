"""Locate ffmpeg, probe videos, run ffmpeg with progress reporting."""
from __future__ import annotations

import re
import shutil
import subprocess

_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # no flashing console windows on Windows
_cached = None

_PROGRESS_KEYS = {"frame", "fps", "bitrate", "total_size", "dup_frames", "drop_frames", "speed", "progress",
                  "out_time", "out_time_us", "out_time_ms"}


def find_ffmpeg():
    """System ffmpeg if present, otherwise the one bundled with the imageio-ffmpeg package."""
    global _cached
    if _cached:
        return _cached
    path = shutil.which("ffmpeg")
    if not path:
        try:
            import imageio_ffmpeg
            path = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            path = None
    _cached = path
    return path


def probe(path) -> dict:
    """{duration, fps, width, height} of a video file (any key may be missing)."""
    ff = find_ffmpeg()
    if not ff:
        return {}
    r = subprocess.run([ff, "-hide_banner", "-i", str(path)], capture_output=True, text=True,
                       errors="replace", creationflags=_NOWIN)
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
    """Run ffmpeg; call on_progress(0..1) while it encodes. Raises RuntimeError with ffmpeg's message."""
    ff = find_ffmpeg()
    if not ff:
        raise RuntimeError("ffmpeg was not found - run setup.bat again (it installs a copy automatically).")
    cmd = [ff, "-hide_banner", "-loglevel", "error", "-nostdin", "-progress", "pipe:1", "-nostats", *args]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         errors="replace", creationflags=_NOWIN)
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
