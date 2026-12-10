"""The built-in recorder for real: it films an actual window on this PC (a small test window that appears for ~15 s in the
bottom-right corner of the screen), with the real encoder and, if this PC has speakers, the real sound capture.
Checks the picture, the size, the colour tags, the sound, that the video's clock matches the computer's clock (a white
flash at a known moment must show up at the right time in the file) and that the recording survives the window closing.

Skipped (counts as passed) on a PC without a desktop / without ffmpeg's window capture."""
import os
os.environ["LOLREC_TEST_CAPTURE"] = "real"      # not the generated picture that the other suites film (set before common)
import ctypes
import ctypes.wintypes as wt
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROJ, fresh_project

fresh_project()
from lolrec import capture                                    # noqa: E402  (the copy in PROJ)
from lolrec.ffmpegutil import find_ffmpeg, probe              # noqa: E402

results = []


def ok(c, m):
    results.append(bool(c))
    print(("PASS " if c else "FAIL ") + m, flush=True)


# (the measuring needs filters that the slim ffmpeg lolrec ships does not have: use the complete one for that)
full_ffmpeg = lambda: __import__("imageio_ffmpeg").get_ffmpeg_exe()
ff = find_ffmpeg()
filters = subprocess.run([ff, "-hide_banner", "-filters"], capture_output=True, text=True).stdout
if sys.platform != "win32" or "gfxcapture" not in filters:
    print("SKIPPED: no window capture here")
    raise SystemExit(0)

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
import tkinter as tk                                          # noqa: E402

root = tk.Tk()
root.title("lolrec capture test (this window closes by itself)")
W, H = 640, 360
root.geometry(f"{W}x{H}+{root.winfo_screenwidth() - W - 40}+{root.winfo_screenheight() - H - 100}")
canvas = tk.Canvas(root, width=W, height=H, bg="black", highlightthickness=0)
canvas.pack()
box = canvas.create_rectangle(0, 140, 60, 200, fill="#ffcc00")
root.update()
hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
rect = wt.RECT()
ctypes.windll.user32.GetClientRect(hwnd, ctypes.byref(rect))
state = {"x": 0, "dx": 6}


def pump(seconds, flash_at=None, t_start=None, out=None):
    """Keep the window alive and moving (frames only arrive from a window that changes) for `seconds`."""
    end = time.monotonic() + seconds
    flashed = False
    while time.monotonic() < end:
        state["x"] += state["dx"]
        if not 0 <= state["x"] <= W - 60:
            state["dx"] = -state["dx"]
        canvas.coords(box, state["x"], 140, state["x"] + 60, 200)
        if flash_at is not None and not flashed and time.monotonic() - t_start >= flash_at:
            canvas.configure(bg="white")
            root.update()
            out["flash"] = time.monotonic()
            flashed = True
        root.update()
        time.sleep(0.008)


cfg = {"video_fps": 30, "video_height": 1080, "video_bitrate_mbps": 10, "loading_timeout_seconds": 20, "record_audio": True}
enc_file = PROJ / "cache" / "encoder.txt"
win = (hwnd, rect.right, rect.bottom)

# ---- 1. a normal recording, with a flash at a known time
cap = capture.Capture(cfg, PROJ / "rec1", finder=lambda: win, encoder_file=enc_file)
t0 = time.monotonic()
cap.start()
got = False
while time.monotonic() - t0 < 15 and not got:
    root.update()
    got = cap.wait_for_picture(0.05)
ok(got, f"the first picture arrived after {time.monotonic() - t0:.1f} s")
flash = {}
pump(5.0, flash_at=2.5, t_start=time.monotonic(), out=flash)
out = cap.stop()
ok(out is not None and out.name == "video.mp4" and cap.problem is None, f"the finished video: {out} (problem: {cap.problem})")
info = probe(out)
ok((info["width"], info["height"]) == (rect.right // 2 * 2, rect.bottom // 2 * 2), f"the picture has the window's size: {info.get('width')}x{info.get('height')} (window {rect.right}x{rect.bottom})")
ok(abs(info["fps"] - 30) < 1, f"constant 30 fps: {info['fps']}")
ok(4.5 < info["duration"] < 8.5, f"duration {info['duration']:.1f} s for about 5-6 s of recording")
ok(enc_file.exists() and enc_file.read_text().strip() in capture.ENCODERS, f"the encoder that worked is remembered: {enc_file.read_text().strip()}")
meta = subprocess.run([ff, "-hide_banner", "-i", str(out)], capture_output=True, text=True).stderr
ok("smpte170m" in meta and "tv" in meta and "gbr" not in meta, "the colours are tagged so browsers read them right (BT.601, limited range)")
ok("h264" in meta, "H.264, which every browser plays")
has_audio = "Audio: aac" in meta
ok(has_audio and cap.audio_problem is None, f"the game's sound is recorded too (AAC), even while it is silent (problem: {cap.audio_problem})")
# the clock: the first white frame must be where the computer's clock says it should be
exp = flash["flash"] - cap.rec_start
p = subprocess.run([full_ffmpeg(), "-hide_banner", "-i", str(out), "-map", "0:v", "-vf", "signalstats,metadata=print:key=lavfi.signalstats.YAVG",
                    "-f", "null", "-"], capture_output=True, text=True)
pts, last = None, None
for ln in p.stderr.splitlines():
    m = re.search(r"pts_time:([\d.]+)", ln)
    if m:
        last = float(m[1])
    m = re.search(r"YAVG=([\d.]+)", ln)
    if m and float(m[1]) > 128 and pts is None:
        pts = last
ok(pts is not None and abs(pts - exp) < 0.25, f"the flash is in the video at {pts} s; the clock says {exp:.2f} s")
ok(not (PROJ / "rec1" / "video.mkv").exists() and not (PROJ / "rec1" / "audio.mka").exists(), "temporary files are cleaned up")


def new_pictures(video, since=0.0):
    """How many pictures per second differ from the one before (the test window never stands still)."""
    p = subprocess.run([full_ffmpeg(), "-hide_banner", "-ss", str(since), "-i", str(video), "-map", "0:v", "-vf",
                        "mpdecimate=hi=256:lo=128:frac=0.001,showinfo", "-f", "null", "-"], capture_output=True, text=True)
    t = [float(x) for x in re.findall(r"pts_time:([\d.]+)", p.stderr)]
    return (len(t) - 1) / (t[-1] - t[0]) if len(t) > 1 and t[-1] > t[0] else 0.0


rate = new_pictures(out, 1.0)
ok(rate > 25, f"no stutter: {rate:.1f} new pictures a second at 30 fps")

# ---- 1b. the sound: only the game's own. This test process is "the game" and plays 440 Hz (very quietly); another program
# that has nothing to do with it plays 1000 Hz at the same time, and must not be in the recording.
import io, math, struct, threading, wave, winsound


def tone(freq, secs, amp=0.08):
    n = int(44100 * secs)
    b = io.BytesIO()
    w = wave.open(b, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100)
    w.writeframes(b"".join(struct.pack("<h", int(amp * 32767 * math.sin(2 * math.pi * freq * i / 44100))) for i in range(n)))
    w.close()
    return b.getvalue()


def strength(samples, rate, f):                 # how much of the frequency f is in the sound (Goertzel)
    k = 2 * math.cos(2 * math.pi * f / rate)
    s1 = s2 = 0.0
    for x in samples:
        s1, s2 = x + k * s1 - s2, s1
    return math.sqrt(max(0.0, s1 * s1 + s2 * s2 - k * s1 * s2)) / max(1, len(samples))


other_tone = PROJ / "other_tone.py"      # the "other program": plays 1000 Hz for 3 s
other_tone.write_text(
    "import io, math, struct, wave, winsound\n"
    "n = 44100 * 3\n"
    "b = io.BytesIO()\n"
    "w = wave.open(b, 'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100)\n"
    "w.writeframes(b''.join(struct.pack('<h', int(0.08 * 32767 * math.sin(2 * math.pi * 1000 * i / 44100))) for i in range(n)))\n"
    "w.close()\n"
    "winsound.PlaySound(b.getvalue(), winsound.SND_MEMORY)\n", encoding="utf-8")
cap4 = capture.Capture(cfg, PROJ / "rec4", finder=lambda: win, encoder_file=enc_file)
cap4.start()
t0 = time.monotonic()
while time.monotonic() - t0 < 15 and not cap4.wait_for_picture(0.05):
    root.update()
# a program started through Windows' own process creation is not a child of this one (a child would count as part of the game)
subprocess.run(["powershell", "-NoProfile", "-Command",
                f"Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{{CommandLine='\"{sys.executable}\" \"{other_tone}\"'}} | Out-Null"],
               capture_output=True)
wave440 = tone(440, 3.0)
t_tone = time.monotonic()
threading.Thread(target=lambda: winsound.PlaySound(wave440, winsound.SND_MEMORY), daemon=True).start()
pump(3.6)
out4 = cap4.stop()
raw = subprocess.run([full_ffmpeg(), "-v", "error", "-i", str(out4), "-map", "0:a", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                     capture_output=True).stdout
pcm = struct.unpack("<%dh" % (len(raw) // 2), raw)
mine, theirs = strength(pcm, 8000, 440), strength(pcm, 8000, 1000)
ok(cap4.audio_problem is None and mine > 50, f"the game's own sound is in the recording (440 Hz strength {mine:.0f})")
# the sound is in step with the picture: its first moment is where the computer's clock says it started
peak = max(abs(x) for x in pcm)
onset = next((i / 8000 for i in range(0, len(pcm) - 80, 80) if max(abs(x) for x in pcm[i:i + 80]) > peak * 0.2), None)
exp_onset = t_tone - cap4.rec_start
ok(onset is not None and abs(onset - exp_onset) < 0.3, f"the sound is in step with the picture: starts at {onset} s, the clock says {exp_onset:.2f} s")
ok(theirs < mine * 0.05, f"another program's sound is not (1000 Hz strength {theirs:.1f})")

# a game that is gone: no sound, a reason, and the picture is still recorded
real_pid = capture.window_pid
capture.window_pid = lambda h: 999999
cap5 = capture.Capture(cfg, PROJ / "rec5", finder=lambda: win, encoder_file=enc_file)
cap5.start()
t0 = time.monotonic()
while time.monotonic() - t0 < 15 and not cap5.wait_for_picture(0.05):
    root.update()
pump(1.5)
out5 = cap5.stop()
capture.window_pid = real_pid
ok(out5 is not None and cap5.audio_problem and "not running" in cap5.audio_problem and "Audio:" not in
   subprocess.run([ff, "-hide_banner", "-i", str(out5)], capture_output=True, text=True).stderr,
   f"no game process -> a video without sound and the reason: {cap5.audio_problem}")

# ---- 2. the window closes in the middle of the recording (the game was closed): what was recorded is kept
cap2 = capture.Capture(cfg, PROJ / "rec2", finder=lambda: win, encoder_file=enc_file)
cap2.start()
t0 = time.monotonic()
while time.monotonic() - t0 < 15 and not cap2.wait_for_picture(0.05):
    root.update()
pump(1.5)
root.geometry(f"{W + 160}x{H + 90}")     # the window changes size in the middle of the recording
pump(2.0)
root.destroy()                       # the window is gone while ffmpeg still films it
time.sleep(1.5)
t = time.monotonic()
out2 = cap2.stop()
info2 = probe(out2) if out2 else {}
ok(out2 is not None and info2.get("duration", 0) > 2.5 and time.monotonic() - t < 20,
   f"closing the window does not lose the recording: {info2.get('duration')} s saved, stopped in {time.monotonic() - t:.1f} s")
rate = new_pictures(out2, 2.5)     # (after the change; the sound runs on a little after the window is gone)
ok(rate > 20, f"the picture goes on after the window changed size: {rate:.1f} new pictures a second")

# ---- 3. a window that never appears: nothing is saved, and the reason is told
cap3 = capture.Capture(dict(cfg, loading_timeout_seconds=1.5), PROJ / "rec3", finder=lambda: None, encoder_file=enc_file)
cap3.start()
time.sleep(2.5)
ok(cap3.stop() is None and cap3.problem, f"no window -> no video, with a reason: {cap3.problem}")
ok(cap3.trouble(100) and cap3.trouble(0) == cap3.problem, "trouble() reports it during a game")

fails = results.count(False)
print(f"{results.count(True)} passed, {fails} failed")
raise SystemExit(1 if fails else 0)
