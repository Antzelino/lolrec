"""The built-in recorder for real: it films an actual window on this PC (small test windows that open for a few seconds
in the bottom-right corner of the screen, behind your other windows and without taking the keyboard), with the real encoder and, if this PC has
speakers, the real sound capture (with tones too quiet to hear).
Checks the picture, the size, the colour tags, the sound, that the video's clock matches the computer's clock (a white
flash at a known moment must show up at the right time in the file) and that the recording survives the window closing.

Parts, so that run_all can run them side by side (each has its own window and recorder):
    py test_capture.py video     # a normal recording: picture, size, colours, clock, no stutter
    py test_capture.py sound     # only the game's own sound, in step with the picture
    py test_capture.py edges     # no sound source, the window changing and closing, a window that never appears

Skipped (counts as passed) on a PC without a desktop / without ffmpeg's window capture."""
import os
os.environ["LOLREC_TEST_CAPTURE"] = "real"      # not the generated picture that the other suites film (set before common)
import ctypes
import ctypes.wintypes as wt
import io
import math
import re
import struct
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROJ, fresh_project

PARTS = sys.argv[1:] or ["video", "sound", "edges"]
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
import winsound                                               # noqa: E402

W, H = 640, 360
cfg = {"video_fps": 30, "video_height": 1080, "video_bitrate_mbps": 10, "loading_timeout_seconds": 20, "record_audio": True}
enc_file = PROJ / "cache" / "encoder.txt"
capture.LIVE_JOIN_AFTER = 0.5     # (join during the recording almost at once: these recordings last seconds, games minutes)
from lolrec import livejoin                                   # noqa: E402


u32 = ctypes.WinDLL("user32")
g32 = ctypes.WinDLL("gdi32")
u32.CreateWindowExW.restype = wt.HWND
u32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
u32.DefWindowProcW.restype = ctypes.c_ssize_t
u32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
u32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
u32.GetDC.restype = wt.HDC
u32.GetDC.argtypes = [wt.HWND]
u32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
u32.FillRect.argtypes = [wt.HDC, ctypes.POINTER(wt.RECT), wt.HBRUSH]
u32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
u32.DestroyWindow.argtypes = [wt.HWND]
u32.GetForegroundWindow.restype = wt.HWND
u32.AdjustWindowRectEx.argtypes = [ctypes.POINTER(wt.RECT), wt.DWORD, wt.BOOL, wt.DWORD]
u32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
u32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
u32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
g32.CreateSolidBrush.restype = wt.HBRUSH
g32.CreateSolidBrush.argtypes = [wt.COLORREF]
g32.DeleteObject.argtypes = [wt.HGDIOBJ]


class _WndClass(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", ctypes.c_void_p), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]


_wc = _WndClass(lpfnWndProc=ctypes.cast(u32.DefWindowProcW, ctypes.c_void_p).value, lpszClassName="lolrecCaptureTest",
                hbrBackground=g32.CreateSolidBrush(0))
u32.RegisterClassW(ctypes.byref(_wc))
STYLE, EXSTYLE = 0x00CF0000, 0    # an ordinary window (Windows will not film a "tool" or "no-activate" one); it is shown without activating it
BLACK, WHITE, YELLOW = (g32.CreateSolidBrush(c) for c in (0x000000, 0xFFFFFF, 0x00CCFF))


class Window:
    """The test window that gets filmed: a box that never stands still. It is a plain Windows window that opens behind
    your other windows and never takes the keyboard (Windows films a covered window just the same; it cannot film one
    that is minimised or off the screen)."""

    def __init__(self, place: int):
        x = max(0, u32.GetSystemMetrics(0) - (W + 40) * (place + 1))
        self.hwnd = u32.CreateWindowExW(EXSTYLE, "lolrecCaptureTest", "lolrec capture test (this window closes by itself)",
                                        STYLE, x, u32.GetSystemMetrics(1) - H - 100, 100, 100, None, None, None, None)
        self.bg = BLACK
        self.resize(W, H, show=True)
        self.x, self.dx = 0, 6
        self.drawn = []       # when each new picture was put up
        self.draw()

    def resize(self, w, h, show=False):
        """Give the window a drawing area of w x h (behind every other window, without taking the keyboard)."""
        r = wt.RECT(0, 0, w, h)
        u32.AdjustWindowRectEx(ctypes.byref(r), STYLE, False, EXSTYLE)
        flags = 0x2 | 0x10 | (0x40 if show else 0x4)       # NOMOVE | NOACTIVATE | (SHOWWINDOW, else NOZORDER)
        u32.SetWindowPos(self.hwnd, wt.HWND(1), 0, 0, r.right - r.left, r.bottom - r.top, flags)   # HWND_BOTTOM
        rect = wt.RECT()
        u32.GetClientRect(self.hwnd, ctypes.byref(rect))
        self.win = (self.hwnd, rect.right, rect.bottom)
        self.messages()

    def messages(self):
        msg = wt.MSG()
        while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):      # PM_REMOVE
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))

    def draw(self):
        dc = u32.GetDC(self.hwnd)
        rect = wt.RECT()
        u32.GetClientRect(self.hwnd, ctypes.byref(rect))
        u32.FillRect(dc, ctypes.byref(rect), self.bg)
        u32.FillRect(dc, ctypes.byref(wt.RECT(self.x, 140, self.x + 60, 200)), YELLOW)
        u32.ReleaseDC(self.hwnd, dc)
        g32.GdiFlush()
        self.messages()

    def close(self):
        u32.DestroyWindow(self.hwnd)
        self.messages()

    def pump(self, seconds, flash_at=None, out=None):
        """Keep the window alive and moving (frames only arrive from a window that changes) for `seconds`."""
        start = time.monotonic()
        flashed = False
        while time.monotonic() - start < seconds:
            self.x += self.dx
            if not 0 <= self.x <= W - 60:
                self.dx = -self.dx
            if flash_at is not None and not flashed and time.monotonic() - start >= flash_at:
                self.bg = WHITE
                self.draw()
                out["flash"] = time.monotonic()
                flashed = True
            self.draw()
            self.drawn.append(time.monotonic())
            time.sleep(0.008)

    def record(self, folder, finder=None, config=cfg):
        """Start filming this window and wait for the first picture."""
        cap = capture.Capture(config, PROJ / folder, finder=finder or (lambda: self.win), encoder_file=enc_file)
        t0 = time.monotonic()
        cap.start()
        while not cap.wait_for_picture(0.02) and time.monotonic() - t0 < 15:
            self.messages()
        cap.first_after = time.monotonic() - t0
        return cap


def new_pictures(video, since=0.0):
    """How many pictures per second differ from the one before (the test window never stands still)."""
    p = subprocess.run([full_ffmpeg(), "-hide_banner", "-ss", str(since), "-i", str(video), "-map", "0:v", "-vf",
                        "mpdecimate=hi=256:lo=128:frac=0.001,showinfo", "-f", "null", "-"], capture_output=True, text=True)
    t = [float(x) for x in re.findall(r"pts_time:([\d.]+)", p.stderr)]
    return (len(t) - 1) / (t[-1] - t[0]) if len(t) > 1 and t[-1] > t[0] else 0.0


def joining_settled(w, cap) -> None:
    """Keep the window going until joining during the recording runs with the final moment of video second 0. (Here it
    starts 0.5 s in, before that moment has settled - the first second corrects it by up to ~70 ms; in a game it starts
    30 s in.)"""
    t = time.monotonic()
    while time.monotonic() - t < 20:
        live = cap._live
        if live is not None and (not live.with_audio or
                                 abs(cap._audio_t0 - cap._rec_start - live.shift) <= capture.LIVE_SHIFT_TOLERANCE / 2):
            return
        w.pump(0.1)


def has_sound(video) -> bool:
    return "Audio:" in subprocess.run([ff, "-hide_banner", "-i", str(video)], capture_output=True, text=True).stderr


def boxes(video) -> list:
    """The top-level parts of an MP4 file, in order (the index, 'moov', must come before the pictures, 'mdat'). The
    room kept for the index shows as a big 'free' part after it (+faststart, the slower way, leaves 8 bytes)."""
    out, pos = [], 0
    with open(video, "rb") as f:
        while True:
            f.seek(pos)
            h = f.read(16)
            if len(h) < 8:
                return out
            size, kind = struct.unpack(">I4s", h[:8])
            if size == 1:
                size = struct.unpack(">Q", h[8:16])[0]
            out.append(kind.decode("latin-1") + ("" if kind != b"free" else f" {size}"))
            if size < 8:
                return out
            pos += size


def packets(video) -> dict:
    """Per stream (0 = picture, 1 = sound): (size, checksum, start, end) of every packet, in order; times in seconds of
    the video."""
    text = subprocess.run([full_ffmpeg(), "-hide_banner", "-i", str(video), "-map", "0", "-c", "copy", "-f", "framemd5", "-"],
                          capture_output=True, text=True).stdout
    tb = {int(m[1]): int(m[2]) / int(m[3]) for m in re.finditer(r"#tb (\d+): (\d+)/(\d+)", text)}
    out = {}
    for r in ([x.strip() for x in ln.split(",")] for ln in text.splitlines() if ln and not ln.startswith("#")):
        s, pts, dur = int(r[0]), int(r[2]), int(r[3])
        # (per stream: a sound a few ms earlier or later is stored between other pictures)
        out.setdefault(s, []).append((r[4], r[5], pts * tb[s], (pts + dur) * tb[s]))
    return out


def alike_where_played(live, after) -> tuple:
    """Whether two joins of one recording are the same in all that plays: every picture and every piece of sound that
    plays (from video second 0 on), at the same moment. Joining afterwards (`after`) may also have sound from before
    second 0: when the sound began before the picture, it finds second 0 by jumping in the sound file, lands a little
    before it (here: at its start) and keeps what lies in between, timed before second 0, where no player plays it. The
    joiner during the recording (`live`) reads the growing file through a pipe, cannot jump, and starts with the first
    piece that plays. Returns (alike, what was found)."""
    a, b = packets(live), packets(after)
    av, aa, bv, ba = a.get(0, []), a.get(1, []), b.get(0, []), b.get(1, [])
    early = max(0, len(ba) - len(aa))
    pairs = list(zip(av, bv)) + list(zip(aa, ba[early:]))
    same = len(av) == len(bv) and len(aa) == len(ba) - early and all(x[:2] == y[:2] for x, y in pairs)
    unplayed = all(p[3] < 0.0005 for p in ba[:early])        # (each over before second 0)
    apart = max((abs(x[2] - y[2]) for x, y in pairs), default=0.0)
    said = (f"{len(av)} and {len(bv)} pictures, {len(aa)} and {len(ba) - early} pieces of sound, "
            f"{'the same' if same else 'DIFFERENT'}, times at most {apart * 1000:.1f} ms apart; joined afterwards has "
            f"{early} more at the start, {'all over before second 0' if unplayed else 'SOME OF THEM PLAY'}")
    return same and unplayed and apart < 0.0005 and len(pairs) > 100, said


# ---- a normal recording, with a flash at a known time
if "video" in PARTS:
    w = Window(0)
    cap = w.record("rec1")
    ok(cap.wait_for_picture(0), f"the first picture arrived after {cap.first_after:.1f} s")
    ok(u32.GetForegroundWindow() != w.hwnd, "the test window opened without taking the keyboard")
    # Let the recording get going before measuring it: started on a busy PC, ffmpeg begins behind and fills the first
    # moments with repeated pictures. (A recorder that stutters keeps adding repeats, and is measured after 4 s anyway.)
    t, repeats, since = time.monotonic(), None, time.monotonic()
    while time.monotonic() - t < 4 and not (repeats is not None and time.monotonic() - since > 0.6):
        w.pump(0.1)
        now = cap._progress.get("dup_frames")
        if now != repeats:
            repeats, since = now, time.monotonic()
    going = time.monotonic() - cap.rec_start     # video time from which the recording is judged
    flash = {}
    w.pump(2.4, flash_at=1.2, out=flash)
    joining_settled(w, cap)
    recorded = time.monotonic() - cap.rec_start
    out = cap.stop()
    w.close()
    ok(out is not None and out.name == "video.mp4" and cap.problem is None, f"the finished video: {out} (problem: {cap.problem})")
    ok(cap.joined == "live", f"it was joined during the recording, so it is ready at once: {cap.joined}")
    info = probe(out)
    ok((info["width"], info["height"]) == (w.win[1] // 2 * 2, w.win[2] // 2 * 2), f"the picture has the window's size: {info.get('width')}x{info.get('height')} (window {w.win[1]}x{w.win[2]})")
    ok(abs(info["fps"] - 30) < 1, f"constant 30 fps: {info['fps']}")
    ok(abs(info["duration"] - recorded) < 0.75, f"duration {info['duration']:.1f} s for {recorded:.1f} s of recording")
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
    b = boxes(out)
    ok(b[:2] == ["ftyp", "moov"] and b[-1] == "mdat" and any(x.startswith("free ") and int(x[5:]) > 1000 for x in b),
       f"the index is at the front (players can start at once), written in one pass: {b}")
    rate = new_pictures(out, going)
    gaps = sorted(b - a for a, b in zip(w.drawn, w.drawn[1:]))
    window = f"the window itself: {len(gaps) / sum(gaps):.0f} a second, longest gap {gaps[-1] * 1000:.0f} ms"
    # (a recording cannot show more new pictures than the test window draws: when the PC is busy the window draws less, and
    # that is the PC's, not the recorder's. What the recorder must do is keep up with what is drawn.)
    ok(rate > min(25, 0.8 * len(gaps) / sum(gaps)), f"no stutter: {rate:.1f} new pictures a second at 30 fps ({window})")
    # and a browser can play what the graphics card made: Edge, which lolrec's own window is made of. The picture is dark
    # just before the flash and white just after it, so jumping lands where it should.
    import base64
    from playwright.sync_api import sync_playwright
    from web import play
    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        pg = b.new_page()
        pg.evaluate("""b64 => { const v = document.createElement('video'); v.preload = 'auto'; document.body.append(v);
            v.src = URL.createObjectURL(new Blob([Uint8Array.from(atob(b64), c => c.charCodeAt(0))], {type: 'video/mp4'})); }""",
                    base64.b64encode(out.read_bytes()).decode())
        white = pts if pts is not None else exp
        got = play(pg, "video", [white - 0.2, white + 0.2])
        b.close()
    ok(not got.get("error") and (got["width"], got["height"]) == (info["width"], info["height"]) and got["light"][0] < 60
       and got["light"][1] > 200 and got["played"] > 0.2, f"Edge plays it and can jump in it: {got}")


# ---- the sound: only the game's own. This test process is "the game" and plays 440 Hz (too quietly to hear); another program
# that has nothing to do with it plays 1000 Hz at the same time, and must not be in the recording.
# How loud the test tones are: -60 dB (a thousandth of full loudness), too faint to hear at a normal volume, yet the
# recorder gets every bit of them (Windows hands it the sound digitally, before your speakers: no noise drowns them).
# (Muting them in Windows' volume mixer does not work: the recorder hears what the mixer lets through, as with the game.)
AMP = 0.001


def tone(freq, secs, amp=AMP):
    n = int(44100 * secs)
    b = io.BytesIO()
    wv = wave.open(b, "wb"); wv.setnchannels(1); wv.setsampwidth(2); wv.setframerate(44100)
    wv.writeframes(b"".join(struct.pack("<h", int(amp * 32767 * math.sin(2 * math.pi * freq * i / 44100))) for i in range(n)))
    wv.close()
    return b.getvalue()


def strength(samples, rate, f):                 # how much of the frequency f is in the sound (Goertzel)
    k = 2 * math.cos(2 * math.pi * f / rate)
    s1 = s2 = 0.0
    for x in samples:
        s1, s2 = x + k * s1 - s2, s1
    return math.sqrt(max(0.0, s1 * s1 + s2 * s2 - k * s1 * s2)) / max(1, len(samples))


if "sound" in PARTS:
    w = Window(1)
    playing = PROJ / "other_tone.playing"
    other_tone = PROJ / "other_tone.py"      # the "other program": plays 1000 Hz, and says when it starts
    other_tone.write_text(
        "import io, math, struct, wave, winsound\n"
        "n = int(44100 * 2.5)\n"
        "b = io.BytesIO()\n"
        "w = wave.open(b, 'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100)\n"
        f"w.writeframes(b''.join(struct.pack('<h', int({AMP} * 32767 * math.sin(2 * math.pi * 1000 * i / 44100))) for i in range(n)))\n"
        "w.close()\n"
        f"open({str(playing)!r}, 'w').close()\n"
        "winsound.PlaySound(b.getvalue(), winsound.SND_MEMORY)\n", encoding="utf-8")
    capture.TIDY = False             # (keep the raw picture and sound: joined at the end too, below, for comparison)
    cap4 = w.record("rec4")
    # a program started through Windows' own process creation is not a child of this one (a child would count as part of the game)
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    f"Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{{CommandLine='\"{sys.executable}\" \"{other_tone}\"'}} | Out-Null"],
                   capture_output=True)
    t0 = time.monotonic()
    while not playing.exists() and time.monotonic() - t0 < 10:
        w.pump(0.05)
    ok(playing.exists(), "the other program is playing its sound")
    TONE = 1.2
    wave440 = tone(440, TONE)
    played = []      # when PlaySound was done (it returns when the sound has been played)
    player = threading.Thread(target=lambda: (winsound.PlaySound(wave440, winsound.SND_MEMORY), played.append(time.monotonic())), daemon=True)
    t_tone = time.monotonic()
    player.start()
    w.pump(1.6)
    while not played and time.monotonic() - t_tone < 10:
        w.pump(0.05)
    joining_settled(w, cap4)
    out4 = cap4.stop()
    w.close()
    capture.TIDY = True
    ok(cap4.joined == "live", f"joined during the recording: {cap4.joined}")
    # what was joined during the recording is exactly what joining afterwards makes, in all that plays (see
    # alike_where_played): every picture and every piece of sound, at the same moment (so the sound is in step in both).
    # (With the same place for the sound: the one at the end may be up to LIVE_SHIFT_TOLERANCE apart, which can move the
    # first sound packet in or out.)
    final_shift = cap4._audio_t0 - cap4._rec_start
    cap4._audio_t0 = cap4._rec_start + (cap4.live_shift if cap4.live_shift is not None else final_shift)
    cap4.final_file = PROJ / "rec4" / "end.mp4"
    cap4._mux(True)
    alike, found = alike_where_played(out4, cap4.final_file)
    ok(alike and abs(final_shift - cap4.live_shift) <= capture.LIVE_SHIFT_TOLERANCE,
       f"joined during the recording = joined afterwards, in all that plays: {found}; sound placed "
       f"{(final_shift - cap4.live_shift) * 1000:+.1f} ms from where joining afterwards puts it")
    raw = subprocess.run([full_ffmpeg(), "-v", "error", "-i", str(out4), "-map", "0:a", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                         capture_output=True).stdout
    pcm = struct.unpack("<%dh" % (len(raw) // 2), raw)
    mine, theirs = strength(pcm, 8000, 440), strength(pcm, 8000, 1000)
    ok(cap4.audio_problem is None and mine > 50 * AMP / 0.08, f"the game's own sound is in the recording (440 Hz strength {mine:.2f})")
    # the sound is in step with the picture: its first moment is where the computer's clock says it started
    peak = max(abs(x) for x in pcm)
    onset = next((i / 8000 for i in range(0, len(pcm) - 80, 80) if max(abs(x) for x in pcm[i:i + 80]) > peak * 0.2), None)
    # it began somewhere between being asked for and (done - its length): on a busy PC those are noticeably apart
    earliest = t_tone - cap4.rec_start
    latest = max(earliest, (played[0] - TONE if played else t_tone) - cap4.rec_start)
    ok(onset is not None and earliest - 0.3 < onset < latest + 0.3,
       f"the sound is in step with the picture: starts at {onset} s, the clock says {earliest:.2f} to {latest:.2f} s")
    ok(theirs < mine * 0.05, f"another program's sound is not (1000 Hz strength {theirs:.2f})")
    ok(cap4._sound is not None and cap4._sound.garbled == 0,
       f"no piece of real sound is taken for noise: {cap4._sound.garbled if cap4._sound else '?'} replaced")

    # Windows' capture of one program breaks up after a while, so it is opened anew every 20 seconds: here all the time, with
    # Windows taking a quarter of a second over each new one. The tone must stay whole and as long as it was
    from lolrec import procaudio

    def tone_in(video):
        """How long the tone in the video is, how many 5 ms stretches of silence it has, and its first and last moment."""
        raw = subprocess.run([full_ffmpeg(), "-v", "error", "-i", str(video), "-map", "0:a", "-ac", "1", "-ar", "48000",
                              "-f", "f32le", "-"], capture_output=True).stdout
        pcm = struct.unpack("<%df" % (len(raw) // 4), raw)
        loud = [i for i, x in enumerate(pcm) if abs(x) > AMP / 4]
        inside = pcm[loud[0] + 2400:loud[-1] - 2400] if loud else ()      # (50 ms in from each end)
        silent = sum(1 for i in range(0, len(inside) - 240, 240) if max(abs(x) for x in inside[i:i + 240]) < AMP / 20)
        if not loud:
            return 0.0, silent, None, None
        return (loud[-1] - loud[0]) / 48000, silent, loud[0] / 48000, (loud[-1] + 1) / 48000

    def record_tone(folder):
        """Record the window while "the game" plays the tone. Also returns every piece of sound lolrec got from Windows,
        with Windows' time stamp of it."""
        got, real = [], procaudio.ProcessSound.start

        def noting(self, on_data, timeout=10.0):
            return real(self, lambda chunk, when: (got.append((when, chunk)), on_data(chunk, when)), timeout)
        procaudio.ProcessSound.start = noting
        try:
            w = Window(3)
            cap = w.record(folder)
            w.pump(0.4)
            player = threading.Thread(target=lambda: winsound.PlaySound(wave440, winsound.SND_MEMORY), daemon=True)
            player.start()
            w.pump(1.8)
            player.join(10)
            out = cap.stop()
            w.close()
        finally:
            procaudio.ProcessSound.start = real
        return cap, out, got

    def stamped(got, cap):
        """Where Windows' time stamps put the tone's first and last moment (seconds of video; with the sound placed as the
        video was joined: during the recording it may be up to LIVE_SHIFT_TOLERANCE from where joining afterwards puts it)."""
        shift = cap.live_shift if cap.joined == "live" else cap._audio_t0 - cap._rec_start
        first = last = None
        for when, chunk in got:
            idx = [i // 2 for i, x in enumerate(struct.unpack("<%df" % (len(chunk) // 4), chunk)) if abs(x) > AMP / 4]
            if when is not None and idx:
                first = first if first is not None else when + idx[0] / 48000 - cap._audio_t0 + shift
                last = when + (idx[-1] + 1) / 48000 - cap._audio_t0 + shift
        return first, last

    def in_place(cap, got, start, end):
        """The tone is where Windows' time stamps say it was, within 10 ms at each end (it is put there however late it
        was read, and the time a reopening took is put in front of it)."""
        first, last = stamped(got, cap)
        good = None not in (first, last, start, end) and abs(start - first) <= 0.01 and abs(end - last) <= 0.01
        return good, ("no tone" if None in (first, last, start, end) else
                      f"it starts {(start - first) * 1000:+.0f} ms and ends {(end - last) * 1000:+.0f} ms from where Windows' time stamps put it")

    said = []
    real_log, capture.log = capture.log, lambda m: (said.append(m), real_log(m))
    real_activate = procaudio.ProcessSound._activate

    def slow_activate(self, meanwhile=None):       # Windows taking its time: the old capture must record until it is done
        asked = time.monotonic()
        client = real_activate(self, meanwhile)
        while meanwhile and time.monotonic() - asked < 0.25:
            meanwhile()
            time.sleep(0.005)
        return client

    procaudio.ProcessSound.renew_after, procaudio.ProcessSound._activate = 0.3, slow_activate
    cap7, out7, got7 = record_tone("rec7")
    procaudio.ProcessSound.renew_after, procaudio.ProcessSound._activate = procaudio.RENEW_AFTER, real_activate
    length, silent, start, end = tone_in(out7)
    renewals = cap7._sound.renewals if cap7._sound else 0
    ok(renewals >= 2 and silent <= 2 and abs(length - TONE) < 0.15,
       f"opening the capture anew {renewals} times: the tone stays whole ({silent} silent 5 ms stretches) and {length:.2f} s "
       f"long (played {TONE}); {cap7._mender.mended} gaps smoothed over")
    good, said_where = in_place(cap7, got7, start, end)
    ok(good, f"... and in its place: {said_where}")
    ok(cap7._sound is not None and cap7._sound.raised, "the sound is read at a raised priority (a busy PC must not make it late)")

    # should it break up all the same (here every ninth 10 ms piece is lost), it is mended and opened anew at once
    real_start = procaudio.ProcessSound.start

    def lossy_start(self, on_data, timeout=10.0):
        count = [0]

        def lossy(chunk, when):
            count[0] += 1
            on_data(bytes(len(chunk)) if count[0] % 9 == 0 else chunk, when)
        return real_start(self, lossy, timeout)

    procaudio.ProcessSound.start, capture.BREAKUP_SECONDS = lossy_start, 0.6
    cap8, out8, got8 = record_tone("rec8")
    procaudio.ProcessSound.start, capture.BREAKUP_SECONDS, capture.log = real_start, 5.0, real_log
    length, silent, start, end = tone_in(out8)
    ok(silent <= 2 and abs(length - TONE) < 0.15 and cap8._mender.mended >= 5 and any("breaking up" in m for m in said),
       f"lost pieces are smoothed over ({cap8._mender.mended} gaps, {silent} silent 5 ms stretches, {length:.2f} s of tone) "
       "and the capture is opened anew")
    good, said_where = in_place(cap8, got8, start, end)
    ok(good, f"... and the tone is in its place: {said_where}")

    # pieces that are not sound (seen in real games: 10 ms of full-scale noise) are caught, real sound never is - even
    # sound louder than full scale (float keeps it; the player limits it)
    def floats(xs): return struct.pack("<%df" % len(xs), *xs)
    wave = [math.sin(i / 7) for i in range(960)]
    ok(not procaudio._garbled(floats([x * 0.001 for x in wave])) and not procaudio._garbled(floats([x * 3.9 for x in wave]))
       and not procaudio._garbled(bytes(3840)),
       "quiet sound, sound at 4x full scale and silence are kept")
    as16 = struct.pack("<1920h", *[int(3000 * math.sin(i / 7)) for i in range(1920)])     # 16-bit sound read as float
    ok(procaudio._garbled(os.urandom(3840)) and procaudio._garbled(as16)
       and procaudio._garbled(floats(wave[:500] + [math.nan] + wave[501:])) and procaudio._garbled(floats([math.inf] + wave[1:])),
       "random data, 16-bit sound read as float, a NaN and an infinity are taken for noise")


if "edges" in PARTS:
    w = Window(2)
    # a game that is gone: no sound, a reason, and the picture is still recorded
    real_pid = capture.window_pid
    capture.window_pid = lambda h: 999999
    room = capture.MOOV_PER_PACKET, capture.MOOV_BASE, livejoin.ROOM_SECONDS, livejoin.ROOM_BASE
    # (and too little room kept for the index, both during the recording and afterwards: the old way is used)
    capture.MOOV_PER_PACKET, capture.MOOV_BASE, livejoin.ROOM_SECONDS, livejoin.ROOM_BASE = 0, 64, 0, 64
    cap5 = w.record("rec5")
    w.pump(1.5)
    out5 = cap5.stop()
    capture.MOOV_PER_PACKET, capture.MOOV_BASE, livejoin.ROOM_SECONDS, livejoin.ROOM_BASE = room
    capture.window_pid = real_pid
    ok(out5 is not None and cap5.audio_problem and "not running" in cap5.audio_problem and not has_sound(out5),
       f"no game process -> a video without sound and the reason: {cap5.audio_problem}")
    b = boxes(out5) if out5 else []
    ok(probe(out5).get("duration", 0) > 0.5 and b == ["ftyp", "moov", "free 8", "mdat"],
       f"too little room for the index -> joined the slower way, still a good video with the index at the front: {b}")
    ok(cap5.live_tried and cap5.joined == "end" and not (PROJ / "rec5" / livejoin.NAME).exists(),
       f"... after joining during the recording failed (tried: {cap5.live_tried}, joined: {cap5.joined}), and its file is gone")

    # the start of the video was corrected a lot after joining began: the sound would be off, so it is joined afterwards
    capture.LIVE_RESTARTS = 0       # (or the joining would just start over with it)
    cap6 = w.record("rec6")
    w.pump(1.5)
    tried = cap6.live_tried
    cap6._audio_t0 += 0.1
    out6 = cap6.stop()
    capture.LIVE_RESTARTS = 5
    ok(tried and cap6.joined == "end" and out6 is not None and has_sound(out6) and probe(out6).get("duration", 0) > 1,
       f"sound/picture moment changed by 100 ms -> joined afterwards instead (tried: {tried}, joined: {cap6.joined})")

    # the window closes in the middle of the recording (the game was closed): what was recorded is kept
    cap2 = w.record("rec2")
    w.pump(1.5)               # (long enough to be past a slow start, which would count against the smoothness below)
    w.resize(W + 160, H + 90)     # the window changes size in the middle of the recording
    resized = time.monotonic() - cap2.rec_start
    w.pump(2.0)
    recorded = time.monotonic() - cap2.rec_start
    w.close()                            # the window is gone while ffmpeg still films it
    time.sleep(0.8)
    t = time.monotonic()
    out2 = cap2.stop()
    info2 = probe(out2) if out2 else {}
    ok(out2 is not None and info2.get("duration", 0) > recorded - 0.5 and time.monotonic() - t < 20,
       f"closing the window does not lose the recording: {info2.get('duration')} s saved of {recorded:.1f}, stopped in {time.monotonic() - t:.1f} s")
    rate = new_pictures(out2, resized + 0.2)     # (after the change; the sound runs on a little after the window is gone)
    drawn = [t - cap2.rec_start for t in w.drawn if resized + 0.2 <= t - cap2.rec_start <= recorded]
    drawing = (len(drawn) - 1) / (drawn[-1] - drawn[0]) if len(drawn) > 1 else 0.0     # (see the smoothness check above)
    ok(rate > min(20, 0.7 * drawing), f"the picture goes on after the window changed size: {rate:.1f} new pictures a second (the window itself drew {drawing:.0f} a second)")

    # a window that never appears: nothing is saved, and the reason is told
    cap3 = capture.Capture(dict(cfg, loading_timeout_seconds=0.5), PROJ / "rec3", finder=lambda: None, encoder_file=enc_file)
    cap3.start()
    t = time.monotonic()
    while not cap3.problem and time.monotonic() - t < 10:
        time.sleep(0.05)
    ok(cap3.stop() is None and cap3.problem, f"no window -> no video, with a reason: {cap3.problem}")
    ok(cap3.trouble(100) and cap3.trouble(0) == cap3.problem, "trouble() reports it during a game")

fails = results.count(False)
print(f"{results.count(True)} passed, {fails} failed")
raise SystemExit(1 if fails else 0)
