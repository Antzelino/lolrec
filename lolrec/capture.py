"""The built-in recorder: films League's game window and records the game's sound. No other program is needed.

Video: ffmpeg grabs the window with Windows' own screen-capture API (the same one OBS's "Window Capture" uses) and
encodes it on the graphics card (NVIDIA / AMD / Intel; the processor is the fallback), so the game barely notices.
Our own ffmpeg build (tools/ffmpeg-build) takes only the pictures it needs from Windows; any other ffmpeg works too, but
costs the game a few more frames. NVIDIA records at constant quality: quiet moments make small files.
Sound: only the game's own sound - Windows' "process loopback" of League's process (lolrec/procaudio.py), so music,
voice chat and other programs are not in the video - encoded to AAC by a second ffmpeg. Windows' capture is opened anew
every 20 seconds (it breaks up after a while otherwise), and the tiny gap that leaves is smoothed over (lolrec/soundfix.py).
Both go to temporary files, which are joined into one video.mp4 (no re-encoding) while the game is on
(lolrec/livejoin.py), so it is ready when the game is left; if that did not work, they are joined at the end (~5 s a GB).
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
from collections import deque
from pathlib import Path

from .diag import free_gb
from .ffmpegutil import find_ffmpeg
from .soundfix import Mender
from .util import log, scrub

WINDOWS = sys.platform.startswith("win")
GAME_EXE = "league of legends.exe"
# Tests: a generated picture and silence instead of the League window and the speakers (set by tests/common.py)
FAKE = os.environ.get("LOLREC_TEST_CAPTURE") == "fake"
NO_WINDOW = os.environ.get("LOLREC_TEST_CAPTURE") == "none"      # ... or a game window that can never be found
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_BELOW_NORMAL = 0x00004000   # an ffmpeg that does heavy processor work (libx264) must never take it away from the game
_NORMAL = 0x00000020         # the others use little processor, but must be on time: below normal, a game that keeps
                             # the processor busy could make them late (a stutter in the recording)

# Order to try the video encoders in (the one that worked last time goes first; see _encoder_order).
# "h264_nvenc_basic" is for older NVIDIA cards that cannot do the extra compression tricks.
ENCODERS = ["h264_nvenc", "h264_nvenc_basic", "h264_amf", "h264_qsv", "libx264"]
# With "B-frames" ffmpeg reports its progress this many pictures behind (it counts in decoding order), which would put
# video second 0 that much too late.
REORDER_FRAMES = {"h264_nvenc": 2, "libx264": 2}
# room kept at the front of a finished video for its index (see Capture._mux)
MOOV_PER_PACKET = 40
MOOV_BASE = 1_000_000
# Joining while the game is on (lolrec/livejoin.py) starts after this many seconds of picture: by then the moment of
# video second 0 (rec_start) has settled. If it still moves by more than LIVE_SHIFT_TOLERANCE seconds (the sound would
# be off by that much), the live result is not used.
LIVE_JOIN_AFTER = 30.0
LIVE_SHIFT_TOLERANCE = 0.015
LIVE_RESTART_WITHIN = 300.0  # (later, starting over would mean reading the whole recording again during the game)
LIVE_RESTARTS = 5
TIDY = True                  # tests: False keeps the raw picture and sound after saving
# Every so often: this many gaps in the game's sound since the last look mean it is breaking up (it should not: its
# capture is opened anew in time, see procaudio), and the capture is opened anew at once.
BREAKUP_SECONDS = 5.0
BREAKUP_GAPS = 5
# Windows hands nothing over while the game is silent, so the sound file is kept going with the clock - this many seconds
# behind it: a piece that is only read late (Windows keeps 0.2 s for us) still finds its own place, by its time stamp.
SOUND_FILL_BEHIND = 0.25


class CaptureError(Exception):
    pass


# ------------------------------------------------------------------ the game window (Windows only)

def find_game_window():
    """(window handle, width, height) of League's game window (its drawing area, in pixels), or None if there is none."""
    if FAKE:
        return (0, 640, 360)
    found = [(w * h, hwnd, w, h) for hwnd, w, h, visible in game_windows() if visible and w >= 200 and h >= 200]
    if not found:
        return None
    _, hwnd, w, h = max(found)
    return hwnd, w, h


def describe_windows() -> str:
    """For the log, when there is no window to film: what the game process does have."""
    try:
        found = [f"{w}x{h} {'visible' if visible else 'hidden'}" for _, w, h, visible in game_windows()]
    except Exception as e:
        return f"could not list windows ({e})"
    return ", ".join(found[:8]) or "the game process has no window"


def game_windows() -> list:
    """[(window handle, width, height, visible)] of every window of League's game process."""
    if NO_WINDOW or not WINDOWS:
        return []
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
                found.append((int(hwnd), r.right, r.bottom, bool(user32.IsWindowVisible(hwnd))))
        finally:
            kernel32.CloseHandle(h)
        return True
    user32.EnumWindows(proto(each), 0)
    return found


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


def _spawn(cmd, heavy=False, **kw) -> subprocess.Popen:
    """Start an ffmpeg (tied to lolrec); heavy = it does the encoding on the processor (lower priority than the game)."""
    p = subprocess.Popen(cmd, creationflags=_NOWIN | (_BELOW_NORMAL if heavy else _NORMAL), **kw)
    _bind_to_job(p)
    return p


def _log_ffmpeg(stream, what: str, keep=None) -> None:
    """Pass what ffmpeg complains about into the log as it happens (not the same line over and over, and not without end)."""
    seen = {}
    try:
        for line in stream:
            if isinstance(line, bytes):
                line = line.decode("utf-8", "replace")
            line = line.strip()
            if not line:
                continue
            if keep is not None:
                keep.append(line)
            kind = re.sub(r"0x[0-9a-fA-F]+|\d+", "#", line)
            seen[kind] = seen.get(kind, 0) + 1
            if seen[kind] <= 3 and len(seen) <= 40:
                log(f"ffmpeg ({what}): {scrub(line)[:400]}" + (" (not logging more of these)" if seen[kind] == 3 else ""))
    except (OSError, ValueError):
        pass


# ------------------------------------------------------------------ video settings

def _even(n: float) -> int:
    return max(2, int(n) // 2 * 2)


def video_size(win_w: int, win_h: int, cfg: dict):
    """The picture size to record: the window's own size (the size the game is played at), or at most video_height
    tall if that is set (the shape never changes). Never wider than 4096: the graphics cards' H.264 encoders stop
    there (a super-wide 5120x1440 screen is recorded at 4096x1152)."""
    cap = int(cfg.get("video_height") or 0) or win_h
    scale = min(1.0, cap / win_h, MAX_WIDTH / win_w)
    if scale >= 1.0:
        return _even(win_w), _even(win_h)
    return _even(win_w * scale), _even(win_h * scale)


MAX_WIDTH = 4096


def _encoder_args(enc: str, cfg: dict, size=(1920, 1080)):
    """(output options, filter to add after the capture) for one encoder."""
    fps = int(cfg.get("video_fps") or 30)
    quality = int(cfg.get("video_quality") or 30)      # lower = better picture, bigger file
    # the most a busy moment may use; the setting is for 1080p, a bigger picture gets more (never less)
    mbps = round(float(cfg.get("video_bitrate_mbps") or 10) * max(1.0, size[0] * size[1] / (1920 * 1080)), 1)
    peak = ["-maxrate", f"{mbps:g}M", "-bufsize", f"{mbps * 2:g}M", "-g", str(fps * 2)]
    if enc.startswith("h264_nvenc"):
        # p4, no spatial AQ: p6 + spatial AQ (a slightly better picture) at 1440p made the recording choppy while the
        # graphics card was busy with the game (12% repeated pictures, uneven steps; measured Dec 2026, RTX 3070) -
        # either one alone was fine, but p4 is enough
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
    args, tail = _encoder_args(enc, cfg, size)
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
        self._frames = 0              # pictures of the current part, and when the last new one came (for the log)
        self._frame_at = None
        self._progress = {}
        self._stalled = False
        self._heard = 0               # sample frames that really came from the game (the rest is filled-in silence)
        self._sound = None
        self._sound_lost = False
        self._mender = None
        self.video_file = self.dir / "video.mkv"
        self.audio_file = self.dir / "audio.mka"
        self.final_file = self.dir / "video.mp4"
        self.joined = None            # how the video was finished: "live" (during the game) or "end"
        self.live_tried = False       # joining during the game was started
        self.live_shift = None        # the sound's place that the live joining used (within LIVE_SHIFT_TOLERANCE of the last)
        self._live = None
        self._live_lock = threading.Lock()
        self._vproc_out = None        # the file the running video ffmpeg writes

    # ---- public

    @property
    def rec_start(self):
        return self._rec_start

    def start(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        log(f"Capture: working in {self.dir} ({free_gb(self.dir)}).")
        if find_ffmpeg() is None:
            self.problem = "ffmpeg was not found."
            log("WARNING: ffmpeg was not found.")
            return
        self._vthread = threading.Thread(target=self._video_loop, name="capture-video", daemon=True)
        self._vthread.start()
        if self.cfg.get("record_audio", True):
            self._athread = threading.Thread(target=self._audio_loop, name="capture-audio", daemon=True)
            self._athread.start()
        threading.Thread(target=self._live_loop, name="capture-livejoin", daemon=True).start()

    def describe(self) -> str:
        """One line about how the recording is doing, for the log."""
        if self._frame_at is None:
            text = "Picture: none yet"
        else:
            size = sum(p[0].stat().st_size for p in self.parts if p[0].exists())
            text = (f"Picture: {self._frames} frames in part {len(self.parts)}, last new one "
                    f"{time.monotonic() - self._frame_at:.0f} s ago, {size / 1e6:.0f} MB, "
                    f"{self._progress.get('drop_frames', '?')} dropped, {self._progress.get('dup_frames', '?')} repeated, "
                    f"speed {self._progress.get('speed', '?')}")
        if not self.cfg.get("record_audio", True):
            return text + ". Sound: off."
        if self.audio_problem:
            return text + f". Sound: none ({self.audio_problem})"
        if self._audio_t0 is None:
            return text + ". Sound: not started yet."
        return (text + f". Sound: {self._heard / 48000:.0f} s heard from the game in {time.monotonic() - self._audio_t0:.0f} s"
                + self._sound_notes() + ".")

    def _sound_notes(self) -> str:
        """What went wrong with the sound Windows handed over, for the log (empty when nothing did)."""
        s = self._sound
        if s is None:
            return ""
        out = ""
        if s.garbled:
            first = f" at video {s.first_garbled - self._rec_start:.1f} s" if self._rec_start is not None else ""
            out += f"; {s.garbled} pieces were noise, not sound ({s.garbled_ms:.0f} ms, first{first}), replaced with silence"
        marks = ", ".join(f"{n} {what}{'s' if n > 1 else ''}" for what, n in s.flagged.items() if n)
        if marks:
            out += f"; Windows marked {marks}"
        if s.renewals:
            out += f"; capture opened anew {s.renewals} times"
        if s.renew_problem:
            out += f"; WARNING: opening the capture anew failed ({s.renew_problem})"
        if s.raised is False:
            out += "; WARNING: it is read at normal priority (could not be raised): on a busy PC it can come too late"
        m = self._mender
        if m is not None:
            if m.mended:
                out += f"; {m.mended} short gaps ({m.mended_ms:.0f} ms) smoothed over"
            if m.too_long:
                out += (f"; {m.too_long} gaps where it was opened anew too long to smooth over ({m.too_long_ms:.0f} ms of "
                        "sound missing: Windows was slow to start the new capture)")
            if m.failed:
                out += f"; WARNING: smoothing over a gap failed ({m.failed})"
        return out

    def watch(self) -> None:
        """Call now and then while the game is on: says in the log when the picture or the sound stops arriving."""
        if self._stop.is_set():
            return
        if self._frame_at is not None:
            stalled = time.monotonic() - self._frame_at > 10
            if stalled != self._stalled:
                self._stalled = stalled
                log("WARNING: no new picture for 10 s. " + describe_windows() if stalled else "The picture is arriving again.")
        sound = self._sound
        if sound is not None and sound.lost and not self._sound_lost:
            self._sound_lost = True
            log(f"WARNING: the game's sound stopped arriving: {sound.lost}")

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
        log("Stopping the recording. " + self.describe())
        self._end()
        t = time.monotonic()
        live = self._take_live()
        try:
            if not self._video_parts():
                self.problem = self.problem or "the game window could not be recorded."
                return None
            a_ok = self._audio_ok and self.audio_file.exists() and self.audio_file.stat().st_size > 0
            if live is not None and self._live_usable(live, a_ok) and live.finish():
                os.replace(live.file, self.final_file)
                self.joined, self.live_shift = "live", live.shift
                log(f"Saving: the video was joined during the game; ready {time.monotonic() - t:.1f} s after the recording "
                    f"ended.")
            else:
                if live is not None:
                    live.close()
                sizes = ", ".join(f"{f.name} {f.stat().st_size / 1e6:.1f} MB" for f in
                                  [*(p[0] for p in self._video_parts()), self.audio_file] if f.exists())
                log(f"Saving: joining the picture and the sound... ({sizes}; sound {'included' if a_ok else 'NOT included'})")
                try:
                    self._mux(a_ok)
                except Exception as e:
                    log(f"WARNING: could not finish the video ({type(e).__name__}: {e})")
                    self.problem = "the video could not be finished."
                    return None
                self.joined = "end"
                log(f"Saving: joined in {time.monotonic() - t:.1f} s.")
        finally:
            if live is not None and self.joined != "live":
                live.close()
        for f in [*(p[0] for p in self.parts), self.audio_file, self.dir / "parts.txt"] if TIDY else []:
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass
        return self.final_file

    def abort(self) -> None:
        """Stop filming but delete nothing (but what the live joiner made, which is no use unfinished)."""
        self._end()
        self._drop_live()

    def keep(self, folder) -> list:
        """The video could not be finished: move the raw picture and sound into `folder` and return their names. Nothing is
        kept if there is no picture at all."""
        self._end()
        self._drop_live()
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
        log(f"Capture: removing {self.dir}.")
        self._end()
        self._drop_live()
        shutil.rmtree(self.dir, ignore_errors=True)

    # ---- internals

    def _live_loop(self) -> None:
        """Start joining during the game once the picture has run LIVE_JOIN_AFTER seconds (and the sound has started, or
        will not), and keep an eye on it. Only the first part of the picture: if it has to be restarted, everything is
        joined at the end. If the start of the video is corrected by more than half of LIVE_SHIFT_TOLERANCE early in the
        game (first LIVE_RESTART_WITHIN seconds; it hardly moves after the first seconds), the joining starts over."""
        from . import livejoin
        if not livejoin.available():
            return
        restarts = 0
        while not self._stop.wait(0.5):
            live = self._live
            if live is not None:
                if len(self.parts) > 1:
                    why = "the picture is being restarted"
                elif live.proc.poll() is not None:
                    why = "the joiner stopped"
                else:
                    moved = (self._audio_t0 - self._rec_start - live.shift) if live.with_audio else 0.0
                    if abs(moved) <= LIVE_SHIFT_TOLERANCE / 2 or time.monotonic() - self._rec_start > LIVE_RESTART_WITHIN:
                        continue
                    if restarts >= LIVE_RESTARTS:
                        why = "the start of the video keeps being corrected"
                    else:
                        restarts += 1
                        log(f"Capture: the start of the video was corrected by {moved * 1000:+.0f} ms; joining starts over.")
                        self._drop_live(keep_going=True)
                        continue
                log(f"Capture: {why}; picture and sound will be joined at the end.")
                self._drop_live(keep_going=True)
                return
            if len(self.parts) > 1:
                return
            if not self.parts or self._rec_start is None or time.monotonic() - self._rec_start < LIVE_JOIN_AFTER:
                continue
            if self._athread is not None and self._athread.is_alive() and self._audio_t0 is None:
                continue                  # the sound is still starting
            vp, out, ap = self._vproc, self._vproc_out, self._aproc
            if vp is None or vp.poll() is not None or out != self.parts[0][0]:
                log("Capture: the picture is being restarted; it will be joined with the sound at the end.")
                return
            sound = self._audio_t0 is not None and ap is not None and ap.poll() is None
            shift = self._audio_t0 - self._rec_start if sound else None
            with self._live_lock:
                if self._stop.is_set():
                    return
                try:
                    self._live = livejoin.LiveJoin(find_ffmpeg(), self.dir, out, vp, self.audio_file if sound else None,
                                                   ap, shift, int(self.cfg.get("video_fps") or 30))
                except Exception as e:
                    log(f"Capture: could not start joining during the game ({type(e).__name__}: {e}); "
                        f"it will be done at the end.")
                    return
            self.live_tried = True
            log(f"Capture: joining picture and sound during the game ("
                + (f"sound {shift:+.3f} s" if sound else "no sound") + ").")

    def _take_live(self, keep_going=False):
        with self._live_lock:
            if keep_going and self._stop.is_set():
                return None               # (stopping: stop() takes it)
            live, self._live = self._live, None
        return live

    def _drop_live(self, keep_going=False) -> None:
        live = self._take_live(keep_going)
        if live is not None:
            live.close()

    def _live_usable(self, live, with_audio: bool) -> bool:
        """Is what was joined during the game the same as joining now would make?"""
        why = None
        if len(self._video_parts()) != 1:
            why = "the picture was restarted during the game"
        elif live.with_audio != with_audio:
            why = "the sound " + ("stopped" if live.with_audio else "started late")
        elif with_audio:
            moved = (self._audio_t0 - self._rec_start) - live.shift
            log(f"Saving: since joining began, the start of the video was corrected by {moved * 1000:+.1f} ms.")
            if abs(moved) > LIVE_SHIFT_TOLERANCE:
                why = f"the sound would be {moved * 1000:+.0f} ms off"
        if why:
            log(f"Saving: not using what was joined during the game ({why}).")
        return why is None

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
        cmd += ["-map", "0:v", *(["-map", "1:a"] if with_audio else []), "-c", "copy"]
        # The index (moov) goes at the front of the file, where players want it. "+faststart" puts it there by writing the
        # whole file a second time (half of the saving time on a hard disk); instead room for it is kept free at the
        # front and filled in at the end. Measured: ~13 bytes per picture/sound packet (1.7 MB for a 22-minute game); kept:
        # MOOV_PER_PACKET, plus MOOV_BASE. Too little room makes ffmpeg fail, and then the old way is used.
        started = parts[0][1] if parts[0][1] is not None else self._rec_start
        seconds = time.monotonic() - started if started is not None else 6 * 3600
        packets = seconds * (int(self.cfg.get("video_fps") or 30) + 100)
        for how in (["-moov_size", str(int(packets * MOOV_PER_PACKET) + MOOV_BASE)], ["-movflags", "+faststart"]):
            # stdin: never lolrec's own. Under the launcher that is a pipe lolrec is reading from, and an ffmpeg that has
            # it freezes for good. The time limit is far above what even a very long game needs.
            r = subprocess.run([*cmd, *how, str(self.final_file)], stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, errors="replace", creationflags=_NOWIN, timeout=900)
            if r.stderr and r.stderr.strip():
                log(f"ffmpeg (joining, exit code {r.returncode}):\n" + r.stderr.strip()[-3000:])
            if r.returncode == 0 and self.final_file.exists():
                return
            if how[0] == "-moov_size":
                log("Saving: joining with the index at the front failed; trying the slower way.")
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
        began = said = time.monotonic()
        window = None
        log(f"Capture: encoders to try, in order: {', '.join(order)}.")
        while not self._stop.is_set() and (self.parts or time.monotonic() < deadline):
            win = self.find()
            if win is None:
                if time.monotonic() - said >= 15:
                    said = time.monotonic()
                    log(f"Capture: no game window to film after {said - began:.0f} s. {describe_windows()}")
                self._stop.wait(0.5)
                continue
            size = size or video_size(win[1], win[2], cfg)
            if win != window:
                window = win
                log(f"Capture: game window {win[1]}x{win[2]} (handle {win[0]}), recording at {size[0]}x{size[1]}.")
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
                    self.problem = "this ffmpeg is too old to record a window (restart lolrec to get a newer one)."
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
        if self.problem:
            log(f"Capture: giving up on the picture: {self.problem} {describe_windows()}")

    def _run_video(self, ff, win, enc, out: Path, size):
        """Run ffmpeg once. Returns (it produced pictures, why it ended)."""
        cmd = _video_command(ff, win, enc, self.cfg, out, size)
        out.unlink(missing_ok=True)
        log("Capture: starting ffmpeg: " + subprocess.list2cmdline(cmd))
        started = time.monotonic()
        p = _spawn(cmd, heavy=enc == "libx264" or FAKE, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                   text=True, errors="replace")
        self._vproc, self._vproc_out = p, out
        if self._stop.is_set():       # stop() came while it was starting
            self._ask_to_finish(p)
        err = deque(maxlen=20)
        reader = threading.Thread(target=_log_ffmpeg, args=(p.stderr, "video", err), name="ffmpeg-video-log", daemon=True)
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
                if int(val) > frames:
                    self._frames, self._frame_at = int(val), time.monotonic()
                frames = int(val)
            elif key in ("drop_frames", "dup_frames", "speed"):
                self._progress[key] = val
            elif key == "progress" and frames >= 1 and out_time is not None and out_time >= 0:
                # the video has reached `out_time` seconds right now; the earliest such estimate is the closest one.
                # Not the last report (ffmpeg was asked to finish, or the window is gone): by then the encoder has handed
                # over the pictures it held back (B-frames), out_time jumps ahead, and the estimate would be `lag` too
                # early - which put the sound and the markers ~2 pictures late in every game until Dec 2026.
                final = val == "end" or self._stop.is_set()
                est = time.monotonic() - out_time - lag
                if (best is None or est < best) and (not final or best is None):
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
                    log(f"Recording the game window ({enc}). First picture after {time.monotonic() - started:.1f} s.")
        p.wait()
        reader.join(2)
        log(f"Capture: ffmpeg (video) ended with exit code {p.returncode} after {time.monotonic() - started:.0f} s, "
            f"{frames} frames{', stopped by lolrec' if self._stop.is_set() else ''}.")
        why = " | ".join(list(err)[-3:]) if err else f"ffmpeg exited with code {p.returncode}"
        return got, re.sub(r"\s+", " ", why)[:300]

    # ---- sound

    def _open_sound(self, q):
        """Start listening to the game's sound (only the game: its process and what it starts). Returns the listener, or
        None with .audio_problem set. The game window may still be starting up, so it is looked for until the video
        gives up too."""
        from .procaudio import ProcessSound
        deadline = time.monotonic() + float(self.cfg.get("loading_timeout_seconds", 900))
        pid = None
        began = said = time.monotonic()
        while pid is None:
            win = self.find()
            if win is not None:
                pid = window_pid(win[0])
            elif self._stop.is_set() or time.monotonic() > deadline:
                self.audio_problem = "the game was not found."
                return None
            else:
                if time.monotonic() - said >= 60:
                    said = time.monotonic()
                    log(f"Capture: sound still waits for the game window after {said - began:.0f} s.")
                self._stop.wait(0.5)
        log(f"Capture: asking Windows for the sound of process {pid}.")
        sound = ProcessSound(pid)
        try:
            sound.start(lambda data, when: q.put((data, when)))
        except OSError as e:
            self.audio_problem = str(e)
            return None
        log("Capture: listening to the game's sound.")
        return sound

    def _audio_loop(self) -> None:
        q = queue.SimpleQueue()
        sound = None
        rate, ch = 48000, 2
        if not FAKE:
            try:
                sound = self._sound = self._open_sound(q)
            except Exception as e:
                self.audio_problem = str(e)
            if sound is None:
                log(f"WARNING: no sound will be recorded in this game - {self.audio_problem}")
                return
        ff = find_ffmpeg()
        cmd = [ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "f32le", "-ar", str(rate), "-ac", str(ch),
               "-i", "pipe:0", "-ac", "2", "-c:a", "aac", "-b:a", "160k", "-f", "matroska", str(self.audio_file)]
        proc = self._aproc = _spawn(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        threading.Thread(target=_log_ffmpeg, args=(proc.stderr, "sound"), name="ffmpeg-sound-log", daemon=True).start()
        t0 = time.monotonic()
        self._audio_t0 = t0
        bpf = 4 * ch                  # bytes per sample frame (32-bit float)
        written = 0                   # sample frames given to the mender (and on to ffmpeg) so far
        mender = self._mender = Mender()     # (hands the sound on a quarter of a second later; its length is unchanged)
        looked, holes = t0, 0         # when the sound was last checked for breaking up, and the holes there were then
        behind = SOUND_FILL_BEHIND if sound is not None else 0.0     # (no sound to wait for: silence in step with the clock)
        near = rate // 500            # (2 ms: closer than that to where it belongs, a piece just goes on where the last ended)
        ended = None                  # when the recording was stopped
        try:
            while True:
                if sound is not None and time.monotonic() - looked >= BREAKUP_SECONDS:
                    if mender.mended - holes >= BREAKUP_GAPS:
                        log("Capture: the game's sound is breaking up; opening its capture anew.")
                        sound.renew()
                    looked, holes = time.monotonic(), mender.mended
                try:
                    data, when = q.get(timeout=0.02)
                except queue.Empty:
                    data = when = None
                if data is not None:
                    self._heard += len(data) // bpf
                    if when is not None:
                        # where Windows' time stamp puts this piece, however late it was read: the time before it that
                        # nothing came for (a silence, the capture being opened anew, a lost piece) is silence, and a part
                        # of it that is already written (filled in for a silence, or before the start) is left out
                        at = round((when - t0) * rate)
                        if at > written + near:
                            # (while the capture was being opened anew it is sound lost in the switch: see soundfix)
                            own = sound is not None and sound.reopening_within(t0 + written / rate, when)
                            proc.stdin.write(mender.add(bytes((at - written) * bpf), own))
                            written = at
                        elif at < written - near:
                            data = data[(written - at) * bpf:]
                    if data:
                        proc.stdin.write(mender.add(data))
                        written += len(data) // bpf
                else:
                    # Windows sends nothing while it is silent: fill the gap so the sound stays in step with the clock
                    gap = int((time.monotonic() - t0 - behind) * rate) - written
                    if gap >= rate // 25:
                        proc.stdin.write(mender.add(bytes(gap * bpf)))
                        written += gap
                if self._stop.is_set():
                    ended = ended or time.monotonic()
                    if sound is not None:
                        sound.stop()          # no more sound arrives; write what is still waiting, then finish
                    if q.empty():
                        break
            gap = int((ended - t0) * rate) - written       # (silent up to the end of the recording)
            if gap > 0:
                proc.stdin.write(mender.add(bytes(gap * bpf)))
                written += gap
            proc.stdin.write(mender.finish())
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
                log("WARNING: ffmpeg (sound) did not finish; closing it.")
                proc.kill()
            log(f"Capture: sound ended (ffmpeg exit code {proc.poll()}): {self._heard / rate:.0f} s heard from the game, "
                f"{written / rate:.0f} s written{self._sound_notes()}.")
        if self.audio_file.exists() and self.audio_file.stat().st_size > 0:
            self._audio_ok = True
