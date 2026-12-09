"""Clip export: cut a range out of a recorded game with ffmpeg (frame-accurate re-encode)."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from .ffmpegutil import find_ffmpeg, probe, run_ffmpeg
from .storage import library_path, safe_game_dir
from .util import read_json, write_json_atomic

JOBS: dict = {}
_LOCK = threading.Lock()
_ONE_AT_A_TIME = threading.Semaphore(1)
MAX_CLIP_SECONDS = 900
AUDIO_KBPS = 128


class ClipError(Exception):
    pass


def clips_dir(cfg) -> Path:
    d = Path(cfg["clips_dir"])
    d.mkdir(parents=True, exist_ok=True)
    return d


def safe_name(s: str) -> str:
    """Letters/digits of any language, spaces and . _ - only (safe as a Windows file name)."""
    s = re.sub(r"[^\w .\-]", "", s or "", flags=re.UNICODE)
    s = re.sub(r"\s+", " ", s).strip(" .")
    return s[:80]


def clip_files(cfg, cid: str):
    """(mp4, json, jpg) paths for clip id `cid`, or None if the id is not a plain file stem."""
    if not cid or cid != Path(cid).name or cid in (".", ".."):
        return None
    d = clips_dir(cfg)
    return d / f"{cid}.mp4", d / f"{cid}.json", d / f"{cid}.jpg"


# ------------------------------------------------------------------ encoding

def _video_filters(src_h, src_fps, kbps):
    """For a bitrate target, shrink resolution/fps so the picture does not fall apart."""
    vf = []
    if kbps is None:
        return vf, None
    if kbps >= 5000:
        max_h = 1080
    elif kbps >= 2000:
        max_h = 720
    elif kbps >= 900:
        max_h = 540
    else:
        max_h = 360
    if src_h and src_h > max_h:
        vf.append(f"scale=-2:{max_h}")
    fps = None
    if kbps < 3000 and src_fps and src_fps > 30.5:
        vf.append("fps=30")
    return vf, fps


def _encode(src, out, ss, dur, quality, info, progress):
    common_in = ["-ss", f"{ss:.4f}", "-i", str(src), "-t", f"{dur:.4f}",
                 "-map", "0:v:0", "-map", "0:a:0?"]
    tail = ["-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k", "-movflags", "+faststart",
            "-f", "mp4", str(out)]
    if not quality.startswith("size:"):
        crf = {"best": 17, "balanced": 23}.get(quality)
        if crf is None:
            raise ClipError(f"unknown quality {quality!r}")
        run_ffmpeg([*common_in, "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), *tail],
                   total_seconds=dur, on_progress=progress)
        return None

    try:
        mb = float(quality.split(":", 1)[1])
    except ValueError:
        raise ClipError("bad size target")
    if mb < 0.5:
        raise ClipError("size target is too small")
    target = mb * 1024 * 1024
    factor = 0.93  # container overhead + rate-control slack
    log_base = Path(str(out) + ".pass")
    for attempt in range(2):
        total_kbps = target * 8 / 1000 / max(dur, 0.1) * factor
        v_kbps = int(total_kbps - AUDIO_KBPS)
        if v_kbps < 100:
            raise ClipError(f"{mb:g} MB is too small for a {dur:.0f} s clip - pick a bigger size or a shorter clip")
        vf, _ = _video_filters(info.get("height"), info.get("fps"), v_kbps)
        vf_args = ["-vf", ",".join(vf)] if vf else []
        enc = ["-c:v", "libx264", "-preset", "veryfast", "-b:v", f"{v_kbps}k", "-maxrate", f"{int(v_kbps * 1.4)}k",
               "-bufsize", f"{v_kbps * 2}k", *vf_args, "-passlogfile", str(log_base)]
        try:
            run_ffmpeg([*common_in, *enc, "-pass", "1", "-an", "-f", "null", "-"], total_seconds=dur,
                       on_progress=lambda p: progress(0.4 * p))
            run_ffmpeg([*common_in, *enc, "-pass", "2", *tail], total_seconds=dur,
                       on_progress=lambda p: progress(0.4 + 0.6 * p))
        finally:
            for p in out.parent.glob(out.name + ".pass*"):
                try:
                    p.unlink()
                except OSError:
                    pass
        size = out.stat().st_size
        if size <= target or attempt == 1:
            return size > target  # True = still over the target
        factor *= (target / size) * 0.96  # one retry, aimed a bit lower
    return False


def _thumbnail(clip: Path, jpg: Path, dur: float) -> None:
    try:
        run_ffmpeg(["-ss", f"{dur / 2:.2f}", "-i", str(clip), "-frames:v", "1", "-vf", "scale=320:-2", "-y", str(jpg)])
    except Exception:
        pass


def _run_job(job, cfg, src, game, gdir, start, end, name, quality, fps):
    try:
        with _ONE_AT_A_TIME:
            job["state"] = "running"
            dur = end - start
            half_frame = 0.5 / fps if fps else 0.0
            ss = max(0.0, start - half_frame)
            info = probe(src)
            d = clips_dir(cfg)
            me = game.get("me", {}).get("index")
            players = game.get("players") or []
            champ = players[me]["champion"] if me is not None and me < len(players) else ""
            stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            base = safe_name(name) or safe_name(f"{champ} {stamp}") or stamp
            stem, n = base, 2
            while (d / f"{stem}.mp4").exists():
                stem = f"{base} ({n})"
                n += 1
            mp4, js, jpg = d / f"{stem}.mp4", d / f"{stem}.json", d / f"{stem}.jpg"
            part = d / f"{stem}.part"
            try:
                over = _encode(src, part, ss, dur, quality, info, lambda p: job.__setitem__("progress", round(p, 3)))
                os.replace(part, mp4)
            finally:
                if part.exists():
                    try:
                        part.unlink()
                    except OSError:
                        pass
            _thumbnail(mp4, jpg, dur)
            meta = {"id": stem, "name": stem, "gameId": game.get("id"), "champion": champ,
                    "createdAt": datetime.now().isoformat(timespec="seconds"),
                    "videoStart": round(start, 3), "videoEnd": round(end, 3), "duration": round(dur, 3),
                    "quality": quality, "bytes": mp4.stat().st_size, "overTarget": bool(over)}
            write_json_atomic(js, meta)
            job["clip"] = meta
            job["progress"] = 1.0
            job["state"] = "done"
    except Exception as e:
        job["state"] = "error"
        job["error"] = str(e)


def start_clip(cfg, game_id, start, end, name, quality) -> str:
    """Validate the request and start encoding in a background thread. Returns a job id."""
    if not find_ffmpeg():
        raise ClipError("ffmpeg was not found - run setup.bat again (it installs a copy automatically).")
    lib = library_path(cfg)
    gdir = safe_game_dir(lib, game_id)
    if not gdir:
        raise ClipError("game not found")
    game = read_json(gdir / "game.json")
    game["id"] = game_id
    video = game.get("video")
    if not video:
        raise ClipError("this game has no video")
    src = gdir / video["file"]
    if not src.is_file():
        raise ClipError("the video file is missing")
    try:
        start, end = float(start), float(end)
    except (TypeError, ValueError):
        raise ClipError("bad start/end")
    if not (0 <= start < end):
        raise ClipError("the clip must have a positive length")
    if end - start > MAX_CLIP_SECONDS:
        raise ClipError(f"clips are limited to {MAX_CLIP_SECONDS // 60} minutes")
    vdur = video.get("duration")
    if vdur and end > vdur + 1.0:
        raise ClipError("the clip ends after the end of the video")
    quality = str(quality or "balanced")
    if quality not in ("best", "balanced") and not re.fullmatch(r"size:\d+(\.\d+)?", quality):
        raise ClipError("bad quality setting")
    job = {"id": uuid.uuid4().hex[:12], "state": "queued", "progress": 0.0, "error": None, "clip": None,
           "created": time.time()}
    with _LOCK:
        for k in [k for k, j in JOBS.items() if time.time() - j["created"] > 3600]:
            JOBS.pop(k, None)
        JOBS[job["id"]] = job
    threading.Thread(target=_run_job, daemon=True,
                     args=(job, cfg, src, game, gdir, start, end, name, quality, video.get("fps"))).start()
    return job["id"]


def job_status(job_id):
    return JOBS.get(job_id)


# ------------------------------------------------------------------ the clip library

def list_clips(cfg) -> list:
    out = []
    d = clips_dir(cfg)
    for js in d.glob("*.json"):
        try:
            meta = read_json(js)
        except Exception:
            continue
        mp4 = d / f"{js.stem}.mp4"
        if not mp4.is_file():
            continue
        meta["id"] = js.stem
        meta["bytes"] = mp4.stat().st_size
        meta["hasThumb"] = (d / f"{js.stem}.jpg").is_file()
        out.append(meta)
    out.sort(key=lambda m: m.get("createdAt", ""), reverse=True)
    return out


def delete_clip(cfg, cid: str) -> bool:
    files = clip_files(cfg, cid)
    if not files or not files[0].exists():
        return False
    for p in files:
        for _ in range(5):
            try:
                p.unlink(missing_ok=True)
                break
            except OSError:
                time.sleep(0.3)
    return True


# ------------------------------------------------------------------ OS helpers

def _test_desktop(action: str, path: Path) -> bool:
    """Under the test runner (env LOLREC_TEST_DESKTOP_LOG = a file), log the action instead of opening Explorer or
    touching the real clipboard, so running the tests never pops up windows on the owner's PC."""
    log = os.environ.get("LOLREC_TEST_DESKTOP_LOG")
    if not log:
        return False
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"{action}\t{path}\n")
    return True


def reveal(path: Path) -> None:
    """Show a file in Explorer (Finder / file manager elsewhere)."""
    path = Path(path)
    if _test_desktop("reveal", path):
        return
    if sys.platform.startswith("win"):
        subprocess.Popen(["explorer", "/select,", str(path)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path.parent)])


def copy_file_to_clipboard(path: Path) -> None:
    """Put the *file* on the Windows clipboard so it can be pasted straight into Discord/WhatsApp Web."""
    if _test_desktop("copy", Path(path)):
        return
    if not sys.platform.startswith("win"):
        raise ClipError("copying a file to the clipboard only works on Windows")
    env = dict(os.environ, LOLREC_CLIP=str(path))
    r = subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -LiteralPath $env:LOLREC_CLIP"],
                       env=env, capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise ClipError("could not copy: " + (r.stderr or "").strip()[:200])
