"""Joining picture and sound into the finished video WHILE the game is recorded, so that it is ready the moment the game
is left (joining afterwards copies the whole recording: ~5 s per GB on a hard disk).

The recorders write video.mkv and audio.mka exactly as before; those stay the safety net. A third ffmpeg (the joiner)
reads both as they grow - lolrec copies the new bytes into two Windows pipes - and writes joining.mp4. When the recorders
end, the pipes are closed, the joiner writes the index and is done. Only copying, no re-encoding: measured ~0.5% of one
processor core at 22 Mbit/s, and as much extra writing to the disk as the recording itself. No graphics card.
Capture decides whether the result is used (see Capture._live_usable); if not, it is joined at the end as before.
"""
from __future__ import annotations

import os
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

from .util import log

try:
    import _winapi
except ImportError:          # (not Windows: no live joining)
    _winapi = None

NAME = "joining.mp4"         # in the recording's working folder; a crash leaves it unfinished (watcher.keep_unfinished)
# Room kept at the front of the video for its index (so players can start at once): enough for a game of ROOM_SECONDS.
# A longer game does not fit: then the joiner fails at the end and the recording is joined afterwards, as before.
# Measured: the index takes up to ~20 bytes per picture and ~12 per sound packet (~47 a second); kept: 30 and 18.
ROOM_SECONDS = 4200
ROOM_BASE = 256_000
_OUTBOUND = 0x2              # PIPE_ACCESS_OUTBOUND
_FIRST_INSTANCE = 0x80000    # FILE_FLAG_FIRST_PIPE_INSTANCE: fail rather than share a pipe someone else made
_REJECT_REMOTE = 0x8         # PIPE_REJECT_REMOTE_CLIENTS
_CHUNK = 1 << 20


class _Cancelled(Exception):
    pass


class _Feeder(threading.Thread):
    """Copies a growing file into a pipe until the ffmpeg writing it has ended and everything is sent."""

    def __init__(self, path: Path, writer, name: str, cancel: threading.Event):
        super().__init__(name=f"livejoin-{name[-1]}", daemon=True)
        self.path, self.writer, self.cancel = path, writer, cancel
        self.pipe = rf"\\.\pipe\{name}"
        self.h = _winapi.CreateNamedPipe(self.pipe, _OUTBOUND | _winapi.FILE_FLAG_OVERLAPPED | _FIRST_INSTANCE,
                                         _REJECT_REMOTE, 1, _CHUNK, _CHUNK, 0, _winapi.NULL)
        self.sent = 0
        self.complete = False
        self.error = None

    def _wait(self, ov) -> int:
        while _winapi.WaitForSingleObject(ov.event, 250) != _winapi.WAIT_OBJECT_0:
            if self.cancel.is_set():
                ov.cancel()
                ov.GetOverlappedResult(True)
                raise _Cancelled
        n, err = ov.GetOverlappedResult(True)
        if err:
            raise OSError(err, "pipe")
        return n

    def run(self) -> None:
        try:
            # (asked here, in the thread that waits for it: Windows cancels what a thread asked for when it ends)
            self._wait(_winapi.ConnectNamedPipe(self.h, overlapped=True))      # done when the joiner opens the pipe
            with open(self.path, "rb") as f:
                while True:
                    ended = self.writer.poll() is not None   # (asked before reading: all it wrote is then readable)
                    data = f.read(_CHUNK)                    # (what is there now; at the end, nothing until more comes)
                    if data:
                        while data:
                            ov, _ = _winapi.WriteFile(self.h, data, overlapped=True)
                            n = self._wait(ov)
                            self.sent += n
                            data = data[n:]
                    elif ended:
                        self.complete = True
                        return
                    elif self.cancel.wait(0.25):
                        raise _Cancelled
        except _Cancelled:
            pass
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            log(f"Joining during the game: could not pass on {self.path.name} ({self.error}) after {self.sent} bytes.")
        finally:
            try:
                _winapi.CloseHandle(self.h)
            except OSError:
                pass


class LiveJoin:
    """One joiner. video/audio: the files being recorded and the ffmpeg processes writing them (audio may be None).
    shift: when the sound began, in video time (as in Capture._mux)."""

    def __init__(self, ff: str, folder: Path, video: Path, video_writer, audio, audio_writer, shift, fps: int):
        from .capture import _log_ffmpeg, _spawn        # (capture imports this module)
        self.file = Path(folder) / NAME
        self.with_audio = audio is not None
        self.shift = shift
        self.started = time.monotonic()
        self._cancel = threading.Event()
        tag = f"lolrec-{os.getpid()}-{int(time.time() * 1000) % 10**9}"
        self._feeders = [_Feeder(Path(video), video_writer, tag + "-v", self._cancel)]
        if audio is not None:
            self._feeders.append(_Feeder(Path(audio), audio_writer, tag + "-a", self._cancel))
        room = int(ROOM_SECONDS * (fps * 30 + 50 * 18)) + ROOM_BASE
        cmd = [ff, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", self._feeders[0].pipe]
        if audio is not None:
            cmd += (["-itsoffset", f"{shift:.3f}"] if shift >= 0 else ["-ss", f"{-shift:.3f}"]) + ["-i", self._feeders[1].pipe]
        cmd += ["-map", "0:v", *(["-map", "1:a"] if audio is not None else []), "-c", "copy", "-moov_size", str(room),
                str(self.file)]
        self.errors = deque(maxlen=5)
        try:
            # (stdin: never lolrec's own, see Capture._mux)
            self.proc = _spawn(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        except OSError:
            self._close_pipes()
            raise
        threading.Thread(target=_log_ffmpeg, args=(self.proc.stderr, "joining", self.errors), name="ffmpeg-join-log",
                         daemon=True).start()
        for f in self._feeders:
            f.start()

    def finish(self) -> bool:
        """Call once the recorders have ended: waits until the joiner has written the rest (it never waits on one that is
        stuck: 20 s without any progress is enough). True = self.file is the finished video."""
        last, since = None, time.monotonic()
        while self.proc.poll() is None:
            now = (sum(f.sent for f in self._feeders), self.file.stat().st_size if self.file.exists() else 0)
            if now != last:
                last, since = now, time.monotonic()
            elif time.monotonic() - since > 20:
                log("Saving: the joiner made no progress for 20 s; giving up on it.")
                return False
            time.sleep(0.05)
        for f in self._feeders:
            f.join(5)
        why = None
        if self.proc.returncode != 0:
            why = f"ffmpeg exit code {self.proc.returncode} ({' | '.join(self.errors) or 'no message'})"
        elif not all(f.complete for f in self._feeders):
            why = "not everything reached it: " + ", ".join(f"{f.path.name} {f.error or 'unfinished'}" for f in self._feeders)
        elif not self.file.exists():
            why = "no file"
        if why:
            log(f"Saving: joining during the game did not work ({why}).")
        return why is None

    def close(self) -> None:
        """Stop it and remove what it wrote (safe to call more than once)."""
        self._cancel.set()
        if self.proc.poll() is None:
            self.proc.kill()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                pass
        for f in self._feeders:
            if f.is_alive():
                f.join(5)
        self.file.unlink(missing_ok=True)

    def _close_pipes(self) -> None:
        for f in self._feeders:
            try:
                _winapi.CloseHandle(f.h)
            except OSError:
                pass


def available() -> bool:
    return _winapi is not None
