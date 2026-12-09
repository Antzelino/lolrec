"""Saving a recording must never hang or lose it:
- under the real app, lolrec's standard input is a pipe from the launcher that it is always reading from; an ffmpeg that
  inherits it never ends (this froze "Saving the game..." for good);
- if the picture ends while the game is still on, it is started again and the parts are joined, keeping the timing;
- if the video cannot be finished, the raw recording is kept."""
import os
import shutil
import subprocess
import sys
import threading
import time

from common import PROJ, WORK, fresh_project

CHILD = "--under-launcher"


def record_like_the_app():
    """Runs in a child whose standard input is a pipe being read, like lolrec under its launcher."""
    sys.path.insert(0, str(PROJ))
    from lolrec.capture import Capture
    from lolrec.ffmpegutil import probe
    threading.Thread(target=lambda: os.read(0, 1024), daemon=True).start()
    time.sleep(0.5)
    # ffmpeg only looks at its standard input in jobs longer than half a second: a long game's join is one, this
    # short clip's is not, so it is slowed down to the clip's own speed
    real_run = subprocess.run
    subprocess.run = lambda cmd, **kw: real_run([*cmd[:1], *(["-readrate", "1"] if "-map" in cmd else []), *cmd[1:]], **kw)
    cap = Capture({}, PROJ / "rec-pipe")
    cap.start()
    assert cap.wait_for_picture(20), cap.problem
    time.sleep(1.5)
    out = cap.stop()
    assert out, cap.problem
    assert probe(out).get("duration", 0) > 1, probe(out)
    print("saved", flush=True)


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    if not ok:
        sys.exit(1)


def main():
    fresh_project()
    from lolrec import capture
    from lolrec.ffmpegutil import probe

    p = subprocess.Popen([sys.executable, __file__, CHILD], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    done = threading.Event()
    threading.Thread(target=lambda: (p.wait(), done.set()), daemon=True).start()
    finished = done.wait(40)
    if not finished:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
    out = p.stdout.read()
    check(finished and p.returncode == 0 and "saved" in out, "saving ends while standard input is being read\n" + out)

    # the picture ends by itself (a clean exit of ffmpeg) -> a new part, same timeline
    cap = capture.Capture({"record_audio": False}, PROJ / "rec-parts")
    cap.start()
    check(cap.wait_for_picture(20), "recording started")
    t0 = cap.rec_start
    time.sleep(2)
    first = cap._vproc
    first.stdin.write("q")
    first.stdin.flush()
    end = time.monotonic() + 20
    while len(cap.parts) < 2 and time.monotonic() < end:
        time.sleep(0.1)
    check(len(cap.parts) == 2, "the picture is started again after it ended")
    time.sleep(2)
    check(cap.rec_start == t0 or abs(cap.rec_start - t0) < 0.3, "video second 0 stays the first part's")
    length = time.monotonic() - t0
    video = cap.stop()
    check(video is not None, f"the parts are joined ({cap.problem})")
    d = probe(video)["duration"]
    check(abs(d - length) < 1.0, f"the video is as long as the recording ({d:.1f} s of {length:.1f} s)")
    r = subprocess.run([capture.find_ffmpeg(), "-v", "error", "-nostdin", "-i", str(video), "-f", "null", "-"],
                       capture_output=True, text=True)
    check(r.returncode == 0 and not r.stderr.strip(), "the joined video decodes cleanly " + r.stderr[:300])
    check(sorted(f.name for f in (PROJ / "rec-parts").iterdir()) == ["video.mp4"], "the parts are removed")

    # joining fails -> nothing is deleted
    cap = capture.Capture({"record_audio": False}, PROJ / "rec-broken")
    cap.start()
    check(cap.wait_for_picture(20), "recording started")
    time.sleep(1)

    def broken(with_audio):
        raise capture.CaptureError("test")
    cap._mux = broken
    check(cap.stop() is None, "a failed join gives no video")
    game = PROJ / "rec-game"
    game.mkdir()
    kept = cap.keep(game)
    check(kept == ["video.mkv"] and (game / "video.mkv").stat().st_size > 0, f"the raw recording is kept ({kept})")
    print("ALL OK")


if __name__ == "__main__":
    record_like_the_app() if CHILD in sys.argv else main()
