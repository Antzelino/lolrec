"""Smooths over tiny holes in the game's sound: a few thousandths of a second of pure silence in the middle of it, heard as
a tick or, many together, as choppy sound.

They come where the capture of the game's sound is opened anew (procaudio.RENEW_AFTER - every 20 seconds, so that Windows'
capture never gets to the point where it breaks up), and should Windows lose a piece of the sound anyway.

    mender = Mender()
    out = mender.add(chunk)          # returns the sound, mended, a quarter of a second behind
    out = mender.add(silence, True)  # silence the recorder put in where it opened the capture anew (see MAX_OWN_HOLE)
    out = mender.finish()            # ... and the rest of it

The sound is 32-bit float stereo at 48000 Hz (8 bytes a frame); what comes out is as long as what went in."""
from __future__ import annotations

import array

RATE, FRAME = 48000, 8
BLOCK = RATE // 2000          # holes are looked for in blocks of 0.5 ms...
MIN_HOLE = 2 * BLOCK          # ... so any run of pure silence of 1 ms or more is seen (real sound never has that)
MAX_HOLE = RATE // 10         # silences longer than 100 ms are real ones (menus, loading) and are left alone...
# ... except where the recorder made the hole itself, opening the capture anew: on a busy PC Windows can take ~70 ms longer
# to start the new one, and with the silence a new capture starts with, the gap then passed 100 ms (Dec 2026, with the
# processor 90% busy: 1 reopening in ~60)
MAX_OWN_HOLE = RATE // 4
EDGE = RATE // 100            # the 10 ms on each side that say whether there is sound around a hole
SETTLE = RATE * 15 // 100     # a hole is mended once this much sound came after it
DELAY = RATE // 4             # the sound is handed on this much later
_ZERO = bytes(FRAME)
_ZEROS = bytes(BLOCK * FRAME)
QUIET = 1e-4                  # -80 dB: sound no louder than this is as good as silence


def _loud(chunk: bytes) -> bool:
    samples = array.array("f", chunk)
    return bool(samples) and max(max(samples), -min(samples)) > QUIET


class Mender:
    def __init__(self):
        self._buf = bytearray()    # the sound from frame _base on: some already handed on (kept to mend with), rest to come
        self._base = 0             # frame number (since the start) of _buf[0]
        self._sent = 0             # frames handed on
        self._scanned = 0          # frames looked at for holes (a multiple of BLOCK)
        self._run = None           # frame where the silence that is going on started
        self._sound_before = False     # ... and whether there was sound right before it
        self._own = []             # frames where silence the recorder put in for a reopening begins (see add)
        self._holes = []           # [(first frame, frame after)] found, not yet mended
        self.mended = 0            # holes smoothed over
        self.mended_ms = 0.0
        self.too_long = 0          # holes of the recorder's own that were too long to smooth over (the sound is missing)
        self.too_long_ms = 0.0
        self.failed = None         # why mending a hole did not work (the hole is left as it is; the sound goes on)

    def add(self, chunk: bytes, own: bool = False) -> bytes:
        """own: chunk is silence put in for sound that Windows did not hand over while the capture was being opened anew:
        the hole it is part of is smoothed over up to MAX_OWN_HOLE long."""
        if own:
            self._own.append(self._base + len(self._buf) // FRAME)
        self._buf += chunk
        self._scan()
        end = self._base + len(self._buf) // FRAME
        while self._holes and end - self._holes[0][1] >= SETTLE:
            self._try_mend(*self._holes.pop(0))
        return self._hand_on(end - DELAY)

    def finish(self) -> bytes:
        while self._holes:
            self._try_mend(*self._holes.pop(0))
        self._run = None            # (a silence at the very end is not a hole)
        return self._hand_on(self._base + len(self._buf) // FRAME)

    # ---- finding the holes

    def _zero(self, frame: int) -> bool:
        i = (frame - self._base) * FRAME
        return self._buf[i:i + FRAME] == _ZERO

    def _longest(self, a: int, b: int | None = None) -> int:
        """How long the silence from frame a (to b) can be and still be a hole."""
        return MAX_OWN_HOLE if any(a <= f and (b is None or f < b) for f in self._own) else MAX_HOLE

    def _scan(self) -> None:
        end = self._base + len(self._buf) // FRAME
        while self._scanned + BLOCK <= end:
            k = self._scanned
            self._scanned += BLOCK
            i = (k - self._base) * FRAME
            if self._buf[i:i + BLOCK * FRAME] == _ZEROS:
                if self._run is None:
                    a = k
                    while a > self._base and self._zero(a - 1):
                        a -= 1
                    self._run = a
                    self._sound_before = a > self._base and _loud(self._part(max(self._base, a - EDGE), a))
            elif self._run is not None:
                b = k
                while self._zero(b):
                    b += 1
                longest = self._longest(self._run, b)
                if MIN_HOLE <= b - self._run <= longest and self._run > 0:     # (silence at the start is not a hole)
                    self._holes.append((self._run, b))
                elif longest == MAX_OWN_HOLE and b - self._run > longest and self._sound_before:
                    self.too_long += 1
                    self.too_long_ms += (b - self._run) * 1000 / RATE
                self._run = None

    def _hand_on(self, upto: int) -> bytes:
        if self._holes:
            upto = min(upto, self._holes[0][0])
        if self._run is not None and self._scanned - self._run <= self._longest(self._run):
            upto = min(upto, self._run)
        if upto <= self._sent:
            return b""
        out = bytes(self._buf[(self._sent - self._base) * FRAME:(upto - self._base) * FRAME])
        self._sent = upto
        drop = self._sent - self._base - (MAX_HOLE + EDGE)     # enough is kept for the left side of a later hole
        if drop > 0:
            del self._buf[:drop * FRAME]
            self._base += drop
            self._own = [f for f in self._own if f >= self._base]
        return out

    # ---- mending one

    def _part(self, a: int, b: int) -> bytes:
        return bytes(self._buf[(a - self._base) * FRAME:(b - self._base) * FRAME])

    def _try_mend(self, a: int, b: int) -> None:
        try:
            self._mend(a, b)
        except Exception as e:      # (a hole left in is better than the game's sound stopping)
            self.failed = self.failed or repr(e)

    def _mend(self, a: int, b: int) -> None:
        """Fill the hole [a, b) with the sound before it played backwards, fading into the sound after it played
        backwards: both ends join up with what is there, so there is no click and no gap."""
        end = self._base + len(self._buf) // FRAME
        next_hole = self._holes[0][0] if self._holes else (self._run if self._run is not None else end)
        left = max(self._base, a - MAX_HOLE, a - (b - a))       # as much on each side as the hole is long, if there is
        right = min(next_hole, b + (b - a), end)
        if a - left < MIN_HOLE or right - b < MIN_HOLE:
            return
        if not (_loud(self._part(max(self._base, a - EDGE), a)) and _loud(self._part(b, min(next_hole, b + EDGE, end)))):
            return                                               # a silence in near-silence: nothing to mend
        before, after, out = array.array("f"), array.array("f"), array.array("f")
        before.frombytes(self._part(left, a))
        after.frombytes(self._part(b, right))
        n, nl, nr = b - a, len(before) // 2, len(after) // 2
        for i in range(n):
            w = (i + 0.5) / n
            x, y = nl - 1 - i % nl, (n - 1 - i) % nr
            out.append(before[2 * x] * (1 - w) + after[2 * y] * w)
            out.append(before[2 * x + 1] * (1 - w) + after[2 * y + 1] * w)
        self._buf[(a - self._base) * FRAME:(b - self._base) * FRAME] = out.tobytes()
        self.mended += 1
        self.mended_ms += n * 1000 / RATE
