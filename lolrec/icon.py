"""lolrec's icon, drawn in code (no image files to ship): a dark tile with a gold ring - a "record" button in the
viewer's colours. While a game is being recorded the dot in the middle turns red.

Used for the tray icon, the exe's icon (build.py) and the browser tab (favicon). Standard library only."""
from __future__ import annotations

import math
import struct

BG = (0x1c, 0x1c, 0x1f)
EDGE = (0x3a, 0x3a, 0x42)
GOLD = (0xc8, 0xaa, 0x6e)
RED = (0xe5, 0x48, 0x4d)
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 256)


def _cover(d: float) -> float:
    """Signed distance (pixels, negative inside) -> how much of the pixel the shape covers (anti-aliasing)."""
    return min(1.0, max(0.0, 0.5 - d))


def _over(dst, rgb, a):
    """Paint colour rgb with coverage a over the pixel dst = [r, g, b, alpha] (straight alpha, 0..1)."""
    if a <= 0:
        return
    da = dst[3]
    oa = a + da * (1 - a)
    for i in range(3):
        dst[i] = (rgb[i] * a + dst[i] * da * (1 - a)) / oa
    dst[3] = oa


def pixels(size: int, recording: bool = False) -> list:
    """Rows (top first) of (r, g, b, a) 0..255."""
    s = float(size)
    c = s / 2
    half, rad = s / 2, s * 0.22                     # the tile: the whole square, rounded corners
    ring_r, ring_w = s * 0.31, max(1.3, s * 0.085)  # gold ring
    dot_r = s * (0.17 if recording else 0.12)
    dot = RED if recording else GOLD
    rows = []
    for y in range(size):
        row = []
        for x in range(size):
            px, py = x + 0.5 - c, y + 0.5 - c
            qx, qy = abs(px) - (half - rad), abs(py) - (half - rad)
            box = math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - rad
            dist = math.hypot(px, py)
            p = [0.0, 0.0, 0.0, 0.0]
            _over(p, EDGE, _cover(box))
            _over(p, BG, _cover(box + max(1.0, s / 32)))            # 1 px lighter edge so the tile shows on dark taskbars
            _over(p, GOLD, _cover(abs(dist - ring_r) - ring_w / 2))
            _over(p, dot, _cover(dist - dot_r))
            row.append(tuple(min(255, round(v)) for v in p[:3]) + (min(255, round(p[3] * 255)),))
        rows.append(row)
    return rows


def dib(size: int, recording: bool = False) -> bytes:
    """One icon image in the format inside .ico files (BITMAPINFOHEADER + 32-bit BGRA rows + AND mask).
    Windows' CreateIconFromResourceEx takes exactly this."""
    rows = pixels(size, recording)
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    color = b"".join(bytes((b, g, r, a)) for row in reversed(rows) for (r, g, b, a) in row)
    mask_row = ((size + 31) // 32) * 4
    return header + color + bytes(mask_row * size)   # mask all 0: the alpha channel decides


def png(size: int, recording: bool = False) -> bytes:
    """The icon as a PNG file (.ico files store their 256 px image this way: much smaller)."""
    import zlib
    raw = b"".join(bytes([0]) + bytes(v for px in row for v in px) for row in pixels(size, recording))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (bytes([0x89]) + b"PNG" + bytes([13, 10, 26, 10]) + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def ico(recording: bool = False, sizes=ICO_SIZES) -> bytes:
    images = [png(n, recording) if n >= 256 else dib(n, recording) for n in sizes]
    out = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    for n, img in zip(sizes, images):
        out += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(img), offset)
        offset += len(img)
    return out + b"".join(images)


_cache: dict = {}


def favicon() -> bytes:
    if "fav" not in _cache:
        _cache["fav"] = ico(sizes=(16, 32, 48))
    return _cache["fav"]


def write_ico(path) -> None:
    """Save the icon as a .ico file (for the exe's icon, see build.py), if it is not there yet."""
    from pathlib import Path
    path = Path(path)
    data = ico()
    if path.is_file() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
