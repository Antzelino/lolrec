"""The built-in recorder: films League's game window and records the game's sound. No other program is needed.

Video: ffmpeg grabs the window with Windows' own screen-capture API (the same one OBS's "Window Capture" uses) and
encodes it on the graphics card (NVIDIA / AMD / Intel; the processor is the fallback), so the game barely notices.
Our own ffmpeg build (tools/ffmpeg-build) takes only the pictures it needs from Windows; any other ffmpeg works too, but
costs the game a few more frames. NVIDIA records at constant quality: quiet moments make small files.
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
# "h264_nvenc_basic" is for older NVIDIA cards that cannot do the extra compression tricks.
ENCODERS = ["h264_nvenc", "h264_nvenc_basic", "h264_amf", "h264_qsv", "libx264"]
# With "B-frames" ffmpeg reports its progress this many pictures behind (it counts in decoding order), which would put
# video second 0 that much too late.
REORDER_FRAMES = {"h264_nvenc": 2, "libx264": 2}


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
    fps = int(cfg.get("video_fps") or 30)
    quality = int(cfg.get("video_quality") or 30)      # lower = better picture, bigger file
    mbps = float(cfg.get("video_bitrate_mbps") or 10)  # the most a busy moment may use
    peak = ["-maxrate", f"{mbps:g}M", "-bufsize", f"{mbps * 2:g}M", "-g", str(fps * 2)]
    if enc.startswith("h264_nvenc"):
        args = ["-c:v", "h264_nvenc", "-preset", "p4", "-tune", "hq", "-multipass", "disabled", "-rc", "vbr",
                "-cq", str(quality), "-b:v", "0", "-delay", "0", *peak]
        if enc == "h264_nvenc":       # about 15% smaller at the same quality (RTX 20 series and newer)
            args += ["-bf", "3", "-b_ref_mode", "middle", "-temporal-aq", "1"]
        else:
            args += ["-bf", "0"]
        return args, ""
    rate = ["-b:v", f"{mbps * 0.6:g}M", *peak]
    if enc == "h264_amf":
        return ["-c:v", enc, "-quality", "balanced", "-rc", "vbr_peak", *rate], ""
    if enc == "h264_qsv":
        return ["-c:v", enc, "-preset", "medium", *rate], ",hwmap=derive_device=qsv,format=qsv"
    # no usable graphics-card encoder: the processor does it (more work for it, so a lighter setting)
    return (["-c:v", "libx264", "-preset", "veryfast", "-crf", str(quality - 4), *peak, "-pix_fmt", "yuv420p"],
            ",hwdownload,format=bgra,scale=out_color_matrix=smpte170m:out_range=tv,format=yuv420p")


# What the encoders write: the colours are converted with the "BT.601" matrix and limited range (measured with
# NVENC; ffmpeg would otherwise label the file with the capture's RGB tags, which browsers cannot read).
_COLOR_TAGS = ["-vf", "setparams=colorspace=smpte170m:color_primaries=bt709:color_trc=iec61966-2-1:range=tv"]


def _video_command(ff, win, enc, cfg, out: Path, size):
    hwnd = win[0]
    fps = int(cfg.get("video_fps") or 30)
    args, tail = _encoder_args(enc, cfg)
    if FAKE:
        # a moving test picture instead of the window; always the processor
        src = f"testsrc2=size=640x360:rate={fps}"
        realtime = ["-re"]     # a generated picture would otherwise be made much faster than the clock
        args = ["-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-pix_fmt", "yuv420p", "-g", str(fps * 2)]
    else:
        realtime = []
        ow, oh = size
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
        self._vproc = self._aproc = None
        self.parts = []               # [file, clock time of its first picture]; more than one if the picture had to be restarted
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
        if not self._video_parts():
            self.problem = self.problem or "the game window could not be recorded."
            return None
        a_ok = self._audio_ok and self.audio_file.exists() and self.audio_file.stat().st_size > 0
        t = time.monotonic()
        log("Saving: joining the picture and the sound...")
        try:
            self._mux(a_ok)
        except Exception as e:
            log(f"WARNING: could not finish the video ({e})")
            self.problem = "the video could not be finished."
            return None
        log(f"Saving: joined in {time.monotonic() - t:.1f} s.")
        for f in [*(p[0] for p in self.parts), self.audio_file, self.dir / "parts.txt"]:
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass
        return self.final_file

    def abort(self) -> None:
        """Stop filming but delete nothing."""
        self._end()

    def keep(self, folder) -> list:
        """The video could not be finished: move the raw picture and sound into `folder` and return their names. Nothing is
        kept if there is no picture at all."""
        self._end()
        kept = []
        parts = self._video_parts()
        if parts:
            for f in [*(p[0] for p in parts), self.audio_file]:
                if f.exists() and f.stat().st_size > 0:
                    try:
                        shutil.move(str(f), str(Path(folder) / f.name))
                    except OSError as e:
                        log(f"WARNING: could not move {f} ({e}); it stays there.")
                        return kept
                    kept.append(f.name)
        shutil.rmtree(self.dir, ignore_errors=True)
        return kept

    def discard(self) -> None:
        self._end()
        shutil.rmtree(self.dir, ignore_errors=True)

    # ---- internals

    def _video_parts(self) -> list:
        return [p for p in self.parts if p[0].exists() and p[0].stat().st_size > 0]

    def _end(self) -> None:
        self._stop.set()
        self._ask_to_finish(self._vproc)
        for thread, name in ((self._vthread, "_vproc"), (self._athread, "_aproc")):
            if thread is None:
                continue
            thread.join(20)
            p = getattr(self, name)
            if thread.is_alive() and p is not None and p.poll() is None:
                log("WARNING: ffmpeg did not stop when asked; closing it.")
                p.kill()
                thread.join(10)

    @staticmethod
    def _ask_to_finish(p) -> None:
        if p is not None and p.poll() is None:
            try:
                p.stdin.write("q")
                p.stdin.flush()
            except (OSError, ValueError):
                pass

    def _mux(self, with_audio: bool) -> None:
        ff = find_ffmpeg()
        cmd = [ff, "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
        parts = self._video_parts()
        if len(parts) == 1:
            cmd += ["-i", str(parts[0][0])]
        else:      # each part starts at its own moment: "duration" is where the next one begins, so the timing stays right
            lines = ["ffconcat version 1.0"]
            for i, (f, start) in enumerate(parts):
                lines.append(f"file '{f.name}'")
                if i + 1 < len(parts):
                    lines.append(f"duration {parts[i + 1][1] - start:.3f}")
            listing = self.dir / "parts.txt"
            listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
            cmd += ["-f", "concat", "-safe", "0", "-i", str(listing)]
        if with_audio:
            d = self._audio_t0 - self._rec_start      # when the sound began, in video time (negative = before the video)
            cmd += (["-itsoffset", f"{d:.3f}"] if d >= 0 else ["-ss", f"{-d:.3f}"]) + ["-i", str(self.audio_file)]
        cmd += ["-map", "0:v", *(["-map", "1:a"] if with_audio else []), "-c", "copy",
                "-movflags", "+faststart", str(self.final_file)]
        # stdin: never lolrec's own. Under the launcher that is a pipe lolrec is reading from, and an ffmpeg that has it
        # freezes for good. The time limit is far above what even a very long game needs.
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                           creationflags=_NOWIN, timeout=900)
        if r.returncode != 0 or not self.final_file.exists():
            raise CaptureError((r.stderr or "ffmpeg failed").strip().splitlines()[-1])

    # ---- video

    def _video_loop(self) -> None:
        cfg = self.cfg
        ff = find_ffmpeg()
        deadline = time.monotonic() + float(cfg.get("loading_timeout_seconds", 900))
        order = _encoder_order(self.encoder_file) if self.encoder_file else list(ENCODERS)
        failures = 0
        short = 0
        size = None          # the picture size of the first part; later parts must have the same
        while not self._stop.is_set() and (self.parts or time.monotonic() < deadline):
            win = self.find()
            if win is None:
                self._stop.wait(0.5)
                continue
            size = size or video_size(win[1], win[2], cfg)
            got = False
            for enc in order:
                if self._stop.is_set():
                    return
                if FAKE and enc != order[0]:
                    break
                out = self.dir / f"video.{len(self.parts)}.mkv" if self.parts else self.video_file
                started = time.monotonic()
                got, why = self._run_video(ff, win, enc, out, size)
                if got:
                    if self.encoder_file and not FAKE and enc != "h264_nvenc_basic":   # (try the full one next time)
                        try:
                            self.encoder_file.parent.mkdir(parents=True, exist_ok=True)
                            self.encoder_file.write_text(enc, encoding="utf-8")
                        except OSError:
                            pass
                    break
                if "No such filter" in why:
                    self.problem = ("this ffmpeg is too old to record a window (restart lolrec to get a newer one).")
                    log(f"WARNING: no video - {why}")
                    return
                log(f"Video encoder {enc} did not start ({why}); trying the next one...")
            if got:
                if self._stop.is_set():
                    return
                # nobody asked it to stop: the game is closing, or Windows ended the capture in the middle of the game
                short = short + 1 if time.monotonic() - started < 5 else 0
                log(f"The picture stopped ({why}); starting it again if the game is still there.")
                if short >= 5:
                    log("WARNING: the picture keeps stopping; giving up on it for this game.")
                    return
                order, failures = [enc], 0
                self._stop.wait(1.0)
                continue
            failures += 1
            if failures >= 3 and not self.parts:
                self.problem = "none of the video encoders could record the game window."
                return
            self._stop.wait(5.0 if self.parts else 1.0)
        if not self._first_frame.is_set() and not self._stop.is_set():
            self.problem = "the game window never appeared."

    def _run_video(self, ff, win, enc, out: Path, size):
        """Run ffmpeg once. Returns (it produced pictures, why it ended)."""
        cmd = _video_command(ff, win, enc, self.cfg, out, size)
        out.unlink(missing_ok=True)
        p = _spawn(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
        self._vproc = p
        if self._stop.is_set():       # stop() came while it was starting
            self._ask_to_finish(p)
        err = []
        reader = threading.Thread(target=lambda: [err.append(ln.strip()) for ln in p.stderr], daemon=True)
        reader.start()
        got = False
        out_time = None
        frames = 0
        best = None
        lag = 0.0 if FAKE else REORDER_FRAMES.get(enc, 0) / int(self.cfg.get("video_fps") or 30)
        for line in p.stdout:     # progress report: key=value lines, a block every 0.25 s
            key, _, val = line.strip().partition("=")
            if key == "out_time_us" and val.lstrip("-").isdigit():
                out_time = int(val) / 1e6
            elif key == "frame" and val.isdigit():
                frames = int(val)
            elif key == "progress" and frames >= 1 and out_time is not None and out_time >= 0:
                # the video has reached `out_time` seconds right now; the earliest such estimate is the closest one
                est = time.monotonic() - out_time - lag
                if best is None or est < best:
                    best = est
                    if got:
                        part[1] = best
                    if not self.parts or self.parts[0][0] == out:     # video second 0 = the first part's
                        self._rec_start = best
                if not got:
                    got = True
                    part = [out, best]
                    self.parts.append(part)
                    self._first_frame.set()
                    log(f"Recording the game window ({enc}).")
        p.wait()
        reader.join(2)
        why = " | ".join(err[-3:]) if err else f"ffmpeg exited with code {p.returncode}"
        return got, re.sub(r"\s+", " ", why)[:300]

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
        proc = self._aproc = _spawn(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
