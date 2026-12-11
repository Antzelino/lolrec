"""Clip sizes. A clip cannot look better than the recording it is cut from, so it should not be much bigger either:
- "Balanced" stays about as big as that stretch of the recording, "Best" at most a quarter bigger;
- "Fit under N MB" is a limit, not a goal: a big limit gives the Best clip, not a file of N MB."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROJ, fake_recording, fresh_project

fresh_project()
from lolrec import clips                       # noqa: E402
from lolrec.ffmpegutil import probe            # noqa: E402

res = []


def ok(c, m):
    res.append(bool(c))
    print(("PASS " if c else "FAIL ") + m, flush=True)


# a recording that is costly to encode again (moving picture with noise), at a modest data rate, as lolrec records
src = fake_recording("noisy", ["-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=15,noise=alls=12:allf=t", "-f", "lavfi", "-i",
                               "sine=frequency=440", "-t", "5", "-c:v", "libx264", "-preset", "veryfast", "-b:v", "2500k",
                               "-maxrate", "5M", "-bufsize", "10M", "-g", "30", "-pix_fmt", "yuv420p", "-c:a", "aac"])
START, LENGTH = 1.0, 3.0     # (long enough to measure a data rate, short enough that five encodes take seconds)
piece = src.stat().st_size * LENGTH / probe(src)["duration"] / 1e6        # MB of the recording in that stretch
info = probe(src)
(PROJ / "out").mkdir()


def clip(quality, length=LENGTH):
    out = PROJ / "out" / "clip.part"
    over = clips._encode(src, out, START, length, quality, info, lambda p: None)
    size, i = out.stat().st_size / 1e6, probe(out)
    out.unlink()
    return size, i, over


balanced, _, _ = clip("balanced")
ok(balanced <= piece * 1.15, f"Balanced: {balanced:.1f} MB for {piece:.1f} MB of recording")
best, _, _ = clip("best")
ok(balanced * 0.95 <= best <= piece * 1.35, f"Best: {best:.1f} MB, at least Balanced and at most about a quarter over the recording")
for limit in (100, 25):
    size, i, over = clip(f"size:{limit}")
    ok(size <= best * 1.05 and not over and i.get("height") == 720, f"'Fit under {limit} MB' is not blown up: {size:.1f} MB at {i.get('height')}p")
size, i, over = clip("size:0.7")
ok(size * 1e6 <= 0.7 * 1024 * 1024 and not over and i.get("height") < 720, f"'Fit under 0.7 MB' still squeezes it in, at a smaller picture: {size:.2f} MB at {i.get('height')}p")
ok(abs(i.get("duration", 0) - LENGTH) < 0.2, f"and it has the right length ({i.get('duration')} s)")
ok(not list((PROJ / "out").iterdir()), "no helper files are left behind")

print(f"{res.count(True)} passed, {res.count(False)} failed")
raise SystemExit(1 if False in res else 0)
