"""Tiny holes in the game's sound (lolrec/soundfix.py) are smoothed over from the sound around them; real silences are
left alone; and what comes out is exactly as long as what went in. Made-up sound, no Windows audio."""
import array
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lolrec.soundfix import MAX_HOLE, RATE, Mender      # noqa: E402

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

edges = punched(game, [(0, 4800), (N - 1000, N)])       # silence at the very start and end of a recording
out, m = run(edges)
ok(out == edges, "silence at the start and the end is left alone")

m = Mender()
step, held = 480, []
for at in range(0, RATE * F * 2, step * F):
    held.append((at // F + step, len(m.add(sound(step, at, 0.3)))))
behind = [fed - sum(x for _, x in held[:i + 1]) // F for i, (fed, _) in enumerate(held)]
ok(max(behind) <= RATE // 4 + step, f"the sound is handed on at most a quarter of a second late ({max(behind) / RATE:.2f} s)")

print(f"{res.count(True)} passed, {res.count(False)} failed")
raise SystemExit(1 if False in res else 0)
