"""The built-in recorder: films League's game window and records what you hear. No other program is needed.

Video: ffmpeg grabs the window with Windows' own screen-capture API (the same one OBS's "Window Capture" uses) and
encodes it on the graphics card (NVIDIA / AMD / Intel; the processor is the fallback), so the game barely notices.
Sound: only the game's own sound - Windows' "process loopback" of League's process (lolrec/procaudio.py), so music,
voice chat and other programs are not in the video - encoded to AAC by a second ffmpeg.
Both go to temporary files; when the game is over they are joined into one video.mp4 (no re-encoding: seconds).
Video and sound are separate on purpose: whichever fails, the other is still saved.

Everything ffmpeg runs in is tied to lolrec with a Windows "job": if lolrec dies, the recording stops with it.
"""
from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from .ffmpegutil import find_ffmpeg
from .util import log

WINDOWS = sys.platform.startswith("win")
GAME_EXE = "league of legends.exe"
# Tests: a generated picture and silence instead of the League window and the speakers (set by tests/common.py)
FAKE = os.environ.get("LOLREC_TEST_CAPTURE") == "fake"
NO_WINDOW = os.environ.get("LOLREC_TEST_CAPTURE") == "none"      # ... or a game window that can never be found
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_BELOW_NORMAL = 0x00004000   # ffmpeg should never take CPU time away from the game

# Order to try the video encoders in (the one that worked last time goes first; see _encoder_order).
ENCODERS = ["h264_nvenc", "h264_amf", "h264_qsv", "libx264"]


class CaptureError(Exception):
    pass


# ------------------------------------------------------------------ the game window (Windows only)

def find_game_window():
    """(window handle, width, height) of League's game window (its drawing area, in pixels), or None if there is none."""
    if FAKE:
        return (0, 640, 360)
    if NO_WINDOW or not WINDOWS:
        return None
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    try:   # real pixels, whatever the display scaling is (only for this thread)
        user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        pass
    found = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = kernel32.OpenProcess(0x1000, False, pid.value)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return True
        try:
            buf = ctypes.create_unicode_buffer(1040)
            n = wintypes.DWORD(1040)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) \
                    and os.path.basename(buf.value).lower() == GAME_EXE:
                r = wintypes.RECT()
                user32.GetClientRect(hwnd, ctypes.byref(r))
                if r.right >= 200 and r.bottom >= 200:
                    found.append((r.right * r.bottom, int(hwnd), r.right, r.bottom))
        finally:
            kernel32.CloseHandle(h)
        return True
    user32.EnumWindows(proto(each), 0)
    if not found:
        return None
    _, hwnd, w, h = max(found)
    return hwnd, w, h


def window_pid(hwnd) -> int:
    """The process that owns a window."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32")
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


# ------------------------------------------------------------------ a Windows job: ffmpeg dies with lolrec

_job = None


def _bind_to_job(proc: subprocess.Popen) -> None:
    global _job
    if not WINDOWS:
        return
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        if _job is None:
            class BASIC(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class IO(ctypes.Structure):
                _fields_ = [(n, ctypes.c_uint64) for n in ("a", "b", "c", "d", "e", "f")]

            class EXT(ctypes.Structure):
                _fields_ = [("Basic", BASIC), ("Io", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            job = k32.CreateJobObjectW(None, None)
            info = EXT()
            info.Basic.LimitFlags = 0x2000   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
            if not job or not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
                return
            _job = job
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.AssignProcessToJobObject(_job, int(proc._handle))
    except Exception as e:   # only a safety net
        log(f"(could not tie ffmpeg to lolrec: {e})")


def _spawn(cmd, **kw) -> subprocess.Popen:
    p = subprocess.Popen(cmd, creationflags=_NOWIN | _BELOW_NORMAL, **kw)
    _bind_to_job(p)
    return p


# ------------------------------------------------------------------ video settings

def _even(n: float) -> int:
    return max(2, int(n) // 2 * 2)


def video_size(win_w: int, win_h: int, cfg: dict):
    """The picture size to record: the window's own size, at most video_height tall (the shape never changes)."""
    cap = int(cfg.get("video_height") or 1080)
    if win_h <= cap:
        return _even(win_w), _even(win_h)
    return _even(win_w * cap / win_h), _even(cap)


def _encoder_args(enc: str, cfg: dict):
    """(output options, filter to add after the capture) for one encoder."""
    fps = int(cfg.get("video_fps") or 60)
    mbps = float(cfg.get("video_bitrate_mbps") or 10)
    rate = ["-b:v", f"{mbps:g}M", "-maxrate", f"{mbps * 1.5:g}M", "-bufsize", f"{mbps * 2:g}M", "-g", str(fps * 2)]
    if enc == "h264_nvenc":
        return ["-c:v", enc, "-preset", "p5", "-tune", "hq", "-rc", "vbr", "-bf", "2", *rate], ""
    if enc == "h264_amf":
        return ["-c:v", enc, "-quality", "balanced", "-rc", "vbr_peak", *rate], ""
    if enc == "h264_qsv":
        return ["-c:v", enc, "-preset", "medium", *rate], ",hwmap=derive_device=qsv,format=qsv"
    # no usable graphics-card encoder: the processor does it (more work for it, so a lighter setting)
    return (["-c:v", "libx264", "-preset", "veryfast", *rate, "-pix_fmt", "yuv420p"],
            ",hwdownload,format=bgra,scale=out_color_matrix=smpte170m:out_range=tv,format=yuv420p")


# What the encoders write: the colours are converted with the "BT.601" matrix and limited range (measured with
# NVENC; ffmpeg would otherwise label the file with the capture's RGB tags, which browsers cannot read).
_COLOR_TAGS = ["-vf", "setparams=colorspace=smpte170m:color_primaries=bt709:color_trc=iec61966-2-1:range=tv"]


def _video_command(ff, win, enc, cfg, out: Path):
    hwnd, w, h = win
    fps = int(cfg.get("video_fps") or 60)
    args, tail = _encoder_args(enc, cfg)
    if FAKE:
        # a moving test picture instead of the window; always the processor
        src = f"testsrc2=size=640x360:rate={fps}"
        realtime = ["-re"]     # a generated picture would otherwise be made much faster than the clock
        args = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", str(fps * 2)]
    else:
        realtime = []
        ow, oh = video_size(w, h, cfg)
        src = (f"gfxcapture=hwnd={hwnd}:max_framerate={fps}:resize_mode=scale_aspect:width={ow}:height={oh}{tail}")
    return [ff, "-hide_banner", "-loglevel", "warning", "-y", "-progress", "pipe:1", "-nostats", "-stats_period", "0.25",
            *realtime, "-f", "lavfi", "-i", src, "-fps_mode", "cfr", "-r", str(fps), *args, *_COLOR_TAGS, "-f", "matroska", str(out)]


def _read_encoder_choice(path: Path):
    try:
        e = path.read_text(encoding="utf-8").strip()
        return e if e in ENCODERS else None
    except OSError:
        return None


def _encoder_order(path: Path):
    first = _read_encoder_choice(path)
    return ([first] if first else []) + [e for e in ENCODERS if e != first]


# ------------------------------------------------------------------ the recording

class Capture:
    """Records one game. start() returns at once; stop() ends it and returns the finished .mp4 (or None).

    rec_start: time.monotonic() at the moment of the video's first picture (None until it is known), so that
    "video time = clock time - rec_start". problem: a sentence for the user if something did not work."""

    def __init__(self, cfg: dict, workdir, finder=None, encoder_file=None):
        self.cfg = cfg
        self.dir = Path(workdir)
        self.find = finder or find_game_window
        self.encoder_file = Path(encoder_file) if encoder_file else None
        self.problem = None
        self.audio_problem = None      # why there is no sound (the picture is recorded anyway)
        self._stop = threading.Event()
        self._vthread = self._athread = None
        self._vproc = None
        self._first_frame = threading.Event()
        self._rec_start = None
        self._audio_t0 = None
        self._audio_ok = False
        self.video_file = self.dir / "video.mkv"
        self.audio_file = self.dir / "audio.mka"
        self.final_file = self.dir / "video.mp4"

    # ---- public

    @property
    def rec_start(self):
        return self._rec_start

    def start(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        if find_ffmpeg() is None:
            self.problem = "ffmpeg was not found."
            return
        self._vthread = threading.Thread(target=self._video_loop, name="capture-video", daemon=True)
        self._vthread.start()
        if self.cfg.get("record_audio", True):
            self._athread = threading.Thread(target=self._audio_loop, name="capture-audio", daemon=True)
            self._athread.start()

    def wait_for_picture(self, timeout: float) -> bool:
        return self._first_frame.wait(timeout)

    def trouble(self, game_seconds: float):
        """A sentence if recording is known to have failed, else None. (A game that is already running but has no picture
        yet is a failure too: the game window is up by then.)"""
        if self.problem:
            return self.problem
        if game_seconds > 45 and not self._first_frame.is_set():
            return "the game window could not be recorded."
        return None

    def stop(self):
        """End the recording and join video + sound. Returns the finished file, or None (see .problem)."""
        self._end()
        v_ok = self.video_file.exists() and self.video_file.stat().st_size > 0 and self._rec_start is not None
        if not v_ok:
            self.problem = self.problem or "the game window could not be recorded."
            return None
        a_ok = self._audio_ok and self.audio_file.exists() and self.audio_file.stat().st_size > 0
        try:
            self._mux(a_ok)
        except Exception as e:
            log(f"WARNING: could not finish the video ({e})")
            self.problem = "the video could not be finished."
            return None
        for f in (self.video_file, self.audio_file):
            f.unlink(missing_ok=True)
        return self.final_file

    def discard(self) -> None:
        self._end()
        shutil.rmtree(self.dir, ignore_errors=True)

    # ---- internals

    def _end(self) -> None:
        self._stop.set()
        p = self._vproc
        if p is not None and p.poll() is None:
            try:
                p.stdin.write("q")
                p.stdin.flush()
            except (OSError, ValueError):
                pass
        for t in (self._vthread, self._athread):
            if t is not None:
                t.join(30)

    def _mux(self, with_audio: bool) -> None:
        ff = find_ffmpeg()
        cmd = [ff, "-hide_banner", "-loglevel", "error", "-y", "-i", str(self.video_file)]
        if with_audio:
            d = self._audio_t0 - self._rec_start      # when the sound began, in video time (negative = before the video)
            cmd += (["-itsoffset", f"{d:.3f}"] if d >= 0 else ["-ss", f"{-d:.3f}"]) + ["-i", str(self.audio_file)]
        cmd += ["-map", "0:v", *(["-map", "1:a"] if with_audio else []), "-c", "copy",
                "-movflags", "+faststart", str(self.final_file)]
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", creationflags=_NOWIN)
        if r.returncode != 0 or not self.final_file.exists():
            raise CaptureError((r.stderr or "ffmpeg failed").strip().splitlines()[-1])

    # ---- video

    def _video_loop(self) -> None:
        cfg = self.cfg
        ff = find_ffmpeg()
        deadline = time.monotonic() + float(cfg.get("loading_timeout_seconds", 900))
        order = _encoder_order(self.encoder_file) if self.encoder_file else list(ENCODERS)
        failures = 0
        while not self._stop.is_set() and time.monotonic() < deadline:
            win = self.find()
            if win is None:
                self._stop.wait(0.5)
                continue
            for enc in order:
                if self._stop.is_set():
                    return
                if FAKE and enc != order[0]:
                    break
                got, why = self._run_video(ff, win, enc)
                if got:
                    if self.encoder_file and not FAKE:
                        try:
                            self.encoder_file.parent.mkdir(parents=True, exist_ok=True)
                            self.encoder_file.write_text(enc, encoding="utf-8")
                        except OSError:
                            pass
                    return    # the picture ran; whenever it ends (game closed / stop) so does the recording
                if "No such filter" in why:
                    self.problem = ("this ffmpeg is too old to record a window (restart lolrec to get a newer one).")
                    log(f"WARNING: no video - {why}")
                    return
                log(f"Video encoder {enc} did not start ({why}); trying the next one...")
            failures += 1
            if failures >= 3:
                self.problem = "none of the video encoders could record the game window."
                return
            self._stop.wait(1.0)
        if not self._first_frame.is_set() and not self._stop.is_set():
            self.problem = "the game window never appeared."

    def _run_video(self, ff, win, enc):
        """Run ffmpeg once. Returns (True, "") if it produced pictures, else (False, why it could not)."""
        cmd = _video_command(ff, win, enc, self.cfg, self.video_file)
        self.video_file.unlink(missing_ok=True)
        p = _spawn(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
        self._vproc = p
        err = []
        threading.Thread(target=lambda: [err.append(ln.strip()) for ln in p.stderr], daemon=True).start()
        got = False
        out_time = None
        frames = 0
        best = None
        for line in p.stdout:     # progress report: key=value lines, a block every 0.25 s
            key, _, val = line.strip().partition("=")
            if key == "out_time_us" and val.lstrip("-").isdigit():
                out_time = int(val) / 1e6
            elif key == "frame" and val.isdigit():
                frames = int(val)
            elif key == "progress" and frames >= 1 and out_time is not None and out_time >= 0:
                # the video has reached `out_time` seconds right now; the earliest such estimate is the closest one
                est = time.monotonic() - out_time
                if best is None or est < best:
                    best = est
                    self._rec_start = best
                if not got:
                    got = True
                    self._first_frame.set()
                    log(f"Recording the game window ({enc}).")
        p.wait()
        if not got:
            why = " | ".join(err[-3:]) if err else f"ffmpeg exited with code {p.returncode}"
            return False, re.sub(r"\s+", " ", why)[:300]
        if p.returncode not in (0, None) and not self._stop.is_set():
            log(f"The video recording ended early ({err[-1] if err else 'code ' + str(p.returncode)}).")
        return True, ""

    # ---- sound

    def _open_sound(self, q):
        """Start listening to the game's sound (only the game: its process and what it starts). Returns the listener, or
        None with .audio_problem set. The game window may still be starting up, so it is looked for until the video
        gives up too."""
        from .procaudio import ProcessSound
        deadline = time.monotonic() + float(self.cfg.get("loading_timeout_seconds", 900))
        pid = None
        while pid is None:
            win = self.find()
            if win is not None:
                pid = window_pid(win[0])
            elif self._stop.is_set() or time.monotonic() > deadline:
                self.audio_problem = "the game was not found."
                return None
            else:
                self._stop.wait(0.5)
        sound = ProcessSound(pid)
        try:
            sound.start(q.put)
        except OSError as e:
            self.audio_problem = str(e)
            return None
        return sound

    def _audio_loop(self) -> None:
        q = queue.SimpleQueue()
        sound = None
        rate, ch = 48000, 2
        if not FAKE:
            try:
                sound = self._open_sound(q)
            except Exception as e:
                self.audio_problem = str(e)
            if sound is None:
                log(f"WARNING: no sound will be recorded in this game - {self.audio_problem}")
                return
        ff = find_ffmpeg()
        cmd = [ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "s16le", "-ar", str(rate), "-ac", str(ch),
               "-i", "pipe:0", "-ac", "2", "-c:a", "aac", "-b:a", "160k", "-f", "matroska", str(self.audio_file)]
        proc = _spawn(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        t0 = time.monotonic()
        self._audio_t0 = t0
        bpf = 2 * ch                  # bytes per sample frame
        written = 0                   # sample frames given to ffmpeg so far
        try:
            while True:
                try:
                    data = q.get(timeout=0.02)
                except queue.Empty:
                    data = None
                if data is not None:
                    proc.stdin.write(data)
                    written += len(data) // bpf
                else:
                    # Windows sends nothing while it is silent: fill the gap so the sound stays in step with the clock
                    gap = int((time.monotonic() - t0) * rate) - written
                    if gap >= rate // 25:
                        proc.stdin.write(bytes(gap * bpf))
                        written += gap
                if self._stop.is_set():
                    if sound is not None:
                        sound.stop()          # no more sound arrives; write what is still waiting, then finish
                    if q.empty():
                        break
            self._audio_ok = True
        except (OSError, ValueError) as e:
            log(f"The sound recording stopped early ({e}).")
        finally:
            try:
                if sound is not None:
                    sound.stop()
            except Exception:
                pass
            try:
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(20)
            except subprocess.TimeoutExpired:
                proc.kill()
        if self.audio_file.exists() and self.audio_file.stat().st_size > 0:
            self._audio_ok = True
