"""Tiny holes in the game's sound (lolrec/soundfix.py) are smoothed over from the sound around them; real silences are
left alone; and what comes out is exactly as long as what went in. And the recorder puts every piece of sound where
Windows' time stamp says it belongs, however late it gets it (capture._audio_loop). Made-up sound, no Windows audio."""
import array
import math
import random
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import WORK                                  # noqa: E402
from lolrec import capture                               # noqa: E402
from lolrec.soundfix import MAX_HOLE, MAX_OWN_HOLE, RATE, Mender      # noqa: E402

res = []


def ok(c, m):
    res.append(bool(c))
    print(("PASS " if c else "FAIL ") + m, flush=True)


F = 8                                                   # bytes a frame: 32-bit float stereo


def sound(n, seed, loud=0.3):
    r = random.Random(seed)
    a = array.array("f")
    for i in range(n):
        v = loud * math.sin(i / 11) + 0.1 * loud * (r.random() - 0.5)
        a.append(v)
        a.append(v * 0.7)
    return bytes(a)


def floats(b):
    a = array.array("f")
    a.frombytes(b)
    return a


def silent_frames(b):
    return sum(1 for i in range(0, len(b), F) if b[i:i + F] == bytes(F))


def punched(b, holes):
    out = bytearray(b)
    for x, y in holes:
        out[x * F:y * F] = bytes((y - x) * F)
    return bytes(out)


def run(data, sizes=(480,)):
    """data through a mender, in pieces."""
    m, out, at = Mender(), bytearray(), 0
    r = random.Random(5)
    while at < len(data):
        size = r.choice(sizes) * F
        out += m.add(data[at:at + size])
        at += size
    out += m.finish()
    return bytes(out), m


N = 4 * RATE
game = sound(N, 2)
r = random.Random(1)
holes, p = [], 30000
while p < N - 30000:                                    # the shapes seen in real recordings: 1 to 40 ms, often close
    length = r.choice([480, 480, 480, 960, 1440, 1920, 100, 64])
    holes.append((p, p + length))
    p += length + r.choice([480, 960, 2400, 4800, 200])

out, m = run(punched(game, holes))
ok(len(out) == len(game) and m.mended == len(holes) and silent_frames(out) == 0,
   f"every hole is filled, the sound is as long as before ({m.mended} of {len(holes)})")
inside = set()
for a, b in holes:
    inside.update(range(a * 2, b * 2))
got, want = floats(out), floats(game)
ok(all(got[i] == want[i] for i in range(len(want)) if i not in inside), "... and nothing outside the holes changes")
ok(max(abs(x) for x in got) <= max(abs(x) for x in want) + 1e-6, "... and the fill is no louder than the sound around it")
out2, _ = run(punched(game, holes), sizes=(480, 1, 960, 4800, 333))
ok(out2 == out, "the same with pieces of odd sizes")

quiet = punched(game, [(50000, 50000 + MAX_HOLE + 2000)])                          # a menu's silence
hush = quiet[:100000 * F] + sound(20000, 4, 0.00005) + quiet[120000 * F:]
hush = punched(hush, [(108000, 108960)])                                        # a short one in near-silence
out, m = run(hush)
ok(out == hush and m.mended == 0, "real silences stay: a long one, and a short one in near-silence")

def run_own(data, a, own):
    """data through a mender as the recorder hands it over where it opened the capture anew at frame a: first the silence
    it put in for the sound Windows did not hand over (`own` frames, marked as its own), then what Windows handed over."""
    m, out, at = Mender(), bytearray(), 0
    while at < len(data) // F:
        size = own if at == a else min(480, a - at) if at < a else 480
        out += m.add(data[at * F:(at + size) * F], at == a)
        at += size
    out += m.finish()
    return bytes(out), m


# where the recorder opened the capture anew, on a busy PC Windows can be slow to start the new one: 90 ms never handed
# over, then the 35 ms of silence a new capture starts with. That is smoothed over too (up to MAX_OWN_HOLE); the same
# silence anywhere else is a real one, and so is a longer one (which is counted for the log)
slow = punched(game, [(60000, 60000 + 6000)])
out, m = run_own(slow, 60000, 4320)
ok(len(out) == len(slow) and m.mended == 1 and silent_frames(out) == 0,
   f"a 125 ms gap where the capture was opened anew is smoothed over ({m.mended} gaps)")
out, m = run(slow)
ok(out == slow and m.mended == 0, "... the same silence anywhere else stays")
long_one = punched(game, [(60000, 60000 + MAX_OWN_HOLE + 2400)])
out, m = run_own(long_one, 60000, MAX_OWN_HOLE)
ok(out == long_one and m.mended == 0 and m.too_long == 1,
   f"... and one longer than {MAX_OWN_HOLE * 1000 // RATE} ms stays and is counted ({m.too_long})")

edges = punched(game, [(0, 4800), (N - 1000, N)])       # silence at the very start and end of a recording
out, m = run(edges)
ok(out == edges, "silence at the start and the end is left alone")

m = Mender()
step, held = 480, []
for at in range(0, RATE * F * 2, step * F):
    held.append((at // F + step, len(m.add(sound(step, at, 0.3)))))
behind = [fed - sum(x for _, x in held[:i + 1]) // F for i, (fed, _) in enumerate(held)]
ok(max(behind) <= RATE // 4 + step, f"the sound is handed on at most a quarter of a second late ({max(behind) / RATE:.2f} s)")


# ---- the recorder puts each piece where Windows' time stamp says. Made up as Windows hands it over: a tone in 10 ms
# pieces, each read 12 ms after its moment - but 150 ms of it read late (lolrec was busy), and at a reopening of the
# capture 50 ms that never come and then 30 ms of silence (what Windows does). On a busy PC this put the game's sound up
# to 0.17 s early or late, with holes too long to smooth over (found Dec 2026); here it happens every time. And at a second
# reopening Windows is slow to start the new capture (on a busy PC it can take ~70 ms longer, Dec 2026): 90 ms that never
# come, then 40 ms of silence - longer than a gap anywhere else is smoothed over.
class Handed:
    """Stands in for procaudio.ProcessSound: hands the planned pieces over at the planned moments."""
    renewals, renew_problem, raised, lost, garbled, flagged = 0, None, True, None, 0, {}

    def __init__(self, cap, plan, reopenings=()):
        self.cap, self.plan, self.reopenings, self._stop = cap, plan, reopenings, threading.Event()

    def reopening_within(self, a, b):
        t0 = self.cap._audio_t0
        return any(t0 + x <= b and a <= t0 + y for x, y in self.reopenings)

    def start(self, on_data):
        def run():
            while self.cap._audio_t0 is None and not self._stop.is_set():
                time.sleep(0.001)
            t0 = self.cap._audio_t0
            for moment, piece, read_at in self.plan:        # (seconds after the sound's start)
                self._stop.wait(max(0.0, t0 + read_at - time.monotonic()))
                if self._stop.is_set():
                    return
                on_data(piece, t0 + moment)
        threading.Thread(target=run, daemon=True).start()

    def stop(self):
        self._stop.set()

    def renew(self):
        pass


PIECE = RATE // 100
plan, k = [], 0
for i in range(int(0.4 * 100), int(1.6 * 100)):          # the tone: from 0.4 to 1.6 s
    moment = i / 100
    piece = bytes(array.array("f", [0.3 * math.sin(2 * math.pi * 440 * (n + i * PIECE) / RATE) for n in range(PIECE) for _ in (0, 1)]))
    if 1.0 <= moment < 1.05 or 1.3 <= moment < 1.39:
        continue                                          # the switch to a new capture: nothing
    if 1.05 <= moment < 1.08 or 1.39 <= moment < 1.43:
        piece = bytes(len(piece))                         # the new capture's first moments: silence
    read_at = moment + 0.012
    if 0.7 <= moment < 0.85:
        read_at = 0.85 + 0.012 + (moment - 0.7) / 100     # lolrec busy: all of these read 0.15 s late, in one go
    plan.append((moment, piece, read_at))
cap = capture.Capture({"record_audio": True}, WORK / "mend-placing")
cap.dir.mkdir(parents=True, exist_ok=True)
capture.FAKE = False                                      # (this test has its own sound, see Handed)
# (silence is filled in this far behind the clock here: on a busy PC this test's own stand-in for Windows can hand pieces
# over later than planned too, and the lateness the check is about must not depend on how busy the PC is)
capture.SOUND_FILL_BEHIND = 1.0
src = Handed(cap, plan, reopenings=[(0.99, 1.01), (1.29, 1.31)])     # (when the capture was being opened anew)
cap._open_sound = lambda q: (src.start(lambda data, when: q.put((data, when))), src)[1]
loop = threading.Thread(target=cap._audio_loop, daemon=True)
loop.start()
while cap._audio_t0 is None or time.monotonic() - cap._audio_t0 < 2.0:
    time.sleep(0.02)
stopped = time.monotonic() - cap._audio_t0
cap._stop.set()
loop.join(30)
raw = subprocess.run([capture.find_ffmpeg(), "-v", "error", "-i", str(cap.audio_file), "-ac", "1", "-ar", str(RATE),
                      "-f", "f32le", "-"], capture_output=True).stdout
pcm = struct.unpack("<%df" % (len(raw) // 4), raw)
loud = [i for i, x in enumerate(pcm) if abs(x) > 0.05]
first, last = (loud[0] / RATE, (loud[-1] + 1) / RATE) if loud else (None, None)
inside = pcm[loud[0] + 480:loud[-1] - 480] if loud else ()
quiet = sum(1 for i in range(0, len(inside) - 240, 240) if max(abs(x) for x in inside[i:i + 240]) < 0.01)
ok(first is not None and abs(first - 0.4) <= 0.003 and abs(last - 1.6) <= 0.003 and quiet == 0,
   f"each piece of sound is where its time stamp says, however late it came: the tone is at {first} to {last} s "
   f"(0.4 to 1.6 s), {quiet} silent 5 ms stretches in it ({cap._mender.mended} gaps smoothed over)")
around = pcm[int(1.28 * RATE):int(1.46 * RATE)]
slow = sum(1 for i in range(0, len(around) - 240, 240) if max(abs(x) for x in around[i:i + 240]) < 0.01)
ok(loud and slow == 0, f"... also where Windows was slow to start the new capture (130 ms without sound): {slow} silent "
                       "5 ms stretches there")
ok(cap._audio_ok and abs(len(pcm) / RATE - stopped) < 0.1,
   f"... and the sound file runs to the end of the recording ({len(pcm) / RATE:.2f} s, stopped at {stopped:.2f} s)")

print(f"{res.count(True)} passed, {res.count(False)} failed")
raise SystemExit(1 if False in res else 0)
