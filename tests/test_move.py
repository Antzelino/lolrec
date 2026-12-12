"""Changing the games or clips folder moves lolrec's videos there (lolrec/move.py), and nothing gets lost:
only lolrec's own videos move; on the same drive they are renamed, to another drive copied and then deleted; there must be
room; a failure or a crash leaves every video in one of the two folders (and undoes a half-done move); it waits while a game
is recorded, and also takes the game recorded meanwhile. "Another drive" and "free space" are stood in for here."""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PROJ, fresh_project

fresh_project()
from lolrec import config, move, status                 # noqa: E402
from lolrec.storage import CLIPS_DB, GAMES_DB, MOVING, iter_games, save_game     # noqa: E402

res = []


def ok(c, m):
    res.append(bool(c))
    print(("PASS " if c else "FAIL ") + m, flush=True)


def video(folder: Path, name: str, size=150_000) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / name
    f.write_bytes(os.urandom(size))
    return f


def game(lib: Path, gid: str, with_video=True) -> None:
    v = video(lib, f"{gid}.mp4") if with_video else None
    save_game({"id": gid, "status": "complete", "folder": str(lib), "players": [], "markers": [],
               "video": {"file": v.name, "size": v.stat().st_size, "offset": 1.0} if v else None})


def clip(folder: Path, cid: str, name: str) -> None:
    v = video(folder, f"{name}.mp4", 40_000)
    CLIPS_DB.mkdir(parents=True, exist_ok=True)
    (CLIPS_DB / f"{cid}.json").write_text(json.dumps({"id": cid, "name": name, "file": v.name, "bytes": v.stat().st_size,
                                                       "createdAt": f"2026-12-0{len(cid)}T10:00:00"}), encoding="utf-8")


def finish(limit=30):
    t = time.time()
    while MOVING.is_set() and time.time() - t < limit:
        time.sleep(0.05)
    return move.status_now()


def games_in(lib) -> list:
    return sorted(gid for gid, _ in iter_games(Path(lib)))


cfg = config.load_config
A = Path(cfg()["library_dir"])          # PROJ/games
game(A, "2026-12-01_10-00-00_Ahri")
game(A, "2026-12-02_10-00-00_Zed")
game(A, "2026-12-03_10-00-00_Lux", with_video=False)      # events only
clip(A / "clips", "c1", "Ahri penta")
(A / "notes.txt").write_text("mine")
video(A, "holiday.mp4", 151_234)                          # somebody else's video in the same folder
ALL = ["2026-12-01_10-00-00_Ahri", "2026-12-02_10-00-00_Zed", "2026-12-03_10-00-00_Lux"]
ok(games_in(A) == ALL, "three games to start with")

# ---------------------------------------------------------------- same drive: renamed
B = PROJ / "moved games"
p = move.plan(cfg(), str(B), "")
ok(p["games"] == 2 and p["clips"] == 1 and p["copyBytes"] == 0 and not p["short"], f"the plan: 2 videos and 1 clip, nothing to copy: {p}")
move.start(cfg(), str(B), "")
st = finish()
c = cfg()
ok(st["state"] == "done" and c["library_dir"] == str(B) and c["clips_dir"] == str(B / "clips"), f"moved, and the folders switched: {st}")
ok(games_in(B) == ALL and games_in(A) == [], "all three games are in the new folder (the one without video too)")
ok(sorted(f.name for f in B.iterdir() if f.is_file()) == ["2026-12-01_10-00-00_Ahri.mp4", "2026-12-02_10-00-00_Zed.mp4"]
   and (B / "clips" / "Ahri penta.mp4").is_file(), "the videos and the clip are there")
ok(sorted(f.name for f in A.iterdir()) == ["holiday.mp4", "notes.txt"], f"only lolrec's own files moved; the empty clips folder is gone: {[f.name for f in A.iterdir()]}")
ok(not move.JOURNAL.exists(), "nothing is left of the plan")

# ---------------------------------------------------------------- another drive: copied, then the originals deleted
real_device, real_disk = move._device, move.disk
move._device = lambda p: 2 if "other drive" in str(p) else 1
C = PROJ / "other drive" / "games"
sizes = {f.name: f.stat().st_size for f in B.glob("*.mp4")}
p = move.plan(cfg(), str(C), "")
ok(p["copyBytes"] == p["bytes"] > 0, f"to another drive everything is copied: {p['copyBytes']} bytes")
move.start(cfg(), str(C), "")
st = finish()
ok(st["state"] == "done" and cfg()["library_dir"] == str(C) and games_in(C) == ALL, f"copied to the other drive: {st}")
ok({f.name: f.stat().st_size for f in C.glob("*.mp4")} == sizes and not list(B.glob("*.mp4")) and not list(C.rglob("*" + move.PART)),
   "same files and sizes there, the originals gone, no half copies")

# ---------------------------------------------------------------- not enough room
move.disk = lambda folder: {"free": 1_000_000, "total": 10**12, "drive": "Q:"}
before = json.loads(config.CONFIG_PATH.read_text(encoding="utf-8"))
try:
    move.start(cfg(), str(B), "")
    ok(False, "a move that does not fit is refused")
except move.MoveError as e:
    ok("Not enough room" in str(e) and "Q:" in str(e), f"a move that does not fit is refused before it starts: {e}")
ok(json.loads(config.CONFIG_PATH.read_text(encoding="utf-8")) == before and games_in(C) == ALL, "...and nothing changed")
move.disk = real_disk

# ---------------------------------------------------------------- it fails halfway: undone, everything still in the old folder
real_copy, copied = move._copy, []


def failing_copy(src, dst):
    if copied:
        raise OSError(28, "There is not enough space on the disk")
    real_copy(src, dst)
    copied.append(dst)


move._copy = failing_copy
move.start(cfg(), str(B), "")
st = finish()
ok(st["state"] == "error" and "Nothing was moved" in st["error"] and "space" in st["error"], f"a failure is reported: {st.get('error')}")
ok(cfg()["library_dir"] == str(C) and games_in(C) == ALL and len(list(C.glob("*.mp4"))) == 2, "every video is still in the old folder, which stays the folder")
ok(copied and not copied[0].exists() and not list(B.rglob("*.mp4")), "the copy that was made is removed again")
move._copy = real_copy

# ---------------------------------------------------------------- names already taken in the new folder
D = PROJ / "other drive" / "taken"
video(D, "2026-12-01_10-00-00_Ahri.mp4", 999)                                   # another file of that name
D.mkdir(exist_ok=True)
(D / "2026-12-02_10-00-00_Zed.mp4").write_bytes((C / "2026-12-02_10-00-00_Zed.mp4").read_bytes())   # the same video, there already
move.start(cfg(), str(D), "")
st = finish()
ok(st["state"] == "done" and games_in(D) == ALL, f"moved next to files that were there: {st}")
ok((D / "2026-12-01_10-00-00_Ahri.mp4").stat().st_size == 999 and (D / "2026-12-01_10-00-00_Ahri (2).mp4").is_file(),
   "a different file of the same name is kept; the video gets a name of its own")
rec = json.loads((GAMES_DB / "2026-12-01_10-00-00_Ahri.json").read_text(encoding="utf-8"))
ok(rec["video"]["file"] == "2026-12-01_10-00-00_Ahri (2).mp4" and rec["folder"] == str(D), "its record knows the new name")
ok(not list(C.glob("*.mp4")), "the video that was there already was not copied twice, and its original is gone")

# ---------------------------------------------------------------- the clips folder alone
E = PROJ / "own clips"
move.start(cfg(), None, str(E))
st = finish()
ok(st["state"] == "done" and cfg()["clips_dir"] == str(E) and (E / "Ahri penta.mp4").is_file() and games_in(D) == ALL,
   f"changing only the clips folder moves only the clips: {st}")

# ---------------------------------------------------------------- never during a game
move._device = real_device
status.set_state("recording")
move.start(cfg(), str(B), None)                          # (the clips folder of your own is not changed)
time.sleep(1.0)       # (nothing to wait for: it must NOT happen)
st = move.status_now()
ok(st["state"] == "waiting" and cfg()["library_dir"] == str(D) and len(list(D.glob("*.mp4"))) == 3, f"while a game is recorded it waits: {st['state']}")
game(D, "2026-12-04_10-00-00_Garen")                     # the game being recorded is saved in the old folder
status.set_state("waiting")
st = finish()
ok(st["state"] == "done" and games_in(B) == sorted(ALL + ["2026-12-04_10-00-00_Garen"]), "after the game it moves, the new game too")
ok(cfg()["clips_dir"] == str(E) and (E / "Ahri penta.mp4").is_file(), "a clips folder of your own stays where it is")

# ---------------------------------------------------------------- the server refuses what would get in the way, while it moves
from lolrec.server import app        # noqa: E402
web = app.test_client()
H = {"X-LolRec": "1", "Host": "127.0.0.1"}
status.set_state("recording")
move.start(cfg(), str(D), "")
r1 = web.delete("/api/games/2026-12-04_10-00-00_Garen", headers=H)
r2 = web.post("/api/settings", headers=H, json={"library_dir": str(PROJ / "third")})
r3 = web.post("/api/clips", headers=H, json={"gameId": "2026-12-04_10-00-00_Garen", "start": 0, "end": 1})
r4 = web.get("/api/settings", headers=H).get_json()
ok(r1.status_code == 409 and r2.status_code == 409 and r3.status_code == 400 and "being moved" in r3.get_json()["error"],
   f"no deleting, no other folder and no new clip while the videos are moved: {r1.status_code} {r2.status_code} {r3.get_json()}")
ok(r4["move"]["state"] == "waiting" and r4["library_dir"] == str(B), "Settings show the move waiting; the folder is the old one until it is done")
r5 = web.post("/api/settings", headers=H, json={"seek_lead_seconds": 2})
ok(r5.status_code == 200 and cfg()["seek_lead_seconds"] == 2, "other settings can still be saved meanwhile")
status.set_state("waiting")
finish()
r6 = web.get("/api/folders", query_string={"library_dir": str(PROJ / "nothing here"), "clips_dir": ""}, headers=H).get_json()
ok(r6["plan"]["games"] == 3 and r6["drives"]["games"]["free"] > 0, f"the page can ask what a folder would get, and its free space: {r6['plan']['games']}")
r7 = web.post("/api/settings", headers=H, json={"library_dir": str(PROJ / "empty"), "clips_dir": str(E)})
ok(r7.status_code == 200 and r7.get_json()["move"]["state"] in ("waiting", "moving", "done"), "a Save that moves answers at once, saying so")
finish()
r8 = web.post("/api/settings", headers=H, json={"library_dir": str(D), "clips_dir": str(E)})
finish()
ok(cfg()["library_dir"] == str(D) and games_in(D) == sorted(ALL + ["2026-12-04_10-00-00_Garen"]), "and back")
EMPTY = PROJ / "nothing at all"
for f in GAMES_DB.glob("*.json"):
    f.rename(f.with_suffix(".bak"))
r9 = web.post("/api/settings", headers=H, json={"library_dir": str(EMPTY), "clips_dir": str(E)})
ok(r9.status_code == 200 and cfg()["library_dir"] == str(EMPTY) and not MOVING.is_set(), "with nothing to move the folder just changes")
for f in GAMES_DB.glob("*.bak"):
    f.rename(f.with_suffix(".json"))
config.update_config({"library_dir": str(D)})

# ---------------------------------------------------------------- lolrec closed in the middle: the next start tidies up
src = D / "2026-12-04_10-00-00_Garen.mp4"
half = PROJ / "half" / src.name
half.parent.mkdir()
half.write_bytes(src.read_bytes())
(half.parent / (src.name + move.PART)).write_bytes(b"x")
renamed_src, renamed_dst = D / "2026-12-02_10-00-00_Zed.mp4", PROJ / "half" / "2026-12-02_10-00-00_Zed.mp4"
renamed_src.rename(renamed_dst)
move.JOURNAL.parent.mkdir(parents=True, exist_ok=True)
move.JOURNAL.write_text(json.dumps({"phase": "copy", "updates": {}, "items": [
    {"src": str(src), "dst": str(half), "how": "copy"}, {"src": str(renamed_src), "dst": str(renamed_dst), "how": "rename"}]}))
move.recover()
ok(src.is_file() and not half.exists() and not list(half.parent.glob("*" + move.PART)) and renamed_src.is_file() and not renamed_dst.exists()
   and not move.JOURNAL.exists(), "a move cut short before the switch is undone: copies removed, renamed videos back")
half.write_bytes(src.read_bytes())
move.JOURNAL.write_text(json.dumps({"phase": "delete", "updates": {}, "items": [{"src": str(src), "dst": str(half), "how": "copy"}]}))
move.recover()
ok(not src.exists() and half.is_file(), "after the switch, the originals left over are deleted (their copies are complete)")

# ---------------------------------------------------------------- a game whose folder was changed while it was recorded
from lolrec import session                # noqa: E402
s = session.Session.__new__(session.Session)
s.library, s.id, s.game = D, "2026-12-05_10-00-00_Ashe", {"folder": str(D)}
config.update_config({"library_dir": str(B)})
raw = video(PROJ / "rec", "video.mp4")
dest = s._store_video(raw)
ok(dest == B / "2026-12-05_10-00-00_Ashe.mp4" and dest.is_file() and s.game["folder"] == str(B),
   "a game is saved in the folder that is chosen when it ends")

print(f"{res.count(True)} passed, {res.count(False)} failed")
sys.exit(0 if all(res) else 1)
